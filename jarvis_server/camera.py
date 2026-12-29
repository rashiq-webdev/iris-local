"""See the PC's camera from one paired phone. The PC microphone's rules (jarvis_server/mic.py): a PC-side switch (off by default,
turned on at this PC) AND a per-phone grant, a notice on the PC that cannot be hidden (the worker closes the camera if it is covered),
one viewer, no time limit (owner decision 2026-12-20), nothing stored, and a switch-off or revoked grant ends the stream at once. Video only."""
import asyncio
from contextlib import suppress
import json
import subprocess
import threading
import time

from starlette.responses import JSONResponse
from starlette.websockets import WebSocketDisconnect

from jarvis_core import app_devices, cam_stream, permissions, state
from jarvis_core.audio_stream import PATIENCE_SECONDS
from jarvis_server import web
from jarvis_server.mic import _environment  # paused, safe mode, locked / other session, Privacy Mode: the same checks
from jarvis_core.branding import ASSISTANT_NAME

_viewer = threading.Lock()
GRANT = "This phone doesn't have the PC camera permission."
SWITCH = "Allow PC camera on the PC first."
LIMIT = "PC camera ended after 30 minutes."
NO_CAMERA = "No camera was found on this PC."
WORKER_EXIT = {
    cam_stream.EXIT_STOPPED: (1000, "Stopped at the PC."),
    cam_stream.EXIT_NOTICE: (4403, "The camera notice must be visible on the PC."),
    cam_stream.EXIT_LIMIT: (1000, LIMIT),
    cam_stream.EXIT_OPEN: (1011, "Could not open the PC camera (is another app using it?)."),
    cam_stream.EXIT_BUSY: (1013, "Another phone is watching."),
    cam_stream.EXIT_NO_FRAME: (1011, "The PC camera sent no picture."),
}


async def cam_settings(request):
    if not web.authorized(request):
        return web.denied()
    reading = request.method in {"GET", "HEAD"}
    body = {}
    if not reading:
        try:
            await web.read_limited(request, 512)
            body = await web.json_body(request, 512)  # the shared reader: an unreadable body is refused, never "no data"
        except web.BodyTooLarge:
            return JSONResponse({"error": "Request too large."}, status_code=413)
        except web.BodyError as error:
            return JSONResponse({"error": str(error)}, status_code=error.status)
    who = web.caller(request)
    # Reading the setting changes nothing, so it works while paused as it always did ({"enabled": False} is the rule's "no
    # change of ability" input); a change is judged on the body it really sent.
    refused = permissions.authorize("connect.cam.settings", {"enabled": False} if reading else body, who)
    if refused:
        return JSONResponse({"error": refused[0]}, status_code=refused[1])
    if who.channel != "desktop" or not who.this_pc or who.device:
        return JSONResponse({"error": f"Use {ASSISTANT_NAME} Desktop on this PC."}, status_code=403)
    if reading:
        settings = await asyncio.to_thread(state.load_settings)
        return JSONResponse({"enabled": settings.get("connect_pc_cam") is True}, headers={"Cache-Control": "no-store"})
    if "application/json" != request.headers.get("content-type", "").split(";")[0].strip().lower():
        return JSONResponse({"error": "Send JSON."}, status_code=415)
    if not isinstance(body, dict) or type(body.get("enabled")) is not bool:
        return JSONResponse({"error": "Send enabled as true or false."}, status_code=400)
    enabled = body["enabled"]

    def change():
        if enabled:
            reason = _environment(state.load_settings())
            if reason:
                return reason
        updates = {"connect_pc_cam": enabled}
        if not enabled:
            updates["connect_pc_cam_epoch"] = time.time_ns()  # latch even a brief off/on across server processes
        state.save_settings(updates)
        return ""

    reason = await asyncio.to_thread(change)
    if reason:
        return JSONResponse({"error": reason}, status_code=403)
    state.audit("connect_cam", "setting", {"enabled": enabled})
    return JSONResponse({"enabled": enabled})


def _access(ws, device, epochs=None):
    """(0, phone name, epochs) when this phone may watch right now, else (close code, reason, None)."""
    if not web.authorized(ws):
        return 4401, "Pair this phone again.", None
    settings = state.load_settings()
    reason = _environment(settings)
    if reason:
        return 4403, reason, None
    if settings.get("connect_pc_cam") is not True:
        return 4403, SWITCH, None
    grant = app_devices.cam_grant(device)
    if grant is None:
        return 4403, GRANT, None
    name, grant_epoch = grant
    current = (settings.get("connect_pc_cam_epoch"), grant_epoch)
    if epochs is not None and current != epochs:
        return 4403, "Camera access was removed.", None
    return 0, name, current


def pick_camera(settings):
    """The camera to open: the one named in settings (connect_pc_cam_device) if the PC has it, else the first one. "" if none."""
    names = cam_stream.list_devices()
    wanted = settings.get("connect_pc_cam_device")
    if isinstance(wanted, str) and wanted in names:
        return wanted
    return names[0] if names else ""


