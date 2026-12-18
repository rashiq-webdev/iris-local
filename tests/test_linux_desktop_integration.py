"""Linux desktop integration (lane S4): hardened systemd user unit, opt-in autostart entry, Tauri tray/packaging config,
package build script and a purge-completeness check of uninstall.

String and config checks run everywhere. Anything that runs bash, or systemd-analyze, needs Linux and skips otherwise.
Nothing here touches a real home folder: every script runs against a temporary HOME."""
import configparser
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LINUX = ROOT / "scripts" / "linux"
TAURI = ROOT / "desktop" / "src-tauri"
sys.path.insert(0, str(LINUX))
import unit_gen  # noqa: E402

ON_LINUX = sys.platform.startswith("linux")
BASH = shutil.which("bash")
BASE = "/home/u/.local/share/iris-local"
VALID_MAIN_CATEGORIES = {"AudioVideo", "Audio", "Video", "Development", "Education", "Game", "Graphics", "Network", "Office",
                         "Science", "Settings", "System", "Utility"}


def ini(text):
    parser = configparser.ConfigParser(strict=False, interpolation=None)
    parser.optionxform = str
    parser.read_string(text)
    return parser


def server_text(**kwargs):
    return unit_gen.server_unit(f"{BASE}/app", f"{BASE}/venv", f"{BASE}/tools", BASE, **kwargs)


class ServerUnit(unittest.TestCase):
    def test_hardening_and_loopback(self):
        text = server_text()
        service = ini(text)["Service"]
        self.assertEqual(service["NoNewPrivileges"], "true")
        self.assertEqual(service["PrivateTmp"], "true")
        self.assertEqual(service["ProtectSystem"], "strict")
        self.assertEqual(service["ReadWritePaths"], f'"{BASE}"')
        for key in ("ProtectKernelTunables", "ProtectKernelModules", "ProtectControlGroups", "RestrictSUIDSGID", "LockPersonality"):
            self.assertEqual(service[key], "true", key)
        self.assertNotIn("0.0.0.0", text)
        self.assertNotIn("User=", text)  # a user unit runs as the user; it must not ask for another one
        self.assertEqual(ini(text)["Install"]["WantedBy"], "default.target")
        self.assertIn("127.0.0.1", ini(text)["Unit"]["Description"])

    def test_extra_writable_path_is_explicit(self):
        text = server_text(extra_rw=["/home/u/Documents/Iris"])
        self.assertEqual(ini(text)["Service"]["ReadWritePaths"], f'"{BASE}" "/home/u/Documents/Iris"')

    def test_data_env_only_when_asked(self):
        self.assertNotIn("IRIS_DATA_DIR", server_text())
        self.assertIn(f'Environment="IRIS_DATA_DIR={BASE}"', server_text(data_env=True))

    def test_rejects_paths_that_would_break_the_unit(self):
        for bad in ("/home/a%b", '/home/a"b', "/home/a\nExecStart=/bin/sh"):
            with self.assertRaises(ValueError, msg=repr(bad)):
                unit_gen.server_unit(bad, BASE, BASE, BASE)
        with self.assertRaises(ValueError):
            unit_gen.server_unit(f"{BASE}/app", f"{BASE}/venv", f"{BASE}/tools", "")

    def test_ollama_unit_stays_loopback_and_matches_the_runtime_settings(self):
        text = unit_gen.ollama_unit(f"{BASE}/tools")
        self.assertIn("OLLAMA_HOST=127.0.0.1:11436", text)
        self.assertNotIn("0.0.0.0", text)
        self.assertNotIn("ProtectSystem", text)  # Ollama writes its model store under the home folder
        import ollama_runtime
        for key, value in ollama_runtime.SETTINGS.items():
            self.assertEqual(unit_gen.OLLAMA_SETTINGS[key], value, key)

    def test_command_line_prints_the_same_text(self):
        result = subprocess.run([sys.executable, str(LINUX / "unit_gen.py"), "server", "--app", f"{BASE}/app", "--venv", f"{BASE}/venv",
                                 "--tools", f"{BASE}/tools", "--data", BASE], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.replace("\r\n", "\n"), server_text())


