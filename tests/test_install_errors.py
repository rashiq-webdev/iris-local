"""Set-up on a PC without the py launcher, and the reason the app is given when set-up stops.

Reported 2026-12-24: the app showed "The term 'py' is not recognized", which had not stopped anything."""
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(sys.platform == "win32", "the Windows installer")
class SetupErrorTests(unittest.TestCase):
    def run_lines(self, after):
        """The installer's own lines, from the script that ships, on a PATH without py.exe (it lives in C:\\Windows)."""
        text = (ROOT / "scripts/install.ps1").read_text(encoding="utf-8-sig")
        trap = re.search(r"^trap \{\n.*?^\}\n", text, re.M | re.S)[0]
        find = re.search(r"# <find-python>\n(.*?)# </find-python>", text, re.S)[1]
        folder = Path(self.enterContext(tempfile.TemporaryDirectory(ignore_cleanup_errors=True)))
        script = folder / "find.ps1"
        script.write_text("$ErrorActionPreference='Stop'\n" + trap + "\n$Python=''; $DownloadPython=$false\nfunction Step($t) { $t }\n"
                          + find + "\n" + after, encoding="utf-8")
        system = Path(os.environ["SystemRoot"]) / "System32"
        env = {**os.environ, "PATH": f"{system};{system / 'WindowsPowerShell/v1.0'}"}
        return subprocess.run([str(system / "WindowsPowerShell/v1.0/powershell.exe"), "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
                               "-File", str(script)], capture_output=True, text=True, timeout=60, env=env, creationflags=subprocess.CREATE_NO_WINDOW)

    def test_a_pc_without_py_goes_on_quietly(self):
        result = self.run_lines("\"python=[$Python]\"")
        self.assertEqual((result.returncode, result.stdout.strip(), result.stderr.strip()), (0, "python=[]", ""))

    def test_the_reason_it_stopped_is_marked_for_the_app(self):
        result = self.run_lines("throw 'the real reason'")
        self.assertEqual((result.returncode, result.stderr.strip()), (1, "SETUP FAILED: the real reason"))

    def find_python(self, local, path=""):
        system = Path(os.environ["SystemRoot"]) / "System32"
        line = f"$ErrorActionPreference='Stop'; . '{ROOT / 'scripts/find-python.ps1'}'; Find-Python311"
        env = {**os.environ, "LOCALAPPDATA": str(local), "PATH": f"{path};{system};{system / 'WindowsPowerShell/v1.0'}"}
        return subprocess.run([str(system / "WindowsPowerShell/v1.0/powershell.exe"), "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
                               "-Command", line], capture_output=True, text=True, timeout=60, env=env, creationflags=subprocess.CREATE_NO_WINDOW)

    def test_the_other_scripts_look_for_python_instead_of_assuming_py(self):
        with tempfile.TemporaryDirectory() as folder:
            none = self.find_python(folder)
            self.assertNotEqual(none.returncode, 0)
            self.assertIn("open Iris and press Set up", " ".join(none.stderr.split()))
            self.assertNotIn("not recognized", none.stderr)
            own = Path(folder, "OpenJarvisLocal/venv/Scripts/python.exe")
            own.parent.mkdir(parents=True)
            own.write_bytes(b"")
            self.assertEqual(Path(self.find_python(folder).stdout.strip()), own)
        for script in (ROOT / "scripts").glob("*.ps1"):
            if script.name in ("find-python.ps1", "install.ps1"):      # both look first (tested here)
                continue
            code = "\n".join(line.split("#")[0] for line in script.read_text(encoding="utf-8-sig").splitlines())
            self.assertIsNone(re.search(r"(?m)(?:^|[&(;{=]\s*)\s*py(?:\.exe)? -3", code), script.name)


if __name__ == "__main__":
    unittest.main()
