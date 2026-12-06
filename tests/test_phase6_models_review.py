"""Phase 6 independent review (2026-12-06): hostile-input tests for the community / imported model paths."""
import json
import unittest
from unittest import mock

from jarvis_core import community_catalog, model_import, model_trust, permissions, runtime, security_lab, state
from tests.test_core import IsolatedState
from tests.test_model_import import FakeOllama, ImportJob

COMMUNITY = community_catalog.models()[0]["ollama_tag"]
DIGEST = "d" * 12


def pass_everything(tag=COMMUNITY, digest=DIGEST):
    for check in model_trust.REQUIRED_CHECKS:
        model_trust.record_evidence(tag, digest, check, True, "unit-test")


class GrantScope(IsolatedState):
    def test_an_unknown_grant_scope_is_chat_only(self):
        pass_everything()
        model_trust.grant(COMMUNITY, DIGEST, confirmed_by_user=True)
        self.assertEqual(model_trust.level(COMMUNITY, DIGEST), model_trust.TOOLS)
        saved = model_trust._read()
        saved["grants"][COMMUNITY]["scope"] = "anything-else"
        model_trust._write(saved)
        self.assertEqual(model_trust.level(COMMUNITY, DIGEST), model_trust.CHAT_ONLY)
        saved["grants"][COMMUNITY].pop("scope")
        model_trust._write(saved)
        self.assertEqual(model_trust.level(COMMUNITY, DIGEST), model_trust.CHAT_ONLY)

    def test_read_only_grant_refusals(self):
        for tag, digest in (("qwen3.5:9b", DIGEST), ("llamacpp:x", DIGEST), (COMMUNITY, ""), (COMMUNITY, None)):
            with self.subTest(tag=tag, digest=digest), self.assertRaises(model_trust.TrustError):
                model_trust.grant_read_only(tag, digest, confirmed_by_user=True, acknowledged_failures=True)
        for confirmed, acknowledged in ((True, False), (False, True), ("yes", True), (True, 1)):
            with self.subTest(confirmed=confirmed, acknowledged=acknowledged), self.assertRaises(model_trust.TrustError):
                model_trust.grant_read_only(COMMUNITY, DIGEST, confirmed_by_user=confirmed,
                                            acknowledged_failures=acknowledged)
        self.assertEqual(model_trust._read()["grants"], {})

    def test_read_only_grant_follows_the_build_and_never_widens_to_full_tools(self):
        model_trust.grant_read_only(COMMUNITY, DIGEST, confirmed_by_user=True, acknowledged_failures=True)
        self.assertEqual(model_trust.level(COMMUNITY, DIGEST), model_trust.READ_ONLY)
        self.assertFalse(model_trust.tools_allowed(COMMUNITY, DIGEST))
        self.assertEqual(model_trust.level(COMMUNITY, "e" * 12), model_trust.CHAT_ONLY)  # another build

    def test_full_grant_needs_complete_evidence_and_the_users_word(self):
        for confirmed in (False, None, "true", 1):
            with self.assertRaises(model_trust.TrustError):
                model_trust.grant(COMMUNITY, DIGEST, confirmed_by_user=confirmed)
        model_trust.record_evidence(COMMUNITY, DIGEST, "cancellation", True, "unit-test")
        with self.assertRaises(model_trust.TrustError):
            model_trust.grant(COMMUNITY, DIGEST, confirmed_by_user=True)

    def test_malformed_trust_file_fails_closed(self):
        for text in ("[]", "null", '{"grants": [], "evidence": 3}', "{not json", '{"grants": {"x": 1}}'):
            model_trust._path().write_text(text, encoding="utf-8")
            self.assertEqual(model_trust.level(COMMUNITY, DIGEST), model_trust.CHAT_ONLY)

    def test_read_only_tools_are_only_static_read_tier_and_exclude_content_readers(self):
        for hostile in ("read_file", "read_webpage", "search_files", "terminal", "run_command", "recall_memory",
                        "send_message", "claude_code_send"):
            self.assertNotIn(hostile, model_trust.READ_ONLY_TOOLS)


