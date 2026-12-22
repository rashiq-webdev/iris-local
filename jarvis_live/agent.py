"""Local LiveKit worker. The helper functions can be imported without LiveKit."""

from jarvis_core.data_root import data_root
import asyncio
import json
import logging
import os
import re
import sys
import time
from contextlib import aclosing
from dataclasses import dataclass, field, replace
from pathlib import Path
from uuid import uuid4
from jarvis_core.branding import ASSISTANT_NAME, ASSISTANT_NAME_TAMIL, LEGACY_NAME, LEGACY_NAME_TAMIL

try:  # LiveKit plugins must be registered on the main thread at import (the main test suite runs without LiveKit)
    from livekit.plugins import silero
except ImportError:
    silero = None


LOG = logging.getLogger("jarvis_live.timing")
ROOT = "http://127.0.0.1:8765/api/v1"
# Seconds. Silero segments the audio for Whisper. The session can wait longer
# to commit a turn as it learns the caller's pauses.
VAD_MIN_SILENCE = 0.30
ENDPOINT_MIN_DELAY = 0.25
ENDPOINT_MAX_DELAY = 2.0
BOUNDARY = re.compile(r'''(?:[.!?…。！？]+|(?P<clause>[,;:]))["'”’)]*(?=\s)|\n+''')
WORD = re.compile(r"\S*\w\S*")
COMMANDS = {
    "stop": "stop", "wait": "stop", "stop it": "stop", "stop that": "stop",
    "stop talking": "quiet",  # only the voice: the request goes on
    "நிறுத்து": "stop", "நிறுத்துங்க": "stop", "நிறுத்துங்கள்": "stop",
    "end the call": "leave",
    "speak in tamil": "ta", "switch to tamil": "ta",
    "speak in english": "en", "switch to english": "en",
    "தமிழில் பேசு": "ta", "ஆங்கிலத்தில் பேசு": "en",
}


# Dropped around a command: "Iris, stop please" is "stop". What is left must still be a whole command.
_LEADING = {"hey", "ok", "okay", "please"}
_NAMES = {name.casefold() for name in (ASSISTANT_NAME, ASSISTANT_NAME_TAMIL, LEGACY_NAME, LEGACY_NAME_TAMIL)}
STOPPING = {"en": "Okay, stopping.", "ta": "சரி, நிறுத்துகிறேன்."}
STOP_FAILED = {
    "en": f"I couldn't stop that. Please stop it in the {ASSISTANT_NAME} app.",
    "ta": f"அதை நிறுத்த முடியவில்லை. {ASSISTANT_NAME_TAMIL} செயலியில் நிறுத்துங்கள்.",
}


WAITING_FOR_APPROVAL = {
    "en": "I'm waiting for your OK on the screen. Tap Allow or Deny.",
    "ta": "திரையில் உங்கள் அனுமதிக்காக காத்திருக்கிறேன். அனுமதி அல்லது மறு என்பதைத் தொடுங்கள்.",
}


def greeting(lang, hour):
    """What Jarvis says as soon as a call connects (owner, 2026-12-01: Jarvis should speak first)."""
    if lang == "ta":
        return f"வணக்கம், நான் {ASSISTANT_NAME_TAMIL}. என்ன செய்யட்டும்?"
    part = "Good morning" if 5 <= hour < 12 else "Good afternoon" if 12 <= hour < 17 else "Good evening" \
        if 17 <= hour < 23 else "Hi"
    return f"{part}, {ASSISTANT_NAME} here. How can I help?"


def next_language(current, detected):
    """The language Jarvis answers in (and hints to the next STT): the one the caller just spoke, like Jarvis's voice
    calls (2026-12-01: a Tamil question was answered in English because the call stayed on its starting language).
    An unknown or missing detection keeps the current language."""
    return detected if detected in ("en", "ta") else current