class DesktopEntry(unittest.TestCase):
    def test_entry_is_a_valid_autostart_file(self):
        text = unit_gen.desktop_entry("/usr/bin/iris-desktop")
        entry = ini(text)["Desktop Entry"]
        self.assertEqual(entry["Type"], "Application")
        self.assertEqual(entry["Exec"], "/usr/bin/iris-desktop --minimized")
        self.assertEqual(entry["Terminal"], "false")
        self.assertNotIn("Hidden", entry)

    def test_exec_with_spaces_is_quoted(self):
        text = unit_gen.desktop_entry("/home/u/My Apps/Iris.AppImage")
        self.assertIn('Exec="/home/u/My Apps/Iris.AppImage" --minimized', text)

    def test_file_names_are_unique_and_known(self):
        self.assertEqual(unit_gen.AUTOSTART_FILE, "iris-desktop.desktop")
        self.assertNotIn(unit_gen.AUTOSTART_FILE, unit_gen.LEGACY_AUTOSTART_FILES)


class TauriLinuxConfig(unittest.TestCase):
    def setUp(self):
        self.base = json.loads((TAURI / "tauri.conf.json").read_text(encoding="utf-8"))
        self.linux = json.loads((TAURI / "tauri.linux.conf.json").read_text(encoding="utf-8"))

    def test_windows_target_is_unchanged(self):
        self.assertEqual(self.base["bundle"]["targets"], ["nsis"])

    def test_linux_builds_deb_and_appimage_only(self):
        self.assertEqual(self.linux["bundle"]["targets"], ["deb", "appimage"])
        self.assertIn(self.linux["bundle"]["category"], VALID_MAIN_CATEGORIES)
        self.assertRegex(self.base["identifier"], r"^[A-Za-z0-9.-]+$")

    def test_deb_depends_on_the_runtime_libraries(self):
        deb = self.linux["bundle"]["linux"]["deb"]
        for needed in ("libwebkit2gtk-4.1-0", "libgtk-3-0", "libayatana-appindicator3-1"):
            self.assertIn(needed, deb["depends"])
        self.assertTrue(set(deb) <= {"section", "priority", "depends", "recommends", "files", "desktopTemplate", "provides",
                                     "conflicts", "replaces", "changelog", "preInstallScript", "postInstallScript",
                                     "preRemoveScript", "postRemoveScript"}, deb)
        self.assertIn("gnome-shell-extension-appindicator", deb["recommends"])  # GNOME shows no tray without it

    def test_icons_exist_and_are_the_stated_size(self):
        for rel in self.linux["bundle"]["icon"]:
            path = TAURI / rel
            self.assertTrue(path.exists(), rel)
            if path.suffix == ".png":
                width, height = struct.unpack(">II", path.read_bytes()[16:24])
                match = re.search(r"(\d+)x(\d+)", path.name)
                if match:
                    scale = 2 if "@2x" in path.name else 1
                    self.assertEqual((width, height), (int(match[1]) * scale, int(match[2]) * scale), rel)
                else:
                    self.assertEqual(width, height, rel)
        self.assertIn("icons/icon.png", self.linux["bundle"]["icon"])  # the large icon the AppImage and desktop file use

    def test_linux_build_skips_the_windows_payload_step(self):
        self.assertEqual(self.linux["build"]["beforeBuildCommand"], "npm run build")
        self.assertIsNone(self.linux["bundle"]["resources"])

    def test_tray_is_enabled_and_autostart_is_opt_in(self):
        cargo = (TAURI / "Cargo.toml").read_text(encoding="utf-8")
        self.assertIn('features = ["tray-icon"]', cargo)
        main = (TAURI / "src" / "main.rs").read_text(encoding="utf-8")
        self.assertIn('app_name("iris-desktop")', main)
        self.assertIn('target_os = "linux"', main)
        # Nothing in the app turns autostart on by itself: no enable() call outside the plugin's own command.
        self.assertNotRegex(main, r"autolaunch\(\)\s*\.\s*enable")
        settings = (ROOT / "desktop" / "src" / "views" / "Settings.tsx").read_text(encoding="utf-8")
        self.assertEqual(len(re.findall(r"autostartOn\(\)", settings)), 1)  # only inside the user's switch handler
        self.assertIn("checked={atSignIn}", settings)
        caps = json.loads((TAURI / "capabilities" / "default.json").read_text(encoding="utf-8"))
        self.assertIn("autostart:allow-disable", caps["permissions"])  # the switch is reversible


