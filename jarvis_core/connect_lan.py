"""The local-network connection for Iris Connect (C2): HTTPS on the home Wi-Fi, so a paired phone at home doesn't
need Tailscale and gets more speed. OFF by default (setting connect_lan_enabled); the owner turns it on in Iris
Desktop > My devices.

- TLS with a self-signed certificate made once for this install (EC P-256, in %LOCALAPPDATA%\\OpenJarvisLocal\\connect,
  like the push key). Its SHA-256 fingerprint goes to the phone at pairing; the phone pins it, so no certificate
  authority is involved and a different server can't pose as this PC.
- Default-deny (LanGuard): only on networks Windows calls Private (the owner's home Wi-Fi; never a Public network
  such as a cafe, where strangers also have private addresses), only from private addresses; never a desktop session, cookie, forwarded or Tailscale
  header; never the sign-in pages. Every request needs a paired device's key AND a fresh signature by the key pinned
  for it (web.device_ok); devices without a pinned key keep using Tailscale. Only pairing and health need no key.
- Discovery: the listener is advertised over mDNS / DNS-SD as _jarvis-connect._tcp with an install id and the
  certificate fingerprint prefix; no PC or user name is broadcast. The phone treats it as a hint; the pin decides.

Runs inside the main server's event loop as a second uvicorn server; a failure here never stops the main server.
"""
import asyncio
import contextlib
import datetime
import hashlib
import ipaddress
import json
import secrets
import socket
import threading

from . import state

DEFAULT_PORT = 8766
SERVICE = "_jarvis-connect._tcp.local."
FOLDER = state.ROOT / "connect"
CERT = FOLDER / "lan-cert.pem"
KEY = FOLDER / "lan-key.pem"
INSTALL_ID = FOLDER / "install-id"
# Paths that never answer on the local network: web sign-ins, the desktop app's session and helpers (this PC only).
CLOSED = ("/login", "/local-login", "/app/login", "/app/register", "/api/v1/session", "/api/v1/events", "/helper/",
          "/api/v1/connect/pcs", "/api/v1/connect/pcs/")  # other PCs (pc_link): a phone never reaches them through this one
OPEN = {("POST", "/connect/pair"), ("POST", "/connect/pair/begin"), ("GET", "/api/v1/health")}  # no device key needed
REFUSED_HEADERS = (b"authorization", b"cookie", b"x-forwarded-for", b"forwarded", b"tailscale-user-login",
                   b"tailscale-user-name", b"x-real-ip")
# Headers the guard and the app must read the same way (the same list as connect_vpn).
SINGLE_HEADERS = (b"x-jarvis-device", b"x-jarvis-sig", b"x-jarvis-sig2", b"cookie", b"host")
_PRIVATE_IPV4 = tuple(ipaddress.IPv4Network(block) for block in
                      ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"))
_PRIVATE_IPV6 = ipaddress.IPv6Network("fc00::/7")

_state = {"server": None, "task": None, "zeroconf": None, "error": "", "port": 0, "addresses": []}


def settings():
    data = state.load_settings()
    try:
        port = int(data.get("connect_lan_port") or DEFAULT_PORT)
    except (TypeError, ValueError):
        port = DEFAULT_PORT
    return {"enabled": data.get("connect_lan_enabled") is True, "port": port if 1024 <= port <= 65535 else DEFAULT_PORT}


def install_id():
    """A random id for this install, used in the mDNS name (not the PC or user name)."""
    try:
        value = INSTALL_ID.read_text(encoding="utf-8").strip()
        if len(value) == 8:
            return value
    except OSError:
        pass
    value = secrets.token_hex(4)
    FOLDER.mkdir(parents=True, exist_ok=True)
    state.atomic_write(INSTALL_ID, value)
    return value


def ensure_cert():
    """The listener's certificate and key, made once (EC P-256, 5 years). Returns the certificate fingerprint."""
    if not (CERT.is_file() and KEY.is_file()):
        from cryptography import x509
        from cryptography.hazmat.primitives import hashes, serialization
        from cryptography.hazmat.primitives.asymmetric import ec
        from cryptography.x509.oid import NameOID

        key = ec.generate_private_key(ec.SECP256R1())
        name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, f"Iris Connect {install_id()}")])
        now = datetime.datetime.now(datetime.timezone.utc)
        cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
                .serial_number(x509.random_serial_number()).not_valid_before(now - datetime.timedelta(days=1))
                .not_valid_after(now + datetime.timedelta(days=5 * 365))
                .add_extension(x509.SubjectAlternativeName([x509.DNSName(f"jarvis-{install_id()}.local")]), False)
                .add_extension(x509.BasicConstraints(ca=False, path_length=None), True)
                .sign(key, hashes.SHA256()))
        FOLDER.mkdir(parents=True, exist_ok=True)
        state.atomic_write(KEY, key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                                  serialization.NoEncryption()).decode("ascii"))
        state.atomic_write(CERT, cert.public_bytes(serialization.Encoding.PEM).decode("ascii"))
        state.audit("connect_lan", "certificate_created", {"fingerprint": fingerprint()[:23]})
    return fingerprint()


