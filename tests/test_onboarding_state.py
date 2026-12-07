"""Server-side setup state (jarvis_core/onboarding.py): shape, idempotence, backup, recovery, versioning, the evidence rule."""
import json
from unittest import mock

from jarvis_core import onboarding, state
from tests.test_core import IsolatedState


class OnboardingState(IsolatedState):
    def setUp(self):
        super().setUp()
        self.enterContext(mock.patch.object(onboarding, "_evidence", return_value=[]))

    def test_a_new_install_starts_at_the_first_step_with_the_default_level(self):
        view = onboarding.status()
        self.assertEqual((view["level"], view["resume_at"], view["needs_setup"], view["intents"]), ("standard", "welcome", True, []))
        self.assertEqual(view["step_order"], list(onboarding.STEPS))
        self.assertEqual(len(onboarding.STEPS), 10)
        self.assertTrue(onboarding.path().exists())

    def test_the_level_is_not_the_permission_mode(self):
        before = state.load_settings()["mode"]
        onboarding.update({"op": "level", "level": "advanced"})
        self.assertEqual(onboarding.status()["level"], "advanced")
        self.assertEqual(state.load_settings()["mode"], before)
        with self.assertRaises(onboarding.OnboardingError):
            onboarding.update({"op": "level", "level": "safe"})  # a permission mode is not a setup level

    def test_steps_resume_at_the_first_pending_one(self):
        onboarding.update({"op": "step", "id": "welcome", "state": "done"})
        onboarding.update({"op": "step", "id": "intent", "state": "skipped"})
        view = onboarding.status()
        self.assertEqual((view["resume_at"], view["welcome"]), ("check", True))
        with self.assertRaises(onboarding.OnboardingError):
            onboarding.update({"op": "step", "id": "nope", "state": "done"})
        with self.assertRaises(onboarding.OnboardingError):
            onboarding.update({"op": "step", "id": "check", "state": "maybe"})

    def test_model_and_voice_steps_mirror_the_old_flags(self):
        onboarding.update({"op": "step", "id": "model", "state": "skipped"})
        onboarding.update({"op": "step", "id": "voice", "state": "done"})
        view = onboarding.status()
        self.assertTrue(view["model_step"] and view["live_step"])

    def test_intents_are_validated_ordered_and_deduplicated(self):
        view = onboarding.update({"op": "intents", "intents": ["voice", "chat", "voice"]})
        self.assertEqual(view["intents"], ["chat", "voice"])
        with self.assertRaises(onboarding.OnboardingError):
            onboarding.update({"op": "intents", "intents": ["install everything"]})

    def test_repeating_a_change_writes_and_backs_up_nothing(self):
        onboarding.update({"op": "step", "id": "welcome", "state": "done"})
        revision = onboarding.status()["revision"]
        mtime = onboarding.path().stat().st_mtime_ns
        onboarding.update({"op": "step", "id": "welcome", "state": "done"})
        self.assertEqual(onboarding.status()["revision"], revision)
        self.assertEqual(onboarding.path().stat().st_mtime_ns, mtime)

    def test_every_real_change_backs_up_the_previous_file_first(self):
        onboarding.update({"op": "step", "id": "welcome", "state": "done"})
        self.assertTrue(onboarding.backup_path().exists())  # the file made on first read was kept as it was
        onboarding.update({"op": "level", "level": "easy"})
        saved = json.loads(onboarding.backup_path().read_text(encoding="utf-8"))
        self.assertEqual(saved["level"], "standard")
        self.assertEqual(json.loads(onboarding.path().read_text(encoding="utf-8"))["level"], "easy")

    def test_a_corrupt_file_falls_back_to_the_backup_and_is_reported(self):
        onboarding.update({"op": "step", "id": "welcome", "state": "done"})
        onboarding.update({"op": "level", "level": "easy"})
        onboarding.path().write_text("{ not json", encoding="utf-8")
        view = onboarding.status()
        self.assertTrue(view["recovered"])
        self.assertEqual(view["level"], "standard")  # the backup is the state before the last change
        onboarding.update({"op": "level", "level": "advanced"})  # a change repairs the file and keeps the backup
        self.assertFalse(onboarding.status()["recovered"])

    def test_a_corrupt_file_with_no_backup_is_a_fresh_state_not_a_crash(self):
        onboarding.status()
        onboarding.path().write_text("[]", encoding="utf-8")
        self.assertTrue(onboarding.status()["recovered"])

    def test_a_newer_version_is_never_rewritten(self):
        onboarding.status()
        newer = {**json.loads(onboarding.path().read_text(encoding="utf-8")), "version": 9, "level": "easy", "future": 1}
        onboarding.path().write_text(json.dumps(newer), encoding="utf-8")
        view = onboarding.update({"op": "level", "level": "advanced"})
        self.assertTrue(view["read_only"])
        self.assertEqual(json.loads(onboarding.path().read_text(encoding="utf-8")), newer)

    def test_restart_resets_the_steps_only(self):
        onboarding.update({"op": "level", "level": "easy"})
        onboarding.update({"op": "intents", "intents": ["pc"]})
        onboarding.update({"op": "step", "id": "model", "state": "done"})
        onboarding.update({"op": "complete"})
        self.assertFalse(onboarding.status()["needs_setup"])
        view = onboarding.update({"op": "restart"})
        self.assertEqual((view["resume_at"], view["level"], view["intents"], view["model_step"]), ("welcome", "easy", ["pc"], True))
        self.assertTrue(view["needs_setup"])

    def test_the_old_webview_flags_are_imported_once(self):
        view = onboarding.update({"op": "import_legacy", "model_step": True, "live_step": False})
        self.assertTrue(view["completed"] and view["model_step"] and view["legacy_imported"])
        onboarding.update({"op": "restart"})
        again = onboarding.update({"op": "import_legacy", "model_step": True, "live_step": True})
        self.assertTrue(again["needs_setup"])  # a person who chose "Resume setup" is not completed again by the old flag

    def test_import_of_no_flags_does_not_complete_setup(self):
        view = onboarding.update({"op": "import_legacy", "model_step": False, "live_step": False})
        self.assertTrue(view["needs_setup"])

    def test_unknown_changes_are_refused(self):
        for op in ({"op": "wipe"}, {}, "restart", None):
            with self.assertRaises(onboarding.OnboardingError):
                onboarding.update(op)


class EvidenceRule(IsolatedState):
    def test_a_person_with_a_conversation_is_not_sent_through_setup(self):
        with mock.patch("jarvis_core.storage.turns", return_value=[{"user": "hi"}]), \
                mock.patch("jarvis_core.storage.path") as path:
            path.return_value.exists.return_value = True
            view = onboarding.status()
        self.assertFalse(view["needs_setup"])
        self.assertTrue(view["source"].startswith("existing"))
        self.assertTrue(view["model_step"] and view["live_step"])

    def test_a_chosen_non_default_model_counts(self):
        state.save_settings({"everyday_ollama_model": "qwen3.5:4b"})
        self.assertFalse(onboarding.status()["needs_setup"])

    def test_a_fresh_folder_has_no_evidence_and_the_check_creates_nothing_else(self):
        self.assertEqual(onboarding._evidence(), [])
        self.assertTrue(onboarding.status()["needs_setup"])
        self.assertFalse(onboarding.backup_path().exists())

    def test_the_evidence_is_judged_once_only(self):
        onboarding.status()  # created as new
        state.save_settings({"everyday_ollama_model": "qwen3.5:4b"})
        self.assertTrue(onboarding.status()["needs_setup"])
