"""Checks of the Ubuntu installer scripts (scripts/linux). No shellcheck needed.

Template parsing runs everywhere; anything that runs bash on the scripts needs Linux (skipped otherwise)."""
import configparser
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

LINUX = Path(__file__).resolve().parents[1] / "scripts" / "linux"
INSTALL = LINUX / "install.sh"
UNINSTALL = LINUX / "uninstall.sh"
TEMPLATES = LINUX / "templates"
ON_LINUX = sys.platform.startswith("linux")
BASH = shutil.which("bash")


def parse_unit(text):
    parser = configparser.ConfigParser(strict=False, interpolation=None)
    parser.optionxform = str
    parser.read_string(text)
    return parser


def render(name):
    text = (TEMPLATES / name).read_text(encoding="utf-8")
    for key, value in {"@APP@": "/home/u/.local/share/iris-local/app", "@VENV@": "/home/u/.local/share/iris-local/venv",
                       "@TOOLS@": "/home/u/.local/share/iris-local/tools", "@DATA_ENV@": ""}.items():
        text = text.replace(key, value)
    return text


class UnitTemplates(unittest.TestCase):
    def test_server_unit_is_valid_ini_and_local_only(self):
        text = render("iris-server.service.in")
        self.assertNotIn("@", text)
        unit = parse_unit(text)
        self.assertEqual(set(unit.sections()), {"Unit", "Service", "Install"})
        self.assertIn("iris_server.py", unit["Service"]["ExecStart"])
        self.assertEqual(unit["Install"]["WantedBy"], "default.target")
        self.assertNotIn("0.0.0.0", text)  # the server binds 127.0.0.1 itself (voice_call_server.HOST)

    def test_ollama_unit_binds_loopback_on_the_ports_the_code_expects(self):
        text = render("iris-ollama.service.in")
        unit = parse_unit(text)
        self.assertIn("Environment=OLLAMA_HOST=127.0.0.1:11436", text)
        self.assertNotIn("0.0.0.0", text)
        self.assertTrue(unit["Service"]["ExecStart"].endswith("serve"))
        import ollama_runtime  # the unit must mirror the settings the Windows listener uses

        for key, value in ollama_runtime.SETTINGS.items():
            if key != "OLLAMA_KEEP_ALIVE":
                self.assertIn(f"Environment={key}={value}", text)

    def test_launcher_binds_loopback_only(self):
        source = (LINUX / "iris_server.py").read_text(encoding="utf-8")
        self.assertIn('vcs.HOST = "127.0.0.1"', source)
        self.assertNotIn("0.0.0.0", source)
        compile(source, "iris_server.py", "exec")


@unittest.skipUnless(ON_LINUX and BASH, "runs the shell scripts: Linux with bash only")
class Scripts(unittest.TestCase):
    def sh(self, script, *args, env=None):
        full = {**os.environ, **(env or {})}
        return subprocess.run([BASH, str(script), *args], capture_output=True, text=True, env=full, timeout=120)

    def test_syntax(self):
        for script in (INSTALL, UNINSTALL):
            result = subprocess.run([BASH, "-n", str(script)], capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)

    def test_dry_run_lists_the_key_steps_and_changes_nothing(self):
        home = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, home, True)
        env = {"HOME": home, "IRIS_DATA_DIR": "", "XDG_DATA_HOME": "", "XDG_CONFIG_HOME": ""}
        env = {k: v for k, v in env.items() if v}
        result = self.sh(INSTALL, "--dry-run", "--with-cloud", "--install-ollama", env={**env, "IRIS_OS_RELEASE": self.release("24.04")})
        out = result.stdout
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        for expected in ("Checking this machine", "Python 3.11 environment", "Python packages", "Copying the server",
                         "Ollama", "iris-server.service", "iris-ollama.service", "127.0.0.1:8765", "127.0.0.1:11436",
                         "SHA-256", "DRY RUN"):
            self.assertIn(expected, out)
        self.assertEqual(os.listdir(home), [], "a dry run must not create anything")

    def release(self, version, distro="ubuntu"):
        handle = tempfile.NamedTemporaryFile("w", suffix=".os-release", delete=False)
        handle.write(f'ID={distro}\nVERSION_ID="{version}"\n')
        handle.close()
        self.addCleanup(os.unlink, handle.name)
        return handle.name

    def test_refuses_unsupported_systems(self):
        base = {"HOME": tempfile.gettempdir()}
        cases = [({"IRIS_TEST_OS": "Darwin", "IRIS_OS_RELEASE": self.release("24.04")}, "Ubuntu (Linux)"),
                 ({"IRIS_TEST_ARCH": "aarch64", "IRIS_OS_RELEASE": self.release("24.04")}, "x86_64"),
                 ({"IRIS_OS_RELEASE": self.release("20.04")}, "not supported"),
                 ({"IRIS_OS_RELEASE": self.release("12", "debian")}, "Only Ubuntu")]
        for env, message in cases:
            result = self.sh(INSTALL, "--dry-run", env={**base, **env})
            self.assertNotEqual(result.returncode, 0, env)
            self.assertIn(message, result.stderr)

    def test_uninstall_dry_run_keeps_data_by_default(self):
        home = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, home, True)
        data = Path(home) / ".local" / "share" / "iris-local"
        data.mkdir(parents=True)
        (data / "settings.json").write_text("{}")
        result = self.sh(UNINSTALL, "--dry-run", env={"HOME": home, "XDG_DATA_HOME": "", "IRIS_DATA_DIR": ""})
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("[dry-run]", result.stdout)
        self.assertTrue((data / "settings.json").exists())


if __name__ == "__main__":
    unittest.main()