class ScriptText(unittest.TestCase):
    def test_build_script_never_signs_or_publishes(self):
        text = (LINUX / "build_packages.sh").read_text(encoding="utf-8")
        code = "\n".join(line for line in text.splitlines() if not line.lstrip().startswith("#"))
        for forbidden in ("gh release", "gh api", "curl ", "scp ", "rsync", "git push", "gpg ", "--sign", "upload", "sudo apt install -y", "sudo apt-get"):
            self.assertNotIn(forbidden, code, forbidden)
        self.assertIn("unset TAURI_SIGNING_PRIVATE_KEY", text)
        self.assertIn("SHA256SUMS", text)
        self.assertIn("--bundles deb,appimage", text)

    def test_installer_autostart_is_off_by_default(self):
        text = (LINUX / "install.sh").read_text(encoding="utf-8")
        self.assertIn("WITH_AUTOSTART=0", text)
        self.assertIn("unit_gen.py", text)
        self.assertNotIn("templates/", text)
        self.assertFalse((LINUX / "templates").exists())

    def test_uninstall_covers_every_path_the_generator_lists(self):
        text = (LINUX / "uninstall.sh").read_text(encoding="utf-8")
        found = unit_gen.installed_paths("/home/u")
        for path in found["program"]:
            self.assertIn(path.name, text)
        for path in found["units"] + found["autostart"]:
            self.assertIn(path.name, text)


