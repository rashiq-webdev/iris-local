"""The private-VPN connection for Iris (a third listener next to Tailscale Serve and the home-network listener).

The owner's phone and this PC are peers of a private WireGuard network (the PC and the phone each have an address
there; a shared hub forwards only between peers). This listener answers on the PC's VPN address only, with a real
certificate for the owner's VPN domain, so the phone reaches Iris without Tailscale. OFF by default
(setting connect_vpn_enabled); turn it on with `iris-settings vpn on`. Tailscale keeps working unchanged.

The hub is treated as untrusted: a source address is NOT proof of identity (a hub can forge one). So, default-deny:
- Only the configured peer addresses, only on the configured VPN address and domain (Host header).
- Never a forwarded, Tailscale or "transport" header, never an Authorization header (the transport is set only here,
  in the ASGI scope; nothing a client sends can set it); never the sign-in pages, the desktop app's session or the
  helpers, and never pairing: a device is paired over Tailscale or the home network, then used here.
- Every request needs a credential: a fresh signature by the pinned key of a paired device (the same check as the
  home network, web.device_ok), or a web cookie that a SIGNED /app/login made over this listener (web sessions are
  bound to the transport they were created on). Only the health check needs none.
- Web sockets are checked again every second: a removed device, an ended session or a changed key closes them.

Runs inside the main server's event loop as one more uvicorn server; a failure here never stops the main server.
"""
import asyncio
import contextlib
import datetime
import hashlib
import ipaddress
import json
import re
import socket
import time
from pathlib import Path

from . import state
from .branding import ASSISTANT_NAME

DEFAULT_BIND = "10.77.0.2"
DEFAULT_PORT = 443
DEFAULT_PEERS = ("10.77.0.3",)
MAIN_PORT = 8765
RETRY_SECONDS = 15
# Never answered on the VPN: web sign-ins, the desktop app's session and helpers (this PC only), pairing and
# registration (pairing is Tailscale / home network only). /app/login is open on purpose: it needs a signed device key.
CLOSED = ("/login", "/local-login", "/app/register", "/connect/pair", "/connect/pair/begin", "/api/v1/session", "/api/v1/events", "/helper/",
          "/api/v1/connect/pcs", "/api/v1/connect/pcs/")  # other PCs (pc_link): a phone never reaches them through this one
OPEN = {("GET", "/api/v1/health")}  # no credential needed (answers peers only)
# Header names that are refused outright, and prefixes of them (X-Forwarded-*, Tailscale-*, anything that looks like a
# transport marker). The server never reads them for the VPN; refusing them says "someone is trying something".
REFUSED_HEADERS = (b"authorization", b"proxy-authorization", b"cookie2", b"forwarded", b"x-real-ip",
                   b"x-original-forwarded-for", b"x-client-ip", b"true-client-ip", b"cf-connecting-ip")
REFUSED_PREFIXES = (b"x-forwarded-", b"tailscale-", b"x-jarvis-transport", b"x-jarvis-via", b"x-jarvis-vpn",
                    b"jarvis_", b"jarvis-transport", b"x-transport")
