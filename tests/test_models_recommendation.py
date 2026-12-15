import unittest
from unittest import mock

from starlette.testclient import TestClient

from jarvis_core import app_devices, gpu, hardware, tools_misc
from tests.test_core import IsolatedState


class SignedIn(IsolatedState):
    """Signed in as Jarvis Desktop on this PC, with Ollama and the GPU stubbed."""

    def setUp(self):
        super().setUp()
        import voice_call_server as server

        token_file = self.root / "local-hud-token"
        token_file.write_text("t0ken", encoding="utf-8")
        for patch in (
            mock.patch.object(server, "LOCAL_TOKEN", token_file),
            mock.patch.object(server, "_sessions", server._SessionStore(self.root / "web-sessions.json")),
            mock.patch.object(server, "pc_locked", return_value=False),
            mock.patch.object(app_devices, "FILE", self.root / "app-devices.json"),
            mock.patch.object(tools_misc, "local_models", return_value={"installed": [], "loaded": []}),
            mock.patch.object(gpu, "free_mb", return_value=4096),
        ):
            patch.start()
            self.addCleanup(patch.stop)

        self.desk = TestClient(server.build_app(), client=("127.0.0.1", 50123))
        self.addCleanup(self.desk.close)
        session = self.desk.post("/api/v1/session", json={"token": "t0ken"}).json()["session"]
        self.auth = {"Authorization": f"Bearer {session}"}


class ModelsRecommendationTests(SignedIn):
    route = "/api/v1/models"

    def test_models_returns_recommendation(self):
        advice = {
            "hardware": {
                "ram_gb": 32,
                "cpu": "Test CPU",
                "cores": 8,
                "gpu": "Test GPU",
                "vram_gb": 8,
                "driver": "test-driver",
            },
            "tier": "performance",
            "model": "qwen3.5:9b",
            "profile": "balanced",
            "speech": "gpu",
            "why": "The model fits on this GPU.",
            "differs": ["profile is eco; balanced suits this PC"],
        }
        with mock.patch.object(hardware, "recommendation", return_value=advice):
            response = self.desk.get(self.route, headers=self.auth)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["recommendation"], advice)

    def test_models_survives_recommendation_failure(self):
        with mock.patch.object(hardware, "recommendation", side_effect=RuntimeError("probe failed")):
            response = self.desk.get(self.route, headers=self.auth)
        self.assertEqual(response.status_code, 200)
        self.assertIsNone(response.json()["recommendation"])


class ModelInstallTests(SignedIn):
    """The original install API, now backed by the AI Hub download manager (tests/test_model_downloads.py covers the
    progress, failure, cancel and verification paths in depth)."""
    route = "/api/v1/models/install"

    def setUp(self):
        super().setUp()
        from jarvis_core import model_downloads

        self.addCleanup(model_downloads._job.update, dict(model_downloads._job))
        model_downloads._job.update(model_downloads._new_job())
        for name, value in (("_local_weights", {}), ("_free_gb", 500.0)):
            patcher = mock.patch.object(model_downloads, name, return_value=value)
            patcher.start()
            self.addCleanup(patcher.stop)
        import ollama_runtime

        runtime = mock.patch.object(ollama_runtime, "ensure_running")  # never start (or need) a real Ollama listener
        runtime.start()
        self.addCleanup(runtime.stop)
        client = mock.patch.object(model_downloads, "_client", return_value=mock.MagicMock())
        client.start()
        self.addCleanup(client.stop)
        run = mock.patch.object(model_downloads, "_run_pull")  # nothing downloads in the background
        self.thread = run.start()
        self.addCleanup(run.stop)

    def post(self, body):
        return self.desk.post(self.route, json=body, headers=self.auth)

    def test_only_catalog_models_and_only_confirmed(self):
        self.assertEqual(self.post({"model": "qwen3.5:9b"}).status_code, 400)   # not confirmed
        self.assertEqual(self.post({"model": "evil/model", "confirmed": True}).status_code, 400)
        self.assertEqual(self.post({"model": "https://example.org/x.gguf", "confirmed": True}).status_code, 400)
        self.thread.assert_not_called()
        response = self.post({"model": "qwen3.5:9b", "confirmed": True})
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()["running"])
        self.assertEqual(self.thread.call_args.args[0], "qwen3.5:9b")

    def test_one_download_at_a_time(self):
        self.assertEqual(self.post({"model": "qwen3.5:9b", "confirmed": True}).status_code, 200)
        self.assertEqual(self.post({"model": "qwen3.5:4b", "confirmed": True}).status_code, 409)

    def test_status_keeps_the_original_keys(self):
        status = self.desk.get(self.route, headers=self.auth).json()
        self.assertTrue({"model", "running", "status", "completed", "total", "error"} <= set(status))


if __name__ == "__main__":
    unittest.main()
