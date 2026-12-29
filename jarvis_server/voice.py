"""Voice and text turns from the phone or HUD, and teaching the voice lock

Moved out of voice_call_server.build_app() unchanged (Iris 2.0 milestone 3.7). Server state and helpers
are reached through `srv` (the voice_call_server module) at call time, so tests that patch server.X still
apply.
"""
import asyncio
import json
import threading
from collections import deque

import anyio
import numpy
import secrets
import time
from jarvis_core import models, speech, state, strict_local
from starlette.responses import JSONResponse, StreamingResponse
import voice_call_server as srv
from jarvis_server import web
from jarvis_core.branding import ASSISTANT_NAME

_enrolment = {}  # session -> {index: embedding}; kept in memory only until the user saves


def _why(error):
    """What the user reads when a turn fails: the plain sentence where there is one."""
    return speech.problem(error) or (str(error) if isinstance(error, models.NotReady) else f"{ASSISTANT_NAME} error: {error}")


def _brain_name(brain):
    brain = brain if isinstance(brain, dict) else {}
    return str(brain.get("label") or brain.get("model") or ("Local" if brain.get("brain") == "local" else ""))


def _task(brain):
    """The id of the task this request was started as (jarvis_core/agent/loop.py), or "": the chat shows its steps live."""
    return str((brain or {}).get("task") or "") if isinstance(brain, dict) else ""


def _keep(request, data, command, reply, tools, brain, seconds, spoken=False, attached=""):
    """Chat history (jarvis_core/chat_sessions.py): keep this exchange on the PC. Never lets a failure break the reply."""
    try:
        from jarvis_core import chat_sessions

        who = web.caller(request)
        chat_sessions.record(data.get("chat_id") if isinstance(data, dict) else None, who.channel,
                             command, reply, tools=tools or [], brain=_brain_name(brain), seconds=seconds, spoken=spoken, attached=attached,
                             task=_task(brain),
                             owner=chat_sessions.owner_of(who))
    except Exception as error:  # noqa: BLE001
        state.audit("chat_history", "record_failed", {"error": str(error)[:120]})


def _source(request):
    """Whose microphone this is, for the voice gate and the voice lock: the phone app, Iris Desktop (the PC's
    microphone, its own voiceprint when taught), or a web page (the call page)."""
    if request.query_params.get("source") == "app":
        return "app"
    return "desktop" if web.caller(request).channel == "desktop" else "web"


def _mark_desktop(request, data, token, stream_key=""):
    """A typed request from the Iris desktop app on this PC (not a call, not spoken, not another device) may show its
    approvals as a confirmation pill (jarvis_core/confirm_pill.py). Everything else keeps the usual confirmer."""
    who = web.caller(request)
    token.desktop_pc = bool(who.this_pc and who.channel == "desktop" and data.get("spoken") is not True
                            and not stream_key.startswith("live:"))


