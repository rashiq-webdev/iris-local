"""Routes for the phone screen on the PC (Jarvis Connect C8); the rules are in jarvis_core/connect_mirror.py.

- /app/mirror (WebSocket): the phone, with its device key and the "mirror" grant, sends a hello ({"control": the
  phone's own switch}) and then H.264 frames (4-byte header length, JSON header, Annex B payload). It gets commands
  back as JSON text: {"type": "key"} (send a keyframe), taps, swipes, Back/Home/Recents, {"type": "stop"}, and
  {"type": "ack", "frames": n} every ACK_EVERY frames, so the phone knows how far behind the link is (2026-11-28: over
  a slow link the network's own buffers filled, the keep-alive ping waited behind seconds of video and the phone gave
  up after 20 s; the phone's send queue alone can't see that).
- /api/v1/connect/mirror/view (WebSocket): Jarvis Desktop on this PC only (a desktop session, sent as the first
  message, like /api/v1/events), watching one phone and sending control input.
- Every two seconds both ends re-check: the grant, Jarvis paused. Ending either closes the other.
"""
import asyncio
import json
import struct
import time

import anyio
from starlette.responses import JSONResponse
from starlette.websockets import WebSocketDisconnect

import voice_call_server as srv
from jarvis_core import state
from jarvis_server import web
from jarvis_core.branding import ASSISTANT_NAME

ACK_EVERY = 5


def _unpack(data):
    size = struct.unpack(">I", data[:4])[0]
    if size > 4096:
        raise ValueError("header too big")
    header = json.loads(data[4:4 + size])
    if not isinstance(header, dict):
        raise ValueError("the frame header must be an object")
    return header, data[4 + size:]


async def phone_mirror(websocket):
    from jarvis_core import app_devices, connect_mirror, remote_screen  # noqa: F401

    if not web.authorized(websocket) or not websocket.headers.get("x-jarvis-device"):
        await websocket.close(code=4401)
        return
    if web.capability_refused(websocket, "mirror") is not None:
        await websocket.accept()
        await websocket.close(code=4403, reason="This phone isn't allowed to show its screen on the PC.")
        return
    await websocket.accept()
    if state.paused():
        await websocket.close(code=4000, reason=f"{ASSISTANT_NAME} is paused.")
        return
    device = web.caller(websocket).device
    first_frame = None
    try:
        first = await asyncio.wait_for(websocket.receive(), timeout=10)
        if first.get("type") == "websocket.disconnect":
            return
        if first.get("text"):
            hello = json.loads(first["text"])
        else:  # a frame before the hello (an older app): no control, and keep the frame
            hello, first_frame = {}, first.get("bytes")
    except (asyncio.TimeoutError, ValueError, WebSocketDisconnect, RuntimeError):
        await websocket.close(code=4400)
        return
    if not isinstance(hello, dict):
        hello = {}
    send_lock = anyio.Lock()

    async def phone_send(command):
        async with send_lock:
            try:
                await websocket.send_text(json.dumps(command))
            except (WebSocketDisconnect, RuntimeError):
                pass

    stream = connect_mirror.open_stream(device, phone_send, hello.get("control") is True)
    state.audit("connect_mirror", "started", {"device": device, "control_on_phone": stream.control_allowed})
    reason, code = "Mirroring ended.", 4000
    done = anyio.Event()
    received = 1 if first_frame else 0
    if first_frame:
        try:
            header, payload = _unpack(first_frame)
            await connect_mirror.frame_from_phone(stream, header, payload)
        except (ValueError, struct.error):
            pass

    async def receive():
        nonlocal received
        try:
            while True:
                message = await websocket.receive()
                if message["type"] == "websocket.disconnect":
                    break
                if message.get("bytes"):
                    received += 1
                    if received % ACK_EVERY == 0:
                        await phone_send({"type": "ack", "frames": received})
                    try:
                        header, payload = _unpack(message["bytes"])
                    except (ValueError, struct.error):
                        continue
                    await connect_mirror.frame_from_phone(stream, header, payload)
                elif message.get("text"):
                    try:
                        update = json.loads(message["text"])
                    except ValueError:
                        continue
                    if isinstance(update, dict) and "control" in update:  # the phone's switch changed
                        stream.control_allowed = update.get("control") is True
        except (WebSocketDisconnect, RuntimeError):
            pass
        finally:
            done.set()

    async def watch():
        nonlocal reason
        while not done.is_set():
            await anyio.sleep(2)
            if state.paused():
                reason = f"{ASSISTANT_NAME} is paused."
                break
            if not app_devices.allowed(device, "mirror"):
                reason = "This phone isn't allowed to show its screen on the PC any more."
                break
        done.set()

    try:
        async with anyio.create_task_group() as group:
            group.start_soon(receive)
            group.start_soon(watch)
            await done.wait()
            group.cancel_scope.cancel()
    finally:
        connect_mirror.close_stream(stream)
        state.audit("connect_mirror", "ended", {"device": device, "frames": stream.frames})
    try:
        await websocket.close(code=code, reason=reason)
    except RuntimeError:
        pass