def command_words(text):
    """The utterance as COMMANDS spells it: no punctuation, politeness, assistant name or repetition around it."""
    words = re.sub(r"[.!?,…。！？]", " ", text.casefold()).split()
    while len(words) > 1 and words[0] in _LEADING | _NAMES:
        words.pop(0)
    while len(words) > 1 and words[-1] in {"please"} | _NAMES:
        words.pop()
    if len(set(words)) == 1:  # "Stop, stop, stop!"
        words = words[:1]
    return " ".join(words)


def detect_command(text):
    return COMMANDS.get(command_words(text))


async def stop_request(turn_id, send_stop):
    """The caller said "stop": end the request still running on the server, not only the voice (its PC task went on,
    and held up the next request). `turn_id` is the last turn sent to /live/chat, not the "stop" utterance's own turn.
    `send_stop(turn_id)` returns the server's answer, or None when it wasn't acknowledged.

    "idle": nothing was running; "stopped"; "failed": not acknowledged, so it may still be running; "approval": this
    call's question is waiting, and the caller's word is the answer to it."""
    if turn_id is None:
        return "idle"
    answer = await send_stop(turn_id)
    if not isinstance(answer, dict):
        return "failed"
    if answer.get("approval") is True:
        return "approval"
    return "stopped" if answer.get("stopped") is True else "idle"


def split_sentences(text, *, final=False, first_clause=False):
    """Release at most one opening clause at a natural punctuation boundary."""
    result = []
    start = 0
    for match in BOUNDARY.finditer(text):
        if match["clause"]:
            if not first_clause or result or len(WORD.findall(text, start, match.start())) < 6:
                continue
        sentence = text[start:match.end()].strip()
        if sentence:
            result.append(sentence)
        start = match.end()
    tail = text[start:]
    if final and tail.strip():
        result.append(tail.strip())
    return result, "" if final else tail


async def buffered_frames(frames):
    """Let synthesis reach the next sentence while the caller consumes the previous frames."""
    slots = asyncio.Semaphore(50)  # At most one second of 20 ms frames queued here.
    queue = asyncio.Queue()

    async def produce():
        try:
            async with aclosing(frames):
                async for frame in frames:
                    await slots.acquire()
                    queue.put_nowait(frame)
        finally:
            queue.put_nowait(None)  # Completion can always be signalled, even with all slots occupied.

    producer = asyncio.create_task(produce())
    try:
        while (frame := await queue.get()) is not None:
            slots.release()
            yield frame
        await producer
    finally:
        producer.cancel()
        await asyncio.gather(producer, return_exceptions=True)


def parse_event(line):
    """Parse one framed NDJSON line. Exceptions never contain server text."""
    if not line.strip():
        return None
    try:
        obj = json.loads(line)
    except (ValueError, UnicodeError):
        raise ValueError(f"Invalid {ASSISTANT_NAME} NDJSON") from None
    if isinstance(obj, dict):
        kind = obj.get("type")
        if kind in ("reset", "error"):
            return kind, ""
        for event, key in (("text", "text"), ("progress", "text"), ("done", "reply")):
            if kind == event and isinstance(obj.get(key), str):
                return kind, obj[key]
    raise ValueError(f"Invalid {ASSISTANT_NAME} stream event")


class ReplyDraft:
    def __init__(self):
        self.text = ""

    def apply(self, event):
        """Return (clear previous output, append this text)."""
        kind, value = event
        if kind == "error":
            raise RuntimeError(f"{ASSISTANT_NAME} could not complete the turn")
        if kind == "progress":
            # Newlines release the sentence to TTS even when the model sends nothing for several seconds.
            return False, "\n" + value.strip() + "\n"
        if kind == "text":
            self.text += value
            return False, value
        if kind == "reset":
            self.text = ""
            return True, ""
        previous = self.text
        self.text = value  # done.reply is authoritative, including a done-only reply
        if value.startswith(previous):
            return False, value[len(previous):]
        return True, value


def runtime_dir():
    return data_root() / "livekit"