def fingerprint():
    """SHA-256 of the certificate (DER), upper-case hex: what the phone pins. "" before the certificate exists."""
    try:
        from cryptography import x509
        from cryptography.hazmat.primitives import serialization

        cert = x509.load_pem_x509_certificate(CERT.read_bytes())
        return hashlib.sha256(cert.public_bytes(serialization.Encoding.DER)).hexdigest().upper()
    except (OSError, ValueError):
        return ""


def private_address(host):
    """A home-network address: private, not loopback, not link-local, not Tailscale's 100.64/10."""
    try:
        address = ipaddress.ip_address(str(host).split("%")[0])
    except ValueError:
        return False
    if address.version == 6 and address.ipv4_mapped:
        address = address.ipv4_mapped
    if address.version == 4:
        return any(address in network for network in _PRIVATE_IPV4)
    return address in _PRIVATE_IPV6


# at: when the list counts as asked; good_at: the last real answer; tried_at: the last attempt, answered or not.
_profile_cache = {"at": -1e9, "addresses": [], "busy": False, "good_at": -1e9, "tried_at": -1e9,
                  "silent": False}
_profile_lock = threading.Lock()
PROFILE_SECONDS = 60    # how long Windows' answer is used before it is asked again
RETRY_SECONDS = 5       # after a question Windows did not answer (a busy PC): ask again this soon, not in a minute
GRACE_SECONDS = 120     # an unanswered question keeps the last real answer this long; after that nothing counts as home
RECHECK_SECONDS = 10    # a request from a network that isn't on the list asks Windows at most this often
RECHECK_WAIT = 3.5      # and waits this long for the answer: the phone gives up after 5 seconds
NOT_PRIVATE = "This network isn't a Private network in Windows."


def home_addresses(max_age=PROFILE_SECONDS):
    """This PC's IPv4 addresses on networks Windows marks Private. The listener only answers on these: on a Public
    network (a cafe or hotel) it refuses everything. Never blocks: it returns the cached list and refreshes it in
    the background once it is older than `max_age` seconds (refresh_home_addresses does the slow part)."""
    import time

    with _profile_lock:
        stale = time.monotonic() - _profile_cache["at"] >= max_age
        start = stale and not _profile_cache["busy"]
        if start:
            _profile_cache["busy"] = True
        cached = list(_profile_cache["addresses"])
    if start:
        threading.Thread(target=refresh_home_addresses, daemon=True, name="iris-lan-profile").start()
    return cached


NATIVE_WAIT = 5         # Windows answers in about 20 ms; a call that hangs must not keep an old "Private" list alive
_native = {"thread": None}


def _private_addresses(connections, adapters):
    """The private IPv4 addresses of adapters whose every connected network is Private. `connections` is [(adapter id,
    category)], `adapters` is {adapter id: [address]}. Only category 1 is Private (0 Public, 2 Domain), as before."""
    public = {adapter for adapter, category in connections if category != 1}
    home = {adapter for adapter, category in connections if category == 1} - public
    return [ip for adapter, ips in adapters.items() if adapter in home for ip in ips if private_address(ip)]


