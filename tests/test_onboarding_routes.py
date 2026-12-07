"""The setup routes (/api/v1/setup): sign-in first, this-PC-only changes, bodies read by the shared reader, no file for an anonymous call."""
from unittest import mock

from starlette.testclient import TestClient

from jarvis_core import onboarding, permissions, state
from tests.test_models_recommendation import SignedIn

BASE = "/api/v1/setup"


class SetupRoutes(SignedIn):
    def setUp(self):
        super().setUp()
        self.enterContext(mock.patch.object(state, "paused", return_value=False))

    def get(self):
        return self.desk.get(BASE + "/status", headers=self.auth)

    def post(self, **body):
        return self.desk.post(BASE + "/update", headers=self.auth, json=body)

    def test_an_anonymous_call_is_refused_and_creates_no_file(self):
        self.assertEqual(self.desk.get(BASE + "/status").status_code, 401)
        self.assertIn(self.desk.post(BASE + "/update", json={"op": "restart"}).status_code, (401, 403))
        self.assertFalse(onboarding.path().exists())

    def test_the_post_route_is_classified(self):
        self.assertEqual(permissions.ROUTES[BASE + "/update"], "onboarding.update")
        self.assertTrue(permissions.ACTIONS["onboarding.update"].needs_this_pc({}))

    def test_status_of_a_new_install(self):
        view = self.get().json()
        self.assertEqual((view["resume_at"], view["level"], view["needs_setup"]), ("welcome", "standard", True))
        self.assertIn("selected_model", view["facts"])
        self.assertEqual(view["facts"]["paired_devices"], 0)

    def test_changes_are_applied_and_idempotent(self):
        first = self.post(op="step", id="welcome", state="done").json()
        again = self.post(op="step", id="welcome", state="done").json()
        self.assertEqual((first["resume_at"], first["revision"]), ("intent", again["revision"]))
        self.assertEqual(self.post(op="level", level="easy").json()["level"], "easy")

    def test_bad_changes_are_400(self):
        self.assertEqual(self.post(op="step", id="nope", state="done").status_code, 400)
        self.assertEqual(self.post(op="level", level="safe").status_code, 400)
        self.assertEqual(self.post(op="wipe").status_code, 400)

    def test_bodies_follow_the_shared_reader(self):
        raw = self.desk.post(BASE + "/update", headers={**self.auth, "Content-Type": "text/plain"}, content="x")
        self.assertEqual(raw.status_code, 415)
        bad = self.desk.post(BASE + "/update", headers={**self.auth, "Content-Type": "application/json"}, content="[1]")
        self.assertEqual(bad.status_code, 400)

    def test_a_remote_signed_in_caller_cannot_change_the_pcs_setup(self):
        import voice_call_server as server
        remote = TestClient(server.build_app(), client=("203.0.113.9", 50123))  # a documentation address: not this PC
        self.addCleanup(remote.close)
        response = remote.post(BASE + "/update", headers=self.auth, json={"op": "restart"})
        self.assertIn(response.status_code, (401, 403))
        self.assertEqual(self.get().json()["revision"], 0)
