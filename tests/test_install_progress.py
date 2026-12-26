"""Set-up's percentage, side-by-side downloads and the pip fallback (scripts/install.ps1), run from the script that ships."""
import http.server
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import threading
import unittest

ROOT = Path(__file__).resolve().parents[1]
BODY = bytes(range(250)) * 12_000


class Files(http.server.BaseHTTPRequestHandler):
    fails = {}
    cuts = {}     # path -> how many more times the connection drops part of the way
    asked = []    # (path, Range)
    tag = '"one"'

    def do_GET(self):
        self.asked.append((self.path, self.headers.get("Range")))
        if self.path == "/never" or self.fails.get(self.path, 0) > 0:
            self.fails[self.path] = self.fails.get(self.path, 0) - 1
            self.send_error(503)
            return
        start = 0
        if self.headers.get("Range") and self.headers.get("If-Range") == self.tag:
            start = int(self.headers["Range"].removeprefix("bytes=").rstrip("-"))
        body = BODY[start:]
        self.send_response(206 if start else 200)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("ETag", self.tag)
        self.end_headers()
        if self.cuts.get(self.path, 0) > 0:
            self.cuts[self.path] -= 1
            self.wfile.write(body[:700_000])
            self.close_connection = True
            return
        self.wfile.write(body)

    def log_message(self, *args):
        pass