# Headers the app and the guard must read the same way: a repeated one could show the guard one value and the app
# another.
SINGLE_HEADERS = (b"x-jarvis-device", b"x-jarvis-sig", b"x-jarvis-sig2", b"cookie", b"host")
_HOST_NAME = re.compile(r"(?=.{1,253}$)([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?)(\.[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?)+")
_PRIVATE = tuple(ipaddress.IPv4Network(block) for block in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"))

_state = {"server": None, "task": None, "error": "", "port": 0, "bind": "", "config": None,
          "restarts": 0, "last_restart": ""}


def address_up(bind):
    """Whether `bind` is an address of this PC right now (the tunnel is up). Checked before a listener is built, so
    a tunnel that is down costs one cheap socket probe per retry, never the private key or an audit entry."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
            probe.bind((bind, 0))
        return True
    except OSError:
        return False


def private_ipv4(value):
    """A private IPv4 address (not 0.0.0.0, loopback or link-local), as text. "" for anything else."""
    try:
        address = ipaddress.ip_address(str(value).strip())
    except ValueError:
        return ""
    if address.version != 4 or address.is_loopback or address.is_unspecified or address.is_link_local \
            or address.is_multicast:
        return ""
    return str(address) if any(address in network for network in _PRIVATE) else ""


def clean_domain(value):
    """A lower-case DNS name with at least one dot, or "" (it names a certificate file, so it is strict)."""
    text = str(value or "").strip().lower().rstrip(".")
    return text if _HOST_NAME.fullmatch(text) and ".." not in text else ""


def default_cert_dir():
    return state.ROOT / "certs" / "production" / "certificates"


def settings():
    """The configuration, read now (never cached; tests and the CLI change it). "problems" lists what is wrong
    with it: the listener refuses to start with any."""
    data = state.load_settings()
    problems = []
    bind = private_ipv4(data.get("connect_vpn_bind") or DEFAULT_BIND)
    if not bind:
        problems.append("connect_vpn_bind must be a private IPv4 address of this PC (never 0.0.0.0 or localhost)")
    try:
        wanted_port = data.get("connect_vpn_port")
        port = DEFAULT_PORT if wanted_port in (None, "") else int(wanted_port)
    except (TypeError, ValueError):
        port = 0
    if not 1 <= port <= 65535 or port == MAIN_PORT:
        problems.append(f"connect_vpn_port must be 1-65535 and not {ASSISTANT_NAME}'s own port")
        port = DEFAULT_PORT
    domain = clean_domain(data.get("connect_vpn_domain"))
    if not domain:
        problems.append("connect_vpn_domain is not set (the name on the certificate, for example host.duckdns.org)")
    raw_peers = data.get("connect_vpn_peers")
    raw_peers = list(DEFAULT_PEERS) if raw_peers is None else raw_peers
    peers = []
    for item in raw_peers if isinstance(raw_peers, (list, tuple)) else []:
        clean = private_ipv4(item)
        if not clean or clean == bind:
            problems.append(f"connect_vpn_peers has an entry that isn't a private peer address: {str(item)[:40]!r}")
        elif clean not in peers:
            peers.append(clean)
    if not peers:
        problems.append("connect_vpn_peers is empty")
    folder = str(data.get("connect_vpn_cert_dir") or "").strip()
    cert_dir = Path(folder) if folder else default_cert_dir()
    return {"enabled": data.get("connect_vpn_enabled") is True, "bind": bind or DEFAULT_BIND, "port": port,
            "domain": domain, "peers": peers, "cert_dir": cert_dir, "problems": problems}


def cert_paths(config):
    return config["cert_dir"] / f"{config['domain']}.crt", config["cert_dir"] / f"{config['domain']}.key"


def check_cert(config):
    """(problem, expires) for the certificate files. Reads the public certificate only; the private key is just
    checked to exist (the TLS listener reads it once, when it starts)."""
    if not config["domain"]:
        return "No domain is set.", ""
    crt, key = cert_paths(config)
    if not crt.is_file() or not key.is_file():
        return f"No certificate for {config['domain']} in {config['cert_dir']} (needs {crt.name} and {key.name}).", ""
    try:
        from cryptography import x509

        cert = x509.load_pem_x509_certificate(crt.read_bytes())
        names = cert.extensions.get_extension_for_class(x509.SubjectAlternativeName).value.get_values_for_type(
            x509.DNSName)
        ends = getattr(cert, "not_valid_after_utc", None) or cert.not_valid_after.replace(
            tzinfo=datetime.timezone.utc)
    except Exception as error:  # noqa: BLE001 - any unreadable certificate is the same answer
        return f"The certificate couldn't be read: {type(error).__name__}", ""
    if config["domain"] not in [name.lower() for name in names]:
        return f"The certificate isn't for {config['domain']}.", ""
    if ends <= datetime.datetime.now(datetime.timezone.utc):
        return f"The certificate has expired: renew it, then restart {ASSISTANT_NAME}.", ends.date().isoformat()
    return "", ends.date().isoformat()


def public_origin(config=None):
    """https://<domain>[:port]: where the phone reaches this listener (and the wss:// base for Iris Live)."""
    config = config or settings()
    port = "" if config["port"] == 443 else f":{config['port']}"
    return f"https://{config['domain']}{port}" if config["domain"] else ""


def _pin_digest(public_key):
    return hashlib.sha256(public_key.encode("utf-8")).digest()


_audit_window = {"at": 0.0, "count": 0}


def _audit_refusal(why, path):
    """Audit a refusal, at most 20 a minute (a misbehaving hub could otherwise fill the log)."""
    now = time.monotonic()
    if now - _audit_window["at"] > 60:
        _audit_window.update(at=now, count=0)
    _audit_window["count"] += 1
    if _audit_window["count"] <= 20:
        state.audit("connect_vpn", "refused", {"why": why, "path": path[:80]})


async def _refuse(send, status, message):
    body = json.dumps({"error": message}).encode()
    await send({"type": "http.response.start", "status": status,
                "headers": [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode()),
                            (b"x-jarvis-vpn-refused", b"1")]})  # not the LAN marker: the phone must not misread it
    await send({"type": "http.response.body", "body": body})


