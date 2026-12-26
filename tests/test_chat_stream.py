"""Streaming chat replies (launch brief B5): the engine streams only when the request asked for it, the route sends
text / reset / done events, holds the turn lock until the work ends, and its Stop ends only that request."""
import json
import threading
from unittest import mock

import httpx
from tests.web_client import TestClient

from jarvis_core import app_devices, models, state
from tests.test_core import IsolatedState


def ollama_lines(*chunks):
    return "".join(json.dumps(chunk) + "\n" for chunk in chunks).encode()


def fake_ollama(body, seen):
    def handler(request):
        seen.append(json.loads(request.content))
        return httpx.Response(200, content=body)

    return httpx.MockTransport(handler)


class StreamedChatTests(IsolatedState):
    def stream(self, body, token=None):
        seen, events = [], []
        client = httpx.Client(base_url="http://ollama", transport=fake_ollama(body, seen))
        self.addCleanup(client.close)
        response = models.streamed_chat(client, {"model": "m", "messages": [], "stream": False},
                                        lambda kind, piece="": events.append((kind, piece)), token)
        return response, events, seen

    def test_text_is_passed_on_and_the_whole_reply_comes_back(self):
        body = ollama_lines({"message": {"content": "Hel"}}, {"message": {"content": "lo."}},
                            {"message": {"content": ""}, "done": True, "eval_count": 2, "model": "m"})
        response, events, seen = self.stream(body)
        self.assertTrue(seen[0]["stream"])
        self.assertEqual(events, [("reset", ""), ("text", "Hel"), ("text", "lo.")])
        data = response.json()
        self.assertEqual((data["message"]["content"], data["eval_count"]), ("Hello.", 2))
        self.assertNotIn("tool_calls", data["message"])

    def test_a_tool_call_clears_the_preamble_and_is_returned(self):
        call = {"function": {"name": "get_weather", "arguments": {"city": "X"}}}
        body = ollama_lines({"message": {"content": "Let me check."}}, {"message": {"tool_calls": [call]}},
                            {"message": {"content": ""}, "done": True})
        response, events, _ = self.stream(body)
        self.assertEqual(events, [("reset", ""), ("text", "Let me check."), ("reset", "")])
        self.assertEqual(response.json()["message"]["tool_calls"], [call])

    def test_thinking_is_never_passed_on(self):
        body = ollama_lines({"message": {"thinking": "secret plan", "content": ""}},
                            {"message": {"content": "Hi"}, "done": True})
        _, events, _ = self.stream(body)
        self.assertEqual(events, [("reset", ""), ("text", "Hi")])

    def test_a_stream_error_looks_like_a_failed_call(self):
        body = ollama_lines({"error": "error parsing tool call"})
        with self.assertRaisesRegex(RuntimeError, "returned 500"):  # LocalEngine's JSON fallback looks for this
            self.stream(body)

    def test_a_stopped_request_ends_the_read(self):
        token = state.CancelToken("test")
        token.cancel()
        body = ollama_lines({"message": {"content": "1"}}, {"message": {"content": "2"}}, {"done": True})
        response, events, _ = self.stream(body, token)
        self.assertEqual(events, [("reset", ""), ("text", "1")])
        self.assertEqual(response.json()["message"]["content"], "1")


class StreamingClientTests(IsolatedState):
    """The local engine streams only when the request carries a sink, and never JSON-mode turns."""

    def engine_client(self, seen):
        engine = models.make_engine("qwen3.5:4b")
        transport = fake_ollama(ollama_lines({"message": {"content": "ok"}, "done": True}), seen)
        client = type(engine._client)(base_url="http://ollama", transport=transport)
        engine._client.close()
        self.addCleanup(client.close)
        return client

    def tearDown(self):
        state.bind_request(None)
        super().tearDown()

    def test_no_sink_posts_as_before(self):
        seen = []
        client = self.engine_client(seen)
        state.bind_request(state.CancelToken("test"))
        client.post("/api/chat", json={"model": "m", "messages": [], "stream": False})
        self.assertFalse(seen[0]["stream"])

    def test_a_sink_streams_but_not_json_mode(self):
        seen, events = [], []
        client = self.engine_client(seen)
        token = state.CancelToken("test")
        token.on_text = lambda kind, piece="": events.append(kind)
        state.bind_request(token)
        client.post("/api/chat", json={"model": "m", "messages": [], "stream": False})
        client.post("/api/chat", json={"model": "m", "messages": [], "stream": False, "format": "json"})
        self.assertEqual([body["stream"] for body in seen], [True, False])
        self.assertEqual(events, ["reset", "text"])