@unittest.skipUnless(sys.platform == "win32", "the Windows installer")
class SetupProgressTests(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory(ignore_cleanup_errors=True)))
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Files)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        Files.fails, Files.cuts, Files.asked, Files.tag = {}, {}, [], '"one"'
        self.url = f"http://127.0.0.1:{server.server_port}"

    def run_lines(self, body):
        text = (ROOT / "scripts/install.ps1").read_text(encoding="utf-8-sig")
        blocks = "\n".join(re.search(rf"# <{name}>\n(.*?)# </{name}>", text, re.S)[1] for name in ("progress", "downloads", "packages"))
        trap = re.search(r"^trap \{\n.*?^\}\n", text, re.M | re.S)[0]
        script = self.folder / "run.ps1"
        script.write_text("$ErrorActionPreference='Stop'\n" + trap + "function Step($t) { \"== $t\" }\n"
                          f"$cache='{self.folder}'; $venvPython='{sys.executable}'; $retrySeconds=@(0,0,0)\n" + blocks + body, encoding="utf-8")
        env = {**os.environ, "PSModulePath": ""}
        result = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", str(script)],
                                capture_output=True, text=True, timeout=60, env=env, creationflags=subprocess.CREATE_NO_WINDOW)
        result.percents = [int(line.split()[1]) for line in result.stdout.splitlines() if line.startswith("@@ ")]
        return result

    def test_downloads_run_together_and_the_percentage_only_rises(self):
        Files.fails["/a"] = 1  # one passing hiccup is retried
        result = self.run_lines(f"""
$a = Add-Work 'iris' 10; $b = Add-Work 'ai' 30; $c = Add-Work 'start' 1
$one = Start-Download $a '{self.url}/a' "$cache\\a.bin" 3MB
$two = Start-Download $b '{self.url}/b' "$cache\\b.bin" 3MB
Wait-Download $one 'A'; Wait-Download $two 'B'
$a.done = 0.1; Show-Progress
Complete-Work $a; Complete-Work $c
Show-Progress -Finished""")
        self.assertEqual((result.returncode, result.stderr), (0, ""))
        self.assertEqual(((self.folder / "a.bin").read_bytes(), (self.folder / "b.bin").read_bytes()), (BODY, BODY))
        self.assertEqual(result.percents, sorted(result.percents))
        self.assertEqual((result.percents[-1], result.percents.count(100)), (100, 1))
        self.assertEqual(result.stdout.splitlines()[-1], "@@ 100 iris=100 ai=100 start=100")

    def test_no_internet_says_so_and_leaves_no_half_files(self):
        result = self.run_lines(f"""
$a = Add-Work 'iris' 10
Wait-Download (Start-Download $a '{self.url}/never' "$cache\\a.bin" 3MB) 'Python'""")
        self.assertEqual(result.returncode, 1)
        self.assertIn("SETUP FAILED: Python couldn't be downloaded. Check your internet connection", result.stderr)
        self.assertEqual(list(self.folder.glob("a.bin*")), [])

    def test_a_dropped_connection_carries_on_from_where_it_was(self):
        Files.cuts["/a"] = 4  # more drops than there are tries: each one brought something, so it goes on
        result = self.run_lines(f"""
$a = Add-Work 'iris' 10
Wait-Download (Start-Download $a '{self.url}/a' "$cache\\a.bin" 3MB) 'Ollama'""")
        self.assertEqual((result.returncode, result.stderr), (0, ""))
        self.assertEqual((self.folder / "a.bin").read_bytes(), BODY)
        self.assertEqual([wanted for _, wanted in Files.asked], [None, "bytes=700000-", "bytes=1400000-", "bytes=2100000-", "bytes=2800000-"])
        self.assertEqual([path.name for path in self.folder.glob("a.bin*")], ["a.bin"])
        self.assertEqual(result.percents, sorted(result.percents))

    def test_the_next_set_up_carries_on_unless_the_file_changed(self):
        for tag in ('"one"', '"two"'):
            with self.subTest(tag=tag):
                Files.asked = []
                (self.folder / "a.bin").unlink(missing_ok=True)
                (self.folder / "a.bin.partial").write_bytes(BODY[:1_000_000] if tag == '"one"' else b"other file")
                (self.folder / "a.bin.partial.tag").write_text('"one"')
                Files.tag = tag
                result = self.run_lines(f"""
Wait-Download (Start-Download (Add-Work 'iris' 10) '{self.url}/a' "$cache\\a.bin" 3MB) 'Ollama'""")
                self.assertEqual((result.returncode, result.stderr), (0, ""))
                self.assertEqual((self.folder / "a.bin").read_bytes(), BODY)

    def test_a_stopped_set_up_keeps_what_has_arrived(self):
        Files.cuts["/a"] = 1
        Files.fails["/a"] = 0
        result = self.run_lines(f"""
$one = Start-Download (Add-Work 'iris' 10) '{self.url}/a' "$cache\\a.bin" 3MB
while ((Get-Size "$cache\\a.bin.partial") -lt 700000) {{ Update-Download $one; Start-Sleep -Milliseconds 50 }}
throw 'something else failed'""")
        self.assertEqual((result.returncode, result.stderr.strip()), (1, "SETUP FAILED: something else failed"))
        self.assertEqual((self.folder / "a.bin.partial").read_bytes(), BODY[:700_000])
        self.assertTrue((self.folder / "a.bin.partial.tag").is_file())

    def test_a_finished_download_is_kept_for_the_next_try(self):
        (self.folder / "a.bin").write_bytes(b"done")
        result = self.run_lines(f"""
$a = Add-Work 'iris' 10
Wait-Download (Start-Download $a '{self.url}/never' "$cache\\a.bin" 3MB) 'Python'; Show-Progress""")
        self.assertEqual((result.returncode, (self.folder / "a.bin").read_bytes()), (0, b"done"))

    def test_pip_takes_over_when_the_fast_installer_fails(self):
        for uv in ("$env:SystemRoot\\System32\\where.exe", ""):  # an exe that fails, and none at all
            with self.subTest(uv=uv):
                result = self.run_lines(f"""
$uv = "{uv}"
function Invoke-Native($exe, $arguments) {{ [Console]::Out.WriteLine("NATIVE $($arguments -join ' ')") }}
$a = Add-Work 'iris' 10
Install-Packages 'Packages' @('list.txt') $a 0 10 @()""")
                self.assertEqual((result.returncode, result.stderr), (0, ""))
                self.assertRegex(result.stdout, r"NATIVE -m pip --isolated .*--no-deps .* -r list\.txt")
                self.assertEqual("fast installer stopped" in result.stdout, bool(uv))
                self.assertEqual(result.percents[-1], 99)

    def test_a_failure_of_both_is_told_plainly(self):
        result = self.run_lines("""
$uv = ''
function Invoke-Native($exe, $arguments) { throw 'python.exe failed (exit 1)' }
Install-Packages 'Packages' @('list.txt') (Add-Work 'iris' 10) 0 10 @()""")
        self.assertEqual(result.returncode, 1)
        self.assertTrue(result.stderr.startswith("SETUP FAILED: Packages couldn't be installed. Check your internet"), result.stderr)


if __name__ == "__main__":
    unittest.main()
