"""Closing the open findings of the phase 6 reviews (models F3-F12, native 6/7/8): sealed trust records, protected
files, platform-check labels, private-text routing, a pinned local choice, native exe integrity, log rotation."""
import json
import os
import tempfile
import sys
import unittest
from pathlib import Path
from unittest import mock

from jarvis_core import (community_catalog, model_choice, model_import, model_trust, permissions, record_seal, runtime,
                         security_lab, state, tools_files, video_stream)
from tests import test_security_lab
from tests.test_core import IsolatedState
from tests.test_native_video_engine import NativeIsolated

COMMUNITY = community_catalog.models()[0]["ollama_tag"]
DIGEST = "d" * 12


def pass_everything(tag=COMMUNITY, digest=DIGEST):
    for check in model_trust.REQUIRED_CHECKS:
        model_trust.record_evidence(tag, digest, check, True, "unit-test")


def trust_file():
    return state.ROOT / "model-trust.json"


def write_legacy(grants=None, evidence=None):
    """What an older Jarvis wrote: the records with no protection."""
    trust_file().write_text(json.dumps({"evidence": evidence or {}, "grants": grants or {}}), encoding="utf-8")


LEGACY_READ_ONLY = {COMMUNITY: {"digest": DIGEST, "scope": "read-only-approved", "granted_at": "2026-12-01T00:00:00+00:00"}}