async def _stream(ws, session, device, epochs, started):
    async def receive():
        while True:
            msg = await ws.receive()
            if msg["type"] == "websocket.disconnect":
                return 1000, "Phone disconnected."
            # The phone sends nothing during a view; anything else is a protocol error.
            return 1002, "Unexpected camera message."

    async def access():
        code, reason, _ = await asyncio.wait_for(asyncio.to_thread(_access, ws, device, epochs), PATIENCE_SECONDS)
        return code, reason

    async def guard():
        while True:
            result = await access()
            if result[0]:
                return result
            code = session.process.poll()
            if code is not None:
                return WORKER_EXIT.get(code, (1011, "Camera worker stopped."))
            await asyncio.sleep(0.1)

    async def send():
        config = await asyncio.wait_for(asyncio.to_thread(session.hello), cam_stream.FIRST_FRAME_SECONDS + 4)
        result = await access()
        if result[0]:
            return result
        started()
        await asyncio.wait_for(ws.send_json(config), PATIENCE_SECONDS)
        interval = 1 / cam_stream.FPS
        while True:
            began = time.monotonic()
            frame = await asyncio.wait_for(asyncio.to_thread(session.next), PATIENCE_SECONDS)
            if frame:
                result = await access()  # drop an already-read frame if access changed
                if result[0]:
                    return result
                if session.process.poll() is not None:
                    return WORKER_EXIT.get(session.process.returncode, (1011, "Camera worker stopped."))
                await asyncio.wait_for(ws.send_bytes(frame), PATIENCE_SECONDS)
            await asyncio.sleep(max(0, interval - (time.monotonic() - began)))

    tasks = [asyncio.create_task(fn()) for fn in (receive, guard, send)]
    try:
        done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        return next(task for task in tasks if task in done).result()
    finally:
        # Cancel until every task is really gone. On Python 3.11 asyncio.wait_for can swallow a cancel that arrives at the
        # instant its inner call finishes; the task then loops on, and a single cancel plus gather() waited for it forever
        # (the 30-minute limit and every other ending hung in teardown).
        pending = set(tasks)
        while pending:
            for task in pending:
                task.cancel()
            _, pending = await asyncio.wait(pending, timeout=0.5)
        for task in tasks:
            if not task.cancelled():
                task.exception()  # mark retrieved


async def pc_camera(ws):
    if not await asyncio.to_thread(web.authorized, ws):
        await ws.close(code=4401)
        return
    who = await asyncio.to_thread(web.caller, ws)
    await ws.accept()
    if who.channel != "phone" or not who.device:
        await ws.close(code=4403, reason="Open the PC camera on a paired phone.")
        return
    refusal = await asyncio.to_thread(permissions.authorize, "connect.cam.listen", {}, who)
    try:
        code, name_or_reason, epochs = await asyncio.to_thread(_access, ws, who.device)
    except (OSError, ValueError, RuntimeError):
        await ws.close(code=4403, reason="Could not verify camera access.")
        return
    if refusal or code:
        reason = name_or_reason if code else refusal[0][:110]
        state.audit("connect_cam", "refused", {"device": who.device, "why": reason})
        await ws.close(code=code or 4403, reason=reason)
        return
    if not _viewer.acquire(blocking=False):
        state.audit("connect_cam", "refused", {"device": who.device, "why": "Another phone is watching."})
        await ws.close(code=1013, reason="Another phone is watching.")
        return
    session = None
    code, reason = 1011, "Camera worker stopped."
    since = None

    def started():
        nonlocal since
        if since is None:
            state.audit("connect_cam", "start", {"device": who.device})
            since = time.monotonic()

    try:
        camera = await asyncio.to_thread(pick_camera, state.load_settings())
        if not camera:
            code, reason = 1011, NO_CAMERA
        else:
            session = cam_stream.CamSession(name_or_reason, camera)
            async with asyncio.timeout(cam_stream.CAM_LIMIT_SECONDS):
                try:
                    code, reason = await _stream(ws, session, who.device, epochs, started)
                except TimeoutError:
                    code, reason = 1013, "PC camera timed out."
    except TimeoutError:
        code, reason = 1000, LIMIT
    except WebSocketDisconnect:
        code, reason = 1000, "Phone disconnected."
    except (EOFError, OSError, RuntimeError, ValueError):
        code, reason = 1011, "Camera worker stopped."
        if session is not None:
            with suppress(subprocess.TimeoutExpired, OSError):
                result = await asyncio.to_thread(session.process.wait, 0.15)
                code, reason = WORKER_EXIT.get(result, (code, reason))
    except asyncio.CancelledError:
        code, reason = 1001, "Server stopped."
        raise
    finally:
        def finish():
            try:
                if session is not None:
                    session.close()
            finally:
                _viewer.release()
                if since is not None:
                    state.audit("connect_cam", "end", {"device": who.device, "why": reason,
                                                       "seconds": round(time.monotonic() - since, 3)})
                else:
                    state.audit("connect_cam", "failed", {"device": who.device, "why": reason})

        await asyncio.shield(asyncio.to_thread(finish))
    with suppress(WebSocketDisconnect, RuntimeError, OSError, TimeoutError):
        await asyncio.wait_for(ws.close(code=code, reason=reason), 1)
