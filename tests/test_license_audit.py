"""scripts/license_audit.py renders a deterministic, path-free report that flags what it should, from a fixture repo."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import license_audit  # noqa: E402


class AuditTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)

        def write(relative, text):
            path = self.root / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")

        write("requirements.lock", "phonemizer==3.6.0\nflask==3.0\n")
        write("native/Cargo.toml", "[workspace]\n")
        write("native/Cargo.lock", '[[package]]\nname = "x"\nversion = "1"\nsource = "registry+y"\n')
        write("desktop/package-lock.json", json.dumps({"packages": {
            "node_modules/lightningcss": {"version": "1", "license": "MPL-2.0", "dev": True},
            "node_modules/lightningcss-win32-x64-msvc": {"version": "1", "license": "MPL-2.0", "dev": True},
            "node_modules/react": {"version": "19", "license": "MIT"}}}))
        write("config/model_catalog.json", json.dumps({"models": [
            {"name": "Q Coder", "license": {"name": "Qwen Research License", "commercial": False}}]}))

    def render(self):
        return license_audit.render(self.root, None, None, None, use_cargo_metadata=False)

    def test_flags_and_sections(self):
        text, components, _f = self.render()
        self.assertIn("## Flagged components", text)
        self.assertIn("### Non-commercial", text)
        self.assertIn("| model | Q Coder | Qwen Research License (non-commercial) |", text)
        self.assertIn("Rust video worker does not use FFmpeg", text)
        self.assertIn("lightningcss", text)
        weak = text.split("### Weak copyleft")[1].split(chr(10) + "## ")[0]
        self.assertNotIn("needs review", weak)  # lightningcss and its platform packages share one position
        by_name = {c["name"]: c["category"] for c in components}
        self.assertEqual(by_name["react"], "permissive")
        self.assertEqual(by_name["x"], "unknown")  # no licence read -> unknown, not guessed

    def test_deterministic_and_path_free(self):
        first = self.render()[0]
        self.assertEqual(first, self.render()[0])
        for needle in (str(self.root), self.root.as_posix(), "AppData", "Users\\"):
            self.assertNotIn(needle, first)

    def test_no_python_means_python_licences_unread_and_says_so(self):
        text = self.render()[0]
        self.assertIn("No interpreter was given", text)


if __name__ == "__main__":
    unittest.main()
