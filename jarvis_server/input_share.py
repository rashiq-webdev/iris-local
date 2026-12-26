"""C11 session ownership, Desktop routes and the adapter for negotiated input frames."""
import asyncio
from contextlib import suppress
import secrets
import subprocess
import sys
import threading
import time

from starlette.responses import JSONResponse
from starlette.routing import Route, WebSocketRoute
from starlette.websockets import WebSocketDisconnect

from jarvis_core import app_devices, connect_input, device_commands, permissions, state
from jarvis_core.winapi import system_name
from jarvis_server.taskutil import cancel_all
from jarvis_server import web
from jarvis_core.branding import ASSISTANT_NAME


_guard = threading.RLock()
_active = None
_emergency_probe = None
HOTKEY_REQUIRED = f"Open {ASSISTANT_NAME} Desktop: its emergency hotkey must be active"


def bind_emergency_hotkey(probe):
    """Probe returns the emergency dispatcher only while its local hotkey is registered."""
    global _emergency_probe
    with _guard:
        _emergency_probe = probe


def _emergency_dispatcher():
    return _emergency_probe() if _emergency_probe is not None else None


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
        self.next_hotkey_check = time.monotonic() + 0.25
        self.task = None
        self.process = None
        self.last_report = None
        self.local = None
        self.remote = None
        self.pause = None
        self.child_armed = False

    def view(self):
        return {"device": self.device, "edge": self.edge, "session": self.id,
                "phase": self.sender.phase if self.sender else "starting"}

    def deliver(self, frames):
        if self.sender.phase == "closed":
            _finish(self, self.sender.reason, frames)
        elif frames and not self.channel.send_frames(frames):
            _finish(self, "delivery")


def _finish(session, reason, frames=()):
    global _active
    if session is not _active:
        return
    _active = None
    if session.process is not None:
        try:
            session.process.kill()
        except OSError:
            pass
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
    now = time.monotonic()
    if now >= session.next_hotkey_check:
        if not callable(_emergency_dispatcher()):
            _finish(session, HOTKEY_REQUIRED)
            return
        session.next_hotkey_check = now + 0.25
    if not session.channel.ready():
        _finish(session, "unavailable")
    elif session.last_report is not None and _millis() - session.last_report > 600:
        _finish(session, "capture timeout")
    elif session.sender is None:
        if time.monotonic() >= session.handshake_deadline:
            _finish(session, f"the phone did not answer: turn on {ASSISTANT_NAME} in Accessibility (PC can control this phone) and unlock the phone")
    else:
        session.deliver(session.sender.poll(_millis()))


async def _watch(session):
    try:
        threading.Thread(target=_run_capture, args=(session,), daemon=True).start()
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
        pause = _emergency_dispatcher()
        if not callable(pause):
            _finish(session, HOTKEY_REQUIRED)
            return False
        if session.channel.notify is None:
            return False
        session.sender = connect_input.InputShare(session.edge, local, remote)
        session.pause = pause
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


def receiver_ready(device, session_id, version, size=None):
    """Called by the authenticated receiver adapter after checking consent and its screen."""
    with _guard:
        session = _active
        if session is None or (session.device, session.id) != (device, session_id):
            return False
        _refresh()
        if session is not _active:
            return False
        try:
            if type(version) is not int or version != 1 or session.remote is not None:
                raise ValueError("Invalid receiver handshake")
            session.remote = connect_input.Screen(*(size if size is not None else (1080, 1920)))
            session.channel.expect_socket()
        except (TypeError, ValueError):
            _finish(session, "negotiation")
            return False
        return True


