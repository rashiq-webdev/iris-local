"""Independent review 2026-12-04: trust store (F1, F3, F4, F6, F15). See docs/intelligence/COMMUNITY_MODELS.md."""
import json
import threading
import unittest
from unittest import mock

from jarvis_core import community_catalog, model_trust, models, runtime, state
from jarvis_server import model_manager, web
from jarvis_core import permissions
from tests.test_core import IsolatedState
from tests.test_models_recommendation import SignedIn

COMMUNITY = community_catalog.models()[0]["ollama_tag"]
DIGEST = "d" * 12


def pass_everything(tag=COMMUNITY, digest=DIGEST):
    for check in model_trust.REQUIRED_CHECKS:
        model_trust.record_evidence(tag, digest, check, True, "unit-test")


class LlamaCppGate(IsolatedState):
    """F1: the llama.cpp local provider passes the same trust gate as Ollama."""

    def build(self):
        real = state.load_settings

        def settings():
            return {**real(), "llamacpp_model": "some-gguf"}

        with mock.patch.object(runtime.models, "local_provider", return_value="llamacpp"),                 mock.patch.object(runtime.models, "make_llamacpp_engine", return_value=mock.Mock()),                 mock.patch.object(state, "load_settings", settings):
            return runtime.build("open notepad and type hello", "qwen3.5:9b", "json")

    def test_a_llamacpp_model_is_chat_only(self):
        agent, engine, broker, groups = self.build()
        self.assertEqual(broker.tools, {})
        self.assertEqual(agent.jarvis_brain["model"], "some-gguf")

    def test_llamacpp_has_no_identity_so_no_level_and_no_grant(self):
        tag = model_trust.LLAMACPP_PREFIX + "some-gguf"
        self.assertEqual(model_trust.level(tag, "x" * 12), model_trust.CHAT_ONLY)
        self.assertFalse(model_trust.tools_allowed(tag))
        pass_everything(tag, "x" * 12)
        with self.assertRaises(model_trust.TrustError):
            model_trust.grant(tag, "x" * 12, confirmed_by_user=True)


class Serialized(IsolatedState):
    """F4: a revoke cannot be undone by a concurrent evidence write."""

    def test_a_concurrent_evidence_write_cannot_resurrect_a_revoked_grant(self):
        pass_everything()
        model_trust.grant(COMMUNITY, DIGEST, confirmed_by_user=True)
        real_read = model_trust._read
        holding, revoked = threading.Event(), threading.Event()

        def slow_read():
            saved = real_read()
            if threading.current_thread().name == "writer" and not holding.is_set():
                holding.set()
                revoked.wait(0.4)  # without a lock the revoke finishes here and the write below undoes it
            return saved

        def write():
            model_trust.record_evidence(COMMUNITY, DIGEST, "cancellation", True, "unit-test")

        with mock.patch.object(model_trust, "_read", slow_read):
            writer = threading.Thread(target=write, name="writer")
            writer.start()
            holding.wait(2)
            model_trust.revoke(COMMUNITY)
            revoked.set()
            writer.join(5)
        self.assertEqual(real_read()["grants"], {})
        self.assertEqual(model_trust.level(COMMUNITY, DIGEST), model_trust.CHAT_ONLY)


class MalformedStore(IsolatedState):
    """F15: wrong shapes fail closed."""

    def test_wrong_shapes_mean_no_evidence_and_no_grant(self):
        path = state.ROOT / "model-trust.json"
        good = {"digest": DIGEST, "checks": {name: {"passed": True} for name in model_trust.REQUIRED_CHECKS}}
        for saved in ({"evidence": {COMMUNITY: {"digest": DIGEST, "checks": []}}, "grants": []},
                      {"evidence": [], "grants": {COMMUNITY: []}},
                      {"evidence": {COMMUNITY: {"digest": DIGEST, "checks": {"cancellation": []}}}, "grants": {}},
                      {"evidence": {COMMUNITY: good}, "grants": {COMMUNITY: "yes"}}):
            path.write_text(json.dumps(saved), encoding="utf-8")
            self.assertEqual(model_trust.level(COMMUNITY, DIGEST), model_trust.CHAT_ONLY, saved)
            self.assertEqual(set(model_trust.evidence(COMMUNITY, DIGEST).values()) - {"untested", "passed"}, set())
        path.write_text(json.dumps({"evidence": {COMMUNITY: {"digest": DIGEST, "checks": []}}, "grants": {}}),
                        encoding="utf-8")
        model_trust.record_evidence(COMMUNITY, DIGEST, "cancellation", True, "unit-test")  # recovers, no exception
        self.assertEqual(model_trust.evidence(COMMUNITY, DIGEST)["cancellation"], "passed")


