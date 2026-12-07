"""The knowledge base ships with the server payload and the public export."""
import fnmatch
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import export_public_repo  # noqa: E402
import stage_payload  # noqa: E402


class HelpKnowledgeBaseShippingTests(unittest.TestCase):
    def test_the_kb_files_are_in_the_staged_payload(self):
        files = [path.relative_to(ROOT).as_posix() for path in (ROOT / "help" / "kb").glob("*.json")]
        self.assertGreaterEqual(len(files), 5)
        self.assertEqual(sorted(stage_payload.selected(files)), sorted(files))
        self.assertIn("help/kb/manifest.json", stage_payload.selected(files))

    def test_the_help_modules_are_staged_by_the_existing_pattern(self):
        modules = [f"jarvis_core/{name}.py" for name in ("help_kb", "help_search", "help_registry", "help_troubleshoot",
                                                          "help_diagnostics", "help_errors", "help_brand")]
        self.assertEqual(stage_payload.selected(modules), modules)

    def test_nested_or_other_help_files_are_not_staged(self):
        self.assertEqual(stage_payload.selected(["help/kb/sub/x.json", "help/notes.md", "docs/help/KB_SCHEMA.md"]), [])

    def test_the_public_export_keeps_the_kb_and_docs(self):
        for path in ("help/kb/manifest.json", "help/kb/voice.json", "docs/help/KB_SCHEMA.md", "docs/help/FAQ_CONTENT.md",
                     "jarvis_core/help_kb.py"):
            self.assertFalse(any(fnmatch.fnmatchcase(path, pattern) for pattern in export_public_repo.PRIVATE), path)


if __name__ == "__main__":
    unittest.main()
