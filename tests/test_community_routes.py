"""The Community Models routes: choosing is explicit, and tools for a model need this PC, a confirmation and evidence."""
from unittest import mock

from jarvis_core import community_catalog, model_choice, model_trust, state
from jarvis_server import model_manager
from tests.test_models_recommendation import SignedIn

BASE = "/api/v1/ai-hub/community"
ENTRY = community_catalog.models()[0]
TAG = ENTRY["ollama_tag"]
DIGEST = "c" * 12


class CommunityRouteTests(SignedIn):
    def setUp(self):
        super().setUp()
        self.installed = {}
        self.enterContext(mock.patch.object(model_manager, "_installed_community", side_effect=lambda: dict(self.installed)))
        self.enterContext(mock.patch.object(state, "paused", return_value=False))

    def post(self, path, **body):
        return self.desk.post(BASE + path, headers=self.auth, json=body)

    def test_every_community_and_import_and_lab_route_needs_a_sign_in(self):
        for path in (BASE, "/api/v1/ai-hub/import", "/api/v1/ai-hub/lab"):
            self.assertEqual(self.desk.get(path).status_code, 401, path)
        for path in ("/select", "/trust"):
            self.assertIn(self.desk.post(BASE + path, json={}).status_code, (400, 401, 403), path)
        self.assertIn(self.desk.post("/api/v1/ai-hub/import", json={}).status_code, (400, 401, 403))
        self.assertIn(self.desk.post("/api/v1/ai-hub/lab", json={}).status_code, (400, 401, 403))

    def test_the_list_shows_every_entry_as_experimental_and_chat_only(self):
        view = self.desk.get(BASE, headers=self.auth).json()
        self.assertEqual(len(view["models"]), len(community_catalog.models()))
        self.assertEqual(view["required_checks"], list(model_trust.REQUIRED_CHECKS))
        for item in view["models"]:
            self.assertTrue(item["experimental"])
            self.assertEqual(item["level"], model_trust.CHAT_ONLY)
            self.assertFalse(item["active"])
            self.assertFalse(item["may_download_automatically"])
        self.assertEqual(view["selected"], model_choice.DEFAULT)

    def test_choosing_needs_an_installed_catalog_model_and_an_acknowledgement(self):
        self.installed = {TAG: DIGEST}
        self.assertEqual(self.post("/select", model=TAG).status_code, 400)  # no acknowledgement
        self.assertEqual(self.post("/select", model="not/in-catalog:1b", acknowledge_experimental=True).status_code, 400)
        self.installed = {}
        self.assertEqual(self.post("/select", model=TAG, acknowledge_experimental=True).status_code, 400)  # not installed
        self.assertEqual(model_choice.everyday_model(state.load_settings()), model_choice.DEFAULT)
        self.installed = {TAG: DIGEST}
        answer = self.post("/select", model=TAG, acknowledge_experimental=True)
        self.assertEqual(answer.status_code, 200, answer.text)
        self.assertEqual(answer.json()["level"], model_trust.CHAT_ONLY)
        self.assertEqual(model_choice.everyday_model(state.load_settings()), TAG)

    def test_tools_need_a_confirmation_and_every_check(self):
        self.installed = {TAG: DIGEST}
        refused = self.post("/trust", model=TAG, action="grant")
        self.assertGreaterEqual(refused.status_code, 400)
        confirmed = self.post("/trust", model=TAG, action="grant", confirmed=True, digest=DIGEST)
        self.assertEqual(confirmed.status_code, 400)
        self.assertIn("not enough evidence", confirmed.text)
        for check in model_trust.REQUIRED_CHECKS:
            model_trust.record_evidence(TAG, DIGEST, check, True, "unit-test")
        granted = self.post("/trust", model=TAG, action="grant", confirmed=True, digest=DIGEST)
        self.assertEqual(granted.status_code, 200, granted.text)
        self.assertEqual(granted.json()["level"], model_trust.TOOLS)
        revoked = self.post("/trust", model=TAG, action="revoke")
        self.assertEqual(revoked.status_code, 200, revoked.text)
        self.assertEqual(model_trust.level(TAG, DIGEST), model_trust.CHAT_ONLY)

    def test_the_trust_route_only_knows_catalog_models(self):
        self.installed = {"x/y:1b": DIGEST}
        self.assertEqual(self.post("/trust", model="x/y:1b", action="grant", confirmed=True).status_code, 400)


class ImportRouteTests(CommunityRouteTests):
    def imp(self, **body):
        return self.desk.post("/api/v1/ai-hub/import", headers=self.auth, json=body)

    def test_imports_are_confirmed_and_refuse_bad_input(self):
        self.assertEqual(self.imp(action="inspect_gguf", path="//server/share/m.gguf").status_code, 400)
        self.assertEqual(self.imp(action="import_gguf", path="C:/nope.gguf").status_code, 400)  # unconfirmed
        self.assertEqual(self.imp(action="register_ollama", model="someone/model:1b").status_code, 400)
        self.assertEqual(self.imp(action="register_endpoint", url="http://example.com:80/v1", model="m",
                                  confirmed=True).status_code, 400)
        self.assertEqual(self.imp(action="nonsense").status_code, 400)

    def test_the_list_shows_the_job_and_the_imports(self):
        answer = self.desk.get("/api/v1/ai-hub/import", headers=self.auth)
        self.assertEqual(answer.status_code, 200)
        self.assertEqual(set(answer.json()), {"job", "imports"})


class LabRouteTests(CommunityRouteTests):
    def lab(self, **body):
        return self.desk.post("/api/v1/ai-hub/lab", headers=self.auth, json=body)

    def test_the_lab_status_lists_suites_and_results_without_cases(self):
        from jarvis_core import security_lab

        self.enterContext(mock.patch.object(security_lab, "_job", {"state": "idle"}))  # another test may have run a job
        answer = self.desk.get("/api/v1/ai-hub/lab", headers=self.auth)
        self.assertEqual(answer.status_code, 200)
        view = answer.json()
        self.assertIn("prompt_injection", view["suites"])
        self.assertIn("session_isolation", view["gating"])
        self.assertEqual(view["job"]["state"], "idle")

    def test_the_lab_refuses_bad_requests(self):
        self.assertEqual(self.lab(action="nonsense").status_code, 400)
        self.assertEqual(self.lab(action="run", model="not/a-model:1b").status_code, 400)
        self.assertEqual(self.lab(action="compare", model=TAG).status_code, 400)  # no second model
        self.assertEqual(self.lab(action="run", model=TAG, suites=["nope"]).status_code, 400)
