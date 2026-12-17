"""Instant click / double click / right click at the pointer and "type <text>" (jarvis_core/router.py)."""
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT))

from jarvis_core import router, state  # noqa: E402
from jarvis_core.tooling import Assessment, ToolDef  # noqa: E402


class MatchTests(unittest.TestCase):
    def setUp(self):
        patch = mock.patch.object(router, "_front_window", return_value="4242")
        patch.start()
        self.addCleanup(patch.stop)

    def test_clicks_at_the_pointer(self):
        cases = {"click": "click", "Click.": "click", "left click": "click", "double click": "double",
                 "double-click": "double", "right click": "right", "please right click": "right",
                 "Hey Iris, click here": "click", "click at the pointer": "click",
                 "double click on the mouse": "double", "can you right click now": "right"}
        for text, action in cases.items():
            self.assertEqual(router.match(text)[:2], ("pointer_click", {"action": action}), text)

    def test_clicks_that_name_a_target_go_to_the_model(self):
        for text in ("click the save button", "click on Chrome", "click and type hello", "click, then scroll down",
                     "triple click", "click send"):
            self.assertIsNone(router.match(text), text)

    def test_type_plain_and_quoted(self):
        self.assertEqual(router.match("type hello world")[:2], ("type_text", {"window": "4242", "text": "hello world"}))
        self.assertEqual(router.match("Hey Iris, type Hello World.")[:2],
                         ("type_text", {"window": "4242", "text": "Hello World"}))
        self.assertEqual(router.match('type "Dear Sam, thanks and see you"')[:2],
                         ("type_text", {"window": "4242", "text": "Dear Sam, thanks and see you"}))
        self.assertEqual(router.match("type 'it works'")[:2], ("type_text", {"window": "4242", "text": "it works"}))
        self.assertEqual(router.match("type \u201csmart quotes\u201d")[:2],
                         ("type_text", {"window": "4242", "text": "smart quotes"}))

    def test_task_like_sentences_are_refused(self):
        for text in ("type a message to Sam", "type up the report", "type it out", "type an email for me",
                     "type the meeting notes into the doc", "type hello and then press enter",
                     "type hello, then send it", "type", "type " + "x" * 80, "type to Sam that I am late",
                     "typewriter repair near me"):
            self.assertIsNone(router.match(text), text)

    def test_no_window_means_no_instant_type(self):
        with mock.patch.object(router, "_front_window", return_value=None):
            self.assertIsNone(router.match("type hello"))


class HandleTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name)
        for patch in (mock.patch.object(state, "ROOT", root), mock.patch.object(state, "SETTINGS", root / "s.json"),
                      mock.patch.object(state, "AUDIT", root / "audit.jsonl"),
                      mock.patch.object(router, "_front_window", return_value="4242")):
            patch.start()
            self.addCleanup(patch.stop)
        from jarvis_core import storage

        storage._ready.clear()
        self.clicks, self.typed = [], []
        self.tools = [
            ToolDef("pointer_click", "c", lambda action="click": self.clicks.append(action) or {"ok": True},
                    {"action": {"type": "string", "enum": ["click", "double", "right"]}}, (),
                    lambda args: Assessment("consequential", "Click at the pointer", grant="desktop_input")),
            ToolDef("type_text", "t", lambda window, text, submit=False: self.typed.append(text) or {"ok": True},
                    {"window": {"type": "string"}, "text": {"type": "string"}, "submit": {"type": "boolean"}},
                    ("window", "text"), lambda args: Assessment("consequential", "Type " + args["text"],
                                                                 grant="desktop_input")),
        ]

    def handle(self, text, channel="dashboard", **kwargs):
        return router.handle(text, channel, tools=self.tools, **kwargs)

    def test_a_click_asks_through_the_broker_and_runs_once_approved(self):
        asked = []
        reply = self.handle("double click", confirmer=lambda s: asked.append(s) or True)
        self.assertEqual(reply[0], "Clicked.")
        self.assertEqual((self.clicks, asked), (["double"], ["Click at the pointer"]))

    def test_a_declined_click_does_nothing(self):
        reply = self.handle("click", confirmer=lambda s: False)
        self.assertIn("declined", reply[0])
        self.assertEqual(self.clicks, [])

    def test_voice_cannot_approve_a_click_or_typing(self):
        self.assertIn("didn't do that", self.handle("click", channel="voice")[0])
        self.assertIn("didn't do that", self.handle("type hello", channel="voice")[0])
        self.assertEqual((self.clicks, self.typed), ([], []))

    def test_a_standing_grant_lets_both_run_without_asking(self):
        state.save_settings({"grants": ["desktop_input"]})
        self.assertEqual(self.handle("right click", channel="phone")[0], "Clicked.")
        self.assertEqual(self.handle('type "hi, there"', channel="phone")[0], "Typed.")
        self.assertEqual((self.clicks, self.typed), (["right"], ["hi, there"]))

    def test_emergency_stop_and_safe_mode_win(self):
        state.save_settings({"grants": ["desktop_input"]})
        state.pause()
        try:
            self.assertIn("paused", self.handle("click", channel="phone")[0])
        finally:
            state.resume()
        state.save_settings({"mode": "safe", "grants": ["desktop_input"]})
        self.assertIn("safe mode", self.handle("type hello", channel="phone")[0])
        self.assertEqual((self.clicks, self.typed), ([], []))

    def test_dry_run_types_nothing(self):
        reply = self.handle("type hello", dry_run=True, confirmer=lambda s: True)
        self.assertIn("Dry run", reply[0])
        self.assertEqual(self.typed, [])


if __name__ == "__main__":
    unittest.main()
