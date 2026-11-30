"""C11 session ownership, Desktop routes and the adapter for negotiated input frames."""
import asyncio
import secrets
import threading
import time

from starlette.responses import JSONResponse
from starlette.routing import Route

from jarvis_core import app_devices, connect_input, device_commands, state
from jarvis_server import web


_guard = threading.Lock()
_active = None


def _millis():
    return time.monotonic_ns() // 1_000_000


class Session:
    def __init__(self, device, edge):
        self.device = device
        self.edge = edge
        self.id = secrets.token_hex(16)
        self.channel = device_commands.InputChannel(device, self.id)
        self.sender = None
        self.handshake_deadline = time.monotonic() + 5
        self.task = None

    def view(self):
        return {"device": self.device, "edge": self.edge, "session": self.id,
                "phase": self.sender.phase if self.sender else "starting"}

    def deliver(self, frames):
        if self.sender.phase == "closed":
            _finish(self, self.sender.reason, frames)
        elif frames and not self.channel.send("frames", frames=[frame.hex() for frame in frames]):
            _finish(self, "delivery")


def _finish(session, reason, frames=()):
    global _active
    if session is not _active:
        return
    _active = None
    if session.sender is not None and session.sender.phase != "closed":
        frames = session.sender.stop(reason)
    session.channel.close(frames)
    state.audit("input_share", "stopped", {"device": session.device, "reason": reason})


def emergency_stop():
    """Synchronous take-back for the emergency-stop dispatcher, including during negotiation."""
    with _guard:
        if _active is not None:
            _finish(_active, "paused")


def _refresh():
    session = _active
    if session is None:
        return
    if not session.channel.ready():
        _finish(session, "unavailable")
    elif session.sender is None:
        if time.monotonic() >= session.handshake_deadline:
            _finish(session, "handshake timeout")
    else:
        session.deliver(session.sender.poll(_millis()))


async def _watch(session):
    try:
        while True:
            await asyncio.sleep(connect_input.MOVE_MS / 1000 if session.sender else 0.1)
            with _guard:
                if _active is not session:
                    return
                _refresh()
    finally:
        with _guard:
            _finish(session, "shutdown")


def negotiate(device, session_id, version, local, remote):
    """Adapter callback with the authenticated target ID and both measured Screen objects."""
    with _guard:
        _refresh()
        session = _active
        if session is None or session.device != device or session.id != session_id:
            return False
        if (type(version) is not int or version != 1 or session.sender is not None
                or not all(isinstance(size, connect_input.Screen) for size in (local, remote))):
            _finish(session, "negotiation")
            return False
        session.sender = connect_input.InputShare(session.edge, local, remote)
        if not session.channel.send("ready", version=1, local=[local.width, local.height],
                                    remote=[remote.width, remote.height]):
            _finish(session, "delivery")
            return False
        return True


def capture(session_id, operation, *args):
    """In-process entry for the owning capture adapter. A stale callback cannot address a new session."""
    with _guard:
        session = _active
        if session is None or session.id != session_id or session.sender is None:
            return False
        if not session.channel.ready():
            _finish(session, "unavailable")
            return False
        sender = session.sender
        methods = {"local_point": sender.local_point, "motion": sender.motion, "input": sender.input}
        if operation not in methods:
            raise ValueError("Unknown input operation.")
        frames = methods[operation](*args, _millis())
        session.deliver(frames)
        return session is _active


def _desktop(request):
    if not web.authorized(request):
        return web.denied()
    if (not web.bearer(request) or request.headers.get("x-jarvis-device")
            or web.transport(request) != "local"):
        return _error("Open Jarvis Desktop on this PC.", 403)
    return None


def _error(message, status):
    return JSONResponse({"error": message}, status_code=status)


async def start(request):
    if not web.authorized(request):
        return web.denied()
    refused = await web.check(request, "connect.input.start")  # the shared rules first (this PC only, not safe mode)
    if refused:
        return refused
    refused = _desktop(request)
    if refused:
        return refused
    try:
        await web.read_limited(request, 1024)
        data = await request.json()
    except web.BodyTooLarge:
        return _error("Input-sharing request is too large.", 413)
    except ValueError:
        return _error("Send a device and an edge.", 400)
    if not isinstance(data, dict) or set(data) != {"device", "edge"}:
        return _error("Send a device and an edge.", 400)
    device, edge = data["device"], data["edge"]
    if not isinstance(device, str) or not device or not isinstance(edge, str) or edge not in connect_input.EDGES:
        return _error("Choose a device and a monitor edge.", 400)
    global _active
    with _guard:
        _refresh()
        if _active is not None:
            return _error("Stop the current input-sharing session first.", 409)
        if not app_devices.allowed(device, connect_input.GRANT):
            state.audit("input_share", "refused", {"reason": "target grant"})
            return _error("Enable Share keyboard and mouse for this device.", 403)
        if app_devices.online_period(device) is None:
            state.audit("input_share", "refused", {"device": device, "reason": "offline"})
            return _error("The device is offline.", 409)
        session = Session(device, edge)
        _active = session
        if not session.channel.send("start", version=1, edge=edge):
            _finish(session, "unavailable")
            return _error("Input sharing is unavailable.", 409)
        session.task = asyncio.create_task(_watch(session))
        state.audit("input_share", "started", {"device": device, "edge": edge})
        return JSONResponse(session.view())


async def stop(request):
    if not web.authorized(request):
        return web.denied()
    refused = await web.check(request, "connect.input.stop")
    if refused:
        return refused
    with _guard:
        if _active is not None:
            _finish(_active, "take back")
    return JSONResponse({"phase": "idle"})


async def status(request):
    refused = _desktop(request)
    if refused:
        return refused
    with _guard:
        _refresh()
        result = _active.view() if _active else {"phase": "idle"}
    return JSONResponse(result, headers={"Cache-Control": "no-store"})


ROUTES = [
    Route("/api/v1/connect/input/start", start, methods=["POST"]),
    Route("/api/v1/connect/input/stop", stop, methods=["POST"]),
    Route("/api/v1/connect/input", web.needs("input_share", status), methods=["GET"]),
]
