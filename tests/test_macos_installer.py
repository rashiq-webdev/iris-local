"""scripts/macos/install.sh and uninstall.sh, run with bash on this PC in a folder of their own. uname, sw_vers, launchctl, curl,
tar and the rest of the Mac are small fakes that write down how they were called. This checks the order, the refusals and that
nothing outside the folder is touched. It does not show that the installer works on a real Mac (bash 3.2, BSD tools, launchd)."""
import json
import os
import plistlib
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from jarvis_core import data_root
from tests.test_ci_pins import pins

ROOT = Path(__file__).resolve().parents[1]
MAC = ROOT / "scripts" / "macos"
sys.path.insert(0, str(MAC))
import launch_agent  # noqa: E402

INSTALL, UNINSTALL = MAC / "install.sh", MAC / "uninstall.sh"
HIDDEN = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def find_bash():
    """Git's bash on Windows (never the WSL starter in System32), the system's elsewhere."""
    if sys.platform == "darwin":
        return "/bin/bash"      # bash 3.2, what a Mac user has
    if sys.platform != "win32":
        return shutil.which("bash")
    git = shutil.which("git")
    for folder in Path(git).resolve().parents if git else ():
        if (folder / "usr" / "bin" / "bash.exe").is_file():
            return str(folder / "usr" / "bin" / "bash.exe")
    return None


BASH = find_bash()
# Each fake writes its name and arguments to $LOG. LOADED is there while the fake launchd has the job.
FAKES = {
    "uname": 'case "$1" in -m) echo "${FAKE_ARCH:-arm64}" ;; *) echo "${FAKE_OS:-Darwin}" ;; esac',
    "sw_vers": 'echo "${FAKE_MACOS:-15.2}"',
    "sysctl": 'echo "${FAKE_ROSETTA:-0}"',
    "id": 'echo "${FAKE_UID:-501}"',
    "df": 'echo head; echo "disk 1 1 ${FAKE_FREE_KB:-99999999} 1% /"',
    "sleep": ":",
    "shasum": 'case "$3" in *uv-*) h=$UV_HASH ;; *) h=$OLLAMA_HASH ;; esac; echo "${FAKE_HASH:-$h}  $3"',
    "launchctl": 'echo "launchctl $*" >> "$LOG"\n'
                 'case "$1" in print) [ -e "$LOADED" ] ;; bootout) rm -f "$LOADED" ;; bootstrap) [ -z "${FAKE_NO_GUI:-}" ] && : > "$LOADED" ;; esac',
    # A download makes an empty file. The health address answers only while the job is loaded.
    "curl": 'for a in "$@"; do last=$a; done; echo "curl $last" >> "$LOG"\n'
            'case "$last" in http://127.*) [ -e "$LOADED" ] || [ -n "${FAKE_PORT_USED:-}" ]; exit ;; esac\n'
            'while [ $# -gt 0 ]; do if [ "$1" = --output ]; then : > "$2"; fi; shift; done',
    # Unpacking a download puts the program there; copying the app is done by the real tar.
    "tar": 'case "$*" in *uv-*) n=uv ;; *ollama-darwin*) n=ollama ;; *) exec "$REAL_TAR" "$@" ;; esac\n'
           'echo "unpack $n" >> "$LOG"; cp "$FAKES/program-$n" "$4/$n"; chmod +x "$4/$n"',
    "program-ollama": ":",
    "program-uv": '[ "$1" = --version ] && { echo "uv 0.13.15 (x)"; exit; }; echo "uv $*" >> "$LOG"\n'
                  'case "$1" in pip) [ -z "${FAKE_NO_NET:-}" ] ;;\n'
                  'venv) for a in "$@"; do last=$a; done; mkdir -p "$last/bin"; cp "$FAKES/program-python" "$last/bin/python" ;; esac',
    "program-python": 'case "$1" in -c) exit 0 ;; *) echo "python $*" >> "$LOG"\n'
                      'case "$*" in *get_model.py*) echo "example:1b (1 GB)"; [ -z "${FAKE_NO_MODEL:-}" ]; exit ;; esac\n'
                      'while [ $# -gt 0 ]; do if [ "$1" = --out ]; then : > "$2"; fi; shift; done ;; esac',
}


def literal(name):
    return re.search(rf'(?m)^{name}="([^"]+)"$', INSTALL.read_text(encoding="utf-8"))[1]


