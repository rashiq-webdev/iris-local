"""Which Host names the main server (127.0.0.1) answers to.

A web page on any site can point its own name at 127.0.0.1 (DNS rebinding). The browser then sends that page's requests
here, as this PC. The one thing it cannot change is the Host header, so any request, HTTP or WebSocket, that names
another host is refused before a route sees it.

Allowed: 127.0.0.1, localhost and [::1] with this server's port, and this PC's own tailnet name while `tailscale serve`
sends it here (Serve passes the name the browser asked for). The home-network and VPN listeners wrap the same app and
check their requests themselves; only they can set scope["jarvis_transport"].
"""
import json
import threading
import time

from . import remote_access, state

LOOPBACK = ("127.0.0.1", "localhost", "[::1]")
KEEP, RETRY = 300, 5  # seconds a served name is trusted without asking again; seconds between questions while it is not
_lock = threading.Lock()
_known = {"names": frozenset(), "at": -1e9}


def served_names():
    """The Host values `tailscale serve` sends to this server right now. None when Tailscale could not be asked."""
    try:
        return remote_access.served_hosts()
    except Exception:  # noqa: BLE001 - no Tailscale, not signed in, a changed answer: never a reason to fail a request
        return None


def tailnet_host(host):
    """Whether `host` is this PC's own name on the tailnet, published by Serve. Asks Tailscale (slow: off the event loop)
    only for a *.ts.net name, and not more than once every few seconds."""
    if not host.split(":")[0].endswith(".ts.net"):
        return False
    with _lock:
        age, known = time.monotonic() - _known["at"], host in _known["names"]
        if age < (KEEP if known else RETRY):
            return known
        names = served_names()
        if names is not None:  # when Tailscale does not answer, what it said last stays
            _known["names"] = frozenset(names)
        _known["at"] = time.monotonic()
        return host in _known["names"]


def quick(host, port):
    """True or False when that needs no question to Tailscale, else None."""
    name, _, number = host.rpartition(":")
    if name in LOOPBACK and number == str(port):
        return True
    return None if host.split(":")[0].endswith(".ts.net") else False


class HostGuard:
    """ASGI middleware, outermost in voice_call_server.build_app."""

    def __init__(self, app, port):
        self.app, self.port = app, port

    async def __call__(self, scope, receive, send):
        if scope["type"] not in ("http", "websocket") or scope.get("jarvis_transport") in ("lan", "vpn"):
            return await self.app(scope, receive, send)
        hosts = [value.decode("latin-1").strip().lower() for name, value in scope.get("headers") or [] if name.lower() == b"host"]
        host = hosts[0] if len(hosts) == 1 else ""
        good = quick(host, self.port)
        if good is None:
            import anyio

            good = await anyio.to_thread.run_sync(tailnet_host, host)
        if good:
            return await self.app(scope, receive, send)
        state.audit_capped("host_check", "refused", {"why": "unknown host" if len(hosts) == 1 else "no single Host header",
                                                     "host": host[:100], "path": scope.get("path", "")[:80]})
        if scope["type"] == "websocket":
            return await send({"type": "websocket.close", "code": 4403})
        body = json.dumps({"error": "This address isn't one of this PC's. Open it by its own name."}).encode()
        await send({"type": "http.response.start", "status": 421,
                    "headers": [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode()),
                                (b"cache-control", b"no-store")]})
        await send({"type": "http.response.body", "body": body})
