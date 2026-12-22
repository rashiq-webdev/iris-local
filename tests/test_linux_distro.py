"""jarvis_core/linux_distro.py and the distro handling of scripts/linux/install.sh.

The os-release fixtures below are written from memory of each distribution's file format (the keys that matter:
ID, ID_LIKE, VERSION_ID, VARIANT_ID); they were not copied from real machines. Pure tests run everywhere; the
install.sh checks need Linux with bash (WSL) and run it with --dry-run only."""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from jarvis_core import linux_distro as ld  # noqa: E402

INSTALL = ROOT / "scripts" / "linux" / "install.sh"
ON_LINUX = sys.platform.startswith("linux")
BASH = shutil.which("bash")

FIXTURES = {
    "ubuntu2204": ('NAME="Ubuntu"\nVERSION="22.04.4 LTS (Jammy Jellyfish)"\nID=ubuntu\nID_LIKE=debian\nVERSION_ID="22.04"\n', "debian", "tested"),
    "ubuntu2404": ('PRETTY_NAME="Ubuntu 24.04.1 LTS"\nNAME="Ubuntu"\nVERSION_ID="24.04"\nID=ubuntu\nID_LIKE=debian\n', "debian", "tested"),
    "debian12": ('PRETTY_NAME="Debian GNU/Linux 12 (bookworm)"\nNAME="Debian GNU/Linux"\nVERSION_ID="12"\nID=debian\n', "debian", "untested"),
    "fedora40": ('NAME="Fedora Linux"\nVERSION="40 (Workstation Edition)"\nID=fedora\nVERSION_ID=40\nVARIANT_ID=workstation\n', "fedora", "untested"),
    "arch": ('NAME="Arch Linux"\nPRETTY_NAME="Arch Linux"\nID=arch\nBUILD_ID=rolling\n', "arch", "untested"),
    "tumbleweed": ('NAME="openSUSE Tumbleweed"\n# comment\nID="opensuse-tumbleweed"\nID_LIKE="opensuse suse"\nVERSION_ID="20261201"\n', "suse", "untested"),
    "mint": ('NAME="Linux Mint"\nVERSION_ID="21.3"\nID=linuxmint\nID_LIKE="ubuntu debian"\n', "debian", "untested"),
    "pop": ('NAME="Pop!_OS"\nVERSION_ID="22.04"\nID=pop\nID_LIKE="ubuntu debian"\n', "debian", "untested"),
    "nixos": ('NAME=NixOS\nID=nixos\nVERSION_ID="24.05"\n', "unknown", "refused"),
    "alpine": ('NAME="Alpine Linux"\nID=alpine\nVERSION_ID=3.20.1\n', "unknown", "refused"),
}


class Parse(unittest.TestCase):
    def test_quotes_comments_and_junk(self):
        data = ld.parse_os_release('# c\nID="ubuntu"\nID_LIKE=\'debian x\'\n\nnot a pair\n9BAD=1\nVERSION_ID=22.04\n')
        self.assertEqual(data, {"ID": "ubuntu", "ID_LIKE": "debian x", "VERSION_ID": "22.04"})
        self.assertEqual(ld.parse_os_release(""), {})
        self.assertEqual(ld.parse_os_release(None), {})