@unittest.skipUnless(BASH, "needs bash (on Windows: Git for Windows)")
class Scripts(unittest.TestCase):
    def setUp(self):
        self.base = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.base, True)
        self.home, self.fakes, self.source = self.base / "home", self.base / "fakes", self.base / "down load"
        for folder in (self.home, self.fakes, self.source / "scripts"):
            folder.mkdir(parents=True)
        for name, body in FAKES.items():
            (self.fakes / name).write_text(f"#!/bin/bash\n{body}\n", encoding="utf-8", newline="\n")
            (self.fakes / name).chmod(0o755)
        shutil.copytree(MAC, self.source / "scripts" / "macos", ignore=shutil.ignore_patterns("__pycache__"))
        shutil.copytree(ROOT / "requirements", self.source / "requirements")
        (self.source / "voice_call_server.py").write_text("new\n", encoding="utf-8")
        self.data = self.home / "Library" / "Application Support" / "iris-local"
        self.agent = self.home / "Library" / "LaunchAgents" / "local.iris.server.plist"
        self.log = self.base / "log"

    def sh(self, script, *args, **env):
        def posix(path):
            path = Path(path).as_posix()
            return f"/{path[0].lower()}{path[2:]}" if path[1:2] == ":" else path

        system = "/usr/bin:/bin"
        full = {"PATH": f"{posix(self.fakes)}:{system}", "HOME": posix(self.home), "LOG": posix(self.log),
                "LOADED": posix(self.base / "loaded"), "FAKES": posix(self.fakes), "REAL_TAR": "/usr/bin/tar",
                "UV_HASH": literal("UV_SHA256"), "OLLAMA_HASH": literal("OLLAMA_SHA256"), "MSYS2_PATH_TYPE": "strict",
                "TMPDIR": posix(self.base), "SystemRoot": os.environ.get("SystemRoot", ""), **env}
        self.log.write_text("", encoding="utf-8")
        # MSYS puts its own folders before PATH, so the fakes are put first again inside.
        result = subprocess.run([BASH, "-c", 'PATH="$FAKES:/usr/bin:/bin"; . "$0" "$@"', posix(script), *args], capture_output=True,
                                text=True, encoding="utf-8", env=full, timeout=120, creationflags=HIDDEN, stdin=subprocess.DEVNULL,
                                check=False)
        self.said = result.stdout + result.stderr
        self.ran = self.log.read_text(encoding="utf-8")
        return result.returncode

    def install(self, *args, **env):
        return self.sh(self.source / "scripts" / "macos" / "install.sh", *args, **env)

    def test_it_installs_updates_and_uninstalls(self):
        self.assertEqual(self.install("--yes"), 0, self.said)
        for step in ("unpack uv", "uv python install", "uv venv", "uv pip sync", "unpack ollama", "get_model.py", "launch_agent.py write",
                     "launchctl bootstrap gui/501"):
            self.assertIn(step, self.ran)
        self.assertLess(self.ran.index("uv pip sync"), self.ran.index("launchctl bootstrap"))
        self.assertIn("--require-hashes", self.ran)
        self.assertIn("Iris is running", self.said)
        self.assertTrue((self.data / "app" / "scripts" / "macos" / "uninstall.sh").is_file())
        self.assertTrue((self.data / "logs").is_dir())        # launchd does not make the folder for the log
        self.assertTrue(self.agent.is_file())
        (self.data / "settings.json").write_text("{}", encoding="utf-8")

        (self.source / "voice_call_server.py").write_text("newer\n", encoding="utf-8")
        self.assertEqual(self.install("--yes"), 0, self.said)
        self.assertLess(self.ran.index("launchctl bootout"), self.ran.index("launchctl bootstrap"))
        self.assertNotIn("unpack", self.ran)                  # nothing is downloaded a second time
        self.assertEqual((self.data / "app" / "voice_call_server.py").read_text(encoding="utf-8"), "newer\n")
        self.assertTrue((self.data / "settings.json").is_file())

        self.assertEqual(self.sh(self.data / "app" / "scripts" / "macos" / "uninstall.sh", "--yes"), 0, self.said)
        self.assertIn("launchctl bootout", self.ran)
        self.assertFalse(self.agent.exists())
        self.assertEqual(sorted(path.name for path in self.data.iterdir()), ["logs", "settings.json"])

    def test_a_dry_run_changes_nothing(self):
        self.assertEqual(self.install("--dry-run"), 0, self.said)
        self.assertEqual(list(self.home.iterdir()), [])
        self.assertEqual(self.ran, "")
        for told in ("SHA-256", "macos.lock", "local.iris.server.plist", "Ollama", "Nothing was changed"):
            self.assertIn(told, self.said)

    def test_a_wrong_checksum_stops_before_anything_is_unpacked(self):
        self.assertNotEqual(self.install("--yes", FAKE_HASH="0" * 64), 0)
        self.assertIn("not the expected file", self.said)
        self.assertNotIn("unpack", self.ran)
        self.assertFalse(self.agent.exists())

    def test_failed_packages_leave_the_installed_app_alone(self):
        self.assertEqual(self.install("--yes"), 0, self.said)
        (self.source / "voice_call_server.py").write_text("newer\n", encoding="utf-8")
        self.assertNotEqual(self.install("--yes", FAKE_NO_NET="1"), 0)
        self.assertIn("run this again", self.said)
        self.assertEqual((self.data / "app" / "voice_call_server.py").read_text(encoding="utf-8"), "new\n")
        self.assertIn("launchctl bootstrap", self.ran)        # and it runs again

    def test_without_a_model_iris_still_starts_and_the_missing_step_is_said(self):
        self.assertEqual(self.install("--yes", FAKE_NO_MODEL="1"), 0, self.said)
        self.assertIn("Iris is running", self.said)
        self.assertIn("could not choose a model", self.said)
        shutil.rmtree(self.data / "tools" / "ollama")
        self.assertEqual(self.install("--yes", "--no-ollama"), 0, self.said)
        self.assertIn("no Ollama on this Mac", self.said)
        self.assertEqual(self.install("--yes", "--no-model"), 0, self.said)
        self.assertNotIn("get_model.py", self.ran)

    def test_refusals_are_plain_and_change_nothing(self):
        for env, message in (({"FAKE_OS": "Linux"}, "for macOS"), ({"FAKE_ARCH": "x86_64"}, "Intel processor"),
                             ({"FAKE_MACOS": "13.6"}, "macOS 14"), ({"FAKE_UID": "0"}, "Do not use sudo"),
                             ({"FAKE_FREE_KB": "1000000"}, "is free on this Mac"), ({"IRIS_DATA_DIR": "relative"}, "full path"),
                             ({"FAKE_PORT_USED": "1"}, "Something else already answers")):
            with self.subTest(message=message):
                self.assertNotEqual(self.install("--yes", **env), 0)
                self.assertIn(message, self.said)
                self.assertFalse(self.agent.exists())
        self.assertNotEqual(self.install(), 0)                # no terminal and no --yes
        self.assertIn("--yes", self.said)

    def test_a_terminal_under_rosetta_is_apple_silicon(self):
        self.assertEqual(self.install("--dry-run", FAKE_ARCH="x86_64", FAKE_ROSETTA="1"), 0, self.said)

    def test_when_macos_does_not_start_it_the_reason_is_said(self):
        self.assertNotEqual(self.install("--yes", FAKE_NO_GUI="1"), 0)
        self.assertIn("Sign out, sign in again", self.said)

    def test_uninstall_leaves_a_folder_that_is_not_iris_alone(self):
        precious = self.home / "Documents"
        precious.mkdir()
        (precious / "letter.txt").write_text("x", encoding="utf-8")
        self.assertNotEqual(self.sh(self.source / "scripts" / "macos" / "uninstall.sh", "--yes", "--purge-data",
                                    IRIS_DATA_DIR=self.sh_path(precious)), 0)
        self.assertTrue((precious / "letter.txt").is_file())

    @staticmethod
    def sh_path(path):
        path = Path(path).as_posix()
        return f"/{path[0].lower()}{path[2:]}" if path[1:2] == ":" else path


