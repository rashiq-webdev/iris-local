"""The Android in-app Help is checked against the Python Help engine through a generated fixture."""
import importlib.util
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "gen_android_help_fixtures.py"


def _load():
    spec = importlib.util.spec_from_file_location("gen_android_help_fixtures", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class AndroidHelpFixtureTests(unittest.TestCase):
    def test_the_fixture_is_up_to_date_with_the_knowledge_base_and_the_engine(self):
        gen = _load()
        current = gen.OUT.read_text(encoding="utf-8")
        self.assertEqual(current, gen.build(),
                         "run: python scripts/gen_android_help_fixtures.py (the KB, search or flows changed)")

    def test_the_phone_flows_are_the_ones_whose_article_is_not_windows_only(self):
        from jarvis_core import help_kb, help_troubleshoot
        kb = help_kb.load_kb()
        gen = _load()
        expected = [f.id for f in help_troubleshoot.FLOWS.values() if kb.get(f.article_id).platform != "windows"]
        self.assertEqual(gen.phone_flows(kb), expected)
        self.assertEqual(len(expected), 12)

    def test_the_kb_is_not_copied_under_the_android_sources(self):
        self.assertFalse((ROOT / "android" / "app" / "src" / "main" / "assets" / "help").exists())


if __name__ == "__main__":
    unittest.main()
