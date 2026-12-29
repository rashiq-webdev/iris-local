"""Listen to the PC microphone from one paired phone."""
import asyncio
from contextlib import suppress
import json
import subprocess
import sys
import threading
import time

from starlette.responses import JSONResponse
from starlette.websockets import WebSocketDisconnect

from jarvis_core import app_devices, audio_endpoints, audio_stream, permissions, privacy_mode, sessions, state
from jarvis_core.winapi import system_name
from jarvis_server.taskutil import cancel_all
from jarvis_server import web
import voice_call_server as srv
from jarvis_core.branding import ASSISTANT_NAME

_listener = threading.Lock()
GRANT = "This phone doesn't have the microphone permission."
SWITCH = "Allow PC microphone on the PC first."
MIC_MUTED = "The PC's microphone is muted in Windows. Unmute it on the PC, then try again."
LIMIT = "PC microphone ended after 30 minutes."
WORKER_EXIT = {
    20: (1000, "Stopped at the PC."),
    21: (4403, "The microphone notice must be visible on the PC."),
    22: (1000, LIMIT),
    23: (1011, "Could not open the PC microphone or audio encoder."),
    24: (1013, "Another phone is listening."),
}


def _environment(settings):
    if state.paused():
        return f"{ASSISTANT_NAME} is paused."
    if settings.get("mode") == "safe":
        return f"{ASSISTANT_NAME} is in safe mode."
    if sessions.active_session() != sessions.own_session() or srv.pc_locked() is not False:
        if sys.platform != "win32":
            return f"Lock detection is not available on {system_name()} yet, so the PC's microphone stays off."
        return "Unlock and sign in to this Windows session first."
    # The validated C4 journal is set before display detachment, including during startup.
    if privacy_mode._journal().get("on"):
        return "Privacy Mode is on."
    return ""


async def mic_settings(request):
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
    refused = permissions.authorize("connect.mic.settings", {"enabled": False} if reading else body, who)
    if refused:
        return JSONResponse({"error": refused[0]}, status_code=refused[1])
    if who.channel != "desktop" or not who.this_pc or who.device:
        return JSONResponse({"error": f"Use {ASSISTANT_NAME} Desktop on this PC."}, status_code=403)
    if reading:
        settings = await asyncio.to_thread(state.load_settings)
        return JSONResponse({"enabled": settings.get("connect_pc_mic") is True},
                            headers={"Cache-Control": "no-store"})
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
        updates = {"connect_pc_mic": enabled}
        if not enabled:
            # Latch even a brief off/on across server processes.
            updates["connect_pc_mic_epoch"] = time.time_ns()
        state.save_settings(updates)
        return ""

    reason = await asyncio.to_thread(change)
    if reason:
        return JSONResponse({"error": reason}, status_code=403)
    return JSONResponse({"enabled": enabled})


def _access(ws, device, epochs=None):
    if not web.authorized(ws):
        return 4401, "Pair this phone again.", None
    settings = state.load_settings()
    reason = _environment(settings)
    if reason:
        return 4403, reason, None
    if epochs is None and audio_endpoints.muted(audio_endpoints.CAPTURE):
        # It streamed silence while Windows had the microphone muted: say so instead (2026-12-02).
        return 4403, MIC_MUTED, None
    if settings.get("connect_pc_mic") is not True:
        return 4403, SWITCH, None
    grant = app_devices.mic_grant(device)
    if grant is None:
        return 4403, GRANT, None
    name, grant_epoch = grant
    current = (settings.get("connect_pc_mic_epoch"), grant_epoch)
    if epochs is not None and current != epochs:
        return 4403, "Microphone access was removed.", None
    return 0, name, current


