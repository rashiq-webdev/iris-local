"""install.ps1 replaces the server folder even while a program Iris started (Ollama, adb) has it as its working folder.

Found on a clean VM (2026-12-24): after the first local AI answer every update stopped with "being used by another process"."""
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
MAIN = "voice_call_server.py"


def swap_code():
    """The installer's own lines, from the script that ships."""
    text = (ROOT / "scripts/install.ps1").read_text(encoding="utf-8-sig")
    return "\n".join(re.search(rf"# <{name}>\n(.*?)# </{name}>", text, re.S)[1] for name in ("move-code", "swap"))


@unittest.skipUnless(sys.platform == "win32", "the Windows installer")
class SwapTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory(ignore_cleanup_errors=True)))
        for folder, word in (("server", "old"), ("server.new", "new")):
            (self.root / folder / "jarvis_core").mkdir(parents=True)
            (self.root / folder / MAIN).write_text(word)
            (self.root / folder / "jarvis_core" / "a.py").write_text(word)
        (self.root / "server" / "gone.py").write_text("old")

    def hold(self):
        child = subprocess.Popen([sys.executable, "-c", "input()"], cwd=self.root / "server", stdin=subprocess.PIPE)
        self.addCleanup(child.wait)
        self.addCleanup(child.communicate, b"\n")

    def swap(self, before=""):
        script = self.root / "swap.ps1"
        script.write_text("$ErrorActionPreference='Stop'; $server=$args[0]; $next=\"$server.new\"; $old=\"$server.old\"; $renameTries=1\n"
                          "function Restart-OldServer { Write-Output 'RESTARTED' }\n" + before + "\n" + swap_code(), encoding="utf-8")
        return subprocess.run(["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script), str(self.root / "server")],
                              capture_output=True, text=True, timeout=60, creationflags=subprocess.CREATE_NO_WINDOW)

    def words(self):
        server = self.root / "server"
        return (server / MAIN).read_text(), (server / "jarvis_core/a.py").read_text(), (server / "gone.py").exists()

    def test_a_free_folder(self):
        result = self.swap()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.words(), ("new", "new", False))
        self.assertFalse((self.root / "server.old").exists())

    def test_a_folder_held_by_a_running_program(self):
        self.hold()
        result = self.swap()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.words(), ("new", "new", False))

    def test_a_failure_puts_the_old_version_back(self):
        for held in (False, True):
            with self.subTest(held=held):
                if held:
                    self.hold()
                with open(self.root / "server.new" / "jarvis_core" / "a.py"):  # an open file cannot be moved
                    result = self.swap()
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("the previous one was kept", result.stderr.replace("\n", ""))
                self.assertIn("RESTARTED", result.stdout)
                self.assertEqual(self.words(), ("old", "old", True))

    def test_an_interrupted_swap_is_repaired_first(self):
        text = (ROOT / "scripts/install.ps1").read_text(encoding="utf-8-sig")
        repair = re.search(r"# <repair>\n(.*?)# </repair>", text, re.S)[1]
        old = self.root / "server.old"
        old.mkdir()
        (self.root / "server" / MAIN).rename(old / MAIN)
        move = re.search(r"# <move-code>\n(.*?)# </move-code>", text, re.S)[1]
        with mock.patch.object(sys.modules[__name__], "swap_code", return_value=move + repair):
            result = self.swap()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.words(), ("old", "old", True))


class OllamaFolderTests(unittest.TestCase):
    def test_ollama_does_not_sit_in_the_program_folder(self):
        import ollama_runtime
        with mock.patch.object(ollama_runtime, "command", return_value=["ollama", "serve"]), \
             mock.patch.object(ollama_runtime, "listening", side_effect=[False, True]), \
             mock.patch.object(ollama_runtime.subprocess, "Popen") as popen:
            ollama_runtime.ensure_running()
        folder = Path(popen.call_args.kwargs["cwd"])
        self.assertTrue(folder.is_dir())
        self.assertFalse(folder.is_relative_to(ROOT), folder)


if __name__ == "__main__":
    unittest.main()