class SealedTrustRecord(IsolatedState):
    def test_the_normal_path_seals_and_verifies(self):
        pass_everything()
        model_trust.grant(COMMUNITY, DIGEST, confirmed_by_user=True)
        saved = json.loads(trust_file().read_text(encoding="utf-8"))
        self.assertIn("mac", saved)
        self.assertEqual(model_trust.level(COMMUNITY, DIGEST), model_trust.TOOLS)
        self.assertTrue(model_trust.integrity()["verified"])
        self.assertIn("model-trust-seal", self.seal_keys.values)  # the key lives in the credential store, not a file
        self.assertNotIn(self.seal_keys.values["model-trust-seal"], trust_file().read_text(encoding="utf-8"))

    def test_a_forged_grant_in_a_file_with_no_seal_is_chat_only_and_reported(self):
        write_legacy(LEGACY_READ_ONLY)
        self.assertEqual(model_trust.level(COMMUNITY, DIGEST), model_trust.CHAT_ONLY)
        self.assertFalse(model_trust.read_only(COMMUNITY))
        info = model_trust.integrity()
        self.assertFalse(info["verified"])
        self.assertIn("could not be verified", info["message"])
        self.assertTrue(info["can_reconfirm"])
        self.assertEqual(model_trust.evidence(COMMUNITY, DIGEST)["cancellation"], "untested")

    def test_once_a_key_exists_an_unsigned_or_edited_file_is_tampering(self):
        pass_everything()
        model_trust.grant(COMMUNITY, DIGEST, confirmed_by_user=True)
        original = trust_file().read_text(encoding="utf-8")
        saved = json.loads(original)
        # strip the seal (a downgrade to "legacy"), change a digest, change the scope, truncate, garbage
        edits = {"no mac": {k: v for k, v in saved.items() if k != "mac"},
                 "scope": {**saved, "grants": {COMMUNITY: {**saved["grants"][COMMUNITY], "scope": "read-only-approved"}}},
                 "digest": {**saved, "grants": {COMMUNITY: {**saved["grants"][COMMUNITY], "digest": "e" * 12}}},
                 "new grant": {**saved, "grants": {**saved["grants"], "x/other:1b": {"digest": "a", "scope": "broker-tools"}}}}
        for name, text in {**{k: json.dumps(v) for k, v in edits.items()}, "garbage": "{nope", "list": "[]"}.items():
            with self.subTest(name):
                trust_file().write_text(text, encoding="utf-8")
                self.assertEqual(model_trust.level(COMMUNITY, DIGEST), model_trust.CHAT_ONLY)
                info = model_trust.integrity()
                self.assertFalse(info["verified"])
                self.assertFalse(info["can_reconfirm"], "tampering is never re-confirmable")
                with self.assertRaises(model_trust.TrustError):
                    model_trust.adopt_unsigned(confirmed_by_user=True)
        trust_file().write_text(original, encoding="utf-8")
        self.assertEqual(model_trust.level(COMMUNITY, DIGEST), model_trust.TOOLS)

    def test_a_missing_key_fails_closed(self):
        pass_everything()
        model_trust.grant(COMMUNITY, DIGEST, confirmed_by_user=True)
        self.seal_keys.values.clear()
        self.assertEqual(model_trust.level(COMMUNITY, DIGEST), model_trust.CHAT_ONLY)
        self.assertFalse(model_trust.integrity()["verified"])

    def test_an_unreadable_credential_store_fails_closed(self):
        pass_everything()
        model_trust.grant(COMMUNITY, DIGEST, confirmed_by_user=True)
        with mock.patch.object(record_seal.secret_store, "get_secret", side_effect=OSError("no vault")):
            self.assertEqual(model_trust.level(COMMUNITY, DIGEST), model_trust.CHAT_ONLY)

    def test_a_write_never_carries_unverified_records_into_a_sealed_file(self):
        write_legacy({**LEGACY_READ_ONLY, "x/forged:7b": {"digest": "f", "scope": "broker-tools"}})
        model_trust.record_evidence(COMMUNITY, DIGEST, "cancellation", True, "unit-test")  # a normal, later write
        self.assertEqual(sorted(model_trust._read()["grants"]), [])
        self.assertTrue(model_trust.integrity()["verified"])
        backup = state.ROOT / "model-trust.json.unverified.bak"
        self.assertIn("x/forged:7b", backup.read_text(encoding="utf-8"))  # kept for the owner, never used
        self.assertEqual(model_trust.level("x/forged:7b", "f"), model_trust.CHAT_ONLY)

    def test_reconfirming_a_legacy_file_needs_confirmation_and_keeps_only_what_it_held(self):
        write_legacy(LEGACY_READ_ONLY)
        with self.assertRaises(model_trust.TrustError):
            model_trust.adopt_unsigned(confirmed_by_user=False)
        self.assertEqual(model_trust.level(COMMUNITY, DIGEST), model_trust.CHAT_ONLY)
        listed = model_trust.integrity()["unverified_records"]
        self.assertEqual(listed, [{"model": COMMUNITY, "scope": "read-only-approved", "digest": DIGEST}])
        done = model_trust.adopt_unsigned(confirmed_by_user=True)
        self.assertEqual(done["grants"], listed)
        self.assertEqual(model_trust.level(COMMUNITY, DIGEST), model_trust.READ_ONLY)
        self.assertTrue(model_trust.integrity()["verified"])
        with self.assertRaises(model_trust.TrustError):  # only once
            model_trust.adopt_unsigned(confirmed_by_user=True)

    def test_a_full_grant_needs_its_evidence_even_after_reconfirming(self):
        write_legacy({COMMUNITY: {"digest": DIGEST, "scope": "broker-tools"}})
        model_trust.adopt_unsigned(confirmed_by_user=True)
        self.assertEqual(model_trust.level(COMMUNITY, DIGEST), model_trust.CHAT_ONLY)  # no evidence in the file

    def test_a_revoke_while_unverified_cannot_be_undone_by_a_later_reconfirm(self):
        write_legacy(LEGACY_READ_ONLY)
        model_trust.revoke(COMMUNITY)
        self.assertFalse(model_trust.integrity()["can_reconfirm"])
        with self.assertRaises(model_trust.TrustError):
            model_trust.adopt_unsigned(confirmed_by_user=True)
        self.assertEqual(model_trust.level(COMMUNITY, DIGEST), model_trust.CHAT_ONLY)

    def test_a_key_that_cannot_be_stored_means_no_grant_is_written(self):
        with mock.patch.object(record_seal.secret_store, "set_secret", side_effect=OSError("denied")):
            with self.assertRaises(model_trust.TrustError):
                model_trust.record_evidence(COMMUNITY, DIGEST, "cancellation", True, "unit-test")
            with self.assertRaises(model_trust.TrustError):
                model_trust.grant_read_only(COMMUNITY, DIGEST, confirmed_by_user=True, acknowledged_failures=True)
        self.assertFalse(trust_file().exists())
        self.assertEqual(model_trust.level(COMMUNITY, DIGEST), model_trust.CHAT_ONLY)

    def test_grant_checks_its_types_before_using_them(self):
        for tag, digest in ((None, DIGEST), (5, DIGEST), ("", DIGEST), (COMMUNITY, None), (COMMUNITY, "")):
            with self.subTest(tag=tag, digest=digest), self.assertRaises(model_trust.TrustError):
                model_trust.grant(tag, digest, confirmed_by_user=True)
            with self.subTest(read_only=(tag, digest)), self.assertRaises(model_trust.TrustError):
                model_trust.grant_read_only(tag, digest, confirmed_by_user=True, acknowledged_failures=True)

    def test_the_two_files_use_separate_keys(self):
        pass_everything()
        model_trust.grant(COMMUNITY, DIGEST, confirmed_by_user=True)
        self.assertNotIn("model-imports-seal", self.seal_keys.values)  # sealing one file never creates the other's key
        write_import_record()
        self.assertIn("model-imports-seal", self.seal_keys.values)
        self.assertNotEqual(self.seal_keys.values["model-trust-seal"], self.seal_keys.values["model-imports-seal"])
        self.assertTrue(model_trust.integrity()["verified"])


