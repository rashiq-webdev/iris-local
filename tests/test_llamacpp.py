"""The optional llama.cpp provider (Jarvis 2.0 milestone 5.3), against a stand-in llama.cpp server on 127.0.0.1."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import sys
import threading
import unittest
from unittest import mock

PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT))

from jarvis_core import models, runtime, state  # noqa: E402
from tests.test_core import IsolatedState  # noqa: E402

MODEL = "qwen3-8b-q4_k_m"


class FakeLlamaServer(BaseHTTPRequestHandler):
    """Answers like llama-server: /v1/models and /v1/chat/completions."""
    seen = []

    def log_message(self, *args):
        pass

    def _send(self, body):
        data = json.dumps(body).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        self._send({"object": "list", "data": [{"id": MODEL, "object": "model"}]})

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        FakeLlamaServer.seen.append(body)
        self._send({"id": "c1", "object": "chat.completion", "model": body["model"],
                    "choices": [{"index": 0, "finish_reason": "stop",
                                 "message": {"role": "assistant", "content": "Hello from llama.cpp"}}],
                    "usage": {"prompt_tokens": 5, "completion_tokens": 4, "total_tokens": 9}})


class LlamaCppTests(IsolatedState):
    def setUp(self):
        super().setUp()
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), FakeLlamaServer)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        FakeLlamaServer.seen.clear()

    def settings(self):
        return {"local_provider": "llamacpp", "llamacpp_url": self.url, "llamacpp_model": MODEL}

    def test_only_this_pc(self):
        for bad in ("https://example.com", "http://192.168.1.5:8080", "http://user:pw@127.0.0.1:8080",
                    "http://127.0.0.1:8080/v1", "ftp://127.0.0.1"):
            with self.assertRaises(RuntimeError, msg=bad):
                models.llamacpp_url({"llamacpp_url": bad})
        self.assertEqual(models.llamacpp_url({"llamacpp_url": "http://localhost:8080/"}), "http://localhost:8080")
        self.assertEqual(models.local_provider({"local_provider": "llamacpp", "llamacpp_url": "http://10.0.0.2:80",
                                                "llamacpp_model": "x"}), "ollama")  # a bad address never switches

    def test_off_by_default_and_listed_when_set_up(self):
        self.assertEqual(models.local_provider(state.load_settings()), "ollama")
        found = {item["id"]: item for item in models.catalog(self.settings())}
        self.assertTrue(found["llamacpp"]["ready"])
        self.assertTrue(found["llamacpp"]["active"])
        self.assertFalse(found["ollama"]["active"])
        self.assertEqual(models.provider_of(MODEL, self.settings()).id, "llamacpp")
        self.assertEqual(models.label_of(MODEL, self.settings()), (MODEL, "llama.cpp"))

    def test_engine_talks_to_the_local_server_and_only_its_model(self):
        self.assertEqual(models.llamacpp_models(self.url), [MODEL])
        engine = models.make_llamacpp_engine(self.settings())
        from openjarvis.core.types import Message, Role

        result = engine.generate([Message(role=Role.USER, content="hi")], model=MODEL, max_tokens=99999, num_ctx=8)
        self.assertEqual(result["content"], "Hello from llama.cpp")
        self.assertLessEqual(FakeLlamaServer.seen[-1]["max_tokens"], 1024)       # the profile's limit
        self.assertNotIn("num_ctx", FakeLlamaServer.seen[-1])
        with self.assertRaises(RuntimeError):
            engine.generate([Message(role=Role.USER, content="hi")], model="something-else")
        state.pause()
        self.addCleanup(state.resume)
        with self.assertRaises(RuntimeError):
            engine.generate([Message(role=Role.USER, content="hi")], model=MODEL)

    def test_a_stopped_server_fails_clearly(self):
        engine = models.make_llamacpp_engine({**self.settings(), "llamacpp_url": "http://127.0.0.1:9"})
        from openjarvis.core.types import Message, Role

        with self.assertRaises(RuntimeError) as raised:
            engine.generate([Message(role=Role.USER, content="hi")], model=MODEL)
        self.assertIn("Nothing was sent anywhere else", str(raised.exception))

    def test_build_uses_it_as_the_local_brain(self):
        state.save_settings(self.settings())
        with mock.patch.object(runtime, "make_engine", side_effect=AssertionError("Ollama must not be used")):
            agent, engine, broker, groups = runtime.build("what time is it", runtime.MODELS[0], "dashboard",
                                                          confirmer=lambda summary: False)
        self.assertEqual(agent.jarvis_brain["brain"], "local")
        self.assertEqual(agent.jarvis_brain["model"], MODEL)
        self.assertEqual(agent.jarvis_brain["provider"], "llama.cpp")

    def test_settings_command_checks_the_server_first(self):
        import settings as cli

        with mock.patch.object(sys, "argv", ["settings.py", "local-brain", "llamacpp", "--url", self.url,
                                             "--model", "not-served"]):
            self.assertEqual(cli.main(), 1)
        self.assertEqual(state.load_settings()["local_provider"], "ollama")      # nothing changed
        with mock.patch.object(sys, "argv", ["settings.py", "local-brain", "llamacpp", "--url", self.url]):
            cli.main()                                                           # one model served: picked
        self.assertEqual(state.load_settings()["llamacpp_model"], MODEL)
        self.assertEqual(state.load_settings()["local_provider"], "llamacpp")
        with mock.patch.object(sys, "argv", ["settings.py", "local-brain", "ollama"]):
            cli.main()
        self.assertEqual(state.load_settings()["local_provider"], "ollama")


if __name__ == "__main__":
    unittest.main()
