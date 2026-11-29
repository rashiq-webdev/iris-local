"""The optional Colibri deep brain (launch brief B1), against a stand-in Colibri server on 127.0.0.1."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import sys
import threading
import unittest
from unittest import mock

PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT))

from jarvis_core import models  # noqa: E402
from tests.test_core import IsolatedState  # noqa: E402

MODEL = "qwen36-35b"


def ask(text):
    from openjarvis.core.types import Message, Role

    return [Message(role=Role.USER, content=text)]
KEY = "test-key-0123456789"


class FakeColibri(BaseHTTPRequestHandler):
    """Answers like `coli serve`: bearer auth, /v1/models and /v1/chat/completions."""
    seen = []
    auth = []

    def log_message(self, *args):
        pass

    def _send(self, status, body):
        data = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _authorized(self):
        FakeColibri.auth.append(self.headers.get("Authorization", ""))
        return self.headers.get("Authorization") == f"Bearer {KEY}"

    def do_GET(self):
        if not self._authorized():
            return self._send(401, {"error": {"message": "unauthorized"}})
        self._send(200, {"object": "list", "data": [{"id": MODEL, "object": "model"}]})

    def do_POST(self):
        if not self._authorized():
            return self._send(401, {"error": {"message": "unauthorized"}})
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        FakeColibri.seen.append(body)
        self._send(200, {"id": "c1", "object": "chat.completion", "model": body["model"],
                         "choices": [{"index": 0, "finish_reason": "stop",
                                      "message": {"role": "assistant", "content": "Deep answer"}}],
                         "usage": {"prompt_tokens": 5, "completion_tokens": 2, "total_tokens": 7}})


class ColibriTests(IsolatedState):
    def setUp(self):
        super().setUp()
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), FakeColibri)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        FakeColibri.seen.clear()
        FakeColibri.auth.clear()
        patch = mock.patch.object(models, "colibri_key", return_value=KEY)  # never the real Credential Manager
        patch.start()
        self.addCleanup(patch.stop)

    def settings(self, **extra):
        return {"deep_brain": "colibri", "colibri_url": self.url, "colibri_model": MODEL, **extra}

    def test_off_by_default_and_only_on_this_pc(self):
        from jarvis_core import state

        self.assertEqual(state.load_settings()["deep_brain"], "off")
        self.assertFalse(models.deep_brain_ready(state.load_settings()))
        for bad in ("https://127.0.0.1:11437", "http://10.0.0.2:11437", "http://example.com:11437",
                    "http://user:pw@127.0.0.1:11437", "http://127.0.0.1:11437/v1"):
            with self.assertRaises(RuntimeError, msg=bad):
                models.colibri_url({"colibri_url": bad})
            self.assertFalse(models.deep_brain_ready(self.settings(colibri_url=bad)), bad)
        self.assertFalse(models.deep_brain_ready(self.settings(deep_brain="off")))
        self.assertTrue(models.deep_brain_ready(self.settings()))

    def test_it_answers_with_the_key_and_max_tokens_always_set(self):
        engine = models.make_colibri_engine(self.settings())
        reply = engine.generate(ask("Plan my week"), model=MODEL)
        self.assertEqual(reply["content"], "Deep answer")
        self.assertEqual(FakeColibri.auth[-1], f"Bearer {KEY}")
        self.assertEqual(FakeColibri.seen[-1]["max_tokens"], models.COLIBRI_MAX_TOKENS)  # set even when not asked
        engine.generate(ask("x"), model=MODEL, max_tokens=999_999)
        self.assertEqual(FakeColibri.seen[-1]["max_tokens"], models.COLIBRI_MAX_TOKENS)  # capped
        self.assertEqual(models.colibri_models(self.settings()), [MODEL])

    def test_only_the_pinned_model_and_failures_never_go_elsewhere(self):
        engine = models.make_colibri_engine(self.settings())
        with self.assertRaises(RuntimeError):
            engine.generate(ask("x"), model="some-other-model")
        self.assertEqual(FakeColibri.seen, [])
        down = models.make_colibri_engine(self.settings(colibri_url="http://127.0.0.1:9"))  # nothing listens there
        with self.assertRaises(RuntimeError) as failed:
            down.generate(ask("x"), model=MODEL)
        self.assertIn("Nothing was sent anywhere else", str(failed.exception))

    def test_no_key_no_engine_and_the_catalog_says_so(self):
        with mock.patch.object(models, "colibri_key", return_value=None):
            with self.assertRaises(RuntimeError):
                models.make_colibri_engine(self.settings())
        found = {p["id"]: p for p in models.catalog(self.settings())}
        self.assertTrue(found["colibri"]["ready"])
        self.assertEqual(found["colibri"]["models"], [{"id": MODEL, "label": MODEL}])
        self.assertFalse({p["id"]: p for p in models.catalog(self.settings(deep_brain="off"))}["colibri"]["ready"])
        self.assertEqual(models.provider_of(MODEL, self.settings()).id, "colibri")
        self.assertEqual(models.label_of(MODEL, self.settings()), (MODEL, "Colibri"))
        self.assertEqual(models.local_provider(self.settings()), "ollama")  # the local brain is unchanged

    def test_paused_jarvis_sends_nothing(self):
        from jarvis_core import state

        engine = models.make_colibri_engine(self.settings())
        state.pause()
        self.addCleanup(state.resume)
        with self.assertRaises(RuntimeError):
            engine.generate(ask("x"), model=MODEL)
        self.assertEqual(FakeColibri.seen, [])


if __name__ == "__main__":
    unittest.main()