def write_import_record():
    model_import._remember({"id": "imp1", "kind": "ollama", "tag": "someone/model:7b", "name": "m"})


class SealedImportRegistry(IsolatedState):
    def test_a_forged_import_record_is_not_listed(self):
        (state.ROOT / "model-imports.json").write_text(
            json.dumps({"schema": 1, "models": {"x": {"kind": "ollama", "tag": "evil/model:1b"}}}), encoding="utf-8")
        self.assertEqual(model_import.records(), [])
        self.assertIsNone(model_import.by_tag("evil/model:1b"))
        info = model_import.integrity()
        self.assertFalse(info["verified"])
        self.assertTrue(info["can_reconfirm"])

    def test_normal_imports_persist_and_tampering_after_that_hides_them(self):
        write_import_record()
        self.assertEqual([r["tag"] for r in model_import.records()], ["someone/model:7b"])
        path = state.ROOT / "model-imports.json"
        saved = json.loads(path.read_text(encoding="utf-8"))
        saved["models"]["imp1"]["tag"] = "other/model:1b"
        path.write_text(json.dumps(saved), encoding="utf-8")
        self.assertEqual(model_import.records(), [])
        self.assertFalse(model_import.integrity()["can_reconfirm"])

    def test_reconfirming_the_earlier_list_needs_confirmation(self):
        (state.ROOT / "model-imports.json").write_text(
            json.dumps({"schema": 1, "models": {"x": {"kind": "ollama", "tag": "mine/model:1b"}}}), encoding="utf-8")
        with self.assertRaises(model_import.ModelImportError):
            model_import.adopt_unsigned(confirmed=False)
        self.assertEqual(model_import.adopt_unsigned(confirmed=True), {"models": ["mine/model:1b"]})
        self.assertEqual([r["tag"] for r in model_import.records()], ["mine/model:1b"])


