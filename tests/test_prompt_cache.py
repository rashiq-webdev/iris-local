"""Prompt layout and outgoing Ollama chat bodies, using an in-memory HTTP transport."""
from datetime import datetime
import json
from types import SimpleNamespace
from unittest import mock

import httpx

import ollama_runtime
from jarvis_core import gpu, models, runtime, state
from tests.test_core import IsolatedState


class PromptCacheTests(IsolatedState):
    def test_clock_and_history_change_after_the_stable_prefix(self):
        skill = SimpleNamespace(name="example", instructions="Read the result.")
        system_bytes = []
        for day, history in ((1, "Earlier exchange"), (2, "Earlier exchange\nAnother exchange")):
            now = datetime(2026, 12, day, 9, 15, tzinfo=state.IST)
            system, user = runtime.turn_prompts("Continue", history, [skill], "ta", True, ollama=True, now=now)
            system_bytes.append(system.encode("utf-8"))
            self.assertIn(skill.instructions, system)
            self.assertIn("Reply in Tamil.", system)
            self.assertTrue(system.endswith(runtime.SPOKEN_STYLE))
            self.assertNotIn("Now:", system)
            self.assertEqual(user, f"{history}\nNow: {now:%A %d %B %Y %H:%M}.\nContinue")
        self.assertEqual(*system_bytes)

    def test_other_providers_keep_the_original_layout(self):
        now = datetime(2026, 12, 1, tzinfo=state.IST)
        system, user = runtime.turn_prompts("Continue", "Allowed history", [], "en", False, ollama=False, now=now)
        self.assertEqual(system, runtime.SYSTEM_PROMPT.format(now=now.strftime("%A %d %B %Y %H:%M")))
        self.assertEqual(user, "Allowed history\nContinue")

    def test_wire_tool_definitions_are_stable_and_keep_alive_is_top_level(self):
        from openjarvis.core.types import Message, Role

        model = models.MODELS[1]
        bodies = []

        def respond(request):
            if request.url.path == "/api/tags":
                return httpx.Response(200, json={"models": [{"name": model, "size": 1}]})
            self.assertEqual(request.url.path, "/api/chat")
            bodies.append(json.loads(request.content))
            return httpx.Response(200, json={"model": model, "done": True,
                                             "message": {"role": "assistant", "content": "OK"},
                                             "prompt_eval_count": 10, "eval_count": 1})

        engine = models.make_engine(model)
        client_type = type(engine._client)
        engine._client.close()
        engine._client = client_type(base_url=models.ENDPOINT, transport=httpx.MockTransport(respond))
        self.addCleanup(engine._client.close)
        messages = [Message(role=Role.USER, content="Hello")]
        with mock.patch.object(gpu, "loaded_models", return_value={model}), \
                mock.patch.object(state, "current_request", return_value=None), \
                mock.patch.object(state, "paused", return_value=False), \
                mock.patch.dict(ollama_runtime.SETTINGS, {"OLLAMA_KEEP_ALIVE": "17m"}):
            for names in (("zulu", "alpha"), ("alpha", "zulu")):
                tools = []
                for name in names:
                    properties = {key: {"type": "string"} for key in names}
                    tools.append({"type": "function", "function": {
                        "name": name, "description": name,
                        "parameters": {"type": "object", "properties": properties},
                    }})
                engine.generate(messages, model=model, tools=tools)
                self.assertEqual([tool["function"]["name"] for tool in tools], list(names))
            engine._client.post("/api/chat", json={"model": model, "messages": [], "keep_alive": 0})

        first, second, explicit = bodies
        self.assertEqual([tool["function"]["name"] for tool in first["tools"]], ["alpha", "zulu"])
        self.assertEqual(json.dumps(first["tools"]).encode(), json.dumps(second["tools"]).encode())
        self.assertEqual([first["keep_alive"], second["keep_alive"], explicit["keep_alive"]], ["17m", "17m", 0])

    def test_streaming_body_uses_the_managed_keep_alive(self):
        seen = []
        from tests.test_chat_stream import StreamingClientTests

        client = StreamingClientTests.engine_client(self, seen)
        with mock.patch.object(state, "current_request", return_value=SimpleNamespace(
                on_text=lambda *args: None, cancelled=False)):
            client.post("/api/chat", json={"model": models.MODELS[1], "messages": [], "stream": False})
        self.assertEqual(seen[0]["keep_alive"], ollama_runtime.request_keep_alive())