def _session_cookie(headers):
    from starlette.requests import cookie_parser

    return cookie_parser(headers.get(b"cookie", b"").decode("latin-1")).get("jarvis_call", "")


class VpnGuard:
    """ASGI wrapper for the VPN listener: default-deny (module docstring). It marks allowed requests with
    scope["jarvis_transport"] = "vpn", which web.transport reads; nothing else can set it."""

    def __init__(self, app, config=None):
        self.app = app
        config = config or settings()
        self.bind, self.domain = config["bind"], config["domain"]
        self.port = config.get("port", DEFAULT_PORT)
        self.peers = frozenset(config["peers"])

    async def __call__(self, scope, receive, send):
        kind = scope.get("type")
        if kind == "lifespan":
            return await self.app(scope, receive, send)
        if kind not in ("http", "websocket"):
            return None
        why = self.refusal(scope)
        if why and why[0] != "ok":
            _audit_refusal(why[1], scope.get("path", ""))
            if kind == "websocket":
                await send({"type": "websocket.close", "code": 4403})
                return None
            return await _refuse(send, *why)
        if why and why[2] and kind == "http" and why[5] is not None:  # the signature covers the body: check it first
            from . import connect_identity

            receive, bad = await connect_identity.signed_body(scope, receive, why[5])
            if bad:
                _audit_refusal(bad[1], scope.get("path", ""))
                return await _refuse(send, *bad)
        # Everything a client could have put under a "jarvis_" key is dropped; only this guard sets them.
        marked = {key: value for key, value in scope.items() if not str(key).startswith("jarvis_")}
        marked["jarvis_transport"] = "vpn"
        if why:
            from . import app_devices

            _, who, signed_device, _, _, _ = why
            if signed_device:
                marked["jarvis_device_ok"] = True  # a fresh signature by the pinned key: web.device_ok uses this
            app_devices.mark_seen(who, "vpn")
            if kind == "websocket":
                return await self._websocket(marked, receive, send, why)
        return await self.app(marked, receive, send)

    async def _websocket(self, scope, receive, send, identity):
        _, device_id, signed_device, pin, token, _ = identity
        finished = False
        revoked = False
        headers = dict(scope["headers"])
        key = headers.get(b"x-jarvis-device", b"").decode("latin-1")

        def still_allowed():
            from . import app_devices

            if signed_device:
                item = app_devices.device(key)
                return (item is not None and item.get("id") == device_id and isinstance(item.get("public_key"), str)
                        and _pin_digest(item["public_key"]) == pin)
            import voice_call_server as srv

            entry = srv._sessions.entry(token)
            return bool(entry and entry.get("exp", 0) > time.time() and entry.get("via") == "vpn"
                        and entry.get("device") == device_id and app_devices.exists(device_id))

        async def checked_receive():
            nonlocal finished
            message = await receive()
            if message["type"] == "websocket.disconnect":
                finished = True
            return message

        async def checked_send(message):
            nonlocal finished
            if revoked:
                return
            if message["type"] == "websocket.close" or (
                    message["type"] == "websocket.http.response.body" and not message.get("more_body")):
                finished = True
            await send(message)

        async def run_app():
            try:
                return await self.app(scope, checked_receive, checked_send)
            finally:
                if revoked and not finished:
                    await send({"type": "websocket.close", "code": 4403})

        # Poll once a second: the device and session lookups read the stores (from disk).
        task = asyncio.create_task(run_app())
        try:
            while True:
                done, _ = await asyncio.wait((task,), timeout=1)
                if done:
                    return task.result()
                if not finished and not still_allowed():
                    revoked = True
                    break
        finally:
            if not task.done():
                task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await task

    def refusal(self, scope):
        """A refusal (status, message), None for an open route, or ("ok", device id, signed?, pin, session token,
        signed body hash: None when the signature does not cover the body)."""
        client = (scope.get("client") or ("", 0))[0]
        try:
            address = ipaddress.ip_address(str(client).split("%")[0])
            if address.version == 6 and address.ipv4_mapped:
                address = address.ipv4_mapped
            client = str(address)
        except ValueError:
            return 403, "Only the paired VPN peers."
        if client not in self.peers:
            return 403, "Only the paired VPN peers."
        if (scope.get("server") or ("", 0))[0] != self.bind:
            return 403, "Not the VPN address."
        raw = list(scope.get("headers") or [])
        headers = dict(raw)
        names = [name.lower() for name, _ in raw]
        if any(name in REFUSED_HEADERS or name.startswith(REFUSED_PREFIXES) for name in names):
            return 403, "Not on the VPN connection."
        if any(names.count(name) > 1 for name in SINGLE_HEADERS):
            return 400, "Repeated header."
        authority = headers.get(b"host", b"").decode("latin-1").lower()
        # The whole Host header: the name, or the name with the port this listener really serves (never "name:anything").
        if not self.domain or authority not in (self.domain, f"{self.domain}:{self.port}"):
            return 403, "Not the VPN address."
        path = scope.get("path", "")
        if any(path == closed or (closed.endswith("/") and path.startswith(closed)) for closed in CLOSED):
            return 403, "Not on the VPN connection."
        method = scope.get("method", "GET") if scope.get("type") == "http" else "GET"
        if scope.get("type") == "http" and (method, path) in OPEN:
            return None
        from . import app_devices, connect_identity

        key = headers.get(b"x-jarvis-device", b"").decode("latin-1")
        if key:  # a paired device's own request: its key AND a fresh signature by the key pinned for it
            item = app_devices.device(key)
            if item is None:
                return 401, "Unknown device."
            public_key = item.get("public_key")
            if not public_key:
                return 401, "This device has no pinned key yet."
            good, why, body_hash = connect_identity.check_request(item, method, connect_identity.path_of(scope),
                                                                  connect_identity.text_headers(raw))
            if good and scope.get("type") == "websocket" and body_hash not in (None, connect_identity.EMPTY_BODY):
                good, why = False, "bad signature"  # a WebSocket request has no body
            if not good:
                return 401, why
            return "ok", item["id"], True, _pin_digest(public_key), "", body_hash
        token = _session_cookie(headers)  # the window's own request: a session a signed /app/login made here
        if token:
            import voice_call_server as srv

            entry = srv._sessions.entry(token)
            if (entry and entry.get("exp", 0) > time.time() and entry.get("via") == "vpn" and entry.get("device")
                    and app_devices.exists(entry["device"])):
                return "ok", entry["device"], False, b"", token, None
        return 401, "Signed-in devices only."