@unittest.skipUnless(ON_LINUX and BASH, "runs bash scripts: Linux only")
class ScriptsInATempHome(unittest.TestCase):
    def setUp(self):
        self.home = Path(tempfile.mkdtemp(prefix="iris-s4-"))
        self.addCleanup(shutil.rmtree, self.home, True)
        self.stubs = self.home.parent / (self.home.name + "-bin")
        self.stubs.mkdir()
        self.addCleanup(shutil.rmtree, self.stubs, True)
        # A systemctl that says "no user manager": the scripts must not reach the real one.
        stub = self.stubs / "systemctl"
        stub.write_text("#!/bin/sh\nexit 1\n")
        stub.chmod(0o755)
        self.env = {"HOME": str(self.home), "PATH": f"{self.stubs}:{os.environ['PATH']}"}

    def sh(self, script, *args, env=None):
        return subprocess.run([BASH, str(LINUX / script), *args], capture_output=True, text=True,
                              env={**self.env, **(env or {})}, timeout=120)

    def fake_exec(self):
        exe = self.home / "bin" / "iris-desktop"
        exe.parent.mkdir(exist_ok=True)
        exe.write_text("#!/bin/sh\n")
        exe.chmod(0o755)
        return exe

    # ---- autostart.sh -----------------------------------------------------------------------------------------
    def test_autostart_enable_status_disable_round_trip(self):
        exe = self.fake_exec()
        target = self.home / ".config" / "autostart" / "iris-desktop.desktop"
        self.assertIn("off", self.sh("autostart.sh", "status").stdout)
        dry = self.sh("autostart.sh", "enable", "--exec", str(exe), "--dry-run")
        self.assertEqual(dry.returncode, 0, dry.stderr)
        self.assertFalse(target.exists(), "dry run must not write")
        result = self.sh("autostart.sh", "enable", "--exec", str(exe))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(ini(target.read_text())["Desktop Entry"]["Exec"], f"{exe} --minimized")
        self.assertIn("on", self.sh("autostart.sh", "status").stdout)
        self.assertEqual(self.sh("autostart.sh", "disable").returncode, 0)
        self.assertFalse(target.exists())
        self.assertIn("off", self.sh("autostart.sh", "status").stdout)

    def test_autostart_refuses_a_missing_program_and_leaves_nothing(self):
        result = self.sh("autostart.sh", "enable", "--exec", str(self.home / "nope"))
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse((self.home / ".config").exists())

    def test_disable_leaves_other_apps_entries_alone(self):
        autostart = self.home / ".config" / "autostart"
        autostart.mkdir(parents=True)
        (autostart / "other.desktop").write_text("[Desktop Entry]\n")
        (autostart / "Iris.desktop").write_text("[Desktop Entry]\n")  # written by an earlier build
        self.sh("autostart.sh", "disable")
        self.assertTrue((autostart / "other.desktop").exists())
        self.assertFalse((autostart / "Iris.desktop").exists())

    # ---- installer flags --------------------------------------------------------------------------------------
    def release(self):
        path = self.home.parent / (self.home.name + ".os-release")
        path.write_text('ID=ubuntu\nVERSION_ID="24.04"\n')
        self.addCleanup(path.unlink)
        return str(path)

    def test_installer_dry_run_autostart_is_opt_in_and_changes_nothing(self):
        env = {"IRIS_OS_RELEASE": self.release()}
        plain = self.sh("install.sh", "--dry-run", env=env)
        self.assertEqual(plain.returncode, 0, plain.stdout + plain.stderr)
        self.assertNotIn("Start with my computer", plain.stdout)
        self.assertIn("ProtectSystem=strict", plain.stdout)
        opted = self.sh("install.sh", "--dry-run", "--with-autostart", env=env)
        self.assertEqual(opted.returncode, 0, opted.stdout + opted.stderr)
        self.assertIn("iris-desktop.desktop", opted.stdout)
        self.assertEqual(list(self.home.iterdir()), [], "a dry run must not create anything")

    # ---- purge completeness -----------------------------------------------------------------------------------
    def populate(self, env=None):
        """Create every path the installer, the autostart entry and the units can make, plus data and bystanders."""
        found = unit_gen.installed_paths(str(self.home), env or {})
        created = []
        for key in ("program", "units", "autostart"):
            for path in found[key]:
                path.parent.mkdir(parents=True, exist_ok=True)
                if path.suffix in (".service", ".desktop", ".json"):
                    path.write_text("x")
                else:
                    (path / "sub").mkdir(parents=True)
                    (path / "sub" / "file").write_text("x")
                created.append(path)
        data = found["data"]
        (data / "settings.json").write_text("{}")
        (data / "chats").mkdir()
        (data / "chats" / "one.json").write_text("{}")
        config = Path((env or {}).get("XDG_CONFIG_HOME") or self.home / ".config")
        bystanders = [config / "autostart" / "other.desktop", config / "systemd" / "user" / "other.service"]
        for path in bystanders:
            path.write_text("keep")
        return found, created, bystanders

    def test_uninstall_removes_everything_the_installer_creates_and_keeps_data(self):
        found, created, bystanders = self.populate()
        result = self.sh("uninstall.sh", "--yes")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        leftovers = [str(p) for p in created if p.exists()]
        self.assertEqual(leftovers, [])
        self.assertTrue((found["data"] / "settings.json").exists(), "data is kept unless purged")
        self.assertTrue((found["data"] / "chats" / "one.json").exists())
        for path in bystanders:
            self.assertEqual(path.read_text(), "keep", "uninstall must not touch other apps' files")

    def test_purge_data_removes_the_data_folder_too(self):
        found, created, bystanders = self.populate()
        result = self.sh("uninstall.sh", "--yes", "--purge-data")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertFalse(found["data"].exists())
        self.assertTrue(all(p.exists() for p in bystanders))
        self.assertEqual([p for p in created if p.exists()], [])

    def test_custom_data_and_config_folders_are_covered_too(self):
        data, config = self.home / "elsewhere" / "iris", self.home / "cfg"
        env = {"IRIS_DATA_DIR": str(data), "XDG_CONFIG_HOME": str(config)}
        data.mkdir(parents=True)
        (config / "autostart").mkdir(parents=True)
        (config / "systemd" / "user").mkdir(parents=True)
        found, created, bystanders = self.populate(env)
        result = self.sh("uninstall.sh", "--yes", "--purge-data", env=env)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual([p for p in created if p.exists()], [])
        self.assertFalse(data.exists())

    def test_uninstall_dry_run_removes_nothing_but_lists_the_autostart_entry(self):
        found, created, _ = self.populate()
        result = self.sh("uninstall.sh", "--dry-run")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("iris-desktop.desktop", result.stdout)
        self.assertEqual([p for p in created if not p.exists()], [])

    # ---- build script ----------------------------------------------------------------------------------------
    def test_build_script_check_reports_missing_tools_without_building(self):
        result = self.sh("build_packages.sh", "--check", env={"PATH": f"{self.stubs}:/usr/bin:/bin"})
        if result.returncode == 0:
            self.assertIn("All build tools", result.stdout)
            self.assertNotIn("Missing:", result.stdout)
        else:
            self.assertEqual(result.returncode, 1)
            self.assertIn("Missing:", result.stdout)
        self.assertFalse((ROOT / "dist-linux").exists())

    def test_build_script_dry_run_prints_the_build_and_checksum_steps(self):
        out = self.home / "out"
        result = self.sh("build_packages.sh", "--dry-run", "--out", str(out), env={"PATH": f"{self.stubs}:/usr/bin:/bin"})
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("npx tauri build --bundles deb,appimage", result.stdout)
        self.assertIn("sha256sum", result.stdout)
        self.assertFalse(out.exists())
        self.assertFalse((ROOT / "desktop" / "src-tauri" / "target").exists())

    def test_build_script_refuses_off_linux(self):
        result = self.sh("build_packages.sh", "--dry-run", env={"IRIS_TEST_OS": "Darwin"})
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("built on Linux", result.stderr)