def _network_categories():
    """[(adapter id, category)] of the connected networks, from Windows' Network List Manager. Called through ctypes: the
    adapter id is a GUID, which its scripting interface (pywin32) can't return. The numbers are the methods' places in
    netlistmgr.h, which never change. Any failed call raises: half a list is no answer."""
    import ctypes
    from ctypes import byref, c_int, c_long, c_ulong, c_void_p
    import uuid

    def guid(text):
        return (ctypes.c_ubyte * 16).from_buffer_copy(uuid.UUID(text).bytes_le)

    def call(item, place, *args):
        table = ctypes.cast(item, ctypes.POINTER(ctypes.POINTER(c_void_p))).contents
        kinds = [c_ulong if isinstance(arg, int) else c_void_p for arg in args]
        return ctypes.WINFUNCTYPE(c_long, c_void_p, *kinds)(table[place])(item, *args)

    def check(result):
        if result != 0:
            raise OSError(f"Network List Manager error 0x{result & 0xffffffff:08x}")

    ole = ctypes.WinDLL("ole32")
    started = ole.CoInitializeEx(None, 0) >= 0
    held, found = [], []

    def fetch(item, place):
        out = c_void_p()
        check(call(item, place, byref(out)))
        held.append(out)
        return out

    try:
        manager = c_void_p()
        check(ole.CoCreateInstance(guid("DCB00C01-570F-4A9B-8D69-199FDBA5723B"), None, 23,
                                   guid("DCB00000-570F-4A9B-8D69-199FDBA5723B"), byref(manager)))
        held.append(manager)
        links = fetch(manager, 9)                       # GetNetworkConnections
        while True:
            link, count = c_void_p(), c_ulong()
            result = call(links, 8, 1, byref(link), byref(count))   # Next: 0 one more, 1 the end
            if result == 1 or (result == 0 and not count.value):
                return found
            check(result)
            held.append(link)
            adapter, category = (ctypes.c_ubyte * 16)(), c_int(-1)
            check(call(link, 12, adapter))              # GetAdapterId
            check(call(fetch(link, 7), 18, byref(category)))        # GetNetwork, GetCategory
            found.append((str(uuid.UUID(bytes_le=bytes(adapter))), category.value))
    finally:
        for item in reversed(held):
            call(item, 2)                               # Release
        if started:
            ole.CoUninitialize()


def _read_networks():
    """What _private_addresses needs: the connected networks and {adapter id: [IPv4]}."""
    import ifaddr

    connections = _network_categories()
    adapters = {}
    for adapter in ifaddr.get_adapters():
        name = adapter.name.decode("ascii", "replace") if isinstance(adapter.name, bytes) else str(adapter.name)
        adapters[name.strip("{}").lower()] = [ip.ip for ip in adapter.ips if isinstance(ip.ip, str)]
    return connections, adapters


def _private_from_windows():
    """(addresses, "") straight from Windows, or (None, why) when it did not answer. Starting PowerShell for this took over
    20 seconds on a busy PC, again and again, and the owner's own Wi-Fi was refused until the PC was quiet."""
    if _native["thread"] is not None and _native["thread"].is_alive():
        return None, "still waiting"  # the last call hangs: never pile up more
    answer = {}

    def run():
        try:
            answer["found"] = _private_addresses(*_read_networks())
        except Exception as error:  # noqa: BLE001 - any failure is no answer, never "no Private network"
            answer["why"] = type(error).__name__

    thread = _native["thread"] = threading.Thread(target=run, daemon=True, name="iris-lan-networks")
    thread.start()
    thread.join(NATIVE_WAIT)
    return answer.get("found"), answer.get("why", "TimeoutExpired")


def _private_from_powershell():
    """The same question the slow way, for when the direct one fails."""
    import subprocess

    # Any error stops the script before its last word, so half an answer is never read as "no Private network".
    script = ("$ErrorActionPreference = 'Stop'; $private = @(Get-NetConnectionProfile | "
              "Where-Object { $_.NetworkCategory -eq 'Private' } | Select-Object -ExpandProperty InterfaceIndex); "
              "Get-NetIPAddress -AddressFamily IPv4 | Where-Object { $private -contains $_.InterfaceIndex } | "
              "Select-Object -ExpandProperty IPAddress; 'answered'")
    why = "it stopped with an error"
    try:
        out = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script],
                             capture_output=True, text=True, timeout=20,
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
        lines = [line.strip() for line in out.splitlines()]
        found = [line for line in lines if private_address(line)] if "answered" in lines else None
    except Exception as error:  # noqa: BLE001 - e.g. unreadable text: also no answer, and "busy" must end or nobody asks again
        found, why = None, type(error).__name__
    return found, why


