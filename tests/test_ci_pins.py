"""The Linux CI job installs only pinned, checksummed tools and packages (security review item 8)."""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CI = (ROOT / "appveyor.yml").read_text(encoding="utf-8")


def pins(path):
    """{name: (version, number of hashes)} of a hashed lock."""
    found, name = {}, None
    for line in path.read_text(encoding="utf-8").splitlines():
        pin = re.match(r"([A-Za-z0-9._-]+)(?:\[[^\]]*\])?==([^\s;\\]+)", line)
        if pin:
            name = re.sub(r"[-_.]+", "-", pin[1]).lower()
            found[name] = (pin[2], 0)
        elif re.fullmatch(r"\s+--hash=sha256:[0-9a-f]{64}(?: \\)?", line):
            found[name] = (found[name][0], found[name][1] + 1)
        elif line.strip() and not line.lstrip().startswith("#"):
            raise AssertionError(f"{path.name}: not a pinned, hashed line: {line}")
    return found


class CiPinTests(unittest.TestCase):
    def test_downloaded_tools_have_a_fixed_version_and_a_checksum_written_here(self):
        self.assertNotIn("latest/download", CI)
        self.assertNotRegex(CI, r"(?m)^\s*[^#\n]*curl[^\n|]*\|\s*(ba)?sh")  # a script run as it arrives
        for name in ("UV", "RUSTUP"):
            self.assertRegex(CI, rf'(?m)^\s+{name}_VERSION: "\d+\.\d+\.\d+"$')
            self.assertRegex(CI, rf'(?m)^\s+{name}_SHA256: "[0-9a-f]{{64}}"$')
            self.assertRegex(CI, rf'echo "\${name}_SHA256  [\w./-]+" \| sha256sum -c -')
        self.assertRegex(CI, r'RUST_VERSION: "\d+\.\d+\.\d+"')

    def test_python_packages_come_from_the_hashed_lock_only(self):
        installs = re.findall(r"uv pip install[^\\\n]*(?:\\\n[^\\\n]*)*", CI)
        self.assertEqual(len(installs), 1, installs)
        for part in ("--require-hashes", "-r requirements/linux-ci.lock", "--build-constraint requirements/linux-ci-build.lock"):
            self.assertIn(part, installs[0])
        self.assertNotRegex(installs[0], r"[<>=]=?\d")

    def test_every_locked_package_has_a_hash_and_everything_asked_for_is_locked(self):
        for name in ("linux-ci", "linux-ci-build"):
            lock = pins(ROOT / "requirements" / f"{name}.lock")
            self.assertTrue(lock)
            self.assertEqual([p for p, (_, count) in lock.items() if not count], [])
            wanted = [re.split(r"[\[<>=\s]", line)[0].lower() for line in
                      (ROOT / "requirements" / f"{name}.in").read_text(encoding="utf-8").splitlines() if line and line[0] != "#"]
            self.assertEqual([p for p in wanted if p not in lock], [])

    def test_the_job_tests_the_same_versions_as_the_windows_lock(self):
        windows = {re.sub(r"[-_.]+", "-", name).lower(): version for name, version in re.findall(
            r"(?m)^([A-Za-z0-9._-]+)(?:\[[^\]]*\])?==([^\s;]+)", (ROOT / "requirements.lock").read_text(encoding="utf-8"))}
        linux = pins(ROOT / "requirements" / "linux-ci.lock")
        self.assertGreater(len(windows.keys() & linux.keys()), 40)
        self.assertEqual({p: (v, windows[p]) for p, (v, _) in linux.items() if p in windows and windows[p] != v}, {})


if __name__ == "__main__":
    unittest.main()
