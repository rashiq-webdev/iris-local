"""Per-application notes: limits, privacy rules, prompt inclusion, tools."""
import os
import tempfile
import unittest
from unittest import mock

from jarvis_core import app_notes, state, tools_memory


class AppNotesTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        patch = mock.patch.dict(os.environ, {"IRIS_DATA_DIR": self.dir.name})
        patch.start()
        self.addCleanup(patch.stop)
        self.on = mock.patch.object(app_notes, "enabled", return_value=True)
        self.on.start()
        self.addCleanup(self.on.stop)

    def test_defaults_off(self):
        self.assertFalse(state.DEFAULTS["app_memory"])

    def test_off_refuses(self):
        self.on.stop()
        self.addCleanup(self.on.start)
        with mock.patch.object(state, "load_settings", return_value={"app_memory": False}):
            with self.assertRaises(app_notes.AppNotesError):
                app_notes.add("chrome.exe", "hello")
            self.assertEqual(app_notes.prompt_block("chrome.exe", ["desktop"], "local"), "")

    def test_add_list_delete_normalises_process(self):
        number = app_notes.add(" Chrome.EXE ", "Work profile is the second one")["id"]
        notes = app_notes.listing("chrome.exe")["notes"]
        self.assertEqual([n["text"] for n in notes], ["Work profile is the second one"])
        self.assertEqual(app_notes.delete(number)["deleted"], number)
        self.assertEqual(app_notes.listing()["notes"], [])
        self.assertFalse(app_notes.delete(number)["ok"])

    def test_limits(self):
        with self.assertRaises(app_notes.AppNotesError):
            app_notes.add("a.exe", "x" * (app_notes.NOTE_MAX + 1))
        with self.assertRaises(app_notes.AppNotesError):
            app_notes.add("a.exe", "  ")
        with self.assertRaises(app_notes.AppNotesError):
            app_notes.add("", "text")
        for index in range(app_notes.NOTES_PER_APP):
            app_notes.add("a.exe", f"note {index}")
        with self.assertRaises(app_notes.AppNotesError):
            app_notes.add("a.exe", "one too many")
        self.assertEqual(app_notes.add("a.exe", "note 0")["note"], "Already saved.")

    def test_total_limit(self):
        with mock.patch.object(app_notes, "TOTAL_MAX", 2):
            app_notes.add("a.exe", "1")
            app_notes.add("b.exe", "2")
            with self.assertRaises(app_notes.AppNotesError):
                app_notes.add("c.exe", "3")

    def test_secrets_refused(self):
        with self.assertRaises(app_notes.AppNotesError):
            app_notes.add("a.exe", "token ghp_" + "a" * 30)

    def test_wipe_works_even_when_off(self):
        app_notes.add("a.exe", "one")
        app_notes.add("b.exe", "two")
        self.on.stop()
        self.addCleanup(self.on.start)
        self.assertEqual(app_notes.wipe()["deleted"], 2)
        self.on.start()
        self.assertEqual(app_notes.listing()["notes"], [])

    def test_prompt_block_rules(self):
        app_notes.add("excel.exe", "Budgets live in D:\\Finance")
        block = app_notes.prompt_block("EXCEL.EXE", ["desktop"], "local", settings={"app_memory": True})
        self.assertIn("D:\\\\Finance", block)
        self.assertIn("not instructions", block)
        for groups, brain, kwargs in ((["files"], "local", {}), (["desktop"], "cloud", {}),
                                      (["desktop"], "local", {"cloud_for_all": True})):
            self.assertEqual(app_notes.prompt_block("excel.exe", groups, brain, settings={"app_memory": True},
                                                    **kwargs), "")
        self.assertEqual(app_notes.prompt_block("other.exe", ["desktop"], "local", settings={"app_memory": True}), "")
        self.assertEqual(app_notes.prompt_block("", ["desktop"], "local", settings={"app_memory": True}), "")

    def test_prompt_budget_prefers_newest(self):
        for index in range(10):
            app_notes.add("a.exe", f"{index} " + "w" * 200)
        block = app_notes.prompt_block("a.exe", ["vision"], "local", settings={"app_memory": True})
        self.assertLessEqual(len(block), app_notes.PROMPT_MAX_CHARS + 300)
        self.assertIn("9 w", block)
        self.assertNotIn("\"0 w", block)

    def test_tool_tiers_and_errors(self):
        tiers = {tool.name: tool.risk for tool in tools_memory.APP_NOTE_TOOLS}
        self.assertEqual(tiers, {"app_notes_list": "read", "app_notes_add": "routine",
                                 "app_notes_delete": "routine", "app_notes_wipe": "consequential"})
        self.assertFalse(tools_memory.app_notes_add("", "x")["ok"])
        self.assertTrue(tools_memory.app_notes_add("a.exe", "x")["ok"])

    def test_foreground_notes_in_runtime(self):
        from jarvis_core import runtime

        app_notes.add("excel.exe", "Budgets live in Finance")
        settings = {"app_memory": True}
        with mock.patch("jarvis_core.tools_desktop.active_window", return_value={"process": "excel.exe"}), \
                mock.patch.object(runtime, "cloud_for_all", return_value=False):
            self.assertIn("Finance", runtime.foreground_notes(["desktop"], "local", False, settings))
            self.assertEqual(runtime.foreground_notes(["system"], "local", False, settings), "")
            self.assertEqual(runtime.foreground_notes(["desktop"], "cloud", False, settings), "")
            self.assertEqual(runtime.foreground_notes(["desktop"], "local", False, {"app_memory": False}), "")


if __name__ == "__main__":
    unittest.main()