def chat_body(text, lang):
    body = {"text": text, "lang": lang, "speak": False, "spoken": True, "brain": "live"}
    choice = re.fullmatch(r"(?:ask|use)\s+(deep|cloud)(?:\s*[:,]\s*|\s+)(\S.*)", text, re.I | re.S)
    if choice:
        body.update(text=choice[2].strip(), brain=choice[1].lower())
    return body


@dataclass
class Turn:
    id: str = field(default_factory=lambda: uuid4().hex)
    clock_offset: float = field(default_factory=lambda: time.monotonic() - time.time())
    speech_end: float | None = None
    stt_start: float | None = None
    stt_done: float | None = None
    endpoint: float | None = None
    token: float | None = None
    audio: bool = False
    speech_id: str | None = None  # Currently active synthesis for this turn.

    def mark(self, name, at):
        LOG.info("turn=%s event=%s monotonic_s=%.6f", self.id, name, at)
        return at

    def metric(self, name, start, end):
        if start is not None and end is not None and end >= start:
            LOG.info("turn=%s %s_ms=%.0f", self.id, name, (end - start) * 1000)


async def entrypoint(ctx):
    import aiohttp
    from livekit import rtc
    from livekit.agents import Agent, AgentSession, StopResponse, llm, stt, tts
    from livekit.agents.types import DEFAULT_API_CONNECT_OPTIONS
    from livekit.agents.voice import room_io

    # Read once per job. A new call picks up a rotated server-issued bearer.
    bearer = (runtime_dir() / "agent-token").read_text(encoding="utf-8-sig").strip()
    if not bearer or any(c.isspace() for c in bearer):
        raise RuntimeError("Invalid Live agent token")
    http = aiohttp.ClientSession(
        timeout=aiohttp.ClientTimeout(total=120, sock_connect=3),
        headers={"Authorization": "Bearer " + bearer, "X-Jarvis-Live-Session": uuid4().hex},
        trust_env=False,
    )
    lang = "en"
    current = Turn()
    asked = None  # id of the last turn sent to /live/chat: the one a spoken "stop" is about
    speech_epoch = 0
    revisions = {}
    pending = set()

    def post(path, **kwargs):
        return http.post(ROOT + path, allow_redirects=False, **kwargs)

    def check(response):
        if response.status != 200:
            raise RuntimeError(f"{ASSISTANT_NAME} returned HTTP {response.status}")

    async def cancel_tts(speech_id):
        try:
            async with post("/live/tts/cancel", json={"speech_id": speech_id}, timeout=2) as res:
                check(res)
        except (aiohttp.ClientError, TimeoutError, RuntimeError):
            LOG.warning("Live TTS cancellation was not acknowledged")

    async def stop_turn(turn_id):
        """Stop this call's turn on the server. Only for a spoken "stop", never for a mere interruption: noise and echo
        interrupt too, and used to end PC tasks. Returns the server's answer, None when it gave none."""
        try:
            async with post("/live/chat/stop", json={"turn": turn_id}, timeout=2) as res:
                check(res)
                return await res.json()
        except (aiohttp.ClientError, TimeoutError, RuntimeError, ValueError):
            LOG.warning("Live turn stop was not acknowledged")
            return None

    def background(coro):
        task = asyncio.create_task(coro)
        pending.add(task)
        task.add_done_callback(pending.discard)
        return task

    @dataclass(kw_only=True)
    class Transcript(stt.SpeechData):
        # StreamAdapter forwards the alternative but constructs a new SpeechEvent.
        turn: Turn

    class Recognizer(stt.STT):
        async def _recognize_impl(self, buffer, *, language=None, conn_options):
            nonlocal lang
            frame = rtc.combine_audio_frames(buffer)
            if frame.sample_rate != 16000 or frame.num_channels != 1:
                raise RuntimeError("Expected mono 16 kHz room input")
            turn = Turn()
            selected = lang
            pcm = frame.data.tobytes()
            turn.stt_start = turn.mark("stt_request_start", time.monotonic())
            async with post("/live/stt", params={"lang": selected}, data=pcm,
                            headers={"Content-Type": "application/octet-stream"}) as res:
                check(res)
                result = await res.json()
            text = result["text"]
            if not isinstance(text, str):
                raise RuntimeError("Invalid Live STT response")
            if text.strip():
                selected = lang = next_language(lang, result.get("language"))
            turn.stt_done = turn.mark("stt_done", time.monotonic())
            turn.metric("stt_request", turn.stt_start, turn.stt_done)
            if not text.strip() or result.get("ignored"):
                text = ""
            return stt.SpeechEvent(type=stt.SpeechEventType.FINAL_TRANSCRIPT, request_id=turn.id,
                                   alternatives=[Transcript(language=selected, text=text, turn=turn)])

    class Brain(llm.LLM):
        def chat(self, *, chat_ctx, tools=None, conn_options=DEFAULT_API_CONNECT_OPTIONS, **kwargs):
            return Reply(self, chat_ctx=chat_ctx, tools=[], conn_options=conn_options)

    class Reply(llm.LLMStream):
        async def _run(self):
            nonlocal asked
            turn = current
            item = next((i for i in reversed(self.chat_ctx.items)
                         if isinstance(i, llm.ChatMessage) and i.role == "user"), None)
            if item is None or not item.text_content:
                return

            def send(text="", reset=False, progress=False):
                if text and turn.token is None:
                    turn.token = turn.mark("first_token", time.monotonic())
                    turn.metric("stt_to_first_token", turn.stt_done, turn.token)
                    turn.metric("chat_request_to_first_token", chat_start, turn.token)
                delta = llm.ChoiceDelta(role="assistant", content=text, extra={"reset": reset, "progress": progress})
                self._event_ch.send_nowait(llm.ChatChunk(id=turn.id, delta=delta))

            draft = ReplyDraft()
            body = {**chat_body(item.text_content, lang), "turn": turn.id}  # ties a later stop to this turn
            chat_start = turn.mark("chat_request_start", time.monotonic())
            turn.metric("endpoint_to_chat_request", turn.endpoint, chat_start)
            asked = turn.id
            async with post("/live/chat", json=body) as res:
                if res.status == 423:  # an action of the previous request is waiting for the caller's tap
                    send(WAITING_FOR_APPROVAL.get(lang, WAITING_FOR_APPROVAL["en"]))
                    return
                check(res)
                async for line in res.content:  # aiohttp frames complete lines even across TCP reads
                    event = parse_event(line)
                    if event is None:
                        continue
                    reset, delta = draft.apply(event)
                    if reset:
                        send(reset=True)
                    if delta:
                        send(delta, progress=event[0] == "progress")
                    if event[0] == "done":
                        info = json.loads(line).get("brain")
                        route = info.get("brain") if isinstance(info, dict) else None
                        LOG.info("turn=%s requested=%s reported_brain=%s", turn.id, body["brain"],
                                 route if route in ("local", "deep", "cloud") else "unknown")
                        return
            raise RuntimeError(f"{ASSISTANT_NAME} chat ended before done")

    class Voice(tts.TTS):
        def synthesize(self, text, *, conn_options=DEFAULT_API_CONNECT_OPTIONS):
            return Audio(current, lang, tts=self, input_text=text, conn_options=conn_options)

    class Audio(tts.ChunkedStream):
        def __init__(self, turn, language, **kwargs):
            self.turn = turn
            self.language = language
            super().__init__(**kwargs)

        async def _run(self, output_emitter):
            turn = self.turn
            output_emitter.initialize(request_id=uuid4().hex, sample_rate=24000, num_channels=1,
                                      mime_type="audio/pcm", frame_size_ms=20)
            speech_id = uuid4().hex
            turn.speech_id = speech_id
            body = {"text": self.input_text, "lang": self.language, "speech_id": speech_id}
            try:
                async with post("/live/tts", json=body) as res:
                    check(res)
                    if res.content_type not in ("audio/pcm", "audio/raw", "application/octet-stream"):
                        raise RuntimeError("Expected raw Live TTS audio")
                    size = 0
                    async for chunk in res.content.iter_chunked(960):
                        size += len(chunk)
                        output_emitter.push(chunk)
                    if not size or size % 2:
                        raise RuntimeError("Incomplete Live TTS audio")
            except asyncio.CancelledError:
                await cancel_tts(speech_id)
                raise
            finally:
                if turn.speech_id == speech_id:
                    turn.speech_id = None

    class Assistant(Agent):
        async def stt_node(self, audio, model_settings):
            nonlocal current
            ended = None
            async with aclosing(Agent.default.stt_node(self, audio, model_settings)) as events:
                async for event in events:
                    if event.type == stt.SpeechEventType.END_OF_SPEECH:
                        # StreamAdapter creates this event inside its raw Silero EOS branch,
                        # before it merges frames or calls recognize().
                        ended = (event.created_at, event.speech_end_time)
                    elif event.type == stt.SpeechEventType.FINAL_TRANSCRIPT:
                        current = event.alternatives[0].turn
                        if ended is not None:
                            reported_at, speech_end = ended
                            vad_end = current.mark("vad_end", reported_at + current.clock_offset)
                            if speech_end is not None:
                                current.speech_end = current.mark("vad_speech_end", speech_end + current.clock_offset)
                                current.metric("speech_end_to_vad_end", current.speech_end, vad_end)
                            current.metric("vad_end_to_stt_start", vad_end, current.stt_start)
                            current.metric("vad_end_to_stt", vad_end, current.stt_done)
                        ended = None
                    yield event

        async def on_user_turn_completed(self, turn_ctx, new_message):
            nonlocal lang
            # The SDK computed the commit time before scheduling this async hook.
            metrics = new_message.metrics or {}
            stopped = metrics.get("stopped_speaking_at")
            delay = metrics.get("end_of_turn_delay")
            if stopped is not None and delay is not None:
                current.endpoint = current.mark("endpoint_commit", stopped + delay + current.clock_offset)
                current.metric("stt_done_to_endpoint", current.stt_done, current.endpoint)
            else:
                current.mark("turn_completed_hook", time.monotonic())
            command = detect_command(new_message.text_content or "")
            if command is None:
                return
            await self.session.interrupt()
            if command == "stop":
                outcome = await stop_request(asked, stop_turn)
                if outcome == "approval":
                    # The server decides: "stop" (in any of its forms) declines the question, "wait" is asked again.
                    if command_words(new_message.text_content) != "wait":
                        new_message.content = ["stop"]
                    return
                line = {"stopped": STOPPING, "failed": STOP_FAILED}.get(outcome)
                if line:
                    self.session.say(line[lang], allow_interruptions=True, add_to_chat_ctx=False)
            elif command == "leave":
                ctx.shutdown("Call ended")
            elif command in ("en", "ta"):
                lang = command
            raise StopResponse()

        async def llm_node(self, chat_ctx, tools, model_settings):
            turn, epoch = current, speech_epoch
            stream = self.llm.chat(chat_ctx=chat_ctx)
            transferred = False
            emitted = False
            try:
                async for part in stream:
                    if part.delta.extra["reset"]:
                        if emitted:
                            # An append-only speech handle cannot retract published tokens.
                            # Stop its playout. The replacement owns this same HTTP stream.
                            if current is not turn or epoch != speech_epoch:
                                return
                            stopped = self.session.interrupt()
                            task = background(self.finish_revision(stream, stopped, turn, epoch))
                            revisions[task] = stream
                            task.add_done_callback(revisions.pop)
                            transferred = True
                            return
                    elif part.delta.content:
                        # A reset after only progress has no model text to retract. Keep its playout alive.
                        if not part.delta.extra.get("progress"):
                            emitted = True
                        yield part.delta.content
            finally:
                if not transferred:
                    await stream.aclose()

        async def finish_revision(self, stream, stopped, turn, epoch):
            nonlocal current
            try:
                revised = []
                async with stream:
                    await stopped
                    if turn is not current or epoch != speech_epoch:
                        return
                    current = turn = replace(turn, speech_id=None)
                    async for part in stream:
                        if part.delta.extra["reset"]:
                            revised.clear()
                        elif part.delta.extra.get("progress"):
                            if turn is current and epoch == speech_epoch:
                                self.session.say(part.delta.content.strip(), allow_interruptions=True,
                                                 add_to_chat_ctx=False)
                        elif part.delta.content:
                            revised.append(part.delta.content)
                if turn is current and epoch == speech_epoch and revised:
                    self.session.say("".join(revised), allow_interruptions=True)
            except Exception:
                LOG.warning("Revised Live reply was unavailable")

        async def tts_node(self, text, model_settings):
            turn = current

            async def sentences():
                tail = ""
                first = True
                async for delta in text:
                    ready, tail = split_sentences(tail + delta, first_clause=first)
                    for sentence in ready:
                        first = False
                        yield sentence
                for sentence in split_sentences(tail, final=True, first_clause=first)[0]:
                    yield sentence

            async def sentence_frames():
                async with aclosing(sentences()) as source:
                    async for sentence in source:
                        if turn is not current:
                            return
                        ready = turn.mark("tts_chunk_ready", time.monotonic())
                        async with self.tts.synthesize(sentence) as audio:
                            first = True
                            async for ev in audio:
                                if first:
                                    turn.metric("tts_chunk_to_first_frame", ready, time.monotonic())
                                    first = False
                                yield ev.frame

            async with aclosing(buffered_frames(sentence_frames())) as audio:
                async for frame in audio:
                    if turn is not current:
                        return
                    if not turn.audio:
                        frame_at = turn.mark("first_audio_frame", time.monotonic())
                        turn.metric("first_token_to_first_audio", turn.token, frame_at)
                        turn.metric("speech_end_to_first_frame", turn.speech_end, frame_at)
                        turn.audio = True
                    yield frame

    async def cleanup():
        await session.aclose()
        active = list(revisions.items())
        for task, stream in active:
            task.cancel()
        for task, stream in active:
            await asyncio.gather(task, return_exceptions=True)
            await stream.aclose()
        if pending:
            await asyncio.gather(*tuple(pending), return_exceptions=True)
        await http.close()

    session = AgentSession(turn_handling={
        "turn_detection": "vad",
        "endpointing": {"mode": "dynamic", "min_delay": ENDPOINT_MIN_DELAY, "max_delay": ENDPOINT_MAX_DELAY},
        # A sound without words (Jarvis's own voice echoing on a speaker, a cough) pauses Jarvis and it carries on
        # after 2 s; only real words replace the request (2026-12-01: echo kept stopping a phone call's PC task).
        "interruption": {"enabled": True, "mode": "vad", "resume_false_interruption": True,
                         "false_interruption_timeout": 2.0},
        "preemptive_generation": {"enabled": False},
    })

    ctx.add_shutdown_callback(cleanup)

    @session.on("user_state_changed")
    def user_state(event):
        nonlocal speech_epoch
        if event.new_state == "speaking":
            speech_epoch += 1
            handle = session.current_speech
            if handle is not None and session.agent_state == "speaking":
                start = time.monotonic() - max(0, time.time() - (event.speech_timestamp or event.created_at))
                turn = current

                def finished(speech):
                    if speech.interrupted:
                        turn.metric("interruption", start, turn.mark("interrupted", time.monotonic()))

                handle.add_done_callback(finished)

    @session.on("speech_created")
    def speech_created(event):
        turn = current

        def finished(handle):
            if handle.interrupted:
                # Only the speech: the request itself is replaced when the caller's words arrive as a new turn
                # (/api/v1/live/chat supersedes it). Stopping it here also stopped PC tasks on mere noise.
                if turn.speech_id:
                    background(cancel_tts(turn.speech_id))

        event.speech_handle.add_done_callback(finished)

    agent = Assistant(
        instructions=f"Relay the current voice turn to {ASSISTANT_NAME}.", expressive=False,
        stt=Recognizer(capabilities=stt.STTCapabilities(streaming=False, interim_results=False)),
        vad=ctx.proc.userdata.get("vad") or load_vad(), llm=Brain(),
        tts=Voice(capabilities=tts.TTSCapabilities(streaming=False), sample_rate=24000, num_channels=1),
    )
    await ctx.connect()
    http.headers["X-Jarvis-Live-Room"] = ctx.room.name
    http.headers["X-Jarvis-Live-Job"] = ctx.job.metadata
    await session.start(agent, room=ctx.room, record=False, session_host=False,
                        room_options=room_io.RoomOptions(text_input=False, text_output=False,
                            audio_input=room_io.AudioInputOptions(sample_rate=16000, num_channels=1)))
    # Greet only once the caller is in the room: Jarvis refuses speech for a room whose caller isn't there, and a warm
    # agent joined before the phone, so the greeting got HTTP 403 and was lost (emulator call, 2026-12-01).
    try:
        await asyncio.wait_for(ctx.wait_for_participant(), GREETING_WAIT)
    except asyncio.TimeoutError:
        return
    session.say(greeting(lang, time.localtime().tm_hour), allow_interruptions=True)


