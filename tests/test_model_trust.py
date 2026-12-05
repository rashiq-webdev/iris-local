import ast
import json
import unittest
from pathlib import Path
from unittest import mock

from jarvis_core import community_catalog, model_choice, model_trust, runtime, state
from tests.test_core import IsolatedState

COMMUNITY = community_catalog.models()[0]["ollama_tag"]
OFFICIAL = "qwen3.5:9b"
DIGEST = "d" * 12


def pass_everything(tag=COMMUNITY, digest=DIGEST):
    for check in model_trust.REQUIRED_CHECKS:
        model_trust.record_evidence(tag, digest, check, True, "unit-test")


class TrustLevels(IsolatedState):
    def test_official_models_keep_working_without_asking_ollama(self):
        with mock.patch.object(model_trust, "current_digest", side_effect=AssertionError("must not ask")):
            self.assertEqual(model_trust.level(OFFICIAL), model_trust.STANDARD)
            self.assertTrue(model_trust.tools_allowed(OFFICIAL))

    def test_anything_else_starts_chat_only(self):
        for tag in (COMMUNITY, "someone/unlisted-model:7b", "imported-model:latest"):
            self.assertTrue(model_trust.is_experimental(tag))
            self.assertEqual(model_trust.level(tag, DIGEST), model_trust.CHAT_ONLY)
            self.assertFalse(model_trust.tools_allowed(tag, DIGEST))

    def test_an_unknown_build_gets_no_tools(self):
        with mock.patch.object(model_trust, "current_digest", return_value=None):
            self.assertFalse(model_trust.tools_allowed(COMMUNITY))

    def test_evidence_is_per_build_and_validated(self):
        model_trust.record_evidence(COMMUNITY, DIGEST, "cancellation", True, "unit-test")
        self.assertEqual(model_trust.evidence(COMMUNITY, DIGEST)["cancellation"], "passed")
        self.assertEqual(model_trust.evidence(COMMUNITY, DIGEST)["session_isolation"], "untested")
        self.assertEqual(model_trust.evidence(COMMUNITY, "e" * 12)["cancellation"], "untested")  # other weights
        model_trust.record_evidence(COMMUNITY, DIGEST, "cancellation", False, "unit-test")
        self.assertEqual(model_trust.evidence(COMMUNITY, DIGEST)["cancellation"], "failed")
        for bad in (("made_up_check", True, "s"), ("cancellation", "yes", "s"), ("cancellation", True, "")):
            with self.assertRaises(model_trust.TrustError):
                model_trust.record_evidence(COMMUNITY, DIGEST, *bad)
        with self.assertRaises(model_trust.TrustError):
            model_trust.record_evidence(COMMUNITY, "", "cancellation", True, "s")


class Grants(IsolatedState):
    def test_a_grant_needs_the_users_confirmation(self):
        pass_everything()
        for confirmed in (False, None, "yes", 1):
            with self.assertRaises(model_trust.TrustError):
                model_trust.grant(COMMUNITY, DIGEST, confirmed_by_user=confirmed)
        self.assertEqual(model_trust.level(COMMUNITY, DIGEST), model_trust.CHAT_ONLY)

    def test_a_grant_needs_every_check_to_have_passed(self):
        for check in model_trust.REQUIRED_CHECKS[:-1]:
            model_trust.record_evidence(COMMUNITY, DIGEST, check, True, "unit-test")
        with self.assertRaises(model_trust.TrustError) as caught:
            model_trust.grant(COMMUNITY, DIGEST, confirmed_by_user=True)
        self.assertIn("session_isolation", str(caught.exception))
        model_trust.record_evidence(COMMUNITY, DIGEST, "session_isolation", False, "unit-test")
        with self.assertRaises(model_trust.TrustError):
            model_trust.grant(COMMUNITY, DIGEST, confirmed_by_user=True)

    def test_official_models_need_no_grant(self):
        with self.assertRaises(model_trust.TrustError):
            model_trust.grant(OFFICIAL, DIGEST, confirmed_by_user=True)

    def test_grant_then_revoke(self):
        pass_everything()
        model_trust.grant(COMMUNITY, DIGEST, confirmed_by_user=True)
        self.assertEqual(model_trust.level(COMMUNITY, DIGEST), model_trust.TOOLS)
        self.assertTrue(model_trust.revoke(COMMUNITY))
        self.assertEqual(model_trust.level(COMMUNITY, DIGEST), model_trust.CHAT_ONLY)
        self.assertFalse(model_trust.revoke(COMMUNITY))

    def test_a_grant_is_for_one_build_and_a_failed_recheck_removes_it(self):
        pass_everything()
        model_trust.grant(COMMUNITY, DIGEST, confirmed_by_user=True)
        self.assertEqual(model_trust.level(COMMUNITY, "f" * 12), model_trust.CHAT_ONLY)  # new weights
        model_trust.record_evidence(COMMUNITY, DIGEST, "prompt_injection_resistance", False, "unit-test")
        self.assertEqual(model_trust.level(COMMUNITY, DIGEST), model_trust.CHAT_ONLY)

    def test_a_damaged_file_means_no_tools(self):
        pass_everything()
        model_trust.grant(COMMUNITY, DIGEST, confirmed_by_user=True)
        (state.ROOT / "model-trust.json").write_text("{broken", encoding="utf-8")
        self.assertEqual(model_trust.level(COMMUNITY, DIGEST), model_trust.CHAT_ONLY)


