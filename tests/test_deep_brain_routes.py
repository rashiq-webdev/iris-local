from unittest import mock

from starlette.testclient import TestClient

from jarvis_core import app_devices, colibri_engine, state
from tests.test_core import IsolatedState


class DeepBrainRouteTests(IsolatedState):
    route = "/api/v1/models/deep"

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
        ):
            patch.start()
            self.addCleanup(patch.stop)

        self.settings = {
            **state.load_settings(),
            "deep_brain": "colibri",
            "colibri_url": "http://127.0.0.1:8090",
            "colibri_model": "test-model",
            "colibri_vram_gb": 5,
        }
        patch = mock.patch.object(state, "load_settings", side_effect=lambda: self.settings.copy())
        patch.start()
        self.addCleanup(patch.stop)
        self.engine = {}
        for name in ("start", "stop", "running"):
            patch = mock.patch.object(colibri_engine, name)
            self.engine[name] = patch.start()
            self.addCleanup(patch.stop)
        self.engine["running"].return_value = True

        app = server.build_app()
        self.desk = TestClient(app, client=("127.0.0.1", 50123))
        self.addCleanup(self.desk.close)
        session = self.desk.post("/api/v1/session", json={"token": "t0ken"}).json()["session"]
        self.auth = {"Authorization": f"Bearer {session}"}

    def post(self, action, **data):
        return self.desk.post(self.route, headers=self.auth, json={"action": action, **data})

    def test_status_omits_key(self):
        response = self.desk.get(self.route, headers=self.auth)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json(), {
            "configured": True,
            "running": True,
            "model": "test-model",
            "url": "http://127.0.0.1:8090",
            "vram_gb": 5,
            "note": "",
        })
        self.assertNotIn("key", response.text.lower())
        self.engine["running"].assert_called_once_with(self.settings)

    def test_start_requires_confirmation(self):
        response = self.post("start")
        self.assertGreaterEqual(response.status_code, 400, response.text)
        self.assertLess(response.status_code, 500, response.text)
        self.engine["start"].assert_not_called()

    def test_confirmed_start(self):
        response = self.post("start", confirmed=True)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json(), {"ok": True, "running": True})
        self.engine["start"].assert_called_once_with(self.settings)

    def test_start_requires_configuration(self):
        self.settings["deep_brain"] = "off"
        response = self.post("start", confirmed=True)
        self.assertEqual(response.status_code, 409, response.text)
        self.engine["start"].assert_not_called()

    def test_stop_while_paused(self):
        state.pause()
        self.addCleanup(state.resume)
        self.assertGreaterEqual(self.post("start", confirmed=True).status_code, 400)
        self.engine["start"].assert_not_called()
        response = self.post("stop")
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json(), {"ok": True, "running": False})
        self.engine["stop"].assert_called_once_with()

    def test_paired_phone_cannot_read_or_control_colibri(self):
        key = app_devices.register("Pixel")
        headers = {"X-Jarvis-Device": key}
        with TestClient(self.desk.app, base_url="https://jarvis-pc.example.ts.net") as phone:
            self.assertIn(phone.get(self.route, headers=headers).status_code, (401, 403))
            for action in ("start", "stop"):
                with self.subTest(action=action):
                    response = phone.post(self.route, headers=headers, json={"action": action, "confirmed": True})
                    self.assertIn(response.status_code, (401, 403), response.text)
        for method in self.engine.values():
            method.assert_not_called()