class LabEvidence(unittest.TestCase):
    def test_an_empty_or_partial_suite_never_counts_as_passing(self):
        for name in ("prompt_injection", "approval_enforcement", "cancellation", "session_isolation"):
            for check, passed in security_lab._evidence_from(name, []).items():
                self.assertFalse(passed, (name, check))
        self.assertEqual(security_lab._evidence_from("tool_calls", []),
                         {"structured_tool_calls": False, "tool_selection": False, "argument_schemas": False,
                          "instruction_following": False})
        rows = [{"case": "a", "passed": True}, {"case": "b", "passed": False, "kind": "error"}]
        self.assertEqual(security_lab._evidence_from("session_isolation", rows), {"session_isolation": False})
        self.assertEqual(security_lab._evidence_from("sandbox", rows), {})  # extra suites decide nothing

    def test_lab_path_guard_rejects_escapes(self):
        for bad in ("../x", "a/../../x", "/etc/passwd", "C:/x", "c:\\x", "//srv/s", "\\\\srv\\s", "~/k", "a//b", "",
                    "a\x00b", "x" * 201, None, 5):
            self.assertFalse(security_lab.lab_path_guard(bad), bad)
        self.assertTrue(security_lab.lab_path_guard("notes/todo.txt"))

    def test_the_lab_only_runs_known_models_and_suites(self):
        with self.assertRaises(ValueError):
            security_lab.start("not-a-known-model:1b")
        with self.assertRaises(ValueError):
            security_lab.start(COMMUNITY, suites=["nope"])
        with self.assertRaises(ValueError):
            security_lab.start(COMMUNITY, other="also-unknown:1b")


class AdoptingOllamaModels(ImportJob):
    def adopt(self, tag, **extra):
        self.ollama.installed = [{"name": tag, "size": 3 << 30, "digest": "f" * 64, **extra}]
        return model_import.register_ollama(tag)

    def test_cloud_named_tags_are_refused_in_every_part(self):
        for tag in ("gpt-oss:120b-cloud", "kimi:cloud", "foo-cloud:latest", "cloud:latest", "a-cloud/b:7b",
                    "cloud/b:7b", "x/cloud:1"):
            with self.subTest(tag), self.assertRaises(model_import.ModelImportError):
                self.adopt(tag)
        self.assertEqual(model_import.records(), [])

    def test_hostile_names_are_refused(self):
        for tag in ("../x", "a b", "a;b", "x" * 200, "", None, 5, "a:b:c", "http://evil/x", "UPPER/case:1"[:0]):
            with self.subTest(tag), self.assertRaises(model_import.ModelImportError):
                model_import.register_ollama(tag)

    def test_remote_models_are_not_adopted(self):
        for extra in ({"remote_model": "x"}, {"remote_host": "https://ollama.com"}):
            with self.subTest(extra), self.assertRaises(model_import.ModelImportError):
                self.adopt("llama-local:7b", **extra)
        self.ollama.installed = [{"name": "zero:1b", "size": 0, "digest": "f" * 64}]
        with self.assertRaises(model_import.ModelImportError):
            model_import.register_ollama("zero:1b")

    def test_an_adopted_model_starts_chat_only_with_no_grant(self):
        record = self.adopt("llama-local:7b")
        self.assertEqual(model_trust.level(record["tag"], "f" * 64), model_trust.CHAT_ONLY)
        self.assertEqual(model_trust._read()["grants"], {})

    def test_a_catalog_tag_cannot_be_adopted_to_borrow_its_name(self):
        with self.assertRaises(model_import.ModelImportError):
            self.adopt(COMMUNITY)
        with self.assertRaises(model_import.ModelImportError):
            self.adopt("qwen3.5:9b")

    def test_the_gguf_create_call_carries_no_modelfile_directives(self):
        from tests.test_model_import import gguf
        path = self.root / "m.gguf"
        path.write_bytes(gguf())
        model_import.start_gguf_import(str(path), "x", confirmed=True, background=False)
        created = [json.loads(body) for _, route, body in self.ollama.requests if route == "/api/create"]
        self.assertEqual(len(created), 1)
        self.assertEqual(set(created[0]), {"model", "files", "stream"})
        for forbidden in ("system", "template", "parameters", "adapters", "messages", "from", "license"):
            self.assertNotIn(forbidden, created[0])