async def turn(request):
    if not web.authorized(request):
        return web.denied()
    refused = web.capability_refused(request, "assistant")  # Iris Connect C1: device grants
    if refused:
        return refused
    if state.paused():
        return JSONResponse({"error": f"{ASSISTANT_NAME} is paused. Tap Resume first."}, status_code=409)
    pcm = await request.body()
    if len(pcm) < 3200 or len(pcm) > srv.MAX_AUDIO_SECONDS * 32000 or len(pcm) % 2:
        return JSONResponse({"error": "Send between 0.1 and 30 seconds of 16 kHz audio."}, status_code=400)
    language = request.query_params.get("lang", "en")
    # "Hey Iris" mode: the app always asks for it; the call page when its wake-word switch is on.
    wake_mode = request.query_params.get("wake") == "1" or bool(state.load_settings().get("wake_word"))
    # The Android app detects "Hey Iris" itself (instantly, like Gemini) and then records the request:
    # its word counts as the wake word even when recognition writes the name oddly ("Kajawas").
    source_app = request.query_params.get("source") == "app"
    phone_woke = source_app and request.query_params.get("phone_woke") == "1"
    if language not in {"en", "ta", "auto"}:
        return JSONResponse({"error": "Unsupported language."}, status_code=400)
    if not srv._turn_lock.acquire(blocking=False):
        return JSONResponse({"error": f"{ASSISTANT_NAME} is still working on the previous request."}, status_code=409)
    session = web.session_token(request)
    try:
        def work():
            started = time.monotonic()
            from jarvis_core import voiceprint

            audio_in = numpy.frombuffer(pcm, dtype="<i2").astype("float32") / 32768.0
            # First, in a few milliseconds: is this close, clear speech at all? Background noise, a TV or people
            # further away are dropped here, before the slow steps, and never keep Iris busy.
            heard_gate = voiceprint.gate(audio_in, _source(request))
            if not heard_gate["ok"]:
                return {"heard": "", "reply": "", "ignored": heard_gate["reason"], "speaker_score": None,
                        "loudness": heard_gate["loudness"], "speech_seconds": heard_gate.get("speech_seconds"),
                        "timing": {"hear": round(time.monotonic() - started, 2)}}
            srv.LIVE["stage"] = "hearing"
            speaker = voiceprint.verify(audio_in, heard_gate["speech"],  # other voices never reach the brain
                                        _source(request))
            if not speaker["ok"]:
                if speaker["score"] is not None:  # a lock decision: keep it for tuning (no audio = nothing to check)
                    from jarvis_core import speech

                    speech.LAST_TURN.clear()
                    speech.LAST_TURN.update(skipped="voice lock")
                return {"heard": "", "reply": "", "ignored": speaker["reason"], "speaker_score": speaker["score"],
                        "timing": {"hear": round(time.monotonic() - started, 1)}}
            from jarvis_core import wakeword

            # The wake-word model alone missed most of the user's real "Hey Iris" (scores 0.04-0.4, 2026-11-24),
            # while the transcript caught the name every time: the transcript decides, the model only helps.
            needs_wake = wake_mode and not wakeword.armed() and not phone_woke
            wake_score = wakeword.score(audio_in) if needs_wake and wakeword.available() else None
            srv.ensure_ollama()
            heard, detected = srv.transcribe(pcm, language)
            if wake_mode and not wakeword.heard_name(heard):
                # "Hej Jarvis!" scored just under the English bar and lost to a Tamil guess: in wake mode, any
                # candidate that says the name wins.
                from jarvis_core import speech

                for candidate in speech.LAST_TURN.get("candidates") or []:
                    if wakeword.heard_name(candidate.get("text")) and not candidate.get("problem"):
                        heard, detected = candidate["text"].strip(), candidate.get("language") or "en"
                        break
            srv.LIVE["timing"] = {"hear": round(time.monotonic() - started, 1)}
            if not heard:  # noise, or neither English nor Tamil: no reply, nothing remembered
                return {"heard": "", "reply": "", "note": "No speech recognized.", "ignored": "no clear speech",
                        "speaker_score": speaker["score"], "timing": srv.LIVE["timing"]}
            if needs_wake and not wakeword.heard_name(heard):  # no "Iris" in the words: not for us
                return {"heard": "", "reply": "", "ignored": "no wake word", "wake_score": wake_score,
                        "speaker_score": speaker["score"], "timing": srv.LIVE["timing"]}
            srv.LIVE["heard"] = heard  # confirmed for Iris: the phone's on-screen card shows it from now on
            if wake_mode:
                was_armed = wakeword.armed()
                command = wakeword.strip(heard)
                if not command:  # just "Hey Iris": answer, and listen for the next sentence without it
                    reply = srv.WAKE_REPLY["ta" if detected == "ta" else "en"]
                    audio = srv.speak_quick(reply, detected)
                    wakeword.arm()  # after the voice is ready: the window counts from when the phone gets it
                    return {"heard": heard, "reply": reply, "tools": [], "audio": audio, "wake": True,
                            "wake_score": wake_score, "timing": srv.LIVE["timing"], "speaker_score": speaker["score"]}
                wakeword.disarm()
                heard = command if (needs_wake or was_armed or phone_woke) else heard
            reply_language = detected  # answer in the language actually spoken
            if source_app and srv.ends_conversation(heard):
                reply = "சரி." if reply_language == "ta" else "Okay."
                return {"heard": heard, "reply": reply, "tools": [], "audio": srv.speak_quick(reply, reply_language),
                        "end_conversation": True, "timing": srv.LIVE["timing"], "speaker_score": speaker["score"],
                        "page_language": language, "spoken_language": detected}
            quick = srv.quick_reply(heard, reply_language)
            if quick:  # "hello", "good morning": answered instantly, the brain isn't needed
                audio = srv.speak_quick(quick, reply_language)
                if wake_mode:
                    wakeword.arm()  # the actual request usually follows
                return {"heard": heard, "reply": quick, "tools": [], "audio": audio,
                        "timing": srv.LIVE["timing"], "speaker_score": speaker["score"], "page_language": language,
                        "spoken_language": detected}
            reply, tools, audio, more = srv.run_turn(heard, reply_language, session, speak=True, spoken=True)
            _keep(request, {"chat_id": request.query_params.get("chat_id")}, heard, reply, tools, srv.LIVE["last_brain"],
                  round(time.monotonic() - started, 1), spoken=True)
            return {"heard": heard, "reply": reply, "tools": tools, "audio": audio, "more_audio": more,
                    "brain": srv.LIVE["last_brain"], "task": _task(srv.LIVE["last_brain"]),
                    "seconds": round(time.monotonic() - started, 1), "timing": srv.LIVE.get("timing", {}),
                    "speaker_score": speaker["score"], "page_language": language, "spoken_language": detected}

        try:
            result = await anyio.to_thread.run_sync(work)
        finally:
            srv.LIVE["stage"] = srv.LIVE["heard"] = ""
        if result.get("heard") and not result.get("ignored"):
            result["turn_id"] = secrets.token_hex(6)
            with srv._live_lock:
                srv.LIVE["turns"].append({"id": result["turn_id"], "time": srv._now(), "heard": result["heard"],
                                      "reply": result.get("reply", ""), "brain": result.get("brain") or {},
                                      "tools": result.get("tools") or [],
                                      "source": _source(request)})
        await anyio.to_thread.run_sync(srv.save_voice_debug, pcm, language, result)
        state.audit("voice_call", "turn", {"chars": len(result.get("heard", "")), "tools": result.get("tools"),
                                           "ignored": result.get("ignored"), "timing": result.get("timing"),
                                           "speaker_score": result.get("speaker_score"),
                                           "loudness": result.get("loudness"),
                                           "speech_seconds": result.get("speech_seconds"),
                                           "page_language": language,
                                           "spoken_language": result.get("spoken_language")})
        return JSONResponse(result)
    except strict_local.CloudNotAllowed as error:  # the plain sentence, spoken/shown as it is
        return JSONResponse({"error": str(error), "local_only_mode": True}, status_code=403)
    except Exception as error:  # noqa: BLE001 - report failures to the caller
        return JSONResponse({"error": _why(error)}, status_code=500)
    finally:
        srv._turn_lock.release()


