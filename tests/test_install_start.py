"""The last step of set-up (scripts/install.ps1, run from the script that ships): waiting for Iris to answer, and saying why it doesn't.

Before 2026-12-24 a PC that needed more than a minute for the first start got "did not answer on 127.0.0.1:8765. See voice-call.log
in the install folder", and pressing Set up again answered "already set up"."""
from pathlib import Path
import re
import socket
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SERVER = """import http.server, sys, time
time.sleep({delay})
class H(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200); self.send_header("Content-Type", "application/json"); self.end_headers(); self.wfile.write(b'{{"ok": true}}')
    def log_message(self, *a): pass
http.server.HTTPServer(("127.0.0.1", {port}), H).serve_forever()
"""


def block(name):
    text = (ROOT / "scripts/install.ps1").read_text(encoding="utf-8-sig")
    return re.search(rf"# <{name}>\n(.*?)# </{name}>", text, re.S)[1]


@unittest.skipUnless(sys.platform == "win32", "the Windows installer")
class StartTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory(ignore_cleanup_errors=True))).resolve()
        (self.root / "server").mkdir()
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            self.port = probe.getsockname()[1]

    def wait(self, code, seconds=30, gone=3, late=0):
        main = self.root / "server" / "voice_call_server.py"
        main.write_text(code, encoding="utf-8")
        script = self.root / "start.ps1"
        script.write_text("$ErrorActionPreference='Stop'; $Root=$args[0]; $server=Join-Path $Root 'server'\n"
                          f"$port={self.port}; $startSeconds={seconds}; $goneSeconds={gone}\nfunction Show-Progress {{ }}\n" + block("start")
                          + f"\n$item=@{{done=0}}\n$startedAt=Get-Date\n$p=Start-Process '{sys.executable}' -ArgumentList \"`\"$server\\voice_call_server.py`\"\" -NoNewWindow -PassThru"
                          " -RedirectStandardError (Join-Path $Root 'voice-call.log')\n"
                          f"Start-Sleep -Seconds {late}\n"
                          "try { Wait-Iris $item; 'READY' } catch { \"WHY: $($_.Exception.Message)\" } finally {"
                          " Get-IrisProcess | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue } }\n", encoding="utf-8")
        result = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", str(script), str(self.root)],
                                capture_output=True, text=True, timeout=90, creationflags=subprocess.CREATE_NO_WINDOW)
        self.assertEqual(result.stderr, "")
        return result.stdout.strip()

    def test_a_slow_first_start_is_waited_for(self):
        self.assertEqual(self.wait(SERVER.format(delay=6, port=self.port)), "READY")

    def test_a_server_that_stops_says_why_and_does_not_wait_minutes(self):
        said = self.wait("raise ModuleNotFoundError('No module named x')", seconds=60)
        self.assertIn("Iris stopped while it was starting (ModuleNotFoundError: No module named x)", said)
        self.assertNotIn("127.0.0.1", said)

    def test_a_server_that_stopped_before_the_wait_began_still_says_why(self):
        said = self.wait("raise ModuleNotFoundError('No module named x')", gone=1, late=3)
        self.assertIn("(ModuleNotFoundError: No module named x)", said)

    def test_another_program_on_the_port_is_named(self):
        with socket.socket() as other:
            other.bind(("127.0.0.1", self.port))
            other.listen()
            said = self.wait("raise SystemExit(1)", gone=1)
        self.assertIn("another program (python", said)


@unittest.skipUnless(sys.platform == "win32", "the Windows installer")
class PythonRemovedTests(unittest.TestCase):
    def test_an_environment_whose_python_was_removed_is_repaired(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory(ignore_cleanup_errors=True)))
        base = Path(sys.base_prefix) / "python.exe"
        subprocess.run([base, "-m", "venv", "--without-pip", folder / "venv"], check=True, creationflags=subprocess.CREATE_NO_WINDOW)
        kept = folder / "venv/Lib/site-packages/kept.py"
        kept.write_text("word = 'kept'", encoding="utf-8")
        config = folder / "venv/pyvenv.cfg"
        config.write_text(re.sub(r"(?m)^(home|executable|command) = .*$", r"\1 = C:\\gone\\python.exe", config.read_text()).replace(
            "home = C:\\gone\\python.exe", "home = C:\\gone"), encoding="utf-8")
        script = folder / "repair.ps1"
        native = re.search(r"^function Invoke-Native.*?^}\n", (ROOT / "scripts/install.ps1").read_text(encoding="utf-8-sig"), re.M | re.S)[0]
        script.write_text("$ErrorActionPreference='Stop'; $venv=$args[0]; $Python=$args[1]; $venvPython=Join-Path $venv 'Scripts\\python.exe'\n"
                          "function Step($t) { \"== $t\" }\n" + native + block("venv-repair") + "\n& $venvPython -c 'import kept; print(kept.word)'",
                          encoding="utf-8")
        result = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", str(script),
                                 str(folder / "venv"), str(base)], capture_output=True, text=True, timeout=90, creationflags=subprocess.CREATE_NO_WINDOW)
        self.assertEqual((result.stdout.split("\n")[-2].strip(), "Repairing" in result.stdout), ("kept", True), result.stdout + result.stderr)


if __name__ == "__main__":
    unittest.main()
