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


class FakeStream:
    def __init__(self, lines):
        self.lines = lines

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def raise_for_status(self):
        pass

    def iter_lines(self):
        return iter(self.lines)


class FakeClient:
    lines = []

    def __init__(self, *args, **kwargs):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def stream(self, method, path, json=None):
        assert (method, path) == ("POST", "/api/pull"), (method, path)
        return FakeStream(self.lines)


class ModelInstallTests(SignedIn):
    route = "/api/v1/models/install"

    def setUp(self):
        super().setUp()
        self.addCleanup(tools_misc._pull.update, dict(tools_misc._pull))
        tools_misc._pull.update(model=None, running=False, status="idle", completed=0, total=0, error=None)
        self.run_pull = tools_misc._run_pull   # the real one, for the progress tests
        run = mock.patch.object(tools_misc, "_run_pull")  # nothing downloads in the background
        self.thread = run.start()
        self.addCleanup(run.stop)

    def post(self, body):
        return self.desk.post(self.route, json=body, headers=self.auth)

    def test_only_recommended_models_and_only_confirmed(self):
        self.assertEqual(self.post({"model": "qwen3.5:9b"}).status_code, 400)   # not confirmed
        self.assertEqual(self.post({"model": "evil/model", "confirmed": True}).status_code, 400)
        self.thread.assert_not_called()
        response = self.post({"model": "qwen3.5:9b", "confirmed": True})
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()["running"])
        self.thread.assert_called_once_with("qwen3.5:9b")

    def test_one_download_at_a_time(self):
        self.assertEqual(self.post({"model": "qwen3.5:9b", "confirmed": True}).status_code, 200)
        self.assertEqual(self.post({"model": "qwen3.5:4b", "confirmed": True}).status_code, 409)

    def test_progress_then_done(self):
        FakeClient.lines = ['{"status": "pulling manifest"}', "",
                            '{"status": "pulling abc", "total": 200, "completed": 50}',
                            '{"status": "success"}']
        tools_misc._pull.update(model="qwen3.5:4b", running=True)
        with mock.patch("httpx.Client", FakeClient):
            self.run_pull("qwen3.5:4b")
        status = self.desk.get(self.route, headers=self.auth).json()
        self.assertEqual((status["running"], status["status"]), (False, "done"))

    def test_a_stream_that_ends_early_is_a_failure(self):
        FakeClient.lines = ['{"status": "pulling abc", "total": 200, "completed": 50}']
        tools_misc._pull.update(model="qwen3.5:4b", running=True)
        with mock.patch("httpx.Client", FakeClient):
            self.run_pull("qwen3.5:4b")
        self.assertEqual(tools_misc.pull_status()["status"], "failed")

    def test_an_ollama_error_is_reported(self):
        FakeClient.lines = ['{"error": "file does not exist"}']
        tools_misc._pull.update(model="qwen3.5:4b", running=True)
        with mock.patch("httpx.Client", FakeClient):
            self.run_pull("qwen3.5:4b")
        status = tools_misc.pull_status()
        self.assertEqual((status["running"], status["status"], status["error"]), (False, "failed", "file does not exist"))