def _reply(session, fields):
    op, *args = fields
    if op == "ready" and session.local is None and len(args) == 2:
        session.local = connect_input.Screen(*map(int, args))
    elif op == "ping" and not args:
        pass
    elif session.child_armed:
        values = tuple(map(int, args))
        if op == "enter" and len(values) == 2 and session.sender.phase == "armed":
            now = _millis()
            sender = session.sender
            sender.local_point(*values, now - connect_input.DWELL_MS)
            frames = sender.local_point(*values, now)
            if not frames:
                raise ValueError("Invalid entry point")
            session.deliver(frames)
        elif op in ("motion", "input") and session.sender.phase == "sharing":
            capture(session.id, op, *values)
        else:
            raise ValueError("Unexpected capture event")
        return None
    else:
        raise ValueError("Capture before negotiation")
    if (session.child_armed or session.remote is None or session.local is None
            or session.channel.notify is None):
        return b"ok\n"
    if not negotiate(session.device, session.id, 1, session.local, session.remote):
        raise ValueError("Negotiation failed")
    session.child_armed = True
    return f"arm {session.remote.width} {session.remote.height}\n".encode("ascii")


def _run_capture(session):
    process = None
    try:
        with _guard:
            if session is not _active:
                return
        process = subprocess.Popen(
            [sys.executable, "-m", "jarvis_core.input_capture_win", session.edge, session.device],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            bufsize=0, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        with _guard:
            if session is not _active:
                return
            session.process = process
        while True:
            line = process.stdout.readline(160)
            if not line.endswith(b"\n") or len(line) >= 160:
                return
            stamp, *fields = line.decode("ascii").split()
            with _guard:
                if session is not _active:
                    return
                now = _millis()
                late = not 0 <= now - int(stamp) <= 60
                if late and fields[:1] in (["motion"], ["ping"]) and now - int(stamp) <= 500:
                    # A pointer move that's already stale is dropped (the next one carries the position); a late
                    # ping is still answered. Entry, clicks and keys stay strict: late ones end the session.
                    if fields[:1] == ["motion"]:
                        session.last_report = now
                        continue
                elif late or not session.channel.ready():
                    return
                session.last_report = now
                if fields[:1] == ["end"]:
                    reason = fields[1] if fields[1:] in (["edge"], ["timeout"], ["takeback"], ["desktop"]) else "released"
                    _finish(session, reason)
                    return
                reply = _reply(session, fields)
            if reply is not None and process.stdin.write(reply) != len(reply):
                return
    except (OSError, TypeError, ValueError, AttributeError):
        pass
    finally:
        with _guard:
            _finish(session, "capture unavailable")
        if process is not None:
            try:
                if process.poll() is None:
                    process.kill()
            finally:
                process.stdin.close()
                process.stdout.close()
                if process.wait() == 42 and session.pause is not None:
                    session.pause()


def _desktop(request):
    if not web.authorized(request):
        return web.denied()
    if (not web.bearer(request) or request.headers.get("x-jarvis-device")
            or web.transport(request) != "local"):
        return _error(f"Open {ASSISTANT_NAME} Desktop on this PC.", 403)
    return None


def _error(message, status):
    return JSONResponse({"error": message}, status_code=status)


def _supported():
    return sys.platform == "win32"  # the capture helper uses Windows hooks; Linux (X11/Wayland) has none yet


async def start(request):
    if not web.authorized(request):
        return web.denied()
    refused = await web.check(request, "connect.input.start")  # the shared rules first (this PC only, not safe mode)
    if refused:
        return refused
    if not _supported():  # after the permission check, so every request is authorised before any other answer
        return _error(f"Sharing keyboard and mouse is not available on {system_name()} yet.", 409)
    refused = _desktop(request)
    if refused:
        return refused
    try:
        await web.read_limited(request, 1024)
        data = await web.json_body(request)
    except web.BodyError as error:  # not JSON (415), malformed or not an object (400): the shared reader's answer
        return _error(str(error), error.status)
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
        if not callable(_emergency_dispatcher()):
            return _error(HOTKEY_REQUIRED, 409)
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


async def ready(request):
    if not web.authorized(request):
        return web.denied()
    refused = await web.check(request, "connect.input.ready")  # the shared rules first (grant, not in safe mode)
    if refused:
        return refused
    if web.bearer(request) or not request.headers.get("x-jarvis-device"):
        return _error(f"Use the paired {ASSISTANT_NAME} app.", 403)
    try:
        await web.read_limited(request, 1024)
        data = await web.json_body(request)
    except web.BodyError as error:  # not JSON (415), malformed or not an object (400): the shared reader's answer
        return _error(str(error), error.status)
    except web.BodyTooLarge:
        return _error("Ready report is too large.", 413)
    except (ValueError, RecursionError):
        return _error("Invalid ready report.", 400)
    device = web.request_device(request)
    if not device:
        return _error(f"Use the paired {ASSISTANT_NAME} app.", 403)
    if not isinstance(data, dict) or set(data) != {"session", "version", "width", "height"}:
        return _error("Invalid ready report.", 400)
    session, version = data["session"], data["version"]
    if not isinstance(session, str) or not session or type(version) is not int or version != 1:
        return _error("Invalid session or version.", 400)
    size = (data["width"], data["height"])
    if not all(type(n) is int and 240 <= n <= 8192 for n in size):
        return _error("Screen dimensions must be integers from 240 to 8192.", 400)
    return JSONResponse({"ok": receiver_ready(device, session, version, size)})


async def status(request):
    refused = _desktop(request)
    if refused:
        return refused
    with _guard:
        _refresh()
        result = _active.view() if _active else {"phase": "idle"}
    return JSONResponse(result, headers={"Cache-Control": "no-store"})


async def input_ws(ws):
    if (not ws.headers.get("x-jarvis-device") or web.bearer(ws)
            or not await asyncio.to_thread(web.authorized, ws)):
        await ws.close(code=4401)
        return
    who = await asyncio.to_thread(web.caller, ws)
    if (who.channel != "phone" or not who.device
            or await asyncio.to_thread(permissions.authorize, "connect.input.ready", {}, who)):
        await ws.close(code=4403)
        return

    loop = asyncio.get_running_loop()
    changed = asyncio.Event()
    ended = asyncio.Event()

    def notify():
        # Capture and emergency take-back can run outside the ASGI thread.
        loop.call_soon_threadsafe(ended.set if session.channel.closed else changed.set)

    with _guard:
        session = _active
        attached = (session is not None and session.device == who.device
                    and session.id == ws.query_params.get("session") and session.remote is not None
                    and session.channel.attach(notify))
    if not attached:
        await ws.close(code=4403)
        return

    async def receive():
        while True:
            msg = await ws.receive()
            if msg["type"] == "websocket.disconnect":
                return
            value = msg.get("text") or ""
            count = value[4:]
            if (not value.startswith("ack ") or not 1 <= len(count) <= 16
                    or not count.isascii() or not count.isdecimal()
                    or not session.channel.acknowledge(int(count))):
                raise ValueError("Invalid input acknowledgement")

    async def send():
        heartbeat = loop.time()
        while True:
            changed.clear()
            packet = session.channel.next_packet()
            if packet is not None:
                await ws.send_text(packet.hex())
                heartbeat = loop.time() + 0.2
                continue
            delay = heartbeat - loop.time()
            if delay <= 0:
                await ws.send_text("ping")
                heartbeat = loop.time() + 0.2
            else:
                try:
                    await asyncio.wait_for(changed.wait(), delay)
                except TimeoutError:
                    pass

    tasks = []
    reason = "socket closed"
    code = 1000
    try:
        await asyncio.wait_for(ws.accept(), session.channel.ACK_SECONDS)
        tasks = [asyncio.create_task(work()) for work in (receive, send, ended.wait)]
        done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        for task in done:
            task.result()
    except (WebSocketDisconnect, OSError):
        pass
    except (RuntimeError, TimeoutError, ValueError):
        reason = "input socket interrupted"
        code = 1008
    finally:
        with _guard:
            _finish(session, reason)
        await cancel_all(tasks)
        with suppress(WebSocketDisconnect, RuntimeError, OSError, TimeoutError):
            await asyncio.wait_for(ws.close(code=code), 1)


ROUTES = [
    WebSocketRoute("/api/v1/connect/input/ws", input_ws),
    Route("/api/v1/connect/input/start", start, methods=["POST"]),
    Route("/api/v1/connect/input/stop", stop, methods=["POST"]),
    Route("/api/v1/connect/input/ready", ready, methods=["POST"]),
    Route("/api/v1/connect/input", web.needs("input_share", status), methods=["GET"]),
]