async def _stream(ws, session, device, epochs, started):
    ready = asyncio.Event()
    slots = asyncio.Semaphore(audio_stream.WINDOW)
    inflight = set()
    configured = False

    async def receive():
        while True:
            msg = await ws.receive()
            if msg["type"] == "websocket.disconnect":
                return 1000, "Phone disconnected."
            value = msg.get("text") or ""
            if value == "ready" and configured and not ready.is_set():
                ready.set()
                continue
            if value.startswith("ack ") and len(value) <= 14:
                number = value[4:]
                if number.isascii() and number.isdecimal() and int(number) in inflight:
                    inflight.remove(int(number))
                    slots.release()
                    continue
            return 1002, "Unexpected microphone message."

    async def access():
        code, reason, _ = await asyncio.wait_for(asyncio.to_thread(_access, ws, device, epochs), audio_stream.PATIENCE_SECONDS)
        return code, reason

    async def guard():
        while True:
            result = await access()
            if result[0]:
                return result
            code = session.process.poll()
            if code is not None:
                return WORKER_EXIT.get(code, (1011, "Microphone worker stopped."))
            await asyncio.sleep(0.1)

    async def send():
        nonlocal configured
        config = await asyncio.wait_for(asyncio.to_thread(session.hello), 8)
        result = await access()
        if result[0]:
            return result
        started()
        configured = True
        await asyncio.wait_for(ws.send_json(config), audio_stream.PATIENCE_SECONDS)
        await asyncio.wait_for(ready.wait(), 8)
        while True:
            await asyncio.wait_for(slots.acquire(), audio_stream.ACK_SECONDS)
            packet = await asyncio.wait_for(asyncio.to_thread(session.next), audio_stream.PATIENCE_SECONDS)
            if not packet:
                slots.release()
                continue
            if len(packet) <= audio_stream.SEQ.size:
                return 1011, "Invalid microphone packet."
            result = await access()  # Discard an already-read packet if access changed.
            if result[0]:
                return result
            if session.process.poll() is not None:
                return WORKER_EXIT.get(session.process.returncode, (1011, "Microphone worker stopped."))
            seq, = audio_stream.SEQ.unpack_from(packet)
            inflight.add(seq)
            await asyncio.wait_for(ws.send_bytes(packet), audio_stream.PATIENCE_SECONDS)

    tasks = [asyncio.create_task(fn()) for fn in (receive, guard, send)]
    try:
        done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        return next(task for task in tasks if task in done).result()
    finally:
        await cancel_all(tasks)


async def pc_mic(ws):
    if not await asyncio.to_thread(web.authorized, ws):
        await ws.close(code=4401)
        return
    who = await asyncio.to_thread(web.caller, ws)
    await ws.accept()
    if who.channel != "phone" or not who.device:
        await ws.close(code=4403, reason="Open PC microphone on a paired phone.")
        return
    refusal = await asyncio.to_thread(permissions.authorize, "connect.mic.listen", {}, who)
    try:
        code, name_or_reason, epochs = await asyncio.to_thread(_access, ws, who.device)
    except (OSError, ValueError, RuntimeError):
        await ws.close(code=4403, reason="Could not verify microphone access.")
        return
    if refusal or code:
        reason = name_or_reason if code else refusal[0][:110]
        state.audit("connect_mic", "refused", {"device": who.device, "why": reason})
        await ws.close(code=code or 4403, reason=reason)
        return
    if not _listener.acquire(blocking=False):
        state.audit("connect_mic", "refused", {"device": who.device, "why": "Another phone is listening."})
        await ws.close(code=1013, reason="Another phone is listening.")
        return
    session = None
    code, reason = 1011, "Microphone worker stopped."
    since = None

    def started():
        nonlocal since
        if since is None:
            state.audit("connect_mic", "start", {"device": who.device})
            since = time.monotonic()

    try:
        session = audio_stream.AudioSession(microphone=name_or_reason)
        async with asyncio.timeout(audio_stream.MIC_LIMIT_SECONDS):
            try:
                code, reason = await _stream(ws, session, who.device, epochs, started)
            except TimeoutError:
                code, reason = 1013, "PC microphone timed out."
    except TimeoutError:
        code, reason = 1000, LIMIT
    except WebSocketDisconnect:
        code, reason = 1000, "Phone disconnected."
    except (EOFError, OSError, RuntimeError, ValueError):
        code, reason = 1011, "Microphone worker stopped."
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
                _listener.release()
                if since is not None:
                    state.audit("connect_mic", "end", {"device": who.device, "why": reason,
                                                       "seconds": round(time.monotonic() - since, 3)})
                else:  # it never started: say why (diagnosis, and every attempt is on record)
                    state.audit("connect_mic", "failed", {"device": who.device, "why": reason})

        await asyncio.shield(asyncio.to_thread(finish))
    with suppress(WebSocketDisconnect, RuntimeError, OSError, TimeoutError):
        await asyncio.wait_for(ws.close(code=code, reason=reason), 1)
