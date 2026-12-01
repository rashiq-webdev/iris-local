"""Local speech transport and authenticated room admission for Jarvis Live."""
import hashlib
import hmac
import io
import json
import re
import secrets
import threading
import time
import wave

import anyio
import numpy
from starlette.responses import JSONResponse, StreamingResponse
from starlette.routing import Route

from jarvis_core import gpu, livekit_server, permissions, speech, state
from . import web


ROOT = "/api/v1/live"
_streams = {}  # random id -> (authenticated owner, stop event)
_languages = ("en", "ta", "auto")


def _error(message, status):
    return JSONResponse({"error": message}, status_code=status, headers={"Cache-Control": "no-store"})


def _media_owner(request):
    if web.transport(request) != "local" or not web.helper_local(request):
        return None
    token = web.bearer(request)
    if not token or request.headers.get("x-jarvis-device"):
        return None
    if web.authorized(request):
        return "desktop", hashlib.sha256(token.encode()).digest()
    config = livekit_server.supervisor.snapshot()
    if config is None or not hmac.compare_digest(token.encode(), config.agent.encode()):
        return None
    return "agent", config


async def _access(request, *, agent_only=False, stopping=False):
    credential = _media_owner(request)
    if credential is None or (agent_only and credential[0] != "agent"):
        return None, None, web.denied()
    if credential[0] == "desktop":
        return credential, permissions.Caller("desktop", "", True), None
    room = request.headers.get("x-jarvis-live-room", "")
    proof = request.headers.get("x-jarvis-live-job", "")
    who = await anyio.to_thread.run_sync(livekit_server.room_caller, credential[1], room, proof)
    if who is None:
        return None, None, _error("This Live room is unavailable.", 403)
    # Re-read the device's grant on every turn, including in a call that was
    # already connected when the owner removed access. Stopping needs no grant.
    action = "request.stop" if stopping else "live.session"
    reason = permissions.authorize(action, caller=who)
    if reason:
        return None, None, _error(*reason)
    return ("agent", room), who, None


_HOST = re.compile(r"[A-Za-z0-9.-]{1,253}(?::[0-9]{1,5})?")


def _unavailable():
    if not livekit_server.enabled():
        return _error("Jarvis Live is off.", 409)
    if state.paused():
        return _error("Jarvis is paused.", 409)
    return None


class _Segmented:
    """Use speech._decode's confidence and script filters with an already segmented utterance."""
    def __init__(self, model):
        self.model = model

    def transcribe(self, audio, **options):
        options.pop("vad_parameters", None)
        options.update(beam_size=1, vad_filter=False, condition_on_previous_text=False)
        if options.get("language") == "en" and len(audio) <= 8 * 16000:
            # One greedy decode for short English candidates. _decode still checks confidence.
            options["temperature"] = 0.0
        return self.model.transcribe(audio, **options)


def _recognize(pcm, lang, source):
    from jarvis_core import voiceprint

    # The room already supplies mono 16 kHz PCM. Share one normalized array with both models.
    audio = numpy.frombuffer(pcm, dtype="<i2").astype("float32")
    audio *= 1.0 / 32768.0
    gate = voiceprint.gate(audio, source)
    if not gate["ok"] or not voiceprint.verify(audio, gate["speech"], source)["ok"]:
        return "", "en"
    rms = float(numpy.sqrt(numpy.mean(audio ** 2)))
    if rms < speech.VERY_QUIET_RMS:
        # This threshold rejects every transcript, regardless of its language or length.
        return "", "en"
    with speech._hear_lock:
        general = _Segmented(speech.recognizer())
        text, score, _ = speech._decode(general, audio, "en", speech.HOTWORDS)
        chosen = text, "en"
        if score is None or score < speech.ENGLISH_BAR[lang]:
            tamil = speech.tamil_recognizer()
            ta, ta_score, _ = speech._decode(_Segmented(tamil) if tamil is not None else general, audio, "ta")
            sentence = score is not None and score >= speech.AMBIGUOUS_ENGLISH and len(text.split()) >= 3
            if ta_score is not None and speech.TAMIL_SCRIPT.search(ta) and not (sentence and len(ta.split()) <= 1):
                chosen = ta, "ta"
            elif score is None or (not sentence and score < speech.ENGLISH_BAR["en"]):
                chosen = "", "en"
    if len(chosen[0].split()) <= 1 and rms < speech.QUIET_RMS:
        return "", "en"
    return chosen