GREETING_WAIT = 15.0  # seconds for the caller to join before the greeting is skipped

# One job executor is kept ready with Silero loaded (2026-11-30: with none ready, the first call after a restart
# waited for a cold executor, timed out at the 10 s default, retried and joined after ~10 s; every call also spent
# ~0.65 s loading Silero on the event loop).
IDLE_EXECUTORS = 1
EXECUTOR_START_TIMEOUT = 30.0


def load_vad():
    return silero.VAD.load(min_silence_duration=VAD_MIN_SILENCE)


def prewarm(proc):
    proc.userdata["vad"] = load_vad()


def main():
    if sys.argv[1:] not in (["dev"], ["start"]):
        raise SystemExit("Usage: python -m jarvis_live.agent dev|start")
    if Path(sys.prefix).resolve() != (runtime_dir() / "venv").resolve():
        raise SystemExit("Run with the dedicated LiveKit venv")
    import yaml

    try:
        config = yaml.safe_load((runtime_dir() / "livekit.yaml").read_text(encoding="utf-8-sig"))
        ((key, secret),) = config["keys"].items()
        port = config["port"]
        if type(port) is not int or not 1 <= port <= 65535:
            raise ValueError
        if not all(isinstance(v, str) and v.strip() for v in (key, secret)):
            raise ValueError
    except (OSError, UnicodeError, yaml.YAMLError, KeyError, AttributeError, TypeError, ValueError):
        raise SystemExit("Check port and the single key pair in livekit.yaml") from None
    os.environ.update(LIVEKIT_URL=f"ws://127.0.0.1:{port}", LIVEKIT_API_KEY=key,
                      LIVEKIT_API_SECRET=secret, LIVEKIT_LOG_LEVEL="INFO", LK_DUMP_TTS="0")
    from livekit.agents import AgentServer, cli

    server = AgentServer(host="127.0.0.1", http_proxy=None, num_idle_processes=IDLE_EXECUTORS,
                         initialize_process_timeout=EXECUTOR_START_TIMEOUT, setup_fnc=prewarm)
    server.rtc_session(entrypoint, agent_name="jarvis-live")
    cli.run_app(server)


if __name__ == "__main__":
    main()