async def turn_audio(request):
    """The rest of a spoken reply (see speak_reply): waits until it's made."""
    if not web.authorized(request):
        return web.denied()
    with srv._speech_jobs_lock:
        job = srv.SPEECH_JOBS.get(request.query_params.get("token", ""))
    if not job:
        return JSONResponse({"audio": ""}, status_code=404)
    await anyio.to_thread.run_sync(job["event"].wait, 90)
    with srv._speech_jobs_lock:
        srv.SPEECH_JOBS.pop(request.query_params.get("token", ""), None)
    return JSONResponse({"audio": job["audio"]})


async def turn_preview(request):
    """The words so far, for the phone's on-screen card while the user is still talking, and whether they
    start with "Hey Iris" (the phone asks this the moment someone starts talking: Whisper catches the user's
    "Jarvis" every time, the phone's own wake-word model only sometimes). With the phone voiceprint, a clearly
    different voice gets "voice": false (no wake; the phone closes its card). No brain, nothing remembered."""
    if not web.authorized(request):
        return web.denied()
    refused = web.capability_refused(request, "assistant")  # Iris Connect C1: device grants
    if refused:
        return refused
    pcm = await request.body()
    if len(pcm) < 3200 or len(pcm) > srv.MAX_AUDIO_SECONDS * 32000 or len(pcm) % 2:
        return JSONResponse({"text": ""})
    try:  # the phone's own wake-word score for a half-heard "Hey Iris" (0 when it isn't one)
        phone_hint = min(max(float(request.query_params.get("hint", 0) or 0), 0.0), 1.0)
    except ValueError:
        phone_hint = 0.0

    def work():
        from jarvis_core import speech, voiceprint, wakeword

        audio = numpy.frombuffer(pcm, dtype="<i2").astype("float32") / 32768.0
        # Whose voice? The first second alone barely separates (phone print: the user 0.30-0.71, another voice
        # 0.39), so only a clear miss (APP_EARLY_REJECT) stops the wake here; /turn checks the whole request.
        speaker = voiceprint.verify(audio, source="app") if voiceprint.lock_on() else {"ok": True, "score": None}
        record = voiceprint.load() or {}
        if record.get("app") and speaker.get("score") is not None and speaker.get("seconds", 0) >= 0.8 \
                and speaker["score"] < voiceprint.APP_EARLY_REJECT:
            return "", False, False, speaker["score"]
        # English only: auto-detection guessed Icelandic on short clips. The final turn still handles Tamil.
        segments, _ = speech.recognizer().transcribe(audio, language="en", beam_size=1, vad_filter=False,
                                                     condition_on_previous_text=False)
        words = " ".join(segment.text.strip() for segment in segments).strip()
        wake = wakeword.heard_name(words) or wakeword.near_miss_wake(words, audio, phone_hint)
        return wakeword.strip(words), wake, True, speaker["score"]

    try:
        words, wake, voice, score = await anyio.to_thread.run_sync(work)
        return JSONResponse({"text": words[:300], "wake": wake, "voice": voice, "voice_score": score})
    except Exception:  # noqa: BLE001 - a preview is optional
        return JSONResponse({"text": "", "wake": False, "voice": True, "voice_score": None})