async def stt(request):
    owner, who, refused = await _access(request)
    if refused is not None:
        return refused
    refused = _unavailable()
    if refused is not None:
        return refused
    lang = request.query_params.get("lang", "en")
    source = "desktop" if owner[0] == "desktop" else request.headers.get("x-jarvis-live-source", "app")
    if who.channel == "phone":
        source = "app"
    if lang not in _languages or source not in ("desktop", "app"):
        return _error("Unsupported language or microphone.", 400)
    try:
        pcm = await web.read_limited(request, 30 * 32000)
    except web.BodyTooLarge:
        return _error("Send at most 30 seconds of audio.", 413)
    if not pcm or len(pcm) % 2:
        return _error("Send whole 16-bit mono samples at 16 kHz.", 400)

    def recognize():
        worker_start = time.monotonic()
        result = _recognize(pcm, lang, source)
        return result, worker_start, time.monotonic()

    started = time.monotonic()
    try:
        (text, language), worker_start, worker_end = await anyio.to_thread.run_sync(recognize)
    except Exception:
        return _error("Speech recognition is unavailable.", 503)
    state.audit("live_voice", "stt", {"bytes": len(pcm), "chars": len(text),
                                     "worker_wait_ms": round((worker_start - started) * 1000),
                                     "recognition_ms": round((worker_end - worker_start) * 1000),
                                     "ms": round((time.monotonic() - started) * 1000)})
    return JSONResponse({"text": text, "language": language, "seconds": len(pcm) / 32000},
                        headers={"Cache-Control": "no-store"})


async def _json(request, limit):
    try:
        raw = await web.read_limited(request, limit)
        data = json.loads(raw or b"{}")
    except web.BodyTooLarge:
        return None, _error("Request is too large.", 413)
    except (ValueError, UnicodeError, RecursionError):
        return None, _error("Send a JSON object.", 400)
    if not isinstance(data, dict):
        return None, _error("Send a JSON object.", 400)
    return data, None


def _pcm(sentence, lang):
    gpu.touch("kokoro")
    with speech._lock:
        wav = speech.tamil_wav(sentence) if lang == "ta" else speech.english_wav(sentence)
    with wave.open(io.BytesIO(wav), "rb") as src:
        if src.getsampwidth() != 2 or src.getnchannels() != 1 or src.getcomptype() != "NONE":
            raise ValueError("Invalid model audio.")
        rate = src.getframerate()
        raw = src.readframes(src.getnframes())
    if rate == 24000 or not raw:
        return raw
    samples = numpy.frombuffer(raw, dtype="<i2").astype("float32")
    return numpy.rint(speech._resample(samples, rate, 24000)).clip(-32768, 32767).astype("<i2").tobytes()


class _AudioResponse(StreamingResponse):
    async def __call__(self, scope, receive, send):
        try:
            await super().__call__(scope, receive, send)
        finally:
            _streams.pop(self.headers["x-jarvis-tts-id"], None)


async def tts(request):
    owner, _, refused = await _access(request)
    if refused is not None:
        return refused
    refused = _unavailable()
    if refused is not None:
        return refused
    data, error = await _json(request, 16384)
    if error is not None:
        return error
    text, lang = data.get("text"), data.get("lang", "en")
    if not isinstance(text, str) or not 0 < len(text) <= speech.MAX_SPOKEN_CHARS or lang not in _languages:
        return _error(f"Send up to {speech.MAX_SPOKEN_CHARS} characters and a supported language.", 400)
    if lang == "auto":
        lang = "ta" if speech.TAMIL_SCRIPT.search(text) else "en"
    try:
        spoken = speech.clean_for_speech(text, lang)
    except (ValueError, OverflowError):
        return _error("Invalid speech text.", 400)
    if not spoken:
        return _error("Send text to speak.", 400)
    sentences = re.split(r"(?<=[.!?])\s+", spoken)
    # The agent may name the synthesis itself, so it can cancel before the first byte arrives.
    supplied = data.get("speech_id")
    request_id = supplied if isinstance(supplied, str) and 8 <= len(supplied) <= 128 and supplied.isalnum()         and supplied not in _streams else secrets.token_urlsafe(24)
    stopped = threading.Event()
    _streams[request_id] = owner, stopped

    async def chunks():
        size = 0
        started = time.monotonic()
        try:
            for sentence in sentences:
                if stopped.is_set() or _unavailable() is not None:
                    return
                pcm = await anyio.to_thread.run_sync(_pcm, sentence, lang)
                for offset in range(0, len(pcm), 1920):
                    if stopped.is_set():
                        return
                    chunk = pcm[offset:offset + 1920]
                    size += len(chunk)
                    yield chunk
        except Exception:
            raise RuntimeError("Live speech synthesis failed.") from None
        finally:
            state.audit("live_voice", "tts", {"chars": len(text), "bytes": size,
                                             "ms": round((time.monotonic() - started) * 1000)})

    return _AudioResponse(chunks(), media_type="application/octet-stream",
                          headers={"X-Jarvis-TTS-Id": request_id, "Cache-Control": "no-store",
                                   "X-Audio-Format": "s16le", "X-Audio-Rate": "24000", "X-Audio-Channels": "1"})


