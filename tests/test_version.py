"""Every part of Jarvis says the same version: the repository's VERSION file (release work, D4/D5)."""
import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class VersionTests(unittest.TestCase):
    def test_every_part_matches_the_version_file(self):
        version = (ROOT / "VERSION").read_text(encoding="utf-8").strip()
        self.assertRegex(version, r"^\d+\.\d+\.\d+$")
        found = {
            "desktop/src-tauri/tauri.conf.json": json.loads((ROOT / "desktop/src-tauri/tauri.conf.json").read_text(encoding="utf-8"))["version"],
            "desktop/package.json": json.loads((ROOT / "desktop/package.json").read_text(encoding="utf-8"))["version"],
            "desktop/src-tauri/Cargo.toml": re.search(r'^version = "([^"]+)"', (ROOT / "desktop/src-tauri/Cargo.toml").read_text(encoding="utf-8"), re.M).group(1),
            "pyproject.toml": re.search(r'^version = "([^"]+)"', (ROOT / "pyproject.toml").read_text(encoding="utf-8"), re.M).group(1),
        }
        from jarvis_core import skill_store

        found["jarvis_core/skill_store.py"] = ".".join(map(str, skill_store.JARVIS_VERSION))
        self.assertEqual({name: value for name, value in found.items() if value != version}, {})

    def test_the_android_app_reads_it(self):
        gradle = (ROOT / "android/app/build.gradle.kts").read_text(encoding="utf-8")
        self.assertIn('rootProject.file("../VERSION")', gradle)


class PrereleaseTests(unittest.TestCase):
    def test_the_prerelease_file_is_well_formed_and_the_android_build_reads_it(self):
        # Always present: "beta.N", "beta.N.M" or "final" (jarvis_core/version.py); the release script refuses anything else.
        self.assertRegex((ROOT / "PRERELEASE").read_text(encoding="utf-8").strip(), r"^(beta\.\d{1,2}(\.\d{1,2})?|final)$")
        gradle = (ROOT / "android/app/build.gradle.kts").read_text(encoding="utf-8")
        self.assertIn('rootProject.file("../PRERELEASE")', gradle)

    def test_a_phone_can_install_each_version_over_the_one_before(self):
        """The build file's own pattern and numbers: beta.4 < beta.4.1 < beta.5 < final, all above what was already published."""
        gradle = (ROOT / "android/app/build.gradle.kts").read_text(encoding="utf-8")
        pattern = re.search(r'val beta = Regex\("""(.+?)"""\)', gradle)[1]
        scale, step, final = map(int, re.search(r"versionCode = base \* (\d+) \+ \(if \(beta != null\) beta\[1\]\.toInt\(\) \* (\d+) \+ "
                                                r"\(beta\[2\]\.toIntOrNull\(\) \?: 0\) else (\d+)\)", gradle).groups())

        def code(base, pre=""):
            found = re.fullmatch(pattern, pre)
            self.assertTrue(found or not pre, pre)
            return base * scale + (int(found[1]) * step + int(found[2] or 0) if found else final)

        codes = [2000004, code(20000, "beta.4.1"), code(20000, "beta.5"), code(20000, "beta.10"), code(20000), code(20001, "beta.1"), code(20001)]
        self.assertEqual(codes, sorted(set(codes)))
        self.assertLess(code(999999), 2_100_000_000)    # Android's limit