async def pictures(request):
    """A chat message with photos or video stills: {"text", "lang", "chat_id", "pictures": [{"data": base64, "at": seconds|null}]}.
    The same checks, turn lock and answer as a typed message; the pictures go to the local model only (chat_pictures)."""
    from jarvis_core import chat_pictures

    return await text(request, limit=chat_pictures.MAX_BODY, with_pictures=True)


async def text(request, limit=web.HANDLER_BODY, with_pictures=False):
    if not web.authorized(request):
        return web.denied()
    refused = web.capability_refused(request, "assistant")  # Iris Connect C1: device grants
    if refused:
        return refused
    if state.paused():
        return JSONResponse({"error": f"{ASSISTANT_NAME} is paused. Tap Resume first."}, status_code=409)
    data = await web.json_body(request, limit)
    if not isinstance(data, dict):
        return JSONResponse({"error": "Type a command of up to 2000 characters."}, status_code=400)
    command = str(data.get("text", "")).strip()
    language = data.get("lang", "en")
    if not command or len(command) > 2000 or language not in {"en", "ta", "auto"}:
        return JSONResponse({"error": "Type a command of up to 2000 characters."}, status_code=400)
    seen, attached = {}, ""
    if with_pictures:
        from jarvis_core import chat_pictures

        try:
            seen = {"pictures": await anyio.to_thread.run_sync(chat_pictures.read, data.get("pictures"))}
        except chat_pictures.BadPicture as error:
            return JSONResponse({"error": str(error)}, status_code=400)
        attached = chat_pictures.described(seen["pictures"])
        data = {**data, "brain": "fast"}  # local, whatever else was asked for
    deep = data.get("brain") == "deep"
    if deep and not await anyio.to_thread.run_sync(_deep_running):
        return JSONResponse({"error": _DEEP_UNAVAILABLE}, status_code=409)
    if _asks_cloud_in_strict_mode(data):  # "ask cloud: ..." with strict local-only mode on: say so, send nothing
        return JSONResponse({"heard": command, "reply": strict_local.SENTENCE, "tools": [], "audio": "",
                             "more_audio": "", "brain": {}, "seconds": 0, "local_only_mode": True})
    # brain "fast" (Iris Live): the local Fast brain only - never the cloud, whatever routing would pick.
    brain = data.get("brain")
    # "fast": the local brain only. "live" (Iris Live): local for conversation, the normal choice for PC commands.
    brain_options = {"deep": True} if deep else {"local_only": True} if brain == "fast" else {"local_only": "chat"} if brain == "live" else {}
    if not srv._turn_lock.acquire(blocking=False):
        return JSONResponse({"error": f"{ASSISTANT_NAME} is still working on the previous request."}, status_code=409)
    session = web.session_token(request)
    try:
        def work():
            started = time.monotonic()
            if not deep:
                srv.ensure_ollama()
            # spoken: the phone's "Hey Iris" sends what was said as text (the user's rule, 2026-11-26: only
            # PC requests reach the PC): answer like a voice turn (the voice model, short spoken replies).
            reply, tools, audio, more = srv.run_turn(command, "ta" if language == "ta" else "en", session,
                                           speak=data.get("speak") is True, spoken=data.get("spoken") is True,
                                           on_request=lambda token: _mark_desktop(request, data, token),
                                           **brain_options, **seen)
            seconds = round(time.monotonic() - started, 1)
            _keep(request, data, command, reply, tools, srv.LIVE["last_brain"], seconds, spoken=data.get("spoken") is True, attached=attached)
            return {"heard": command, "reply": reply, "tools": tools, "audio": audio, "more_audio": more,
                    "brain": srv.LIVE["last_brain"], "task": _task(srv.LIVE["last_brain"]),
                    "seconds": seconds}

        result = await anyio.to_thread.run_sync(work)
        state.audit("voice_call", "text_turn", {"chars": len(command), "tools": result.get("tools")})
        return JSONResponse(result)
    except strict_local.CloudNotAllowed as error:
        return JSONResponse({"error": str(error), "local_only_mode": True}, status_code=403)
    except Exception as error:  # noqa: BLE001
        return JSONResponse({"error": _why(error)}, status_code=500)
    finally:
        srv._turn_lock.release()