async def mirror_view(websocket):
    """Jarvis Desktop watches one phone: {"session", "device"} first, then frames out and control input in."""
    from jarvis_core import app_devices, connect_mirror, remote_screen
    from jarvis_server import api_v1

    origin = websocket.headers.get("origin", "")
    if origin and origin not in api_v1.ORIGINS or not web.helper_local(websocket):
        await websocket.close(code=4403)
        return
    await websocket.accept()
    try:
        hello = json.loads(await asyncio.wait_for(websocket.receive_text(), timeout=10))
    except (asyncio.TimeoutError, ValueError, WebSocketDisconnect, RuntimeError):
        await websocket.close(code=4400)
        return
    entry = srv._sessions.entry(str(hello.get("session", "")))
    if not entry or entry.get("exp", 0) <= time.time() or entry.get("device") != "desktop":
        await websocket.close(code=4401, reason="Not signed in.")
        return
    device = str(hello.get("device", ""))
    stream = connect_mirror.get(device)
    if stream is None:
        await websocket.close(code=4004, reason="That phone isn't mirroring. Start it from the phone.")
        return
    queue = await connect_mirror.attach_viewer(stream)
    state.audit("connect_mirror", "watched", {"device": device})
    taps = refused = 0
    done = anyio.Event()

    async def send():
        try:
            while not done.is_set():
                item = await queue.get()
                if item is None:
                    break
                header, payload = item
                await websocket.send_bytes(remote_screen.pack(header, payload))
        except (WebSocketDisconnect, RuntimeError):
            pass
        finally:
            done.set()

    async def receive():
        nonlocal taps, refused
        try:
            while True:
                message = await websocket.receive_text()
                try:
                    command = connect_mirror.clean_input(json.loads(message))
                except ValueError:
                    command = None
                if command is None:
                    continue
                why = ""
                if state.paused():
                    why = f"{ASSISTANT_NAME} is paused."
                elif not app_devices.allowed(device, "mirror"):
                    why = "This phone isn't allowed to show its screen on the PC any more."
                elif not app_devices.allowed(device, "phone.control"):
                    why = "Allow \"Let the PC control this phone\" in My devices first."
                elif not stream.control_allowed:
                    why = "Control is off on the phone."
                if why:
                    refused += 1
                    await websocket.send_text(json.dumps({"type": "refused", "why": why}))
                    continue
                taps += 1
                await stream.phone_send(command)
        except (WebSocketDisconnect, RuntimeError):
            pass
        finally:
            done.set()

    try:
        async with anyio.create_task_group() as group:
            group.start_soon(send)
            group.start_soon(receive)
            await done.wait()
            group.cancel_scope.cancel()
    finally:
        connect_mirror.detach_viewer(stream, queue)
        state.audit("connect_mirror", "unwatched", {"device": device, "input": taps, "refused": refused})
    try:
        await websocket.close(code=4000, reason="The phone stopped mirroring.")
    except RuntimeError:
        pass


async def mirror_status(request):
    """Which phones are mirroring now (Jarvis Desktop on this PC only)."""
    if not web.authorized(request):
        return web.denied()
    if not web.caller(request).this_pc:
        return JSONResponse({"error": f"Only {ASSISTANT_NAME} Desktop on this PC watches phones."}, status_code=403)
    from jarvis_core import app_devices, connect_mirror

    names = {d["id"]: d["name"] for d in app_devices.devices()}
    return JSONResponse({"streams": [{"device": device, "name": names.get(device, "Phone"), **info}
                                     for device, info in connect_mirror.streams().items()]})


def routes():
    from starlette.routing import Route, WebSocketRoute

    return [WebSocketRoute("/app/mirror", phone_mirror),
            WebSocketRoute("/api/v1/connect/mirror/view", mirror_view),
            Route("/api/v1/connect/mirror", mirror_status)]
