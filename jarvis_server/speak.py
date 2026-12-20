"""Talk through this PC: a paired phone's voice on the PC's speakers (owner's request 2026-12-01).

Safeguards, like the PC microphone (jarvis_server/mic.py): the device needs its own "pc_speak" grant (off by
default); refused while Jarvis is paused, in safe mode, during Privacy Mode, or when the PC is locked; one phone at a
time; 30 minutes at most; an always-on-top notice on the PC while it plays (jarvis_core/speak_worker.py); every start,
end, refusal and failure is audited - never audio.

Protocol: the phone sends a JSON config {"type": "config", "codec": "opus", "sampleRate": 48000,
"numberOfChannels": 1}, then binary messages of a 4-byte big-endian sequence number + one Opus packet.
"""
import asyncio
from contextlib import suppress
import json
import subprocess
import threading
import time
from pathlib import Path

from starlette.websockets import WebSocketDisconnect

from jarvis_core import app_devices, audio_endpoints, audio_stream, permissions, state
from jarvis_core.video_stream import console_python
from jarvis_server import web
from jarvis_server.mic import _environment

GRANT = "This phone doesn't have permission to talk through the PC."
SPEAKERS_MUTED = "The PC's speakers are muted in Windows. Unmute them on the PC, then try again."
LIMIT_SECONDS = audio_stream.MIC_LIMIT_SECONDS
IDLE_SECONDS = 10      # no packet for this long: the phone has gone
MAX_PACKET = 1500      # one 20 ms Opus packet is far smaller
_talker = threading.Lock()
WORKER_EXIT = {
    20: (1000, "Stopped at the PC."),
    21: (4403, "The notice must be visible on the PC."),
    22: (1000, "Talk through PC ended after 30 minutes."),
    23: (1011, "The PC's speakers are unavailable."),
    24: (1013, "Another phone is talking through the PC."),
}


def _access(ws, device):
    """0 and the device name when this phone may talk through the PC now, else a close code and the reason."""
    if not web.authorized(ws):
        return 4401, "Pair this phone again."
    reason = _environment(state.load_settings())
    if reason:
        return 4403, reason
    if audio_endpoints.muted(audio_endpoints.RENDER):
        # The phone's voice played into speakers Windows had muted: say so instead (2026-12-02).
        return 4403, SPEAKERS_MUTED
    if not app_devices.allowed(device, "pc_speak"):
        return 4403, GRANT
    info = app_devices.info(device) or {}
    return 0, str(info.get("name") or "Paired phone")


def _spawn(name):
    return subprocess.Popen([console_python(), "-m", "jarvis_core.speak_worker", name],
                            cwd=Path(__file__).resolve().parents[1], stdin=subprocess.PIPE,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


def _valid_config(text):
    try:
        config = json.loads(text)
    except ValueError:
        return False
    return (isinstance(config, dict) and config.get("type") == "config" and config.get("codec") == "opus"
            and config.get("sampleRate") == 48000 and config.get("numberOfChannels") == 1)


async def pc_speak(ws):
    if not await asyncio.to_thread(web.authorized, ws):
        await ws.close(code=4401)
        return
    who = await asyncio.to_thread(web.caller, ws)
    await ws.accept()
    if who.channel != "phone" or not who.device:
        await ws.close(code=4403, reason="Talk through PC from a paired phone.")
        return
    refusal = await asyncio.to_thread(permissions.authorize, "connect.speak", {}, who)
    code, name_or_reason = await asyncio.to_thread(_access, ws, who.device)
    if refusal or code:
        reason = name_or_reason if code else refusal[0][:110]
        state.audit("connect_speak", "refused", {"device": who.device, "why": reason})
        await ws.close(code=code or 4403, reason=reason)
        return
    if not _talker.acquire(blocking=False):
        state.audit("connect_speak", "refused", {"device": who.device, "why": "Another phone is talking."})
        await ws.close(code=1013, reason="Another phone is talking through the PC.")
        return
    worker = None
    since = time.monotonic()
    started = False
    code, reason = 1000, "Phone stopped."
    try:
        first = await asyncio.wait_for(ws.receive(), 5)
        if first["type"] == "websocket.disconnect" or not _valid_config(first.get("text") or ""):
            code, reason = 4400, "Send the audio settings first."
            return
        worker = await asyncio.to_thread(_spawn, name_or_reason)
        state.audit("connect_speak", "start", {"device": who.device})
        started = True
        last_check = time.monotonic()
        expected = None
        while True:
            if worker.poll() is not None:
                code, reason = WORKER_EXIT.get(worker.returncode, (1011, "Talk through PC stopped."))
                return
            if LIMIT_SECONDS is not None and time.monotonic() - since > LIMIT_SECONDS:
                code, reason = WORKER_EXIT[22]
                return
            if time.monotonic() - last_check > 1:  # access can be taken away mid-session
                code, denied = await asyncio.to_thread(_access, ws, who.device)
                if code:
                    reason = denied
                    return
                last_check = time.monotonic()
            try:
                message = await asyncio.wait_for(ws.receive(), IDLE_SECONDS)
            except TimeoutError:
                code, reason = 1000, "The phone stopped sending audio."
                return
            if message["type"] == "websocket.disconnect":
                code, reason = 1000, "Phone disconnected."
                return
            data = message.get("bytes")
            if not data or len(data) <= 4 or len(data) > MAX_PACKET:
                continue
            seq = int.from_bytes(data[:4], "big")
            if expected is not None and seq < expected:
                continue  # an old packet after a newer one: skip, never replay out of order
            expected = seq + 1
            try:
                await asyncio.to_thread(audio_stream.write_record, worker.stdin, data[4:])
            except (OSError, ValueError):
                code, reason = WORKER_EXIT.get(worker.poll(), (1011, "Talk through PC stopped."))
                return
    except (TimeoutError, WebSocketDisconnect):
        code, reason = 1000, "Phone disconnected."
    finally:
        def finish():
            try:
                if worker is not None and worker.poll() is None:
                    with suppress(OSError):
                        worker.stdin.close()  # the worker exits when its input ends
                    try:
                        worker.wait(2)
                    except subprocess.TimeoutExpired:
                        worker.kill()
            finally:
                _talker.release()
                if started:
                    state.audit("connect_speak", "end", {"device": who.device, "why": reason,
                                                         "seconds": round(time.monotonic() - since, 1)})
                else:
                    state.audit("connect_speak", "failed", {"device": who.device, "why": reason})

        await asyncio.shield(asyncio.to_thread(finish))
        with suppress(WebSocketDisconnect, RuntimeError, OSError, TimeoutError):
            await asyncio.wait_for(ws.close(code=code, reason=reason[:120]), 1)
