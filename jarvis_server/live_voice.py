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
from starlette.requests import ClientDisconnect
from starlette.responses import JSONResponse, StreamingResponse
from starlette.routing import Route

from jarvis_core import gpu, livekit_server, permissions, speech, state
from . import web
from jarvis_core.branding import ASSISTANT_NAME, ASSISTANT_NAME_TAMIL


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


async def _access(request, *, agent_only=False, stopping=False, quiet=False):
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
    reason = permissions.authorize(action, caller=who, quiet=quiet)
    if reason:
        return None, None, _error(*reason)
    return ("agent", room), who, None


_HOST = re.compile(r"[A-Za-z0-9.-]{1,253}(?::[0-9]{1,5})?")


def _unavailable():
    if not livekit_server.enabled():
        return _error(f"{ASSISTANT_NAME} Live is off.", 409)
    if state.paused():
        return _error(f"{ASSISTANT_NAME} is paused.", 409)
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


_drop = threading.local()  # why the last _recognize() on this thread returned nothing, when the cause was how quiet the clip was


def _note_drop(reason, loudness, needed):
    _drop.value = {"reason": reason, "loudness": round(float(loudness), 3), "needed": round(float(needed), 3)}


def _recognize(pcm, lang, source):
    from jarvis_core import voiceprint

    _drop.value = None

    # The room already supplies mono 16 kHz PCM. Share one normalized array with both models.
    audio = numpy.frombuffer(pcm, dtype="<i2").astype("float32")
    audio *= 1.0 / 32768.0
    gate = voiceprint.gate(audio, source)
    if not gate["ok"]:
        # Only how loud the clip was is reported back (never the voice lock's verdict, which would tell another voice why it was refused).
        _note_drop("no_speech" if gate.get("reason") == "no speech" else "too_quiet", gate.get("loudness", 0.0), gate.get("minimum", 0.0))
        return "", "en"
    if not voiceprint.verify(audio, gate["speech"], source)["ok"]:
        return "", "en"
    rms = float(numpy.sqrt(numpy.mean(audio ** 2)))
    if rms < speech.VERY_QUIET_RMS:
        # This threshold rejects every transcript, regardless of its language or length.
        _note_drop("too_quiet", rms, speech.VERY_QUIET_RMS)
        return "", "en"
    with speech._hear_lock:
        general = _Segmented(speech.recognizer())
        text, score, _ = speech._decode(general, audio, "en", speech.HOTWORDS)
        chosen = text, "en"
        # Tamil only when the call is in Tamil or the Tamil model is already loaded: loading it mid-call (on the CPU
        # when the GPU is reserved) took 22 s and starved the call's voice detection (2026-12-01, first phone call).
        tamil_ready = lang == "ta" or speech._cache.get("tamil") is not None
        if tamil_ready and (score is None or score < speech.ENGLISH_BAR[lang]):
            tamil = speech.tamil_recognizer()
            ta, ta_score, _ = speech._decode(_Segmented(tamil) if tamil is not None else general, audio, "ta")
            sentence = score is not None and score >= speech.AMBIGUOUS_ENGLISH and len(text.split()) >= 3
            if ta_score is not None and speech.TAMIL_SCRIPT.search(ta) and not (sentence and len(ta.split()) <= 1):
                chosen = ta, "ta"
            elif score is None or (not sentence and score < speech.ENGLISH_BAR["en"]):
                chosen = "", "en"
        elif score is None or score < speech.ENGLISH_BAR["en"]:
            # Not confident English and the Tamil model isn't loaded: this turn stays as below, but load it now so
            # the caller's next try works (it used to stay empty until a Tamil call page loaded it).
            speech.warm_tamil_async()
            # No Tamil this turn: keep a shaky English guess only if it is a real sentence, as above.
            sentence = score is not None and score >= speech.AMBIGUOUS_ENGLISH and len(text.split()) >= 3
            if not sentence:
                chosen = "", "en"
    if len(chosen[0].split()) <= 1 and rms < speech.QUIET_RMS:
        return "", "en"
    return chosen


