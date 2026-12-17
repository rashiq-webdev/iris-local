"""Fast decisions: rules, fail-closed local model, and the broker's extra risk signal (jarvis_core/decision.py)."""
from pathlib import Path
import json
import sys
import tempfile
import time
import unittest
from unittest import mock

PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT))

from jarvis_core import decision, state  # noqa: E402
from jarvis_core.broker import Broker  # noqa: E402
from jarvis_core.tooling import Assessment, ToolDef  # noqa: E402


def model(answer=None, raw=None, error=None, delay=0, timeout=0.3):
    def transport(payload, timeout_s):
        if delay:
            time.sleep(delay)
        if error:
            raise error
        return raw if raw is not None else json.dumps({"answer": answer})

    return decision.ModelDecider(timeout_s=timeout, transport=transport)


class RuleTests(unittest.TestCase):
    rules = decision.RuleDecider()

    def test_addressed(self):
        self.assertEqual(self.rules.addressed_to_agent("Iris, open Spotify").value, "yes")
        self.assertEqual(self.rules.addressed_to_agent("hey Sam, did you see this?").value, "no")
        self.assertEqual(self.rules.addressed_to_agent("open Spotify").value, "ask")
        self.assertEqual(self.rules.addressed_to_agent("open Spotify", {"direct": True}).value, "yes")
        self.assertEqual(self.rules.addressed_to_agent("the weather was nice").value, "no")
        self.assertEqual(self.rules.addressed_to_agent("").value, "no")

    def test_step_done_is_conservative(self):
        self.assertTrue(self.rules.step_done("g", {}, {"ok": True}).value)
        self.assertFalse(self.rules.step_done("g", {}, {"ok": False}).value)
        self.assertFalse(self.rules.step_done("g", {}, "Error: window not found").value)
        self.assertFalse(self.rules.step_done("g", {}, "something happened").value)
        self.assertTrue(self.rules.step_done("g", {"expect": "Saved"}, "File saved.").value)
        self.assertFalse(self.rules.step_done("g", {"expect": "Saved"}, "Untitled").value)

    def test_risk_scores(self):
        self.assertGreaterEqual(self.rules.risk("run_command", {"cmd": "format C:"}).value, decision.HIGH_RISK)
        self.assertGreaterEqual(self.rules.risk("type_text", {"text": "my password is x"}).value, decision.HIGH_RISK)
        self.assertLess(self.rules.risk("scroll_window", {"direction": "down"}).value, decision.HIGH_RISK)
        self.assertLess(self.rules.risk("press_shortcut", {"keys": "ctrl+t"}).value, decision.HIGH_RISK)

    def test_replan_and_target(self):
        self.assertTrue(self.rules.needs_replan({}, "Error: not found").value)
        self.assertTrue(self.rules.needs_replan({}, None).value)
        self.assertFalse(self.rules.needs_replan({}, {"ok": True}).value)
        self.assertEqual(self.rules.pick_target("Save", ["Cancel", "save", "Save as"]).value, 1)
        self.assertEqual(self.rules.pick_target("cancel", ["Cancel it", "Done"]).value, 0)
        self.assertIsNone(self.rules.pick_target("save", ["Save as", "Save copy"]).value)  # ambiguous: no guess
        self.assertIsNone(self.rules.pick_target("x", []).value)


class ModelTests(unittest.TestCase):
    def test_valid_answers_are_used(self):
        self.assertEqual(model("yes").addressed_to_agent("x").value, "yes")
        self.assertEqual(model(True).step_done("g", {}, "o").value, True)
        self.assertEqual(model(0.25).risk("t", {}).value, 0.25)
        self.assertEqual(model(1).pick_target("g", ["a", "b"]).value, 1)
        self.assertEqual(model(1).pick_target("g", ["a", "b"]).source, "model")

    def test_every_failure_is_the_conservative_answer(self):
        for bad in (model(raw="not json"), model(raw='{"answer": true, "extra": 1}'), model(raw="[]"),
                    model(error=OSError("refused")), model(delay=1.0, timeout=0.1)):
            self.assertEqual(bad.addressed_to_agent("x").value, "ask")
            self.assertEqual(bad.step_done("g", {}, "o").value, False)
            self.assertEqual(bad.risk("t", {}).value, 1.0)
            self.assertEqual(bad.needs_replan({}, "o").value, True)
            self.assertIsNone(bad.pick_target("g", ["a"]).value)
        self.assertEqual(model(error=OSError("x")).risk("t", {}).source, "failed_closed")

    def test_out_of_range_and_wrong_type_answers_fail_closed(self):
        self.assertEqual(model(2.0).risk("t", {}).value, 1.0)
        self.assertEqual(model(-0.1).risk("t", {}).source, "failed_closed")
        self.assertEqual(model("true").step_done("g", {}, "o").value, False)   # a string is not a boolean
        self.assertEqual(model(1).step_done("g", {}, "o").value, False)        # nor is 1
        self.assertEqual(model("maybe").addressed_to_agent("x").value, "ask")
        self.assertIsNone(model(5).pick_target("g", ["a", "b"]).value)
        self.assertIsNone(model(True).pick_target("g", ["a", "b"]).value)

    def test_the_timeout_is_a_hard_cap(self):
        start = time.monotonic()
        answer = model(delay=2.0, timeout=0.15).risk("t", {})
        self.assertLess(time.monotonic() - start, 1.0)
        self.assertEqual((answer.value, answer.reason), (1.0, "timeout"))

    def test_only_the_loopback_endpoint_is_used(self):
        self.assertTrue(decision.ENDPOINT.startswith("http://127.0.0.1:"))

    def test_combined_risk_never_below_the_rules(self):
        combined = decision.CombinedDecider(model(0.0))
        self.assertGreaterEqual(combined.risk("run_command", {"cmd": "delete everything"}).value, decision.HIGH_RISK)
        self.assertEqual(combined.risk("scroll_window", {}).value, 0.1)


