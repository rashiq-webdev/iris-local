from unittest import mock

import httpx

from jarvis_core import gpu, model_choice, models, state, tools_misc
from tests.test_models_recommendation import SignedIn


class ModelManagerTests(SignedIn):
    route = "/api/v1/models/choice"
    small = "qwen3.5:4b"
    large = "qwen3.5:9b"

    def setUp(self):
        super().setUp()
        tags = mock.patch.object(tools_misc, "_ollama", return_value={"models": [
            {"name": self.small, "size": 1},
            {"name": self.large, "size": 1, "remote_model": self.large},
            {"name": "other:latest", "size": 1},
        ]})
        self.tags = tags.start()
        self.addCleanup(tags.stop)
        ollama = mock.patch("jarvis_server.model_manager.httpx.Client")
        self.ollama = ollama.start()
        self.addCleanup(ollama.stop)

    def post(self, action, model, headers=None):
        return self.desk.post(self.route, json={"action": action, "model": model},
                              headers=self.auth if headers is None else headers)

    def test_options_include_only_installed_approved_local_models(self):
        with mock.patch.object(gpu, "LLM_MB", {self.small: 4096}):
            response = self.desk.get(self.route, headers=self.auth)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {
            "selected": self.large, "options": [{"name": self.small, "vram_mb": 4096}],
        })

    def test_selection_persists_and_preserves_other_settings(self):
        state.save_settings({"performance_profile": "eco"})
        response = self.post("select", self.small)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"selected": self.small})
        saved = state.load_settings()
        self.assertEqual(saved[model_choice.SETTING], self.small)
        self.assertEqual(saved["performance_profile"], "eco")
        self.assertEqual(model_choice.everyday_model(saved), self.small)
        self.assertEqual(model_choice.everyday_model({model_choice.SETTING: "other"}), self.large)
        self.ollama.assert_not_called()

    def test_bad_model_cannot_be_selected_or_loaded(self):
        for action in ("select", "load"):
            for model in (self.large, "other:latest", []):
                with self.subTest(action=action, model=model):
                    self.assertEqual(self.post(action, model).status_code, 400)
        self.assertNotIn(model_choice.SETTING, state.load_settings())
        self.ollama.assert_not_called()

    def test_warming_uses_the_local_listener_and_keeps_the_selection(self):
        upstream = self.ollama.return_value.__enter__.return_value
        upstream.post.return_value.json.return_value = {"done_reason": "load"}
        response = self.post("load", self.small)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"loaded": self.small})
        upstream.post.assert_called_once_with("/api/generate", json={
            "model": self.small, "prompt": "", "stream": False, "keep_alive": "5m",
            "options": {"num_ctx": models.PROFILES["balanced"]["num_ctx"]},
        })
        self.assertEqual(self.ollama.call_args.kwargs["base_url"], models.ENDPOINT)
        self.assertFalse(self.ollama.call_args.kwargs["trust_env"])
        self.assertNotIn(model_choice.SETTING, state.load_settings())

    def test_catalog_failure_blocks_warming(self):
        self.tags.side_effect = httpx.ConnectError("offline")
        self.assertEqual(self.post("load", self.small).status_code, 502)
        self.ollama.assert_not_called()

    def test_sign_in_and_pause_are_enforced(self):
        self.assertEqual(self.post("select", self.small, headers={}).status_code, 401)
        state.pause()
        for action in ("select", "load"):
            self.assertEqual(self.post(action, self.small).status_code, 409)
        self.tags.assert_not_called()
        self.ollama.assert_not_called()
