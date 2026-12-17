"""Dry run: every check runs, nothing that acts is executed, nobody is asked."""
from pathlib import Path
import json
import sys
import tempfile
import unittest
from unittest import mock

PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT))

from jarvis_core import router, state  # noqa: E402
from jarvis_core.broker import Broker, DRY_RUN_PREFIX, split_dry_run  # noqa: E402
from jarvis_core.tooling import Assessment, ToolDef, to_openjarvis  # noqa: E402


class SplitTests(unittest.TestCase):
    def test_the_words_are_recognised_and_removed(self):
        for text, rest in (("dry run: close the tab", "close the tab"), ("Dry-run mode, open Spotify", "open Spotify"),
                           ("hey iris dry run lock the PC", "lock the PC"), ("DRY RUN - mute", "mute"),
                           ("iris, dryrun: volume up", "volume up")):
            self.assertEqual(split_dry_run(text), (rest, True), text)

    def test_other_requests_are_untouched(self):
        for text in ("open Spotify", "what is a dry run", "run dry", "the dry run failed yesterday", "", "dry run"):
            self.assertEqual(split_dry_run(text), (text, False), text)


class DryRunTests(unittest.TestCase):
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
        self.ran = []
        self.tools = [
            ToolDef("peek", "p", lambda: self.ran.append("peek") or {"ok": True, "seen": 3}, risk="read"),
            ToolDef("tap", "t", lambda: self.ran.append("tap") or {"ok": True},
                    risk=lambda args: Assessment("routine", "Click the Search button")),
            ToolDef("send", "s", lambda: self.ran.append("send") or {"ok": True},
                    risk=lambda args: Assessment("consequential", "Send the email to Ana")),
        ]
        self.asked = []

    def broker(self, **kwargs):
        kwargs.setdefault("confirmer", lambda summary: self.asked.append(summary) or True)
        return Broker(self.tools, "dashboard", **kwargs)

    def call(self, broker, name, **args):
        tool = next(tool for tool in self.tools if tool.name == name)
        if not broker.before_tool_call(name, args):
            return None
        return to_openjarvis(tool, broker).execute(**args)

    def test_off_by_default_and_runs_for_real(self):
        broker = self.broker()
        self.assertFalse(broker.dry_run)
        self.assertEqual(self.call(broker, "tap").content, '{"ok": true}')
        self.assertEqual(self.ran, ["tap"])

    def test_a_routine_action_is_described_not_done(self):
        result = self.call(self.broker(dry_run=True), "tap")
        self.assertTrue(result.success)
        self.assertEqual(result.content, DRY_RUN_PREFIX + "would click the Search button")
        self.assertEqual(self.ran, [])

    def test_a_consequential_action_is_not_asked_and_not_done(self):
        result = self.call(self.broker(dry_run=True), "send")
        self.assertIn("would send the email to Ana (you would be asked first)", result.content)
        self.assertEqual(self.asked, [])
        self.assertEqual(self.ran, [])

    def test_read_only_tools_still_run_so_a_plan_can_see_the_screen(self):
        result = self.call(self.broker(dry_run=True), "peek")
        self.assertIn("seen", result.content)
        self.assertNotIn(DRY_RUN_PREFIX, result.content)
        self.assertEqual(self.ran, ["peek"])

    def test_the_rules_still_refuse(self):
        state.save_settings({"mode": "safe"})
        self.assertIsNone(self.call(Broker(self.tools, "dashboard", dry_run=True, mode="safe",
                                           confirmer=lambda s: True), "tap"))
        state.save_settings({"mode": "assistant"})
        state.pause()
        try:
            self.assertIsNone(self.call(self.broker(dry_run=True), "tap"))
        finally:
            state.resume()
        self.assertEqual(self.ran, [])

    def test_unattended_requests_are_still_read_only(self):
        broker = Broker(self.tools, "unattended", dry_run=True, mode="assistant")
        self.assertIsNone(self.call(broker, "send"))

    def test_a_stopped_request_is_still_stopped(self):
        token = state.start_request("dashboard")
        token.cancel()
        try:
            self.assertIsNone(self.call(self.broker(dry_run=True, cancel=token), "tap"))
        finally:
            state.finish_request(token)

    def test_the_setting_turns_it_on_for_every_request_and_the_argument_overrides_it(self):
        state.save_settings({"dry_run": True})
        self.assertTrue(self.broker().dry_run)
        self.assertFalse(self.broker(dry_run=False).dry_run)
        state.save_settings({"dry_run": False})
        self.assertFalse(self.broker().dry_run)

    def test_it_is_written_to_the_audit_log(self):
        self.call(self.broker(dry_run=True), "send")
        log = state.AUDIT.read_text(encoding="utf-8")
        self.assertIn('"dry_run"', log)
        self.assertIn('would_ask\\": true', log)

    def test_a_second_identical_call_is_described_again(self):
        broker = self.broker(dry_run=True)
        self.assertIn("would click", self.call(broker, "tap").content)
        self.assertIn("would click", self.call(broker, "tap").content)