class Families(unittest.TestCase):
    def test_every_fixture(self):
        for name, (text, family, status) in FIXTURES.items():
            libc = "musl" if name == "alpine" else "glibc"
            info = ld.detect(text, libc=libc)
            self.assertEqual(info["family"], family, name)
            self.assertEqual(info["status"], status, name)
            self.assertEqual(info["ok"], status != "refused", name)

    def test_fields(self):
        info = ld.detect(FIXTURES["mint"][0])
        self.assertEqual((info["id"], info["id_like"], info["version_id"]), ("linuxmint", ["ubuntu", "debian"], "21.3"))
        self.assertEqual(ld.detect(FIXTURES["fedora40"][0])["variant_id"], "workstation")

    def test_only_the_three_ubuntu_lts_are_tested(self):
        self.assertEqual(ld.detect('ID=ubuntu\nVERSION_ID="20.04"\n')["status"], "untested")
        self.assertEqual(ld.detect('ID=ubuntu\nVERSION_ID="26.04"\n')["status"], "tested")

    def test_id_beats_id_like(self):
        self.assertEqual(ld.family_of("fedora", ["debian"]), "fedora")
        self.assertEqual(ld.family_of("rocky", ["rhel", "centos", "fedora"]), "fedora")
        self.assertEqual(ld.family_of("manjaro", ["arch"]), "arch")
        self.assertEqual(ld.family_of("", []), "unknown")

    def test_alpine_and_musl_refused_with_a_clear_message(self):
        info = ld.detect(FIXTURES["alpine"][0], libc="musl")
        self.assertFalse(info["ok"])
        self.assertIn("musl", " ".join(info["messages"]))
        # a glibc distro on a musl libc (odd, but musl wins)
        self.assertFalse(ld.detect(FIXTURES["ubuntu2404"][0], libc="musl")["ok"])
        self.assertEqual(ld.detect_libc("", False, "alpine"), "musl")
        self.assertEqual(ld.detect_libc("ldd (Ubuntu GLIBC 2.39-0ubuntu8) 2.39"), "glibc")
        self.assertEqual(ld.detect_libc("musl libc (x86_64)\nVersion 1.2.5"), "musl")
        self.assertEqual(ld.detect_libc("", True), "musl")

    def test_arch_says_what_is_supported(self):
        info = ld.detect(FIXTURES["ubuntu2404"][0], machine="aarch64")
        self.assertFalse(info["ok"])
        self.assertIn("x86_64", " ".join(info["messages"]))
        self.assertIn("aarch64", " ".join(info["messages"]))

    def test_nixos_message(self):
        self.assertIn("declarative", " ".join(ld.detect(FIXTURES["nixos"][0])["messages"]))

    def test_wsl(self):
        self.assertTrue(ld.is_wsl("Linux version 5.15.167.4-microsoft-standard-WSL2"))
        self.assertTrue(ld.is_wsl("", {"WSL_DISTRO_NAME": "Ubuntu"}))
        self.assertFalse(ld.is_wsl("Linux version 6.8.0-generic"))
        info = ld.detect(FIXTURES["ubuntu2404"][0], proc_version="... microsoft-standard-WSL2")
        self.assertTrue(info["wsl"])
        self.assertEqual(info["status"], "tested")  # WSL does not change the distro verdict, it adds a note
        self.assertTrue(any("WSL" in m for m in info["messages"]))


class Packages(unittest.TestCase):
    def test_every_family_has_every_needed_package(self):
        for key, entry in ld.PACKAGES.items():
            for family in ("debian", "fedora", "arch", "suse"):
                self.assertIn(family, entry, key)
                if key == "xdotool":
                    self.assertIsNone(entry[family])
                else:
                    self.assertIsInstance(entry[family], ld.Pkg, (key, family))
                    self.assertRegex(entry[family].name, r"^[A-Za-z0-9][A-Za-z0-9+._-]*$")  # shell-safe

    def test_real_names_spot_checks(self):
        names = {(k, f): ld.PACKAGES[k][f].name for k in ("libxtst", "pactl", "webkit2gtk", "xclip") for f in ("debian", "fedora", "arch", "suse")}
        self.assertEqual(names[("libxtst", "debian")], "libxtst6")
        self.assertEqual(names[("libxtst", "fedora")], "libXtst")
        self.assertEqual(names[("libxtst", "arch")], "libxtst")
        self.assertEqual(names[("pactl", "arch")], "libpulse")
        self.assertEqual(names[("webkit2gtk", "fedora")], "webkit2gtk4.1")
        self.assertEqual(names[("webkit2gtk", "arch")], "webkit2gtk-4.1")

    def test_xdotool_is_never_suggested(self):
        for family in ("debian", "fedora", "arch", "suse"):
            self.assertEqual(ld.install_command(family, ["xdotool"]), "")

    def test_install_commands_use_the_right_manager(self):
        self.assertEqual(ld.install_command("debian", ["curl", "xclip"]), "sudo apt install curl xclip")
        self.assertEqual(ld.install_command("fedora", ["curl", "libxtst"]), "sudo dnf install curl libXtst")
        self.assertEqual(ld.install_command("arch", ["curl", "pactl"]), "sudo pacman -S --needed curl libpulse")
        self.assertEqual(ld.install_command("suse", ["curl"]), "sudo zypper install curl")
        self.assertEqual(ld.install_command("unknown", ["curl"]), "")
        self.assertEqual(ld.install_command("debian", []), "")

    def test_names_deduplicated(self):
        self.assertEqual(ld.install_command("arch", ["python_venv", "python_pip", "python_venv"]), "sudo pacman -S --needed python python-pip")

    def test_unsure_names_are_reported(self):
        self.assertIn("wireplumber", ld.unsure_names("suse", ["wpctl"]))
        self.assertEqual(ld.unsure_names("debian", ["curl", "xclip", "libxtst"]), [])

    def test_missing_optional(self):
        have = {"xclip": "/usr/bin/xclip", "wpctl": "/usr/bin/wpctl"}.get
        self.assertEqual(ld.missing_optional(have), ["playerctl", "ffmpeg", "espeak", "notify_send"])
        self.assertEqual(ld.missing_optional(lambda c: "x"), [])
        self.assertEqual(ld.missing_optional(lambda c: None)[:2], ["xclip", "wl_clipboard"])

    def test_python_status(self):
        self.assertEqual(ld.python_status({"3.11": "/usr/bin/python3.11", "3.12": "/x"})["use"], "/usr/bin/python3.11")
        other = ld.python_status({"3.10": "/usr/bin/python3.10"})
        self.assertEqual(other["use"], "")
        self.assertIn("3.10", other["message"])
        self.assertIn("uv", ld.python_status({})["message"])