class DesktopApp(unittest.TestCase):
    """The Mac parts of the desktop app: the files agree with each other. Nothing here builds it."""
    TAURI = ROOT / "desktop" / "src-tauri"

    def test_the_mac_build(self):
        config = json.loads((self.TAURI / "tauri.macos.conf.json").read_text(encoding="utf-8"))
        bundle = config["bundle"]
        self.assertEqual(bundle["targets"], ["app", "dmg"])
        self.assertIsNone(bundle["resources"])                        # not the Windows server files
        self.assertEqual(config["build"]["beforeBuildCommand"], "npm run build")
        self.assertEqual(bundle["macOS"], {"minimumSystemVersion": "14.0", "signingIdentity": "-"})
        for icon in bundle["icon"]:
            self.assertTrue((self.TAURI / icon).is_file(), icon)
        self.assertEqual((self.TAURI / "icons" / "icon.icns").read_bytes()[:4], b"icns")

    def test_plain_http_is_allowed_for_this_mac_only(self):
        info = plistlib.loads((self.TAURI / "Info.plist").read_bytes())
        self.assertEqual(info["NSAppTransportSecurity"],
                         {"NSExceptionDomains": {"127.0.0.1": {"NSExceptionAllowsInsecureHTTPLoads": True}}})
        self.assertIn("microphone", info["NSMicrophoneUsageDescription"])

    def test_app_installer_and_server_use_the_same_folder_and_job_name(self):
        rust = (self.TAURI / "src" / "main.rs").read_text(encoding="utf-8")
        self.assertIn('home.join("Library").join("Application Support").join("iris-local")', rust)
        self.assertEqual(data_root.MACOS_DIR_NAME, "iris-local")
        for script in (INSTALL, UNINSTALL):
            text = script.read_text(encoding="utf-8")
            self.assertIn('DATA="${IRIS_DATA_DIR:-$HOME/Library/Application Support/iris-local}"', text)
            self.assertIn(f'LABEL="{launch_agent.LABEL}"', text)
        self.assertIn(f'const LAUNCH_AGENT: &str = "{launch_agent.LABEL}";', (self.TAURI / "src" / "setup.rs").read_text(encoding="utf-8"))

    def test_the_ci_file_pins_what_it_downloads_and_publishes_nothing(self):
        text = (MAC / "appveyor-macos.yml").read_text(encoding="utf-8")
        for name in ("UV", "RUSTUP"):
            for arch in ("X86_64", "AARCH64"):
                self.assertRegex(text, rf'(?m)^  {name}_SHA256_{arch}: "[0-9a-f]{{64}}"$')
        self.assertEqual(text.count("curl "), text.count("shasum -a 256 -c -"))
        self.assertIn(literal("UV_SHA256"), text)
        for word in ("deploy:", "secure:", "notarytool", "APPLE_"):
            self.assertNotIn(word, text)