def refresh_home_addresses():
    """Ask Windows which networks are Private (about 20 ms, but seconds if it has to go through PowerShell: call it off the
    event loop).

    No answer (the PC was too busy, PowerShell failed) is not the answer "none": the last real one stays for at most
    GRACE_SECONDS and Windows is asked again soon. Before, one slow moment made the owner's own Wi-Fi count as Public, the
    phone was refused, and it used the slow way round for minutes."""
    import sys
    import time

    if sys.platform != "win32":
        # Never run powershell.exe from Linux (WSL interop would answer with the Windows host's networks). No answer
        # means no "home" address: the home-network listener stays closed until Linux has its own check.
        with _profile_lock:
            _profile_cache.update(at=time.monotonic(), addresses=[], busy=False, tried_at=time.monotonic())
        return []
    found, why = _private_from_windows()
    if found is None:
        found, why = _private_from_powershell()
    now = time.monotonic()
    with _profile_lock:
        if found is not None:
            _profile_cache.update(at=now, addresses=found, good_at=now)
        else:
            keep = now - _profile_cache["good_at"] < GRACE_SECONDS
            _profile_cache.update(at=now - PROFILE_SECONDS + RETRY_SECONDS,
                                  addresses=_profile_cache["addresses"] if keep else [])
        first_silence = found is None and not _profile_cache["silent"]
        _profile_cache.update(busy=False, tried_at=now, silent=found is None)
        addresses = list(_profile_cache["addresses"])
    if first_silence:  # once per silence, not every few seconds
        state.audit("connect_lan", "windows did not say which networks are Private", {"why": why})
    return addresses


def _ask_now():
    """refresh_home_addresses, or the answer already on its way (home_addresses may have just asked in the background)."""
    import time

    with _profile_lock:
        waiting, _profile_cache["busy"] = _profile_cache["busy"], True
    if not waiting:
        refresh_home_addresses()
        return
    end = time.monotonic() + RECHECK_WAIT
    while _profile_cache["busy"] and time.monotonic() < end:
        time.sleep(0.05)


_recheck = {"task": None}


async def confirm_home(local):
    """A request came in on an address that isn't on the list. The list may be behind (the Wi-Fi just joined, Windows did
    not answer the last time), so ask once more before refusing. One question at a time, shared by all who wait for it, and
    at most one every RECHECK_SECONDS: strangers on a Public network can't keep the PC busy with it."""
    import time

    task = _recheck["task"]
    if task is None or task.done() or task.get_loop() is not asyncio.get_running_loop():
        with _profile_lock:
            if time.monotonic() - _profile_cache["tried_at"] < RECHECK_SECONDS:
                return local in _profile_cache["addresses"]
            _profile_cache["tried_at"] = time.monotonic()
        task = _recheck["task"] = asyncio.create_task(asyncio.to_thread(_ask_now))
    await asyncio.wait({task}, timeout=RECHECK_WAIT)
    return local in home_addresses()


def lan_addresses():
    """This PC's private IPv4 addresses on any network (home_addresses narrows them to Private networks)."""
    found = []
    try:
        import ifaddr

        for adapter in ifaddr.get_adapters():
            for ip in adapter.ips:
                if isinstance(ip.ip, str) and private_address(ip.ip) and ip.ip not in found:
                    found.append(ip.ip)
    except Exception:  # noqa: BLE001 - discovery is best effort
        pass
    return found


def _pin_digest(public_key):
    return hashlib.sha256(public_key.encode("utf-8")).digest()


async def _refuse(send, status, message):
    body = json.dumps({"error": message}).encode()
    await send({"type": "http.response.start", "status": status,
                "headers": [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode()),
                            (b"x-jarvis-lan-refused", b"1")]})  # nothing ran: the phone falls back to Tailscale
    await send({"type": "http.response.body", "body": body})