async def stop():
    server, task = _state["server"], _state["task"]
    _state.update(server=None, task=None, port=0, bind="", config=None)
    if server is not None:
        server.should_exit = True
        if task is not None:
            try:
                await asyncio.wait_for(task, 5)
            except (asyncio.TimeoutError, Exception):  # noqa: BLE001
                task.cancel()
        if server.started:
            state.audit("connect_vpn", "stopped", {})


def cert_stamp(config):
    """Size and modification time of the certificate and key files: a renewed certificate (jarvis_core/cert_renew.py runs
    in another process) changes it, and `apply` then restarts the listener so it serves the new one. None if unreadable."""
    try:
        return tuple((item.st_mtime_ns, item.st_size) for item in (path.stat() for path in cert_paths(config)))
    except OSError:
        return None


def _same(config, running):
    return running is not None and all(running.get(name) == config[name] for name in
                                       ("bind", "port", "domain", "peers", "cert_dir"))         and running.get("cert_stamp") == cert_stamp(config)


async def apply(app_factory):
    """Start or stop the listener to match the settings (called at server start and every few seconds by
    `supervise`). `app_factory` builds the ASGI app (voice_call_server.build_app). Never raises."""
    try:
        return await _apply(app_factory)
    except Exception as error:  # noqa: BLE001 - never takes the main server down
        _state["error"] = f"The VPN connection failed: {type(error).__name__}"
        state.audit_best_effort("connect_vpn", "failed", {"error": repr(error)[:200]})
        return status()


def listener_alive(server):
    """Whether the listening socket of a started uvicorn `server` is still open. When the tunnel adapter flaps, Windows
    reports "The specified network name is no longer available" on the accept call and asyncio closes the listening
    socket, yet the server task keeps running: it looked healthy while nothing could connect. A server that exposes no
    sockets to look at (a test double) counts as alive."""
    servers = getattr(server, "servers", None)
    if not servers:
        return True
    try:
        for item in servers:
            sockets = tuple(item.sockets or ())
            if not sockets:
                return False
            for sock in sockets:
                if sock.fileno() == -1:
                    return False
    except (OSError, ValueError, AttributeError):
        return False
    return True


