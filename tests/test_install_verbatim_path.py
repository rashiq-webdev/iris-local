"""Tauri hands the installer a verbatim path (\\\\?\\C:\\...); Windows PowerShell 5.1's Join-Path fails on it with
'the value of argument "drive" is null'. Windows only: runs the real powershell.exe."""
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class VerbatimPathTests(unittest.TestCase):
    def test_installer_source_is_normalised_before_join_path(self):
        text = (ROOT / "scripts" / "install.ps1").read_text(encoding="utf-8")
        normalise = text.index("[?]")
        self.assertLess(normalise, text.index("$payload = Join-Path $Source"))
        self.assertIn("UNC", text[normalise - 80:normalise + 120])

    def test_rust_launcher_strips_the_prefix(self):
        text = (ROOT / "desktop" / "src-tauri" / "src" / "setup.rs").read_text(encoding="utf-8")
        self.assertIn("plain_path(app.path().resource_dir()", text)

    @unittest.skipUnless(sys.platform == "win32", "needs Windows PowerShell")
    def test_powershell_normalisation_gives_a_joinable_path(self):
        script = (ROOT / "scripts" / "install.ps1").read_text(encoding="utf-8")
        line = next(l for l in script.splitlines() if l.startswith("if ($Source -like"))
        with tempfile.TemporaryDirectory() as folder:
            code = f"$Source = '\\\\?\\{folder}'\n{line}\nJoin-Path $Source 'x'"
            run = subprocess.run(["powershell.exe", "-NoProfile", "-Command", code], capture_output=True, text=True)
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(run.stdout.strip(), str(Path(folder) / "x"))


if __name__ == "__main__":
    unittest.main()