async def cancel(request):
    if web.authorized(request):
        refused = await web.check(request, "request.stop")
        if refused is not None:
            return refused
    owner, _, refused = await _access(request, stopping=True)
    if refused is not None:
        return refused
    data, error = await _json(request, 512)
    if error is not None:
        return error
    request_id = data.get("id", data.get("speech_id"))
    if not isinstance(request_id, str) or not 1 <= len(request_id) <= 128:
        return _error("Send a synthesis id.", 400)
    job = _streams.get(request_id)
    matched = job is not None and job[0] == owner
    if matched:
        job[1].set()
    return JSONResponse({"ok": True, "stopped": matched})


async def chat(request):
    owner, who, refused = await _access(request, agent_only=True)
    if refused is not None:
        return refused
    refused = _unavailable()
    if refused is not None:
        return refused
    from . import voice

    key = "live:" + owner[1]
    turn = await _turn_id(request)
    if turn is None:
        return _error("Send a JSON object.", 400)
    for gone in [room for room in _turns if room not in livekit_server._rooms]:
        _turns.pop(gone, None)
    _turns[owner[1]] = turn  # this room's current turn: a stop for an older turn no longer applies
    # A new turn in the same call replaces an interrupted one still running (barge-in).
    return await voice.text_stream_for_caller(request, session=key, stream_key=key, supersede=True)


_turns = {}  # room -> the agent's id for the room's current turn


async def _turn_id(request):
    """The agent's turn id from the JSON body ("" when it sent none), or None for a body that isn't a JSON object."""
    try:
        data = await request.json()
    except ValueError:
        return None
    if not isinstance(data, dict):
        return None
    turn = data.get("turn", "")
    return turn if isinstance(turn, str) and len(turn) <= 64 else None


async def chat_stop(request):
    """The agent was interrupted: stop its room's running turn now (as the caller's Stop would). Only the agent, only
    its own room's turn; allowed while paused like any stop."""
    if web.authorized(request):  # the shared rules first, like /live/tts/cancel (a signed-in caller is still refused below)
        refused = await web.check(request, "request.stop")
        if refused is not None:
            return refused
    owner, _, refused = await _access(request, agent_only=True, stopping=True)
    if refused is not None:
        return refused
    from . import voice

    turn = await _turn_id(request)
    if turn is None:
        return _error("Send a JSON object.", 400)
    if turn != _turns.get(owner[1], ""):
        return JSONResponse({"ok": True, "stopped": False})  # a late stop for a turn that's already been replaced
    with voice._streams_lock:
        token = voice._streams.get("live:" + owner[1])
    if token is None:
        return JSONResponse({"ok": True, "stopped": False})
    token.cancel()
    state.audit("live_voice", "turn_stopped", {})
    return JSONResponse({"ok": True, "stopped": True})


async def session(request):
    if not web.authorized(request):
        return web.denied()
    refused = await web.check(request, "live.session")
    if refused is not None:
        return refused
    who = web.caller(request)
    phone = who.channel == "phone" and bool(who.device)
    desktop = who.channel == "desktop" and bool(web.bearer(request)) and web.transport(request) == "local"
    if not (phone or desktop) or (desktop and request.headers.get("x-jarvis-device")):
        return _error("Use Jarvis Desktop or a paired device.", 403)
    _, error = await _json(request, 512)
    if error is not None:
        return error
    config = livekit_server.supervisor.snapshot()
    if not livekit_server.enabled() or config is None:
        return _error("Jarvis Live is unavailable.", 503)
    if phone and config.address == "127.0.0.1":
        return _error("Tailscale is unavailable.", 503)
    identity = "phone:" + who.device if phone else "desktop:" + secrets.token_hex(12)
    try:
        result = await anyio.to_thread.run_sync(livekit_server.create_session, config, identity, bool(phone))
    except Exception:
        return _error("Could not open a Live room.", 503)
    host = request.headers.get("host", "")
    if phone and web.transport(request) == "tailscale" and _HOST.fullmatch(host):
        # The phone reached Jarvis over HTTPS (Tailscale Serve): its WebView can't open ws:// from an HTTPS page, so
        # signalling goes through Jarvis's own address (jarvis_server/live_relay.py); audio still goes to LiveKit.
        result = {**result, "url": f"wss://{host}/livekit"}
    return JSONResponse(result, headers={"Cache-Control": "no-store"})


ROUTES = [
    Route(ROOT + "/stt", stt, methods=["POST"]),
    Route(ROOT + "/tts", tts, methods=["POST"]),
    Route(ROOT + "/tts/cancel", cancel, methods=["POST"]),
    Route(ROOT + "/chat", chat, methods=["POST"]),
    Route(ROOT + "/chat/stop", chat_stop, methods=["POST"]),
    Route(ROOT + "/session", session, methods=["POST"]),
]