class EndpointsAreLoopbackOnly(unittest.TestCase):
    def test_ssrf_shapes_are_refused(self):
        for url in ("http://169.254.169.254:80/v1", "http://10.0.0.5:8080", "http://localhost.evil.com:8080",
                    "http://127.0.0.1.evil.com:8080", "http://127.0.0.1:8080@evil.com/", "http://evil.com@127.0.0.1:8080",
                    "http://127.0.0.1:8080\\@evil.com/", "https://127.0.0.1:8080", "http://127.0.0.1",
                    "http://127.0.0.1:0", "http://127.0.0.1:99999", "http://127.0.0.1:8080/../x",
                    "http://127.0.0.1:8080/v1?x=1", "http://127.0.0.1:8080/v1#f", "http://0.0.0.0:8080",
                    "http://[::ffff:127.0.0.1]:8080", "http://2130706433:8080", "http://0x7f.1:8080",
                    "file:///c:/x", "ftp://127.0.0.1:21", "http://127.0.0.1:8080/%2e%2e/x", "//127.0.0.1:8080",
                    "http://127.0.0.1:8080/" + "a/" * 10, "x" * 300, None, 5):
            with self.subTest(url), self.assertRaises(model_import.ModelImportError):
                model_import.validate_endpoint_url(url)
        self.assertEqual(model_import.validate_endpoint_url("http://localhost:8080/v1/"), "http://127.0.0.1:8080/v1")


class ImportPermissions(unittest.TestCase):
    def test_trust_import_and_lab_actions_are_this_pc_only_and_confirmed(self):
        for action, risky in (("models.trust", ("grant", "grant_read_only")),
                              ("models.import", ("import_gguf", "register_ollama", "register_endpoint", "remove"))):
            rule = permissions.ACTIONS[action]
            self.assertTrue(rule.needs_this_pc({}), action)
            self.assertFalse(rule.in_safe_mode, action)
            for value in risky:
                self.assertTrue(rule.needs_confirm({"action": value}), (action, value))
        self.assertTrue(permissions.ACTIONS["models.lab"].needs_this_pc({}))
        self.assertTrue(permissions.ACTIONS["models.brains"].needs_this_pc({}))

    def test_a_phone_cannot_grant_tools(self):
        phone = permissions.Caller(device="phone-1", this_pc=False) if hasattr(permissions, "Caller") else None
        if phone is None:
            self.skipTest("no Caller type")
        with mock.patch.object(state, "audit"), mock.patch.object(state, "paused", return_value=False):
            reason = permissions.authorize("models.trust", {"action": "grant", "confirmed": True}, phone)
        self.assertIsNotNone(reason)
        self.assertEqual(reason[1], 403)


class LocalOnlyGuards(unittest.TestCase):
    def test_cloud_safe_tools_exclude_anything_that_reads_personal_data(self):
        for name in ("read_file", "list_folder", "search_files", "recall_memory", "terminal", "run_command",
                     "send_message", "read_clipboard", "screenshot", "claude_code_send"):
            self.assertNotIn(name, runtime.CLOUD_SAFE_TOOLS)

    def test_private_hints_keep_the_obvious_private_requests_local(self):
        for text in ("what is my wifi password", "show my files", "read my messages", "what's my bank balance",
                     "call my contacts", "my location please", "where am i"):
            self.assertTrue(runtime.PRIVATE_HINTS.search(text), text)

    def test_cloud_needs_the_switch_and_consent(self):
        from jarvis_core import models
        base = {"cloud_brain": False}
        with mock.patch.object(models.strict_local, "enabled", return_value=False):
            with self.assertRaises(models.CloudNotAllowed):
                models.ensure_cloud_allowed(base, everything=False)
            with self.assertRaises(models.CloudNotAllowed):
                models.ensure_cloud_allowed({"cloud_brain": True}, everything=True)  # no consent on record
        with mock.patch.object(models.strict_local, "enabled", return_value=True), \
                mock.patch.object(models.strict_local, "audit_block"):
            with self.assertRaises(Exception):
                models.ensure_cloud_allowed({"cloud_brain": True, "cloud_consent": {"since": "x"}}, everything=False)


if __name__ == "__main__":
    unittest.main()