class ChatStreamRouteTests(IsolatedState):
    def setUp(self):
        super().setUp()
        import voice_call_server as server

        self.server = server
        self.real_ensure = server.ensure_ollama
        token_file = self.root / "local-hud-token"
        token_file.write_text("t0ken", encoding="utf-8")
        for patch in (
            mock.patch.object(server, "LOCAL_TOKEN", token_file),
            mock.patch.object(server, "_sessions", server._SessionStore(self.root / "web-sessions.json")),
            mock.patch.object(server, "pc_locked", return_value=False),
            mock.patch.object(server, "ensure_ollama", return_value=None),
            mock.patch.object(app_devices, "FILE", self.root / "app-devices.json"),
        ):
            patch.start()
            self.addCleanup(patch.stop)
        self.desk = TestClient(server.build_app(), client=("127.0.0.1", 50123))
        self.addCleanup(self.desk.close)
        session = self.desk.post("/api/v1/session", json={"token": "t0ken"}).json()["session"]
        self.auth = {"Authorization": f"Bearer {session}"}

    def events(self, response):
        return [json.loads(line) for line in response.text.splitlines() if line.strip()]

    def test_text_then_done_with_the_reply_to_keep(self):
        def run_turn(command, language, session, speak, on_text, on_request, spoken=False):
            on_request(state.CancelToken("phone"))
            on_text("reset")
            on_text("text", "Hi ")
            on_text("text", "there")
            return "Hi there.", ["tool ok"], "", ""

        with mock.patch.object(self.server, "run_turn", side_effect=run_turn):
            response = self.desk.post("/api/v1/chat/stream", json={"text": "hello"}, headers=self.auth)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["content-type"].split(";")[0], "application/x-ndjson")
        events = self.events(response)
        self.assertEqual([event["type"] for event in events], ["reset", "text", "text", "done"])
        self.assertEqual((events[-1]["reply"], events[-1]["tools"]), ("Hi there.", ["tool ok"]))
        self.assertFalse(self.server._turn_lock.locked())

    def test_without_the_local_ai_quick_answers_work_and_anything_else_says_what_is_missing(self):
        import ollama_runtime
        from jarvis_core import tools_misc

        def ask(text):
            return self.desk.post("/api/v1/chat", json={"text": text}, headers=self.auth)

        self.server.ensure_ollama = self.real_ensure  # a fresh PC: Ollama was left out at set-up, and nothing listens
        with mock.patch.object(ollama_runtime, "ensure_running", side_effect=RuntimeError("Ollama executable is missing")), \
                mock.patch.object(ollama_runtime, "installed", return_value=False), \
                mock.patch.object(models, "ENDPOINT", "http://127.0.0.1:9"), mock.patch.object(models, "_engines", {}):
            clock = ask("what time is it")
            self.assertEqual(clock.status_code, 200, clock.text)
            self.assertTrue(clock.json()["reply"])
            reply = ask("Tell me a story about a lighthouse")
            self.assertEqual(reply.json()["error"], tools_misc.ENGINE_MISSING)
            streamed = self.desk.post("/api/v1/chat/stream", json={"text": "Tell me a story about a lighthouse"}, headers=self.auth)
            self.assertEqual(self.events(streamed)[-1], {"type": "error", "error": tools_misc.ENGINE_MISSING})

    def test_without_any_model_the_answer_says_how_to_get_one(self):
        for names, says in (([], models.NO_MODEL), (["other:1b"], "isn't on this PC")):
            with self.subTest(names=names), mock.patch.object(models, "_engines", {}):
                engine = models.make_engine("qwen3.5:9b")
                engine._client = httpx.Client(base_url="http://127.0.0.1:9", transport=httpx.MockTransport(
                    lambda request, names=names: httpx.Response(200, json={"models": [{"name": name, "model": name, "size": 1, "digest": "d"} for name in names]})))
                with self.assertRaises(models.NotReady) as raised:
                    engine.generate([], model="qwen3.5:9b")
                self.assertIn(says, str(raised.exception))

    def test_an_error_is_an_event_and_frees_the_lock(self):
        with mock.patch.object(self.server, "run_turn", side_effect=RuntimeError("boom")):
            response = self.desk.post("/api/v1/chat/stream", json={"text": "hello"}, headers=self.auth)
        self.assertEqual(self.events(response), [{"type": "error", "error": "Iris error: boom"}])
        self.assertFalse(self.server._turn_lock.locked())

    def test_bad_requests_and_a_busy_turn_are_refused(self):
        self.assertEqual(self.desk.post("/api/v1/chat/stream", json={"text": ""}, headers=self.auth).status_code, 400)
        self.assertEqual(self.desk.post("/api/v1/chat/stream", json={"text": "hi"}).status_code, 401)
        self.server._turn_lock.acquire()
        try:
            self.assertEqual(self.desk.post("/api/v1/chat/stream", json={"text": "hi"},
                                            headers=self.auth).status_code, 409)
        finally:
            self.server._turn_lock.release()

    def test_stop_ends_only_this_request_and_does_not_pause(self):
        started, stopped = threading.Event(), threading.Event()

        def run_turn(command, language, session, speak, on_text, on_request, spoken=False):
            token = state.CancelToken("phone")
            on_request(token)
            started.set()
            stopped.wait(5)
            return ("Stopped." if token.cancelled else "finished"), [], "", ""

        results = {}
        with mock.patch.object(self.server, "run_turn", side_effect=run_turn):
            worker = threading.Thread(target=lambda: results.setdefault("response", self.desk.post(
                "/api/v1/chat/stream", json={"text": "long task"}, headers=self.auth)))
            worker.start()
            self.assertTrue(started.wait(5))
            stop = self.desk.post("/api/v1/chat/stop", headers=self.auth).json()
            stopped.set()
            worker.join(5)
        self.assertEqual(stop, {"ok": True, "stopped": True})
        self.assertEqual(self.events(results["response"])[-1]["reply"], "Stopped.")
        self.assertFalse(state.paused())
        # Nothing left to stop afterwards
        self.assertEqual(self.desk.post("/api/v1/chat/stop", headers=self.auth).json()["stopped"], False)