_streams = {}   # session -> the request token of its streaming chat reply, for /api/v1/chat/stop
_streams_lock = threading.Lock()
def _asks_cloud_in_strict_mode(data):
    """The caller explicitly asked for the cloud brain ("ask cloud: ...") while strict local-only mode is on."""
    if data.get("brain") == "cloud" and strict_local.enabled():
        strict_local.audit_block("cloud_brain_request", "voice")
        return True
    return False


_DEEP_UNAVAILABLE = "The deep brain isn't running: start it in Models."


def approval_waiting():
    """An action is waiting for the owner's tap (phone_confirm): speaking in an Iris Live call must not cancel it."""
    with srv._live_lock:
        pending = srv.LIVE["pending"]
        return pending is not None and not pending["event"].is_set()


async def _supersede(stream_key, allowed):
    """Iris Live: a new turn in the same call replaces that call's unfinished turn (the caller interrupted Iris;
    2026-12-01 the follow-up got 409 because the interrupted turn still held the turn lock). Only this caller's own
    turn is cancelled, the same way its Stop would; anyone else's turn still gets 409. True once the lock is ours."""
    if not allowed:
        return False
    with _streams_lock:
        token = _streams.get(stream_key)
    if token is None or approval_waiting():
        return False  # an approval decides that turn, not the caller's next words
    token.cancel()
    state.audit("voice_call", "chat_superseded", {})
    got = {}

    def wait_for_lock():
        got["lock"] = srv._turn_lock.acquire(timeout=SUPERSEDE_WAIT)
        return got["lock"]

    try:
        return await anyio.to_thread.run_sync(wait_for_lock)
    except BaseException:
        if got.get("lock"):  # cancelled after the thread took the lock: give it back, or every later turn gets 409
            srv._turn_lock.release()
        raise


def _stream_key(request):
    """Whose streaming reply this is, for /api/v1/chat/stop: a paired device by its id (device-key requests carry no
    session), anyone else by their session. Two callers never share a key, so one can't stop the other's reply."""
    if request.headers.get("x-jarvis-device"):
        return "device:" + web.request_device(request)
    return "session:" + web.session_token(request)


def _deep_running():
    from httpx import InvalidURL

    from jarvis_core import colibri_engine, models

    settings = state.load_settings()
    try:
        return models.deep_brain_ready(settings) and colibri_engine.running(settings)
    except (ValueError, InvalidURL):
        return False


async def text_stream(request):
    """POST /api/v1/chat/stream: like /api/v1/chat, but the reply arrives as it is written. The body is one JSON
    object per line: {"type": "text", "text"} (append), {"type": "reset"} (clear: the model started over), then
    {"type": "done", ...the same fields /api/v1/chat returns} or {"type": "error", "error"}. The text only goes to
    the client that asked for it (never to LIVE or the events socket); "done" carries the reply to keep."""
    if not web.authorized(request):
        return web.denied()
    refused = web.capability_refused(request, "assistant")
    if refused:
        return refused
    return await text_stream_for_caller(request, session=web.session_token(request), stream_key=_stream_key(request))