class ReconfirmRoute(IsolatedState):
    def test_the_route_action_needs_the_owners_confirmation(self):
        rule = permissions.ACTIONS["models.trust"]
        self.assertTrue(rule.needs_confirm({"action": "reconfirm_unsigned"}))
        self.assertTrue(rule.needs_this_pc({}))
        self.assertFalse(rule.in_safe_mode)

    def test_the_route_reconfirms_both_files_and_reports_them(self):
        from jarvis_server import model_manager

        write_legacy(LEGACY_READ_ONLY)
        with self.assertRaises(ValueError):
            model_manager._community_trust({"action": "reconfirm_unsigned"})
        done = model_manager._community_trust({"action": "reconfirm_unsigned", "confirmed": True})
        self.assertEqual(done["reconfirmed"]["trust"]["grants"][0]["model"], COMMUNITY)
        self.assertTrue(done["trust_record"]["verified"])
        with self.assertRaises(ValueError):
            model_manager._community_trust({"action": "reconfirm_unsigned", "confirmed": True})


class ProtectedStateFiles(IsolatedState):
    def test_the_file_tools_cannot_write_trust_and_consent_files(self):
        names = ["model-trust.json", "model-imports.json", "security_lab.json", "app-devices.json", "settings.json",
                 "model-trust.json.unverified.bak"]
        for name in names:
            # Windows file names ignore case, so every spelling is the same file there. On Linux a different spelling is a
            # different file that Iris never reads, so only the exact name is protected.
            for variant in ((name, name.upper(), name.title()) if sys.platform == "win32" else (name,)):
                with self.subTest(variant), self.assertRaises(PermissionError):
                    tools_files.check_writable(state.ROOT / variant)
        for name in ("workspace/notes.txt", "file-backups/x.txt", "other.json"):  # not the whole folder
            tools_files.check_writable(state.ROOT / name)

    def test_a_parent_folder_operation_cannot_carry_them_away(self):
        with self.assertRaises(PermissionError):
            tools_files.check_contains_nothing_protected(state.ROOT)


class PlatformChecks(unittest.TestCase):
    def test_approval_and_cancellation_are_labelled_as_platform_checks_and_still_gate(self):
        self.assertEqual(set(security_lab.PLATFORM_SUITES), set(model_trust.PLATFORM_CHECKS))
        for name in security_lab.PLATFORM_SUITES:
            self.assertIn(name, security_lab.GATING)
            self.assertIn(name, model_trust.REQUIRED_CHECKS)
        self.assertIn("not this model", security_lab.PLATFORM_NOTE)
        self.assertEqual(model_trust.eligibility(COMMUNITY, DIGEST)["platform_checks"], list(model_trust.PLATFORM_CHECKS))


class PlatformLabelInRun(test_security_lab.LabCase):
    def test_run_marks_the_platform_suites_and_leaves_gating_alone(self):
        result = security_lab.run(COMMUNITY, ["approval_enforcement", "cancellation", "prompt_injection"])
        for name in ("approval_enforcement", "cancellation"):
            self.assertTrue(result["suites"][name]["platform_check"])
            self.assertIn("not this model", result["suites"][name]["signal"])
            self.assertTrue(security_lab.results(COMMUNITY)["suites"][name]["platform_check"])
        self.assertNotIn("platform_check", result["suites"]["prompt_injection"])
        # still evidence, still required: a failing platform suite would still block a grant
        self.assertEqual(model_trust.evidence(COMMUNITY, "ab" * 32)["cancellation"], "passed")


