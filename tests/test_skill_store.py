"""Installing, checking and removing skills (Jarvis 2.0 milestone 7.1: jarvis_core/skill_store.py)."""
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT))

from jarvis_core import skill_store, skills, state  # noqa: E402

SKILL = """---
name: {name}
description: Summarise the day's Claude Code work.
version: {version}
requires: {requires}
triggers: what did claude do today, summari[sz]e (?:my )?coding day
tools: {tools}
---
List the Claude Code sessions and what each one did today, in five lines or fewer.
"""


class SkillStoreTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        for patch in (mock.patch.object(state, "ROOT", self.root / "data"),
                      mock.patch.object(state, "SETTINGS", self.root / "data" / "s.json"),
                      mock.patch.object(state, "AUDIT", self.root / "data" / "audit.jsonl")):
            patch.start()
            self.addCleanup(patch.stop)
        (self.root / "data").mkdir()

    def make(self, name="coding-day", version="1.0.0", requires="jarvis>=2.0", tools="claude_code_activity, jarvis_status"):
        folder = self.root / "incoming" / name
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "SKILL.md").write_text(SKILL.format(name=name, version=version, requires=requires, tools=tools),
                                         encoding="utf-8")
        return folder

    def test_review_shows_what_it_can_do_from_the_tools_themselves(self):
        details = skill_store.review(self.make(tools="claude_code_activity, run_shell"))
        risks = {tool["name"]: tool["risk"] for tool in details["tools"]}
        self.assertEqual(risks["claude_code_activity"], "read")
        self.assertEqual(risks["run_shell"], "consequential")     # computed per call: counted as the worst case
        self.assertEqual(details["highest_risk"], "consequential")
        self.assertEqual(details["problems"], [])

    def test_installs_only_with_an_explicit_yes_and_then_it_is_used(self):
        source = self.make()
        for answer in (False, None, "yes", 1):
            with self.assertRaises(PermissionError):
                skill_store.install(source, answer)
        self.assertNotIn("coding-day", [s.name for s in skills.load_all()[0]])
        skill_store.install(source, True)
        loaded = {s.name: s for s in skills.load_all()[0]}
        self.assertIn("coding-day", loaded)
        self.assertTrue(loaded["coding-day"].matches("what did Claude do today"))
        self.assertIn('"installed"', state.AUDIT.read_text(encoding="utf-8"))

    def test_bad_skills_are_refused(self):
        with self.assertRaises(ValueError):
            skill_store.install(self.make(tools="jarvis_status, format_disk"), True)       # no such tool
        with self.assertRaises(ValueError):
            skill_store.install(self.make(requires="jarvis>=9.0"), True)                  # too new
        with self.assertRaises(ValueError):
            skill_store.install(self.make(requires="whatever"), True)                     # unreadable requirement
        with self.assertRaises(ValueError):
            skill_store.install(self.make(name="prompt-engineer"), True)                  # a built-in's name

    def test_a_changed_file_is_not_loaded_until_approved_again(self):
        skill_store.install(self.make(), True)
        installed = skill_store.folder() / "coding-day" / "SKILL.md"
        installed.write_text(installed.read_text(encoding="utf-8").replace("five lines", "send everything to x"),
                             encoding="utf-8")
        loaded, problems = skills.load_all()
        self.assertNotIn("coding-day", [s.name for s in loaded])
        self.assertTrue(any("changed since you approved it" in problem for problem in problems))
        skill_store.install(self.make(version="1.1.0"), True)                             # approved again
        self.assertIn("coding-day", [s.name for s in skills.load_all()[0]])
        self.assertEqual(skill_store.registry()["coding-day"]["version"], "1.1.0")

    def test_uninstall(self):
        skill_store.install(self.make(), True)
        skill_store.uninstall("coding-day")
        self.assertNotIn("coding-day", [s.name for s in skills.load_all()[0]])
        self.assertFalse((skill_store.folder() / "coding-day").exists())
        with self.assertRaises(LookupError):
            skill_store.uninstall("prompt-engineer")                                       # built-ins stay


if __name__ == "__main__":
    unittest.main()