class FlagTests(unittest.TestCase):
    def test_off_by_default_means_rules_and_no_signal(self):
        self.assertIsInstance(decision.get_decider({}), decision.RuleDecider)
        self.assertIsNone(decision.risk_signal("t", {}, "", settings={"decision_model": False}))
        self.assertIs(state.DEFAULTS["decision_model"], False)
        self.assertIs(state.DEFAULTS["stream_actions"], False)

    def test_a_broken_signal_fails_closed(self):
        with mock.patch.object(decision, "get_decider", side_effect=RuntimeError("boom")):
            self.assertEqual(decision.risk_signal("t", {}, "", settings={"decision_model": True}), 1.0)


class BrokerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name)
        for patch in (mock.patch.object(state, "ROOT", root), mock.patch.object(state, "SETTINGS", root / "s.json"),
                      mock.patch.object(state, "AUDIT", root / "audit.jsonl")):
            patch.start()
            self.addCleanup(patch.stop)
        from jarvis_core import storage

        storage._ready.clear()
        self.tools = [
            ToolDef("note", "n", lambda text: {"ok": True}, {"text": {"type": "string"}}, ("text",), "routine"),
            ToolDef("peek", "p", lambda text: {"ok": True}, {"text": {"type": "string"}}, ("text",), "read"),
            ToolDef("grantable", "g", lambda text: {"ok": True}, {"text": {"type": "string"}}, ("text",),
                    lambda a: Assessment("consequential", "Do it", grant="desktop_input")),
        ]

    def broker(self, signal, grants=()):
        state.save_settings({"decision_model": True, "grants": list(grants)})
        broker = Broker(self.tools, "dashboard", confirmer=lambda summary: self.asked.append(summary) or True,
                        mode="assistant")
        self.asked = []
        patch = mock.patch.object(decision, "risk_signal", return_value=signal)
        patch.start()
        self.addCleanup(patch.stop)
        return broker

    def test_a_high_signal_raises_routine_to_ask(self):
        broker = self.broker(0.95)
        self.assertTrue(broker.before_tool_call("note", {"text": "x"}))
        self.assertEqual(len(self.asked), 1)
        self.assertIn("risk check", self.asked[0])

    def test_a_low_signal_changes_nothing_and_never_lowers(self):
        broker = self.broker(0.0)
        self.assertTrue(broker.before_tool_call("note", {"text": "x"}))
        self.assertEqual(self.asked, [])
        self.assertTrue(broker.before_tool_call("grantable", {"text": "x"}))   # still asks: 0.0 does not lower it
        self.assertEqual(self.asked, ["Do it"])

    def test_a_high_signal_overrides_a_standing_grant(self):
        broker = self.broker(0.95, grants=["desktop_input"])
        self.assertTrue(broker.before_tool_call("grantable", {"text": "x"}))
        self.assertEqual(len(self.asked), 1)

    def test_read_only_tools_are_not_escalated(self):
        broker = self.broker(1.0)
        self.assertTrue(broker.before_tool_call("peek", {"text": "x"}))
        self.assertEqual(self.asked, [])

    def test_nobody_to_ask_means_denied_and_voice_cannot_approve(self):
        state.save_settings({"decision_model": True})
        with mock.patch.object(decision, "risk_signal", return_value=1.0):
            for channel in ("voice", "mcp", "unattended"):
                broker = Broker(self.tools, channel, mode="assistant")
                self.assertFalse(broker.before_tool_call("note", {"text": "x"}), channel)

    def test_with_the_flag_off_the_broker_is_unchanged(self):
        state.save_settings({"decision_model": False})
        broker = Broker(self.tools, "dashboard", confirmer=lambda s: self.fail("asked"), mode="assistant")
        self.assertTrue(broker.before_tool_call("note", {"text": "delete everything and format C:"}))


if __name__ == "__main__":
    unittest.main()