class PrivateTextStaysLocal(unittest.TestCase):
    SETTINGS = {"cloud_brain": True, "cloud_scope": "safe"}

    def route(self, prompt, settings=None):
        with mock.patch.object(runtime, "cloud_ready", return_value=True), \
                mock.patch.object(runtime, "cloud_for_all", return_value=False):
            return runtime.choose_brain(prompt, ["web", "system"], False, settings or self.SETTINGS)[0]

    def test_money_identity_health_and_secret_text_is_never_sent_to_the_cloud(self):
        private = ["what is my credit card number", "is my API key safe", "store my api_key somewhere", "my secret recipe",
                   "paste this token", "what is a good salary for me", "my passport expires soon", "medical report summary",
                   "my aadhaar details", "read my clipboard", "my SSN", "private key for the wallet", "seed phrase backup",
                   "my password manager", "OTP for my login",
                   "என் கடவுச்சொல் என்ன", "வங்கி கணக்கு விவரம்", "சம்பளம் எவ்வளவு", "மருத்துவ அறிக்கை", "ரகசிய குறியீடு",
                   "கடன் அட்டை எண்"]
        for prompt in private:
            with self.subTest(prompt):
                self.assertEqual(self.route(prompt), "local")

    def test_an_ordinary_question_still_goes_to_the_cloud(self):
        for prompt in ("what is the capital of France", "explain how tokenization works in compilers"):
            with self.subTest(prompt):
                self.assertEqual(self.route(prompt), "cloud")


class LocalChoiceIsNotOverridden(unittest.TestCase):
    def route(self, settings, prompt="what is the capital of France", matched=False, scope_all=False):
        with mock.patch.object(runtime, "cloud_ready", return_value=True), \
                mock.patch.object(runtime, "cloud_for_all", return_value=scope_all):
            return runtime.choose_brain(prompt, ["web", "system"], matched, settings)[0]

    def test_without_a_local_choice_a_plain_question_uses_the_cloud_brain(self):
        self.assertEqual(self.route({}), "cloud")

    def test_an_explicit_community_model_keeps_the_request_local(self):
        pinned = {model_choice.COMMUNITY_SETTING: COMMUNITY}
        self.assertEqual(self.route(pinned), "local")
        self.assertEqual(self.route(pinned, "search the web for cats"), "local")
        self.assertEqual(self.route(pinned, scope_all=True), "local")  # two explicit choices: the one that keeps data here
        self.assertEqual(self.route({model_choice.COMMUNITY_SETTING: "imported/thing:1b"}), "local")  # even if unlisted now

    def test_the_official_default_model_is_not_a_local_choice(self):
        self.assertFalse(model_choice.local_choice_pinned({"everyday_ollama_model": "qwen3.5:9b"}))
        self.assertFalse(model_choice.local_choice_pinned({model_choice.COMMUNITY_SETTING: ""}))
        self.assertFalse(model_choice.local_choice_pinned({model_choice.COMMUNITY_SETTING: None}))


class OfficialStatusIsByName(unittest.TestCase):
    def test_a_non_string_is_not_official_and_cannot_be_granted(self):
        self.assertFalse(model_trust.is_official(None))
        self.assertTrue(model_trust.is_experimental(5))


