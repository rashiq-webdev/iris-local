"""Per-request Colibri selection through streaming chat."""
import json
from types import SimpleNamespace
from unittest import mock

from starlette.applications import Starlette
from starlette.routing import Route
from starlette.testclient import TestClient

from jarvis_core import colibri_engine, models, runtime, skills, state
from jarvis_server import voice
from tests.test_core import IsolatedState


class DeepBrainSelectTests(IsolatedState):
    def setUp(self):
        super().setUp()
        self.settings = {
            **state.load_settings(),
            "deep_brain": "colibri",
            "colibri_url": "http://127.0.0.1:11437",
            "colibri_model": "test-deep",
            "cloud_brain": True,
            "cloud_scope": "all",
        }
        self.patch(state, "load_settings", return_value=self.settings)
        self.patch(voice.web, "authorized", return_value=True)
        self.patch(voice.web, "capability_refused", return_value=None)
        self.patch(voice.web, "session_token", return_value="test-session")
        self.running = self.patch(colibri_engine, "running", return_value=True)
        self.start = self.patch(colibri_engine, "start")
        self.ollama = self.patch(voice.srv, "ensure_ollama")
        app = Starlette(routes=[Route("/api/v1/chat/stream", voice.text_stream, methods=["POST"])])
        self.client = TestClient(app)
        self.addCleanup(self.client.close)

    def patch(self, obj, name, **kwargs):
        patcher = mock.patch.object(obj, name, **kwargs)
        self.addCleanup(patcher.stop)
        return patcher.start()

    def chat(self, **options):
        response = self.client.post("/api/v1/chat/stream", json={"text": "Analyze this", **options})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["content-type"].split(";")[0], "application/x-ndjson")
        return [json.loads(line) for line in response.text.splitlines()]

    def test_unavailable_deep_emits_only_an_error(self):
        self.running.return_value = False
        turn = self.patch(voice.srv, "run_turn")
        expected = [{"type": "error", "error": "The deep brain isn't running: start it in Models."}]
        self.assertEqual(self.chat(brain="deep"), expected)
        self.running.assert_called_once_with(self.settings)
        self.running.reset_mock()
        self.settings["deep_brain"] = ""
        self.assertEqual(self.chat(brain="deep"), expected)
        self.running.assert_not_called()
        self.start.assert_not_called()
        self.ollama.assert_not_called()
        turn.assert_not_called()

    def test_running_deep_uses_colibri_even_with_cloud_all_enabled(self):
        from openjarvis.agents import orchestrator

        engine = mock.Mock()
        factory = self.patch(models, "make_colibri_engine", return_value=engine)
        cloud = self.patch(runtime, "cloud_for_all", side_effect=AssertionError("unexpected cloud selection"))
        local = self.patch(runtime, "make_engine", side_effect=AssertionError("unexpected Ollama engine"))
        self.patch(runtime, "all_tools", return_value=[SimpleNamespace(name="jarvis_status", groups=())])
        self.patch(runtime, "select_groups_info", return_value=(["system"], True))
        self.patch(runtime, "to_openjarvis")
        self.patch(skills, "active_for", return_value=[])

        class FakeAgent:
            def __init__(self, selected_engine, model, *, max_turns, **_kwargs):
                self._max_turns = max_turns
                self.selected_engine = selected_engine
                self.model = model

            def run(self, prompt):
                return self.selected_engine.generate(prompt, model=self.model)

        self.patch(orchestrator, "OrchestratorAgent", new=FakeAgent)
        engine.generate.return_value = SimpleNamespace(tool_results=[], content="Deep reply.")
        done, = self.chat(brain="deep")
        self.assertEqual((done["type"], done["reply"]), ("done", "Deep reply."))
        self.assertEqual((done["brain"]["brain"], done["brain"]["provider"]), ("deep", "Colibri"))
        factory.assert_called_once_with(self.settings)
        self.assertEqual(engine.generate.call_args.kwargs["model"], "test-deep")
        engine._client.close.assert_called_once()
        cloud.assert_not_called()
        local.assert_not_called()
        self.start.assert_not_called()
        self.ollama.assert_not_called()