SUPERSEDE_WAIT = 5.0  # seconds a superseding turn waits for the one it cancelled to wind down


async def text_stream_for_caller(request, *, session, stream_key, supersede=False, live_owner=None):
    """The streaming turn itself, once the caller is authorized: /api/v1/chat/stream (its own sign-in and grant check
    above) and Iris Live's /api/v1/live/chat (the agent's room proof and the room caller's grant, checked on every
    turn in live_voice). Both run the turn exactly the same way."""
    if state.paused():
        return JSONResponse({"error": f"{ASSISTANT_NAME} is paused. Tap Resume first."}, status_code=409)
    data = await web.json_body(request)
    if not isinstance(data, dict):
        return JSONResponse({"error": "Type a command of up to 2000 characters."}, status_code=400)
    command = str(data.get("text", "")).strip()
    language = data.get("lang", "en")
    if not command or len(command) > 2000 or language not in {"en", "ta", "auto"}:
        return JSONResponse({"error": "Type a command of up to 2000 characters."}, status_code=400)
    deep = data.get("brain") == "deep"
    if deep and not await anyio.to_thread.run_sync(_deep_running):
        return StreamingResponse(
            iter((json.dumps({"type": "error", "error": _DEEP_UNAVAILABLE}) + "\n",)),
            media_type="application/x-ndjson",
            headers={"Cache-Control": "no-store"},
        )
    if _asks_cloud_in_strict_mode(data):
        return StreamingResponse(
            iter((json.dumps({"type": "done", "heard": command, "reply": strict_local.SENTENCE, "tools": [],
                              "audio": "", "more_audio": "", "brain": {}, "seconds": 0,
                              "local_only_mode": True}) + "\n",)),
            media_type="application/x-ndjson", headers={"Cache-Control": "no-store"})
    # brain "fast" (Iris Live): the local Fast brain only - never the cloud, whatever routing would pick.
    brain = data.get("brain")
    # "fast": the local brain only. "live" (Iris Live): local for conversation, the normal choice for PC commands.
    brain_options = {"deep": True} if deep else {"local_only": True} if brain == "fast" else {"local_only": "chat"} if brain == "live" else {}
    if not srv._turn_lock.acquire(blocking=False) and not await _supersede(stream_key, supersede):
        return JSONResponse({"error": f"{ASSISTANT_NAME} is still working on the previous request."}, status_code=409)
    loop = asyncio.get_running_loop()
    events = asyncio.Queue()

    def send(event):
        loop.call_soon_threadsafe(events.put_nowait, event)

    def on_text(kind, piece=""):
        send({"type": kind, "text": piece} if kind in ("text", "progress") else {"type": "reset"})

    mine = []   # this request's token

    def on_request(token):
        _mark_desktop(request, data, token, stream_key)
        if stream_key.startswith("live:"):
            token.live_call = stream_key  # an Iris Live call: an approval is asked aloud in this call
            token.live_owner = live_owner
            token.live_steps = deque(maxlen=4)  # references to this turn's running entries in LIVE["steps"]
            token.next_progress = float("-inf")
        mine.append(token)
        with _streams_lock:
            _streams[stream_key] = token

    def work():
        # The turn lock is released when the work ends, not when the response does: a client that goes away doesn't
        # let a second request start while this one still runs.
        started = time.monotonic()
        try:
            if not deep:
                srv.ensure_ollama()
            reply, tools, audio, more = srv.run_turn(command, "ta" if language == "ta" else "en", session,
                                                     speak=data.get("speak") is True, spoken=data.get("spoken") is True,
                                                     on_text=on_text, on_request=on_request, **brain_options)
            state.audit("voice_call", "text_turn", {"chars": len(command), "tools": tools, "streamed": True})
            _keep(request, data, command, reply, tools, srv.LIVE["last_brain"], round(time.monotonic() - started, 1))
            send({"type": "done", "heard": command, "reply": reply, "tools": tools, "audio": audio,
                  "more_audio": more, "brain": srv.LIVE["last_brain"], "task": _task(srv.LIVE["last_brain"]),
                  "seconds": round(time.monotonic() - started, 1)})
        except strict_local.CloudNotAllowed as error:
            send({"type": "error", "error": str(error), "local_only_mode": True})
        except Exception as error:  # noqa: BLE001
            send({"type": "error", "error": _why(error)})
        finally:
            with _streams_lock:
                if mine and _streams.get(stream_key) is mine[0]:
                    del _streams[stream_key]
            srv._turn_lock.release()

    try:
        threading.Thread(target=work, daemon=True, name="chat-stream").start()
    except Exception:
        srv._turn_lock.release()
        raise

    async def lines():
        while True:
            event = await events.get()
            yield json.dumps(event) + "\n"
            if event["type"] in ("done", "error"):
                return

    return StreamingResponse(lines(), media_type="application/x-ndjson", headers={"Cache-Control": "no-store"})