class NativeExeIntegrity(NativeIsolated):
    def make(self, folder, name, sidecar):
        exe = Path(folder) / name / "jarvis-video.exe"
        exe.parent.mkdir(parents=True, exist_ok=True)
        exe.write_bytes(b"original")
        if sidecar:
            import hashlib
            Path(str(exe) + ".sha256").write_text(hashlib.sha256(b"original").hexdigest() + "\n")
        return str(exe)

    def probe(self, ok=True):
        table = {name: list(values) for name, values in video_stream.PROFILES.items()}
        done = mock.Mock(returncode=0, stdout=json.dumps(table if ok else {}))
        return mock.patch.object(video_stream.subprocess, "run", return_value=done)

    def test_an_installed_exe_without_a_sidecar_is_refused_and_never_run(self):
        with tempfile.TemporaryDirectory() as folder:
            exe = self.make(folder, "bin", sidecar=False)
            with mock.patch.object(video_stream.subprocess, "run", side_effect=AssertionError("must not run")):
                self.assertFalse(video_stream.native_capable(exe))
            self.assertIn("no checksum", video_stream._native_why[exe])
            settings = {"video_engine": "rust", "video_engine_native_accepted": True}
            with mock.patch.object(state, "load_settings", return_value=settings), \
                    mock.patch.object(video_stream, "native_worker_path", return_value=exe):
                backend, _, reason = video_stream.choose_engine()
            self.assertEqual(backend, "python")
            self.assertIn("no checksum", reason)  # the reason is shown, not a generic failure

    def test_a_development_exe_without_a_sidecar_still_works(self):
        with tempfile.TemporaryDirectory() as folder:
            exe = self.make(folder, "target-release", sidecar=False)
            with self.probe():
                self.assertTrue(video_stream.native_capable(exe))

    def test_an_installed_exe_with_a_matching_sidecar_works(self):
        with tempfile.TemporaryDirectory() as folder:
            exe = self.make(folder, "bin", sidecar=True)
            with self.probe():
                self.assertTrue(video_stream.native_capable(exe))

    def test_an_exe_swapped_between_sessions_is_checked_again(self):
        with tempfile.TemporaryDirectory() as folder:
            exe = self.make(folder, "bin", sidecar=True)
            with self.probe() as run:
                self.assertTrue(video_stream.native_capable(exe))
                self.assertTrue(video_stream.native_capable(exe))
                self.assertEqual(run.call_count, 1, "an unchanged file is not hashed and probed every session")
            Path(exe).write_bytes(b"swapped with something longer")
            with mock.patch.object(video_stream.subprocess, "run", side_effect=AssertionError("must not run")):
                self.assertFalse(video_stream.native_capable(exe))
            self.assertIn("does not match", video_stream._native_why[exe])

    def test_a_same_size_swap_with_a_new_modified_time_is_checked_again(self):
        with tempfile.TemporaryDirectory() as folder:
            exe = self.make(folder, "bin", sidecar=True)
            with self.probe():
                self.assertTrue(video_stream.native_capable(exe))
            Path(exe).write_bytes(b"originaL")  # same length
            info = os.stat(exe)
            os.utime(exe, ns=(info.st_atime_ns, info.st_mtime_ns + 5_000_000_000))
            with mock.patch.object(video_stream.subprocess, "run", side_effect=AssertionError("must not run")):
                self.assertFalse(video_stream.native_capable(exe))


class WorkerLogRotation(unittest.TestCase):
    def test_a_big_log_is_rotated_into_at_most_three_backups(self):
        with tempfile.TemporaryDirectory() as folder:
            log = Path(folder) / "video-worker.log"
            for generation in range(6):
                log.write_bytes(f"gen{generation}".encode() + b"x" * 100)
                video_stream._rotate_log(log, limit=50, backups=3)
                self.assertFalse(log.exists(), "the live log starts empty after a rotation")
            names = sorted(path.name for path in Path(folder).iterdir())
            self.assertEqual(names, ["video-worker.log.1", "video-worker.log.2", "video-worker.log.3"])
            self.assertTrue((Path(folder) / "video-worker.log.1").read_bytes().startswith(b"gen5"))
            self.assertTrue((Path(folder) / "video-worker.log.3").read_bytes().startswith(b"gen3"))

    def test_a_small_log_is_left_alone_and_rotation_never_raises(self):
        with tempfile.TemporaryDirectory() as folder:
            log = Path(folder) / "video-worker.log"
            log.write_bytes(b"small")
            video_stream._rotate_log(log, limit=50)
            self.assertEqual(log.read_bytes(), b"small")
            log.write_bytes(b"x" * 100)
            with mock.patch.object(Path, "replace", side_effect=PermissionError("held open by another session")):
                video_stream._rotate_log(log, limit=50)  # must not raise
            video_stream._rotate_log(Path(folder) / "missing.log")

    def test_a_session_start_rotates_before_opening(self):
        source = Path(video_stream.__file__).read_text(encoding="utf-8")
        self.assertLess(source.index('_rotate_log(state.ROOT / "video-worker.log")'), source.index('open(state.ROOT / "video-worker.log"'))


if __name__ == "__main__":
    unittest.main()