async def stt(request):
    owner, who, refused = await _access(request, quiet=True)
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
        return result, worker_start, time.monotonic(), getattr(_drop, "value", None)

    started = time.monotonic()
    try:
        (text, language), worker_start, worker_end, dropped = await anyio.to_thread.run_sync(recognize)
    except Exception:
        return _error("Speech recognition is unavailable.", 503)
    detail = {"bytes": len(pcm), "chars": len(text),
              "worker_wait_ms": round((worker_start - started) * 1000),
              "recognition_ms": round((worker_end - worker_start) * 1000),
              "ms": round((time.monotonic() - started) * 1000)}
    body = {"text": text, "language": language, "seconds": len(pcm) / 32000}
    if dropped and not text:  # numbers only: the loudness measured and the least that is accepted, no audio and no words
        detail["dropped"] = dropped
        body["dropped"] = dropped
    state.audit("live_voice", "stt", detail)
    return JSONResponse(body, headers={"Cache-Control": "no-store"})


async def _json(request, limit):
    try:
        raw = await web.read_limited(request, limit)
        data = json.loads(raw or b"{}")
    except web.BodyTooLarge:
        return None, _error("Request is too large.", 413)
    except ClientDisconnect:
        return None, _error("Client disconnected.", 499)
    except (ValueError, UnicodeError, RecursionError):
        return None, _error("Send a JSON object.", 400)
    if not isinstance(data, dict):
        return None, _error("Send a JSON object.", 400)
    return data, None


def _pcm(sentence, lang, stopped):
    gpu.touch("kokoro")
    if lang == "en":
        yield from speech.english_pcm_pieces(sentence, stopped)
        return
    with speech._lock:
        if stopped.is_set():
            return
        wav = speech.tamil_wav(sentence)
    with wave.open(io.BytesIO(wav), "rb") as src:
        if src.getsampwidth() != 2 or src.getnchannels() != 1 or src.getcomptype() != "NONE":
            raise ValueError("Invalid model audio.")
        rate = src.getframerate()
        raw = src.readframes(src.getnframes())
    if rate == 24000 or not raw:
        yield raw
        return
    samples = numpy.frombuffer(raw, dtype="<i2").astype("float32")
    yield numpy.rint(speech._resample(samples, rate, 24000)).clip(-32768, 32767).astype("<i2").tobytes()


def _split(spoken):
    return [part for part in re.split(r"(?<=[.!?])\s+", spoken) if part]


# Fixed phrases (the greeting, "On it.", progress steps) kept as ready audio. On an emulator call after an idle hour
# the greeting's first sentence took 7.0 s to synthesize while Ollama reloaded the brain; the next took 0.7 s
# (2026-12-01). Keep in step with jarvis_live/agent.py greeting() (tests/test_live_phrase_audio.py checks).
GREETING_PARTS = ("Good morning", "Good afternoon", "Good evening", "Hi")
TAMIL_GREETING = f"வணக்கம், நான் {ASSISTANT_NAME_TAMIL}. என்ன செய்யட்டும்?"
_phrase_audio = {}  # (sentence, lang) -> 24 kHz s16le PCM
_phrase_keys = []


def _fixed_phrases():
    if not _phrase_keys:
        from jarvis_core import live_progress, runtime

        texts = [(f"{part}, {ASSISTANT_NAME} here. How can I help?", "en") for part in GREETING_PARTS]
        texts += [(TAMIL_GREETING, "ta")] + [(text, lang) for lang, text in runtime.LIVE_ACK.items()]
        texts += [(text, "en") for text in live_progress.phrases()]
        _phrase_keys.append(frozenset((sentence, lang) for text, lang in texts
                                      for sentence in _split(speech.clean_for_speech(text, lang))))
    return _phrase_keys[0]