async def text_stream_stop(request):
    """POST /api/v1/chat/stop: stop this client's streaming reply (only that request; Iris isn't paused)."""
    if not web.authorized(request):
        return web.denied()
    refused = await web.check(request, "request.stop")
    if refused:
        return refused
    with _streams_lock:
        token = _streams.get(_stream_key(request))
    if token is None:
        return JSONResponse({"ok": True, "stopped": False})
    token.cancel()
    state.audit("voice_call", "chat_stopped", {})
    return JSONResponse({"ok": True, "stopped": True})


async def voice_status(request):
    if not web.authorized(request):
        return web.denied()
    from jarvis_core import voiceprint

    return JSONResponse(voiceprint.status())


async def voice_enroll(request):
    """One enrolment phrase (16 kHz PCM, recorded exactly like a call turn)."""
    if not web.authorized(request):
        return web.denied()
    refused = await web.check(request, "voice.enroll")
    if refused:
        return refused
    pcm = await request.body()
    if len(pcm) < 16000 or len(pcm) > 15 * 32000 or len(pcm) % 2:
        return JSONResponse({"error": "Send 0.5 to 15 seconds of 16 kHz audio."}, status_code=400)
    try:
        index = int(request.query_params.get("index", "0"))
    except ValueError:
        index = -1
    if not 0 <= index < 8:
        return JSONResponse({"error": "Bad phrase number."}, status_code=400)
    from jarvis_core import voiceprint

    audio = numpy.frombuffer(pcm, dtype="<i2").astype("float32") / 32768.0
    try:
        vector, seconds = await anyio.to_thread.run_sync(voiceprint.clip_embedding, audio)
    except ValueError as error:
        return JSONResponse({"error": str(error)}, status_code=422)
    except ImportError as error:
        return JSONResponse({"error": _why(error)}, status_code=500)
    _enrolment.setdefault(web.session_token(request), {})[index] = vector
    return JSONResponse({"ok": True, "index": index, "seconds": seconds})


async def voice_save(request):
    if not web.authorized(request):
        return web.denied()
    refused = await web.check(request, "voice.enroll")
    if refused:
        return refused
    from jarvis_core import voiceprint

    clips = _enrolment.pop(web.session_token(request), {})
    try:
        if web.caller(request).channel == "desktop":  # Iris Desktop teaches the PC microphone's own voiceprint
            voiceprint.enroll_desktop([clips[index] for index in sorted(clips)])
            srv.record_step("done", f"voice lock: this PC's microphone taught ({len(clips)} phrases)")
            return JSONResponse(voiceprint.status())
        record = voiceprint.enroll([clips[index] for index in sorted(clips)])
    except ValueError as error:
        return JSONResponse({"error": str(error)}, status_code=400)
    srv.record_step("done", f"voice lock on ({record['clips']} phrases)")
    return JSONResponse(voiceprint.status())


async def voice_lock(request):
    if not web.authorized(request):
        return web.denied()
    refused = await web.check(request, "voice.lock")
    if refused:
        return refused
    from jarvis_core import voiceprint

    data = await web.json_body(request)
    action = data.get("action")
    if action == "reset":
        voiceprint.reset()
    elif action == "reset_desktop":
        voiceprint.reset_desktop()
    elif action in ("on", "off"):
        if action == "on" and not voiceprint.enrolled():
            return JSONResponse({"error": f"Teach {ASSISTANT_NAME} your voice first."}, status_code=400)
        state.save_settings({"voice_lock": action == "on"})
        state.audit("voice_lock", action, {})
    else:
        return JSONResponse({"error": "Unknown action."}, status_code=400)
    return JSONResponse(voiceprint.status())
