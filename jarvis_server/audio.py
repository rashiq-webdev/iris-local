"""The PC's default audio output on a paired phone (Connect C13, preview)."""
import asyncio
from contextlib import suppress
import json
import threading
import time

from starlette.responses import JSONResponse
from starlette.websockets import WebSocketDisconnect

from jarvis_core import app_devices, audio_stream, permissions, sessions, state
from jarvis_server import web
import voice_call_server as srv
from jarvis_core.branding import ASSISTANT_NAME

_listeners = threading.BoundedSemaphore(2)


async def audio_settings(request):
    if not web.authorized(request):
        return web.denied()
    refused = await web.check(request, "connect.audio.settings")  # the shared rules first (this PC only)
    if refused is not None:
        return refused
    if request.method in {"GET", "HEAD"}:
        settings = await asyncio.to_thread(state.load_settings)
        return JSONResponse({"enabled": settings.get("connect_pc_audio") is True})
    if "json" not in request.headers.get("content-type", ""):
        return JSONResponse({"error": "Send JSON."}, status_code=415)
    try:
        await web.read_limited(request, 512)
        data = await web.json_body(request, 512)
    except web.BodyTooLarge:
        return JSONResponse({"error": "Request too large."}, status_code=413)
    except web.BodyError as error:
        return JSONResponse({"error": str(error)}, status_code=error.status)
    if not isinstance(data, dict) or type(data.get("enabled")) is not bool:
        return JSONResponse({"error": "Send enabled as true or false."}, status_code=400)
    await asyncio.to_thread(state.save_settings, {"connect_pc_audio": data["enabled"]})
    return JSONResponse({"enabled": data["enabled"]})


def _blocked(device):
    if state.paused():
        return f"{ASSISTANT_NAME} is paused."
    if state.load_settings().get("connect_pc_audio") is not True:
        return "Allow PC sound on this PC first."
    if not app_devices.allowed(device, "pc_audio"):
        return "This device does not have the PC sound grant."
    if srv.pc_locked() or sessions.delegate(sessions.SCREEN):
        return "Sign in to this Windows session first."
    return ""


async def _stream(ws, session, who):
    inflight = set()
    credit = asyncio.Event()
    ready = asyncio.Event()
    configured = False

    async def receive():
        while True:
            msg = await ws.receive()
            if msg["type"] == "websocket.disconnect":
                return 1000, "Phone disconnected."
            value = msg.get("text") or ""
            if value == "ready" and configured and not ready.is_set():
                ready.set()
            elif value.startswith("ack ") and len(value) <= 14:
                seq = value[4:]
                if seq.isascii() and seq.isdecimal() and int(seq) in inflight:
                    inflight.remove(int(seq))
                    credit.set()
                else:
                    return 1002, "Invalid audio acknowledgement."
            else:
                return 1002, "Unexpected audio message."

    async def send():
        nonlocal configured
        hello = await asyncio.wait_for(asyncio.to_thread(session.hello), 8)
        if not isinstance(hello, dict):
            return 1011, "PC sound worker sent an invalid start."
        if "error" in hello:  # a close reason is short plain text; the worker's words are never passed on unchecked
            text = hello["error"] if isinstance(hello["error"], str) else ""
            plain = "".join(c for c in text if c.isprintable()).encode("utf-8")[:100].decode("utf-8", "ignore")
            return 1011, plain or "PC sound worker could not start."
        configured = True
        await asyncio.wait_for(ws.send_json(hello), 2)
        await asyncio.wait_for(ready.wait(), 8)
        while True:
            while len(inflight) >= audio_stream.WINDOW:
                credit.clear()
                await asyncio.wait_for(credit.wait(), 5)
            packet = await asyncio.wait_for(asyncio.to_thread(session.next), 2)
            if not packet:
                continue
            if len(packet) <= audio_stream.SEQ.size:
                return 1011, "Invalid worker packet."
            seq, = audio_stream.SEQ.unpack_from(packet)
            inflight.add(seq)
            await asyncio.wait_for(ws.send_bytes(packet), 0.2)

    async def guard():
        end = time.monotonic() + 15 * 60
        while time.monotonic() < end:
            await asyncio.sleep(0.5)
            if not await asyncio.to_thread(web.authorized, ws):
                return 4401, "Pair this phone again."
            reason = await asyncio.to_thread(_blocked, who.device)
            if reason:
                return 4403, reason
        return 1000, "PC sound ended after 15 minutes."

    tasks = [asyncio.create_task(coro()) for coro in (receive, guard, send)]
    try:
        done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        return next(task for task in tasks if task in done).result()
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)


async def pc_audio(ws):
    # The WebView's HttpOnly session was issued using its device key. Native
    # clients use the same key and LAN signature checks as other Connect routes.
    if not await asyncio.to_thread(web.authorized, ws):
        state.audit("connect_audio", "refused", {"why": "sign-in"})
        await ws.close(code=4401)
        return
    who = await asyncio.to_thread(web.caller, ws)
    await ws.accept()
    if who.channel != "phone" or not who.device:
        state.audit("connect_audio", "refused", {"why": "paired device required"})
        await ws.close(code=4403, reason="Open PC sound on a paired phone.")
        return
    refusal = await asyncio.to_thread(permissions.authorize, "connect.audio.listen", {}, who)
    why = refusal[0] if refusal else await asyncio.to_thread(_blocked, who.device)
    if why:
        state.audit("connect_audio", "refused", {"device": who.device, "why": why})
        await ws.close(code=4403, reason=why[:110])
        return
    if not _listeners.acquire(blocking=False):
        state.audit("connect_audio", "refused", {"device": who.device, "why": "busy"})
        await ws.close(code=1013, reason="PC sound is busy.")
        return
    session = None
    code, reason = 1011, "PC sound worker stopped."
    try:
        state.audit("connect_audio", "start", {"device": who.device})
        session = audio_stream.AudioSession()
        code, reason = await _stream(ws, session, who)
    except TimeoutError:
        code, reason = 1013, "PC sound timed out."
    except WebSocketDisconnect:
        code, reason = 1000, "Phone disconnected."
    except (OSError, EOFError, ValueError, RuntimeError):
        pass
    finally:
        try:
            if session is not None:
                await asyncio.shield(asyncio.to_thread(session.close))
        finally:
            _listeners.release()
            state.audit("connect_audio", "end", {"device": who.device, "why": reason})
    with suppress(WebSocketDisconnect, RuntimeError, OSError, TimeoutError):
        await asyncio.wait_for(ws.close(code=code, reason=reason), 1)
