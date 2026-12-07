"""The generated Help content index stays in step with the knowledge base."""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import gen_help_faq  # noqa: E402


class HelpDocsTests(unittest.TestCase):
    def test_faq_content_is_up_to_date(self):
        self.assertEqual(gen_help_faq.main(["--check"]), 0)

    def test_the_schema_doc_lists_every_registered_action(self):
        from jarvis_core import help_registry

        text = (ROOT / "docs" / "help" / "KB_SCHEMA.md").read_text(encoding="utf-8")
        for action in help_registry.ACTIONS:
            self.assertIn(action, text)


if __name__ == "__main__":
    unittest.main()
