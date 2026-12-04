"""The Jarvis Live setup routes: signed in to read, this PC only and confirmed to change."""
from unittest import mock

from jarvis_core import app_devices, livekit_setup, state
from tests.test_models_recommendation import SignedIn

ROUTE = "/api/v1/live/setup"


class LiveSetupRouteTests(SignedIn):
    def setUp(self):
        super().setUp()
        for patch in (mock.patch.object(livekit_setup, "start", return_value={"phase": "running"}),
                      mock.patch.object(livekit_setup, "cancel", return_value={"phase": "running"}),
                      mock.patch.object(livekit_setup, "remove", return_value={"removed": [], "kept": []})):
            self.start_or_other = patch.start()
            self.addCleanup(patch.stop)

    def test_unsigned_requests_are_401(self):
        from starlette.testclient import TestClient

        import voice_call_server as server

        anonymous = TestClient(server.build_app(), client=("127.0.0.1", 50124))
        self.assertEqual(anonymous.get(ROUTE).status_code, 401)
        self.assertEqual(anonymous.post(ROUTE, json={"action": "start", "confirmed": True}).status_code, 401)

    def test_status_is_readable_when_signed_in(self):
        with mock.patch.object(livekit_setup, "components", return_value={
                "server": {"state": "missing", "origin": None}, "packages": {"state": "missing", "origin": None},
                "config": {"state": "missing", "origin": None}}):
            body = self.desk.get(ROUTE, headers=self.auth).json()
        self.assertTrue(body["optional"])
        self.assertFalse(body["ready"])
        self.assertIn("steps", body["plan"])

    def test_start_and_remove_need_confirmation(self):
        for action in ("start", "remove"):
            with self.subTest(action=action):
                response = self.desk.post(ROUTE, headers=self.auth, json={"action": action})
                self.assertEqual(response.status_code, 400)
        livekit_setup.start.assert_not_called()
        livekit_setup.remove.assert_not_called()

    def test_confirmed_start_cancel_and_remove_go_ahead(self):
        self.assertEqual(self.desk.post(ROUTE, headers=self.auth, json={"action": "start", "confirmed": True}).status_code, 200)
        livekit_setup.start.assert_called_once()
        self.assertEqual(self.desk.post(ROUTE, headers=self.auth, json={"action": "cancel"}).status_code, 200)
        self.assertEqual(self.desk.post(ROUTE, headers=self.auth, json={"action": "remove", "confirmed": True}).status_code, 200)

    def test_an_unknown_action_is_a_400_and_a_busy_job_is_a_409(self):
        self.assertEqual(self.desk.post(ROUTE, headers=self.auth, json={"action": "x"}).status_code, 400)
        with mock.patch.object(livekit_setup, "start", side_effect=RuntimeError("already running")):
            response = self.desk.post(ROUTE, headers=self.auth, json={"action": "start", "confirmed": True})
        self.assertEqual(response.status_code, 409)

    def test_not_in_safe_mode_and_not_while_paused_except_cancel(self):
        state.save_settings({"mode": "safe"})
        self.assertEqual(self.desk.post(ROUTE, headers=self.auth, json={"action": "start", "confirmed": True}).status_code, 403)
        state.save_settings({"mode": "assistant"})
        with mock.patch.object(state, "paused", return_value=True):
            self.assertEqual(self.desk.post(ROUTE, headers=self.auth, json={"action": "start", "confirmed": True}).status_code, 409)
            self.assertEqual(self.desk.post(ROUTE, headers=self.auth, json={"action": "cancel"}).status_code, 200)

    def test_a_phone_with_every_grant_cannot_change_it_but_may_read_it(self):
        from starlette.testclient import TestClient

        import voice_call_server as server

        key = app_devices.register("Pixel")
        device = app_devices.devices()[0]["id"]
        app_devices.update(device, grants=list(app_devices.CAPABILITIES))
        phone = TestClient(server.build_app(), base_url="https://jarvis-pc.example.ts.net")
        headers = {"X-Jarvis-Device": key}
        for action in ("start", "remove", "cancel"):
            with self.subTest(action=action):
                response = phone.post(ROUTE, headers=headers, json={"action": action, "confirmed": True})
                self.assertEqual(response.status_code, 403)
        livekit_setup.start.assert_not_called()
        self.assertEqual(phone.get(ROUTE, headers=headers).status_code, 200)

    def test_a_phone_without_the_assistant_grant_cannot_read(self):
        from starlette.testclient import TestClient

        import voice_call_server as server

        key = app_devices.register("Pixel")
        device = app_devices.devices()[0]["id"]
        app_devices.update(device, grants=[])
        phone = TestClient(server.build_app(), base_url="https://jarvis-pc.example.ts.net")
        self.assertEqual(phone.get(ROUTE, headers={"X-Jarvis-Device": key}).status_code, 403)