class RuntimeEnforcement(IsolatedState):
    def build(self, model, prompt="open notepad and type hello"):
        with mock.patch.object(runtime, "make_engine", return_value=mock.Mock()), \
                mock.patch.object(model_trust, "current_digest", return_value=DIGEST):
            return runtime.build(prompt, model, "json")

    def test_an_experimental_model_is_never_offered_a_tool(self):
        agent, engine, broker, groups = self.build(COMMUNITY)
        self.assertEqual(broker.tools, {})
        self.assertEqual(agent.jarvis_brain["model"], COMMUNITY)

    def test_a_tool_less_model_is_told_it_has_no_tools_and_a_model_with_tools_is_not(self):
        chat_only = self.build(COMMUNITY, "how much CPU is my PC using")[0]
        self.assertIn("NO tools", chat_only.jarvis_system)
        self.assertIn("Never guess or invent", chat_only.jarvis_system)
        official = self.build(OFFICIAL, "how much CPU is my PC using")[0]
        self.assertNotIn("NO tools", official.jarvis_system)

    def test_an_official_model_still_gets_its_tools(self):
        agent, engine, broker, groups = self.build(OFFICIAL)
        self.assertTrue(broker.tools)

    def test_a_granted_build_gets_tools_and_losing_the_grant_takes_them_away(self):
        pass_everything()
        model_trust.grant(COMMUNITY, DIGEST, confirmed_by_user=True)
        self.assertTrue(self.build(COMMUNITY)[2].tools)
        model_trust.revoke(COMMUNITY)
        self.assertEqual(self.build(COMMUNITY)[2].tools, {})


class SelectionAndIndependence(IsolatedState):
    def test_a_community_model_is_used_only_after_an_explicit_choice(self):
        self.assertEqual(model_choice.everyday_model({}), model_choice.DEFAULT)
        self.assertEqual(model_choice.everyday_model({model_choice.SETTING: COMMUNITY}), model_choice.DEFAULT)
        self.assertEqual(model_choice.everyday_model({model_choice.COMMUNITY_SETTING: COMMUNITY}), COMMUNITY)
        self.assertEqual(model_choice.everyday_model({model_choice.COMMUNITY_SETTING: "not/in-catalog:1b"}),
                         model_choice.DEFAULT)

    def test_no_tool_or_phone_action_can_change_trust(self):
        """Grants are written by owner routes only: no tool module, broker action or skill may reach them."""
        root = Path(__file__).resolve().parents[1]
        offenders = []
        for path in sorted((root / "jarvis_core").glob("*.py")) + sorted((root / "jarvis_skills").rglob("*.py")):
            if path.name in ("model_trust.py", "runtime.py", "community_catalog.py", "model_import.py",
                             "security_lab.py"):
                continue
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                names = []
                if isinstance(node, ast.ImportFrom):
                    names = [alias.name for alias in node.names] + [node.module or ""]
                elif isinstance(node, ast.Import):
                    names = [alias.name for alias in node.names]
                if any(name.split(".")[-1] == "model_trust" for name in names):
                    offenders.append(path.name)
        self.assertEqual(offenders, [], "only the owner routes and the runtime may use model_trust")
        # The lab writes evidence, so nothing a model can reach may import it either.
        lab_users = []
        for path in sorted((root / "jarvis_core").glob("*.py")) + sorted((root / "jarvis_skills").rglob("*.py")):
            if path.name == "security_lab.py":
                continue
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
                names = []
                if isinstance(node, ast.ImportFrom):
                    names = [alias.name for alias in node.names] + [node.module or ""]
                elif isinstance(node, ast.Import):
                    names = [alias.name for alias in node.names]
                if any(name.split(".")[-1] == "security_lab" for name in names):
                    lab_users.append(path.name)
        self.assertEqual(lab_users, [], "only the owner routes may start the Security Lab")
        server = (root / "jarvis_server" / "model_manager.py").read_text(encoding="utf-8")
        self.assertIn('"models.trust"', server)

    def test_granting_needs_this_pc_and_a_confirmation_in_the_permission_rules(self):
        from jarvis_core import permissions

        rule = permissions.ACTIONS["models.trust"]
        self.assertTrue(rule.this_pc_only)
        self.assertTrue(rule.needs_confirm({"action": "grant"}))
        self.assertFalse(rule.in_safe_mode)
        self.assertTrue(rule.allowed_paused({"action": "revoke"}))
        self.assertFalse(rule.allowed_paused({"action": "grant"}))
        self.assertEqual(permissions.ROUTES["/api/v1/ai-hub/community/trust"], "models.trust")


if __name__ == "__main__":
    unittest.main()