class RouterDryRunTests(unittest.TestCase):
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
        self.pressed = []
        self.tools = [ToolDef("media_key", "m", lambda key, times=1: self.pressed.append(key) or {"ok": True},
                              {"key": {"type": "string"}, "times": {"type": "integer"}}, ("key",),
                              risk=lambda args: Assessment("routine", f"Press the {args['key']} key"))]

    def test_a_fast_command_says_what_it_would_do(self):
        reply, trace = router.handle("volume up", "phone", tools=self.tools, dry_run=True)
        self.assertEqual(reply, DRY_RUN_PREFIX + "would press the volume_up key")
        self.assertEqual(self.pressed, [])
        self.assertTrue(trace[0]["success"])

    def test_without_dry_run_it_still_acts(self):
        reply, _ = router.handle("volume up", "phone", tools=self.tools, dry_run=False)
        self.assertEqual(reply, "Volume up.")
        self.assertEqual(self.pressed, ["volume_up"])


if __name__ == "__main__":
    unittest.main()


class EmptyModelAnswerTests(unittest.TestCase):
    """A dry run whose model says nothing still answers, from the steps the broker recorded."""

    def trace(self, *texts):
        return [{"name": "t", "success": True, "content": text} for text in texts]

    def test_one_step(self):
        from jarvis_core.broker import dry_run_summary
        self.assertEqual(dry_run_summary(self.trace(DRY_RUN_PREFIX + "would open Notepad")),
                         DRY_RUN_PREFIX + "would open Notepad")

    def test_several_steps_are_numbered_in_order(self):
        from jarvis_core.broker import dry_run_summary
        text = dry_run_summary(self.trace(DRY_RUN_PREFIX + "would open Notepad", "a read result",
                                          DRY_RUN_PREFIX + "would type hello"))
        self.assertIn("1. would open Notepad", text)
        self.assertIn("2. would type hello", text)
        self.assertTrue(text.startswith("Dry run, nothing was done"))
        self.assertNotIn("a read result", text)

    def test_nothing_recorded_gives_nothing(self):
        from jarvis_core.broker import dry_run_summary
        self.assertEqual(dry_run_summary(self.trace("plain text")), "")
        self.assertEqual(dry_run_summary(None), "")

    def test_request_with_blank_model_answer_reports_the_steps(self):
        import assistant
        steps = [mock.Mock(tool_name="open_app", success=True, content=DRY_RUN_PREFIX + "would open Notepad"),
                 mock.Mock(tool_name="type_text", success=True, content=DRY_RUN_PREFIX + "would type hello")]
        result = mock.Mock(content="", tool_results=steps, turns=2)
        agent = mock.Mock(jarvis_brain={"brain": "local", "model": "m", "label": "m", "provider": "x"},
                          jarvis_input="x", _max_turns=12)
        agent.run.return_value = result
        broker = mock.Mock(dry_run=True, tainted=set())
        with mock.patch.object(assistant.runtime, "build", return_value=(agent, object(), broker, [])), \
                mock.patch.object(assistant.models, "release_engine"), \
                mock.patch.object(router, "handle", return_value=None), \
                mock.patch.object(assistant.state, "audit"):
            reply, trace, _ = assistant._run_request("dry run: open Notepad and type hello", "m", "json",
                                                  cancel=state.CancelToken(), context="x")
        self.assertIn("1. would open Notepad", reply)
        self.assertIn("2. would type hello", reply)
        agent.run.assert_called_once()  # no retry round for the blank answer


class WindowNameTests(unittest.TestCase):
    def test_scroll_summary_names_the_window_not_its_number(self):
        from jarvis_core import tools_desktop
        with mock.patch.object(tools_desktop, "_target_process", return_value=(263710, "chrome")), \
                mock.patch.object(tools_desktop, "_title", return_value="Inbox - Mail"):
            assessment = tools_desktop._routine_unprotected({"window": "263710"})
        self.assertIn("Inbox - Mail", assessment.summary)
        self.assertNotIn("263710", assessment.summary)

    def test_unknown_window_keeps_the_given_text(self):
        from jarvis_core import tools_desktop
        with mock.patch.object(tools_desktop, "_target_process", side_effect=LookupError("gone")):
            assessment = tools_desktop._routine_unprotected({"window": "263710"})
        self.assertIn("263710", assessment.summary)