class LanGuard:
    """ASGI wrapper for the local-network listener: default-deny (module docstring). It marks allowed requests with
    scope["jarvis_transport"] = "lan", which web.transport reads; nothing else can set it."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        kind = scope.get("type")
        if kind == "lifespan":
            return await self.app(scope, receive, send)
        if kind not in ("http", "websocket"):
            return None
        from . import connect_identity

        why = self.refusal(scope)
        local = (scope.get("server") or ("", 0))[0]
        if why == (403, NOT_PRIVATE) and private_address(local) and await confirm_home(local):
            why = self.refusal(scope)
        if why and why[0] != "ok":
            state.audit("connect_lan", "refused", {"why": why[1], "path": scope.get("path", "")[:80]})
            if kind == "websocket":
                await send({"type": "websocket.close", "code": 4403})
                return None
            return await _refuse(send, *why)
        marked = {**scope, "jarvis_transport": "lan"}
        if why and kind == "http" and why[2] is not None:  # the signature covers the body: check it before a route runs
            receive, bad = await connect_identity.signed_body(scope, receive, why[2])
            if bad:
                state.audit("connect_lan", "refused", {"why": bad[1], "path": scope.get("path", "")[:80]})
                return await _refuse(send, *bad)
        if why:  # a paired device with its pinned key and a fresh signature: web.device_ok uses this result
            from . import app_devices

            marked["jarvis_device_ok"] = True
            app_devices.mark_seen(why[1], "lan")
            if kind == "websocket":
                return await self._websocket(marked, receive, send, why[1], why[3])
        return await self.app(marked, receive, send)

    async def _websocket(self, scope, receive, send, device_id, verified_pin):
        from . import app_devices

        key = dict(scope["headers"])[b"x-jarvis-device"].decode("latin-1")
        local = scope["server"][0]
        finished = False
        revoked = False

        def still_allowed():
            if local not in home_addresses():
                return False
            item = app_devices.device(key)
            return (item is not None and item.get("id") == device_id
                    and isinstance(item.get("public_key"), str)
                    and _pin_digest(item["public_key"]) == verified_pin)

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

        # Poll once a second because the device lookup reads the registry from disk.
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

    @staticmethod
    def refusal(scope):
        """A refusal (status, message), None for an open route, or ("ok", device id, signed body hash, pin). The hash is None
        for a v1 signature."""
        client = scope.get("client") or ("", 0)
        if not private_address(client[0]):
            return 403, "Only devices on this home network."
        local = (scope.get("server") or ("", 0))[0]
        if not private_address(local) or local not in home_addresses():
            return 403, NOT_PRIVATE
        raw = list(scope.get("headers") or [])
        headers = dict(raw)
        if any(name in headers for name in REFUSED_HEADERS):
            return 403, "Not on the local network connection."
        names = [name.lower() for name, _ in raw]
        if any(names.count(name) > 1 for name in SINGLE_HEADERS):
            return 400, "Repeated header."  # the guard reads the last copy, the app the first: one value for both
        path = scope.get("path", "")
        if any(path == closed or (closed.endswith("/") and path.startswith(closed)) for closed in CLOSED):
            return 403, "Not on the local network connection."
        method = scope.get("method", "GET") if scope.get("type") == "http" else "GET"
        if scope.get("type") == "http" and (method, path) in OPEN:
            return None
        key = headers.get(b"x-jarvis-device", b"").decode("latin-1")
        if not key:
            return 401, "Paired devices only."
        from . import app_devices, connect_identity

        item = app_devices.device(key)
        if item is None:
            return 401, "Unknown device."
        if not item.get("public_key"):
            return 401, "This device has no pinned key yet."
        good, why, body_hash = connect_identity.check_request(item, method, connect_identity.path_of(scope),
                                                              connect_identity.text_headers(raw))
        if good and scope.get("type") == "websocket" and body_hash not in (None, connect_identity.EMPTY_BODY):
            good, why = False, "bad signature"  # a WebSocket request has no body
        if not good:
            return 401, why
        return "ok", item["id"], body_hash, _pin_digest(item["public_key"])


async def _advertise(port, fp):
    try:
        from zeroconf import ServiceInfo
        from zeroconf.asyncio import AsyncZeroconf
    except ImportError:
        return None, []
    addresses = home_addresses()
    if not addresses:
        return None, []
    name = f"Jarvis-{install_id()}"
    info = ServiceInfo(SERVICE, f"{name}.{SERVICE}", port=port, server=f"jarvis-{install_id()}.local.",
                       addresses=[socket.inet_aton(a) for a in addresses], properties={"v": "1", "fp": fp[:16]})
    zc = AsyncZeroconf(interfaces=addresses)
    await zc.async_register_service(info)
    return (zc, info), addresses


async def stop():
    server, task, advert = _state["server"], _state["task"], _state["zeroconf"]
    _state.update(server=None, task=None, zeroconf=None, port=0, addresses=[])
    if advert:
        try:
            await advert[0].async_unregister_service(advert[1])
            await advert[0].async_close()
        except Exception:  # noqa: BLE001
            pass
    if server is not None:
        server.should_exit = True
        if task is not None:
            try:
                await asyncio.wait_for(task, 5)
            except (asyncio.TimeoutError, Exception):  # noqa: BLE001
                task.cancel()
        state.audit("connect_lan", "stopped", {})


async def apply(app_factory):
    """Start or stop the listener to match the settings (called at server start and when the owner toggles it).
    `app_factory` builds the ASGI app (voice_call_server.build_app)."""
    wanted = settings()
    running = _state["server"] is not None
    if running and (not wanted["enabled"] or wanted["port"] != _state["port"]):
        await stop()
        running = False
    if not wanted["enabled"] or running:
        return status()
    import uvicorn

    await asyncio.to_thread(refresh_home_addresses)
    try:
        fp = await asyncio.to_thread(ensure_cert)
    except Exception as error:  # noqa: BLE001
        _state["error"] = f"Couldn't make the certificate: {error}"[:200]
        return status()
    config = uvicorn.Config(LanGuard(app_factory()), host="0.0.0.0", port=wanted["port"], log_level="warning",
                            ssl_certfile=str(CERT), ssl_keyfile=str(KEY), proxy_headers=False,
                            server_header=False, log_config=None, timeout_graceful_shutdown=3, lifespan="off")
    server = uvicorn.Server(config)
    server.capture_signals = contextlib.nullcontext  # the main server owns Ctrl+C / shutdown signals

    async def run():
        try:
            await server.serve()
        except (SystemExit, Exception) as error:  # noqa: BLE001 - e.g. the port is taken; keep the main server up
            _state["error"] = f"The local network connection stopped: {error!r}"[:200]
            state.audit("connect_lan", "failed", {"error": repr(error)[:200]})

    _state.update(server=server, task=asyncio.create_task(run()), port=wanted["port"], error="")
    for _ in range(50):  # wait until it listens (or failed)
        if server.started or _state["task"].done():
            break
        await asyncio.sleep(0.1)
    if not server.started:
        await stop()
        _state["error"] = _state["error"] or f"Port {wanted['port']} didn't open."
        return status()
    try:
        advert, addresses = await _advertise(wanted["port"], fp)
        _state.update(zeroconf=advert, addresses=addresses)
    except Exception as error:  # noqa: BLE001 - discovery is optional; the phone can use the last address
        _state["error"] = f"Discovery is off: {error}"[:200]
    state.audit("connect_lan", "started", {"port": wanted["port"], "addresses": len(_state["addresses"])})
    return status()


def status():
    wanted = settings()
    home = home_addresses() if wanted["enabled"] else []
    error = _state["error"]
    if wanted["enabled"] and not home:
        error = ("No Private network: in Windows Settings > Network > your Wi-Fi, set the network profile to Private "
                 "(only on your home Wi-Fi). Until then the local network connection answers nothing.")
    return {"enabled": wanted["enabled"], "running": _state["server"] is not None, "port": wanted["port"],
            "addresses": home, "fingerprint": fingerprint(), "discovery": _state["zeroconf"] is not None,
            "error": error}