class Routes(SignedIn):
    """F3 and F6."""

    def setUp(self):
        super().setUp()
        self.installed = {COMMUNITY: DIGEST}
        self.enterContext(mock.patch.object(model_manager, "_installed_community",
                                            side_effect=lambda: dict(self.installed)))
        self.enterContext(mock.patch.object(state, "paused", return_value=False))
        pass_everything()

    def grant(self, **extra):
        return self.desk.post("/api/v1/ai-hub/community/trust", headers=self.auth,
                              json={"model": COMMUNITY, "action": "grant", "confirmed": True, **extra})

    def test_the_view_shows_the_installed_digest(self):
        view = self.desk.get("/api/v1/ai-hub/community", headers=self.auth).json()
        item = next(row for row in view["models"] if row["tag"] == COMMUNITY)
        self.assertEqual(item["digest"], DIGEST)

    def test_a_grant_needs_the_digest_the_owner_reviewed(self):
        for extra in ({}, {"digest": ""}, {"digest": "e" * 12}, {"digest": 5}):
            answer = self.grant(**extra)
            self.assertEqual(answer.status_code, 400, extra)
            self.assertIn("The model changed since you looked at it; review it again.", answer.text)
        self.assertEqual(model_trust.level(COMMUNITY, DIGEST), model_trust.CHAT_ONLY)
        self.assertEqual(self.grant(digest=DIGEST).status_code, 200)
        self.assertEqual(model_trust.level(COMMUNITY, DIGEST), model_trust.TOOLS)

    def test_a_retag_between_looking_and_confirming_is_refused(self):
        reviewed = DIGEST
        self.installed = {COMMUNITY: "f" * 12}  # other weights under the same tag now
        answer = self.grant(digest=reviewed)
        self.assertEqual(answer.status_code, 400)
        self.assertEqual(model_trust.level(COMMUNITY, "f" * 12), model_trust.CHAT_ONLY)

    def test_a_phone_gets_a_minimal_imports_list(self):
        record = {"id": "gguf-abc", "kind": "gguf", "tag": "imported/x:1", "name": "X", "sha256": "s" * 64,
                  "file_name": "secret-name.gguf", "size_gb": 4.2, "architecture": "llama", "quantization": "Q4",
                  "context_max": 8192, "license": "mit", "warnings": ["w"], "digest": "9f8e7d6c5b4a", "imported_at": "t"}
        self.installed[record["tag"]] = "9f8e7d6c5b4a"
        with mock.patch.object(model_manager.model_import, "records", return_value=[record]):
            full = self.desk.get("/api/v1/ai-hub/community", headers=self.auth).json()
            with mock.patch.object(web, "caller", return_value=permissions.Caller("phone", "pixel", False)),                     mock.patch.object(web, "capability_refused", return_value=None):
                phone = self.desk.get("/api/v1/ai-hub/community", headers=self.auth).json()
        self.assertIn("file_name", full["imports"][0])
        self.assertEqual(full["imports"][0]["digest"], "9f8e7d6c5b4a")
        self.assertEqual(set(phone["imports"][0]), {"id", "kind", "name", "installed", "active", "level"})
        text = json.dumps(phone["imports"])
        for secret in ("secret-name.gguf", "llama", "9f8e7d6c5b4a", "4.2", "mit"):
            self.assertNotIn(secret, text)
        self.assertNotIn("import_job", phone)
        self.assertNotIn("digest", phone["models"][0])


if __name__ == "__main__":
    unittest.main()