@unittest.skipUnless(ON_LINUX and shutil.which("systemd-analyze"), "needs systemd-analyze (Linux)")
class SystemdVerify(unittest.TestCase):
    def test_generated_units_pass_systemd_analyze_verify(self):
        base = Path(tempfile.mkdtemp(prefix="iris-s4-verify-"))
        self.addCleanup(shutil.rmtree, base, True)
        for rel in ("venv/bin/python", "app/scripts/linux/iris_server.py", "tools/ollama/bin/ollama"):
            path = base / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("#!/bin/sh\n")
            path.chmod(0o755)
        units = base / "units"
        units.mkdir()
        (units / "iris-server.service").write_text(unit_gen.server_unit(base / "app", base / "venv", base / "tools", base))
        (units / "iris-ollama.service").write_text(unit_gen.ollama_unit(base / "tools"))
        result = subprocess.run(["systemd-analyze", "--user", "verify", str(units / "iris-ollama.service"), str(units / "iris-server.service")],
                                capture_output=True, text=True, timeout=60, env={**os.environ, "HOME": str(base)})
        iris_lines = [line for line in (result.stdout + result.stderr).splitlines() if "iris-" in line]
        self.assertEqual(iris_lines, [], result.stdout + result.stderr)


if __name__ == "__main__":
    unittest.main()
