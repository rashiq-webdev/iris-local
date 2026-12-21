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
        pre = ROOT / "PRERELEASE"
        if pre.is_file():
            self.assertRegex(pre.read_text(encoding="utf-8").strip(), r"^beta\.\d{1,2}$")
        gradle = (ROOT / "android/app/build.gradle.kts").read_text(encoding="utf-8")
        self.assertIn('rootProject.file("../PRERELEASE")', gradle)