def _prefill_phrases():
    """Warm-up: the English fixed phrases as ready audio. Tamil ones are kept once spoken (loading the Tamil voice
    is heavy; never just for this)."""
    for key in sorted(_fixed_phrases()):
        if key[1] == "en" and key not in _phrase_audio:
            audio = b"".join(_pcm(key[0], "en", threading.Event()))
            if audio:
                _phrase_audio[key] = audio


def _warm_tamil():
    """Warm-up: the Tamil recogniser, in the background (its load no longer blocks English recognition)."""
    speech.warm_tamil_async()


livekit_server.warm_hooks.append(_prefill_phrases)
livekit_server.warm_hooks.append(_warm_tamil)


class _AudioResponse(StreamingResponse):
    async def __call__(self, scope, receive, send):
        try:
            await super().__call__(scope, receive, send)
        finally:
            _streams.pop(self.headers["x-jarvis-tts-id"], None)
            await self.body_iterator.aclose()


async def tts(request):
    owner, _, refused = await _access(request, quiet=True)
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
    sentences = _split(spoken)
    # The agent may name the synthesis itself, so it can cancel before the first byte arrives.
    supplied = data.get("speech_id")
    request_id = supplied if isinstance(supplied, str) and 8 <= len(supplied) <= 128 and supplied.isalnum()         and supplied not in _streams else secrets.token_urlsafe(24)
    stopped = threading.Event()
    _streams[request_id] = owner, stopped

    async def chunks():
        size = 0
        started = time.monotonic()
        first_byte_ms = None
        try:
            for sentence in sentences:
                if stopped.is_set() or _unavailable() is not None:
                    return
                key = sentence, lang
                ready = _phrase_audio.get(key)
                pieces = iter([ready]) if ready is not None else _pcm(sentence, lang, stopped)
                keep = [] if ready is None and key in _fixed_phrases() else None
                while not stopped.is_set():
                    pcm = await anyio.to_thread.run_sync(next, pieces, None)
                    if pcm is None:
                        if keep and not stopped.is_set():
                            _phrase_audio[key] = b"".join(keep)
                        break
                    if keep is not None:
                        keep.append(pcm)
                    for offset in range(0, len(pcm), 1920):
                        if stopped.is_set():
                            return
                        chunk = pcm[offset:offset + 1920]
                        if first_byte_ms is None:
                            first_byte_ms = round((time.monotonic() - started) * 1000)
                        size += len(chunk)
                        yield chunk
        except Exception:
            raise RuntimeError("Live speech synthesis failed.") from None
        finally:
            state.audit("live_voice", "tts", {"chars": len(text), "bytes": size,
                                             "tts_first_byte_ms": first_byte_ms,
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
    for gone in [room for room in _turns if room not in livekit_server._rooms]:
        _turns.pop(gone, None)
    if turn is not None:
        # This room's current turn: a stop for an older turn no longer applies. Also for a spoken approval, so that a
        # "stop" after "yes" reaches the approved request, which runs on in its own turn.
        _turns[owner[1]] = turn
    if voice.approval_waiting():
        spoken = await _spoken_answer(request, key, who)
        if spoken is not None:
            return spoken
        # Another caller's approval, or not asked on a call: the agent says so (423), the request keeps waiting.
        return _error("Waiting for your approval on the screen.", 423)
    if turn is None:
        return _error("Send a JSON object.", 400)
    # A new turn in the same call replaces an interrupted one still running (barge-in).
    return await voice.text_stream_for_caller(request, session=key, stream_key=key, supersede=True,
                                              live_owner=(who.channel, who.device))


_turns = {}  # room -> the agent's id for the room's current turn


async def _turn_id(request):
    """The agent's turn id from the JSON body ("" when it sent none), or None for a body that isn't a JSON object."""
    try:
        data = await web.json_body(request)
    except ValueError:
        return None
    if not isinstance(data, dict):
        return None
    turn = data.get("turn", "")
    return turn if isinstance(turn, str) and len(turn) <= 64 else None


def _say(*texts):
    """A short spoken reply in the chat stream format the agent reads."""
    async def lines():
        for text in texts:
            yield json.dumps({"type": "text", "text": text}) + "\n"
        yield json.dumps({"type": "done", "reply": " ".join(texts)}) + "\n"

    return StreamingResponse(lines(), media_type="application/x-ndjson", headers={"Cache-Control": "no-store"})


ANSWER_WAIT = 60.0  # seconds to wait for the approved action's reply


async def _spoken_answer(request, key, who):
    """The caller answered the question Jarvis asked on this call ("I need your OK to ... Shall I go ahead?").
    Only the call that asked may answer, and only with a clear yes or no (jarvis_core/voice_answer.py: the whole
    utterance must be an answer, so "yes, but first ..." doesn't approve). Any voice is taken, as with Jarvis
    Desktop's spoken approvals (owner's choice): audited "unverified". None when this isn't this call's question."""
    from jarvis_core import voice_answer

    from . import voice

    try:
        data = await web.json_body(request)
    except ValueError:
        return None
    text = data.get("text", "") if isinstance(data, dict) else ""
    with voice.srv._live_lock:
        pending = voice.srv.LIVE["pending"]
        if not pending or pending["event"].is_set() or pending.get("live") != key:
            return None
        answer = voice_answer.classify(text if isinstance(text, str) else "")
        if answer is None:
            return _say("Please say yes or no. You can also tap Allow or Deny.")
        if answer == "yes":  # the same rule as the Allow button: a refused yes leaves the question waiting
            refused = permissions.authorize("approval.answer", {"allow": True}, who, quiet=True)
            if refused:
                return _say(refused[0])
        before = voice.srv.LIVE["last_reply"]
        pending["answer"] = answer == "yes"
        pending["event"].set()
    state.audit("phone_approval", "spoken", {"answer": answer, "voice": "unverified", "summary": pending["summary"]})
    if answer == "no":
        return _say("Okay, I won't.")

    async def lines():
        yield json.dumps({"type": "text", "text": "Okay. "}) + "\n"
        deadline = time.monotonic() + ANSWER_WAIT
        while time.monotonic() < deadline:  # the approved request finishes in its own turn: speak its reply
            with voice._streams_lock:
                running = key in voice._streams
            if not running:
                break
            await anyio.sleep(0.25)
        reply = voice.srv.LIVE["last_reply"]
        said = reply if reply and reply != before else "It's still working on it."
        yield json.dumps({"type": "text", "text": said}) + "\n"
        yield json.dumps({"type": "done", "reply": "Okay. " + said}) + "\n"

    return StreamingResponse(lines(), media_type="application/x-ndjson", headers={"Cache-Control": "no-store"})


async def chat_stop(request):
    """The caller said "stop": stop its room's running turn now (as the caller's Stop would). Only the agent, only its
    own room's turn; allowed while paused like any stop. While this call's own approval question is waiting nothing is
    stopped; "approval" tells the agent to send the caller's word as the answer instead."""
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
    if voice.approval_waiting():
        with voice.srv._live_lock:
            asking = voice.srv.LIVE["pending"]
            ours = bool(asking) and asking.get("live") == "live:" + owner[1]
        # An approval decides that turn (Allow or Deny, spoken or tapped).
        return JSONResponse({"ok": True, "stopped": False, **({"approval": True} if ours else {})})
    if turn != _turns.get(owner[1], ""):
        return JSONResponse({"ok": True, "stopped": False})  # a late stop for a turn that's already been replaced
    with voice._streams_lock:
        token = voice._streams.get("live:" + owner[1])
    if token is None:
        return JSONResponse({"ok": True, "stopped": False})
    token.cancel()
    state.audit("live_voice", "turn_stopped", {})
    return JSONResponse({"ok": True, "stopped": True})


async def pending(request):
    """The call page: is an action waiting for this caller's tap? {"pending": {"id", "summary"} | null}. Same sign-in
    and Jarvis Live permission as starting a call; answered with the existing POST /approve."""
    if not web.authorized(request):
        return web.denied()
    who = web.caller(request)
    if not ((who.channel == "phone" and who.device) or who.channel == "desktop"):
        return web.denied()
    if permissions.authorize("live.session", {}, who, quiet=True):  # polled every second during a call
        return web.denied()
    from . import voice

    room = request.query_params.get("room")
    owner = (who.channel, who.device)
    with voice._streams_lock, voice.srv._live_lock:
        token = next((turn for key, turn in voice._streams.items()
                      if getattr(turn, "live_owner", None) == owner
                      and (room is None or key == "live:" + room)), None)
        steps = [{"tool": step["tool"], "summary": step["summary"]}
                 for step in token.live_steps] if token is not None else []
        waiting = voice.srv.LIVE["pending"]
        body = {"id": waiting["id"], "summary": waiting["summary"]} if waiting and not waiting["event"].is_set() else None
    return JSONResponse({"pending": body, "busy": token is not None, "steps": steps}, headers={"Cache-Control": "no-store"})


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
        return _error(f"Use {ASSISTANT_NAME} Desktop or a paired device.", 403)
    _, error = await _json(request, 512)
    if error is not None:
        return error
    config = livekit_server.supervisor.snapshot()
    if not livekit_server.enabled() or config is None:
        return _error(f"{ASSISTANT_NAME} Live is unavailable.", 503)
    if phone and config.address == "127.0.0.1":
        return _error("Tailscale is unavailable.", 503)
    vpn_origin = ""
    if phone and web.transport(request) == "vpn":
        # Over the VPN the web view reaches Jarvis at the VPN domain (the listener checks the Host header, so this is
        # the configured name, not whatever the client sent); media goes to LiveKit's VPN address (live_address).
        from jarvis_core import connect_vpn

        vpn_origin = connect_vpn.public_origin()
        if not vpn_origin or not livekit_server.live_address():
            return _error(f"{ASSISTANT_NAME} Live over the VPN isn't set up on the PC (live_address).", 503)
    identity = "phone:" + who.device if phone else "desktop:" + secrets.token_hex(12)
    try:
        result = await anyio.to_thread.run_sync(livekit_server.create_session, config, identity, bool(phone))
        livekit_server.warm_for_call()  # background; returns at once
    except Exception:
        return _error("Could not open a Live room.", 503)
    host = request.headers.get("host", "")
    if vpn_origin:
        result = {**result, "url": "wss://" + vpn_origin[len("https://"):] + "/livekit"}
    elif phone and web.transport(request) == "tailscale" and _HOST.fullmatch(host):
        # The phone reached Jarvis over HTTPS (Tailscale Serve): its WebView can't open ws:// from an HTTPS page, so
        # signalling goes through Jarvis's own address (jarvis_server/live_relay.py); audio still goes to LiveKit.
        result = {**result, "url": f"wss://{host}/livekit"}
    elif desktop:
        # Jarvis Desktop runs on this PC: LiveKit always listens on 127.0.0.1 (livekit_server bind_addresses), and
        # that is the one LiveKit address the app's content policy allows (src-tauri/tauri.conf.json, 2026-12-02).
        result = {**result, "url": "ws://127.0.0.1:7880"}
    return JSONResponse(result, headers={"Cache-Control": "no-store"})


ROUTES = [
    Route(ROOT + "/stt", stt, methods=["POST"]),
    Route(ROOT + "/tts", tts, methods=["POST"]),
    Route(ROOT + "/tts/cancel", cancel, methods=["POST"]),
    Route(ROOT + "/chat", chat, methods=["POST"]),
    Route(ROOT + "/chat/stop", chat_stop, methods=["POST"]),
    Route(ROOT + "/session", session, methods=["POST"]),
    Route(ROOT + "/pending", pending, methods=["GET"]),
]