class Text(unittest.TestCase):
    def test_every_download_has_its_checksum_written_in_the_script(self):
        text = INSTALL.read_text(encoding="utf-8")
        for name in ("UV", "OLLAMA"):
            self.assertRegex(text, rf'(?m)^{name}_SHA256="[0-9a-f]{{64}}"$')
            self.assertRegex(text, rf'fetch "https://github\.com/[^"]+" "[^"]+" "\${name}_SHA256"')
        self.assertEqual(text.count("curl --fail --silent --show-error"), 1)      # the one in fetch(), which checks
        self.assertNotRegex(text, r"\|\s*(ba)?sh\b")

    def test_nothing_needs_an_administrator_or_turns_a_protection_off(self):
        for script in (INSTALL, UNINSTALL):
            commands = "\n".join(line for line in script.read_text(encoding="utf-8").splitlines() if not line.lstrip().startswith("#"))
            for word in (r"sudo\s+[a-z/]+\s", "spctl", "xattr", "quarantine", "csrutil", "master-disable"):
                self.assertNotRegex(commands, word, script.name)

    def test_only_what_the_bash_of_a_mac_knows(self):
        for script in (INSTALL, UNINSTALL):
            text = script.read_text(encoding="utf-8")
            for newer in (r"\$\{\w+(,,|\^\^)", r"\b(mapfile|readarray|declare -A|sha256sum|readlink -f)\b", r"\[@\]", r"&>>", r"\|&",
                          r"\bsed -i\b", r"\bgrep -\w*P"):
                self.assertNotRegex(text, newer, script.name)

    def test_the_lock_is_hashed_complete_and_has_the_windows_versions(self):
        lock = pins(ROOT / "requirements" / "macos.lock")
        self.assertEqual([name for name, (_, count) in lock.items() if not count], [])
        asked = [re.split(r"[\[<>=\s]", line)[0].lower() for line in
                 (ROOT / "requirements" / "macos.in").read_text(encoding="utf-8").splitlines() if line and line[0] != "#"]
        self.assertEqual([name for name in asked if name not in lock], [])
        windows = {re.sub(r"[-_.]+", "-", name).lower(): version for name, version in re.findall(
            r"(?m)^([A-Za-z0-9._-]+)(?:\[[^\]]*\])?==([^\s;]+)", (ROOT / "requirements.lock").read_text(encoding="utf-8"))}
        self.assertEqual({name: version for name, (version, _) in lock.items() if windows.get(name, version) != version}, {})
        self.assertIn("keyring", lock)

    def test_the_mac_archive_has_its_own_name_and_must_hold_the_mac_files(self):
        from scripts.linux import make_tarball

        names = make_tarball.REQUIRED + make_tarball.MACOS_REQUIRED
        for name in names:
            self.assertTrue((ROOT / name).is_file(), name)
        with tempfile.TemporaryDirectory() as temp:
            target, _ = make_tarball.build([(name, "100644") for name in names], lambda path: b"x", temp, "9.9.9", 1_700_000_000, "macos")
            self.assertEqual(target.name, "iris-9.9.9-macos.tar.gz")
            with self.assertRaises(SystemExit):
                make_tarball.build([(name, "100644") for name in names[:-1]], lambda path: b"x", temp, "9.9.9", 1_700_000_000, "macos")


if __name__ == "__main__":
    unittest.main()