@unittest.skipUnless(ON_LINUX and BASH, "runs install.sh: Linux with bash only")
class InstallScript(unittest.TestCase):
    def run_install(self, name, *args, **env):
        handle = tempfile.NamedTemporaryFile("w", suffix=".os-release", delete=False)
        handle.write(FIXTURES[name][0])
        handle.close()
        self.addCleanup(os.unlink, handle.name)
        home = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, home, True)
        full = {**os.environ, "HOME": home, "IRIS_OS_RELEASE": handle.name, "IRIS_TEST_OS": "Linux", "IRIS_TEST_ARCH": "x86_64",
                "IRIS_TEST_LIBC": "glibc", "IRIS_TEST_WSL": "0", **env}
        full.pop("IRIS_DATA_DIR", None)
        result = subprocess.run([BASH, str(INSTALL), "--dry-run", *args], capture_output=True, text=True, env=full, timeout=120)
        self.assertEqual(os.listdir(home), [], "a dry run must not create anything")
        return result

    def test_bash_family_matches_the_python_module(self):
        for name, (_text, family, status) in FIXTURES.items():
            if status == "refused":
                continue
            result = self.run_install(name, "--allow-untested")
            self.assertEqual(result.returncode, 0, (name, result.stderr))
            expected = "ok (tested target)" if status == "tested" else "UNTESTED"
            self.assertIn(expected, result.stdout, name)
            if status == "untested":
                self.assertIn(f"({family} family", result.stdout, name)

    def test_untested_distro_needs_the_flag(self):
        for name in ("debian12", "fedora40", "arch", "tumbleweed", "mint", "pop"):
            result = self.run_install(name)
            self.assertNotEqual(result.returncode, 0, name)
            self.assertIn("--allow-untested", result.stderr)

    def test_refused_even_with_the_flag(self):
        result = self.run_install("alpine", "--allow-untested", IRIS_TEST_LIBC="musl")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("musl", result.stderr)
        result = self.run_install("nixos", "--allow-untested")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("NixOS", result.stderr)
        result = self.run_install("ubuntu2404", IRIS_TEST_ARCH="aarch64")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("x86_64", result.stderr)
        self.assertIn("aarch64", result.stderr)

    def test_wsl_is_a_note_not_a_refusal(self):
        result = self.run_install("ubuntu2404", IRIS_TEST_WSL="1")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("WSL detected", result.stdout)

    def test_missing_tools_command_uses_the_family_manager(self):
        # an empty PATH-free sandbox: only bash builtins and a stub dir with the commands bash itself needs
        stub = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, stub, True)
        for tool in ("uname", "id", "grep", "dirname", "cat", "ls", "ldd", "mkdir", "rm", "cut", "tr"):
            found = shutil.which(tool)
            if found:
                os.symlink(found, os.path.join(stub, tool))
        expectations = {"fedora40": "sudo dnf install", "arch": "sudo pacman -S --needed", "tumbleweed": "sudo zypper install", "debian12": "sudo apt install"}
        for name, expected in expectations.items():
            result = self.run_install(name, "--allow-untested", PATH=stub)
            self.assertIn(expected, result.stderr, (name, result.stdout, result.stderr))
            self.assertNotIn("DESTRUCTIVE", result.stderr)


if __name__ == "__main__":
    unittest.main()