async def _apply(app_factory):
    wanted = settings()
    running = _state["server"] is not None
    if running and (not wanted["enabled"] or wanted["problems"] or not _same(wanted, _state["config"])
                    or _state["task"].done()):
        await stop()
        running = False
    if running:
        broken = ""
        if not listener_alive(_state["server"]):
            broken = "its listening socket closed (the VPN adapter probably restarted)"
        elif not await asyncio.to_thread(address_up, _state["bind"]):
            broken = f"{_state['bind']} is no longer an address of this PC"
        if broken:  # rebuild it: below, the normal path waits for the tunnel and starts a fresh listener
            state.audit("connect_vpn", "restarting", {"why": broken})
            _state["restarts"] += 1
            _state["last_restart"] = broken
            await stop()
            running = False
    if not wanted["enabled"] or running:
        if not wanted["enabled"]:
            _state["error"] = ""
        return status()
    if wanted["problems"]:
        _set_error(wanted["problems"][0])
        return status()
    problem, _ = await asyncio.to_thread(check_cert, wanted)
    if problem:
        _set_error(problem)
        return status()
    if not await asyncio.to_thread(address_up, wanted["bind"]):  # the tunnel isn't up (yet): quiet, retried
        _set_error(f"{wanted['bind']} isn't an address of this PC yet (is the VPN up?). Trying again every "
                   f"{RETRY_SECONDS} seconds.")
        return status()
    import uvicorn

    crt, key = cert_paths(wanted)
    stamp = cert_stamp(wanted)  # taken before the files are read, so a renewal during the start restarts it again
    config = uvicorn.Config(VpnGuard(app_factory(), wanted), host=wanted["bind"], port=wanted["port"],
                            log_level="warning", ssl_certfile=str(crt), ssl_keyfile=str(key), proxy_headers=False,
                            server_header=False, log_config=None, timeout_graceful_shutdown=3, lifespan="off")
    server = uvicorn.Server(config)
    server.capture_signals = contextlib.nullcontext  # the main server owns Ctrl+C / shutdown signals

    async def run():
        try:
            await server.serve()
        except (SystemExit, Exception) as error:  # noqa: BLE001 - e.g. the port is taken; keep the main server
            message = f"The VPN connection stopped: {error!r}"[:200]
            if message != _state["error"]:  # a retry that fails the same way is not logged again
                state.audit("connect_vpn", "failed", {"error": repr(error)[:200]})
            _state["error"] = message

    _state.update(server=server, task=asyncio.create_task(run()), port=wanted["port"], bind=wanted["bind"],
                  config={**{name: wanted[name] for name in ("bind", "port", "domain", "peers", "cert_dir")},
                          "cert_stamp": stamp}, error="")
    for _ in range(50):  # wait until it listens (or failed)
        if server.started or _state["task"].done():
            break
        await asyncio.sleep(0.1)
    if not server.started:
        message = _state["error"]
        await stop()
        _set_error(message or f"{wanted['bind']}:{wanted['port']} didn't open (is the VPN up?).")
        return status()
    state.audit("connect_vpn", "started", {"bind": wanted["bind"], "port": wanted["port"],
                                           "peers": len(wanted["peers"])})
    return status()


def _set_error(message):
    if _state["error"] != message:
        state.audit("connect_vpn", "not_running", {"why": message[:200]})
    _state["error"] = message[:300]


async def supervise(server, app_factory):
    """Run `apply` now and every RETRY_SECONDS until the main `server` exits: the listener starts once the VPN
    address exists (the tunnel may come up after Iris), follows `iris-settings vpn on|off` without a restart,
    and is stopped with the main server."""
    try:
        while not server.started:
            if server.should_exit:
                return
            await asyncio.sleep(.05)
        while not server.should_exit:
            try:
                await apply(app_factory)
            except Exception:  # noqa: BLE001 - apply never raises by contract; if it ever does, the loop must go on
                pass
            for _ in range(RETRY_SECONDS * 10):
                if server.should_exit:
                    break
                await asyncio.sleep(.1)
    finally:
        await stop()


def status():
    """What the owner needs to know (no secrets: the key file is only checked to exist)."""
    wanted = settings()
    problem = ""
    expires = ""
    if wanted["enabled"]:
        problem, expires = check_cert(wanted) if wanted["domain"] else ("", "")
        problem = wanted["problems"][0] if wanted["problems"] else problem
    return {"enabled": wanted["enabled"], "running": _state["server"] is not None, "bind": wanted["bind"],
            "port": wanted["port"], "domain": wanted["domain"], "peers": wanted["peers"],
            "cert_dir": str(wanted["cert_dir"]), "cert_expires": expires, "address": public_origin(wanted),
            "error": _state["error"] or problem, "restarts": _state["restarts"],
            "last_restart": _state["last_restart"]}
