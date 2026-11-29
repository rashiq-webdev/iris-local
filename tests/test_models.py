"""Model providers and the cloud consent guard (Jarvis 2.0 milestones 3.6 + 5.4: jarvis_core/models.py)."""
from pathlib import Path
import sys
import unittest
from unittest import mock

PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT))

from jarvis_core import models, runtime, state  # noqa: E402
from tests.test_core import IsolatedState  # noqa: E402


class ProviderTests(unittest.TestCase):
    def test_every_model_has_exactly_one_provider(self):
        for model in runtime.MODELS:
            self.assertEqual(models.provider_of(model).id, "ollama")
        for model in runtime.GROQ_MODELS:
            self.assertEqual(models.provider_of(model).id, "groq")
        for model in runtime.MESSAGES_MODELS:
            self.assertEqual(models.provider_of(model).id, "claude")
        self.assertIsNone(models.provider_of("some-unknown-model"))
        self.assertEqual(models.label_of("claude-opus-5-5"), ("Claude Opus 5.5", "Anthropic"))
        self.assertEqual(models.label_of(runtime.MODELS[0]), (runtime.MODELS[0], "Ollama"))

    def test_runtime_keeps_the_same_names(self):
        for name in ("make_engine", "make_cloud_engine", "make_claude_engine", "cloud_choice", "brain_label",
                     "MESSAGES_MODELS", "GROQ_MODELS", "MODELS", "ENDPOINT", "PROFILES"):
            self.assertIs(getattr(runtime, name), getattr(models, name), name)

    def test_catalog_says_what_can_be_used(self):
        with mock.patch("jarvis_core.secret_store.has_secret", lambda name: name == "anthropic"):
            found = {item["id"]: item for item in models.catalog({})}
        self.assertTrue(found["ollama"]["ready"])
        self.assertTrue(found["claude"]["ready"])
        self.assertFalse(found["groq"]["ready"])                      # no Groq key stored
        self.assertNotIn("claude-fable-5-dd-los-2.6-tpg", [m["id"] for m in found["claude"]["models"]])  # proxy-only
        with mock.patch("jarvis_core.secret_store.has_secret", lambda name: True):
            proxied = {item["id"]: item for item in models.catalog({"claude_base_url": "http://127.0.0.1:18080"})}
        self.assertIn("claude-fable-5-dd-los-2.6-tpg", [m["id"] for m in proxied["claude"]["models"]])

    def test_unknown_models_get_no_engine(self):
        with self.assertRaises(RuntimeError):
            models.engine_for("some-unknown-model")


class ConsentGuardTests(IsolatedState):
    def test_cloud_engines_need_the_cloud_on_and_consent_for_everything(self):
        with self.assertRaises(models.CloudNotAllowed):
            models.ensure_cloud_allowed({"cloud_brain": False}, everything=False)
        models.ensure_cloud_allowed({"cloud_brain": True}, everything=False)          # privacy guard: fine
        with self.assertRaises(models.CloudNotAllowed):
            models.ensure_cloud_allowed({"cloud_brain": True, "cloud_consent": {}}, everything=True)
        models.ensure_cloud_allowed({"cloud_brain": True, "cloud_consent": {"since": "2026-11-27T10:00:00+05:30"}},
                                    everything=True)

    def test_build_checks_the_guard_before_making_a_cloud_engine(self):
        state.save_settings({"cloud_brain": True, "cloud_scope": "safe", "cloud_provider": "groq"})
        made = []
        with mock.patch.object(runtime, "cloud_ready", return_value=True), \
                mock.patch.object(models, "ensure_cloud_allowed", side_effect=models.CloudNotAllowed("no")) as guard, \
                mock.patch.object(runtime, "make_cloud_engine", lambda model: made.append(model)):
            with self.assertRaises(models.CloudNotAllowed):
                runtime.build("what is the weather in Chennai", runtime.MODELS[0], "dashboard",
                              confirmer=lambda summary: False)
        guard.assert_called_once()
        self.assertEqual(made, [])                                                   # nothing sent anywhere


if __name__ == "__main__":
    unittest.main()
