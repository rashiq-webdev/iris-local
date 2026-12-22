"""A spoken "stop" in a Live call ends the request on the server, not only the voice.

The real jarvis_live.agent.entrypoint runs here; LiveKit's classes and the HTTP client are fakes."""
import sys
import types
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from jarvis_live import agent


class Stop(Exception):
    """Stands in for livekit's StopResponse."""


class Base:
    def __init__(self, **options):
        self.__dict__.update(options)


class LLMStream(Base):
    def __init__(self, llm, **options):
        super().__init__(**options)
        self.sent = []
        self._event_ch = SimpleNamespace(send_nowait=self.sent.append)


class Message(Base):
    role = "user"
    metrics = None

    def __init__(self, text):
        super().__init__(content=[text])

    @property
    def text_content(self):
        return "\n".join(self.content)


class Session:
    def __init__(self, **_options):
        self.said, self.interrupts = [], 0

    def on(self, _name):
        return lambda handler: handler

    async def start(self, started, **_options):
        self.agent = started
        started.session = self

    async def interrupt(self):
        self.interrupts += 1

    def say(self, text, **_options):
        self.said.append(text)


class Response:
    def __init__(self, status, body):
        self.status, self.body = status, body
        self.content = self.lines()

    async def lines(self):
        yield b'{"type":"done","reply":"ok"}\n'

    async def json(self):
        return self.body

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_error):
        return False


class Http:
    """The backend: records the calls and answers /live/chat/stop with `answer` (or fails)."""
    def __init__(self):
        self.calls, self.headers = [], {}
        self.status, self.answer = 200, {"ok": True, "stopped": True}

    def post(self, url, json=None, **_options):
        path = url.removeprefix(agent.ROOT)
        self.calls.append((path, json))
        return Response(self.status if path == "/live/chat/stop" else 200, self.answer)


def livekit(session):
    def module(name, **names):
        made = types.ModuleType(name)
        made.__dict__.update(names)
        return made

    stt = SimpleNamespace(STT=Base, SpeechData=type("SpeechData", (), {"__annotations__": {}}), STTCapabilities=Base)
    llm = SimpleNamespace(LLM=Base, LLMStream=LLMStream, ChatMessage=Message, ChoiceDelta=Base, ChatChunk=Base)
    tts = SimpleNamespace(TTS=Base, ChunkedStream=Base, TTSCapabilities=Base)
    room_io = SimpleNamespace(RoomOptions=Base, AudioInputOptions=Base)
    agents = module("livekit.agents", Agent=Base, AgentSession=lambda **_o: session, StopResponse=Stop,
                    llm=llm, stt=stt, tts=tts)
    return {"livekit": module("livekit", rtc=SimpleNamespace(), agents=agents), "livekit.agents": agents,
            "livekit.agents.types": module("livekit.agents.types", DEFAULT_API_CONNECT_OPTIONS=None),
            "livekit.agents.voice": module("livekit.agents.voice", room_io=room_io)}


class SpokenStopTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        import tempfile
        from pathlib import Path

        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        (Path(folder.name) / "agent-token").write_text("test-token", encoding="utf-8")
        self.session, self.http = Session(), Http()

        async def nothing():
            return None

        ctx = SimpleNamespace(proc=SimpleNamespace(userdata={"vad": object()}), connect=nothing,
                              wait_for_participant=nothing, add_shutdown_callback=lambda _call: None,
                              shutdown=lambda _why: None, room=SimpleNamespace(name="room"),
                              job=SimpleNamespace(metadata="proof"))
        # aiohttp belongs to the voice environment, not to the main one these tests run in.
        web = types.ModuleType("aiohttp")
        web.ClientSession = lambda **_options: self.http
        web.ClientTimeout, web.ClientError = Base, OSError
        self.enterContext(patch.dict(sys.modules, {**livekit(self.session), "aiohttp": web}))
        self.enterContext(patch.object(agent, "runtime_dir", return_value=Path(folder.name)))
        await agent.entrypoint(ctx)
        self.session.said.clear()  # the greeting

    async def ask(self, text):
        """The brain turn as LiveKit runs it. Returns the turn id the backend received."""
        items = [Message(text)]
        await self.session.agent.llm.chat(chat_ctx=SimpleNamespace(items=items))._run()
        path, body = self.http.calls[-1]
        self.assertEqual(path, "/live/chat")
        return body["turn"]

    async def say(self, text):
        """The caller's words reach the turn hook. Returns (message, whether the hook consumed the turn)."""
        message = Message(text)
        try:
            await self.session.agent.on_user_turn_completed(None, message)
        except Stop:
            return message, True
        return message, False

    def stops(self):
        return [body for path, body in self.http.calls if path == "/live/chat/stop"]

    async def test_stop_ends_the_request_that_was_sent_and_says_so(self):
        turn = await self.ask("open Chrome")
        _, consumed = await self.say("Stop!")
        self.assertTrue(consumed)
        self.assertEqual(self.stops(), [{"turn": turn}])
        self.assertEqual(self.session.interrupts, 1)
        self.assertEqual(self.session.said, [agent.STOPPING["en"]])

    async def test_tamil_stop_is_answered_in_the_calls_language(self):
        await self.say("Speak in Tamil")
        await self.ask("குரோமை திற")
        await self.say("நிறுத்துங்க")
        self.assertEqual(len(self.stops()), 1)
        self.assertEqual(self.session.said, [agent.STOPPING["ta"]])

    async def test_nothing_running_is_only_silence(self):
        await self.say("stop")  # before any request
        self.assertEqual(self.stops(), [])
        await self.ask("hello")
        self.http.answer = {"ok": True, "stopped": False}  # the reply was already complete, only being spoken
        _, consumed = await self.say("stop")
        self.assertTrue(consumed)
        self.assertEqual(self.session.said, [])

    async def test_an_unacknowledged_stop_is_never_reported_as_stopped(self):
        await self.ask("open Chrome")
        self.http.status = 500
        with self.assertLogs(agent.LOG, "WARNING"):
            await self.say("stop")
        self.assertEqual(self.session.said, [agent.STOP_FAILED["en"]])

    async def test_stop_answers_this_calls_waiting_question(self):
        await self.ask("open Chrome")
        self.http.answer = {"ok": True, "stopped": False, "approval": True}
        for words, sent in (("Iris, stop it", "stop"), ("நிறுத்துங்க", "stop"), ("Wait.", "Wait.")):
            with self.subTest(words=words):
                message, consumed = await self.say(words)
                self.assertFalse(consumed)  # it goes on to /live/chat as the answer
                self.assertEqual(message.text_content, sent)
        self.assertEqual(self.session.said, [])

    async def test_stop_talking_silences_only_the_voice_and_wait_stops_the_request(self):
        turn = await self.ask("open Chrome")
        _, consumed = await self.say("Stop talking")
        self.assertTrue(consumed)
        self.assertEqual((self.session.interrupts, self.stops(), self.session.said), (1, [], []))
        await self.say("wait")
        self.assertEqual(self.stops(), [{"turn": turn}])

    async def test_ordinary_words_and_language_commands_stop_nothing_here(self):
        await self.ask("open Chrome")
        _, consumed = await self.say("stop the music")  # a new request: /live/chat supersedes the old one
        self.assertFalse(consumed)
        await self.say("speak in Tamil")
        self.assertEqual(self.stops(), [])


if __name__ == "__main__":
    unittest.main()