class ClaudeStreamTests(IsolatedState):
    """The Claude engine streams only with a sink; text after a tool_use block starts is never shown."""

    def engine(self, events, final):
        from types import SimpleNamespace as NS

        class Stream:
            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def __iter__(self):
                return iter(events)

            def get_final_message(self):
                return final

        calls = []
        messages = NS(create=lambda **params: calls.append("create") or final,
                      stream=lambda **params: calls.append("stream") or Stream())
        with mock.patch("jarvis_core.secret_store.get_secret", return_value="test-key"):
            engine = models.make_claude_engine(next(iter(models.MESSAGES_MODELS)))
        engine._client = NS(messages=messages)
        return engine, calls

    def setUp(self):
        super().setUp()
        from types import SimpleNamespace as NS

        self.NS = NS
        self.final = NS(usage=NS(input_tokens=5, output_tokens=3), stop_reason="end_turn", model="m",
                        content=[NS(type="text", text="Hi there")])
        self.addCleanup(state.bind_request, None)

    def delta(self, text):
        return self.NS(type="content_block_delta", delta=self.NS(type="text_delta", text=text))

    def run_engine(self, events, sink=True):
        engine, calls = self.engine(events, self.final)
        shown = []
        token = state.CancelToken("test")
        if sink:
            token.on_text = lambda kind, piece="": shown.append((kind, piece))
        state.bind_request(token)
        result = engine.generate([], model=next(iter(models.MESSAGES_MODELS)))
        return result, calls, shown

    def test_no_sink_is_not_streamed(self):
        result, calls, _ = self.run_engine([], sink=False)
        self.assertEqual((calls, result["content"]), (["create"], "Hi there"))

    def test_text_is_streamed_and_the_final_message_is_used(self):
        result, calls, shown = self.run_engine([self.delta("Hi "), self.delta("there")])
        self.assertEqual(calls, ["stream"])
        self.assertEqual(shown, [("reset", ""), ("text", "Hi "), ("text", "there")])
        self.assertEqual(result["content"], "Hi there")

    def test_a_tool_call_clears_the_preamble(self):
        tool = self.NS(type="content_block_start", content_block=self.NS(type="tool_use"))
        _, _, shown = self.run_engine([self.delta("Checking."), tool, self.delta("hidden")])
        self.assertEqual(shown, [("reset", ""), ("text", "Checking."), ("reset", "")])
