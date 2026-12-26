import hashlib
import json
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from scripts import prepare_release


def field(number, value):
    return bytes([(number << 3) | 2, len(value)]) + value


class PrepareReleaseTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        (self.root / "VERSION").write_text("2.0.0\n", encoding="utf-8")
        (self.root / "PRERELEASE").write_text("final\n", encoding="utf-8")
        self.changelog = self.root / "CHANGELOG.md"
        self.notes = "## Unreleased\n\n- New release.\n"
        self.changelog.write_text(f"# Changelog\n\n{self.notes}\n## Older\n\nOld notes.\n", encoding="utf-8")
        self.private_list = self.root / "private.txt"
        self.private_list.write_text("private-fixture.invalid\n", encoding="utf-8")
        self.installer = self.root / "Jarvis_2.0.0_x64-setup.exe"
        self.installer.write_bytes(b"Installer fixture")
        self.apk = self.root / "app-release.apk"
        with zipfile.ZipFile(self.apk, "w") as archive:
            archive.writestr("assets/fixture.txt", "APK fixture")
        self.aab = self.root / "app-release.aab"
        self.write_bundle(b"2.0.0")
        self.output = self.root / "candidate"
        mock = patch.object(prepare_release.subprocess, "run")
        self.aapt = mock.start()
        self.addCleanup(mock.stop)
        self.aapt.return_value.returncode = 0
        self.aapt.return_value.stdout = "package: name='example.jarvis' versionCode='2' versionName='2.0.0'\n"

    def write_bundle(self, version):
        attribute = field(1, b"http://schemas.android.com/apk/res/android")
        attribute += field(2, b"versionName") + field(3, version)
        with zipfile.ZipFile(self.aab, "w") as archive:
            archive.writestr("base/manifest/AndroidManifest.xml", field(1, field(4, attribute)))

    def prepare(self):
        prepare_release.prepare(
            self.installer, self.apk, self.aab, self.output, root=self.root, private_list=self.private_list,
        )

    def test_writes_release_metadata(self):
        self.prepare()
        manifest = json.loads((self.output / "manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["version"], "2.0.0")
        expected = []
        for path in (self.installer, self.apk, self.aab):
            data = path.read_bytes()
            expected.append({"name": path.name, "size_bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()})
        self.assertEqual(manifest["files"], expected)
        sums = "".join(f"{item['sha256']}  {item['name']}\n" for item in expected)
        self.assertEqual((self.output / "SHA256SUMS.txt").read_text(encoding="utf-8"), sums)
        self.assertEqual((self.output / "RELEASE_NOTES.md").read_text(encoding="utf-8"), self.notes)

    def test_refuses_installer_version_mismatch(self):
        self.installer = self.installer.rename(self.root / "Jarvis_1.0.0_x64-setup.exe")
        with self.assertRaisesRegex(ValueError, "installer filename must match VERSION"):
            self.prepare()
        self.assertFalse(self.output.exists())

    def test_refuses_apk_version_mismatch(self):
        self.aapt.return_value.stdout = "package: name='example.jarvis' versionName='1.0.0'\n"
        with self.assertRaisesRegex(ValueError, "APK versionName must match VERSION and PRERELEASE"):
            self.prepare()
        self.assertFalse(self.output.exists())

    def test_refuses_bundle_version_mismatch(self):
        self.write_bundle(b"1.0.0")
        with self.assertRaisesRegex(ValueError, "AAB versionName must match VERSION and PRERELEASE"):
            self.prepare()
        self.assertFalse(self.output.exists())

    def test_refuses_private_release_notes(self):
        self.changelog.write_text("## Unreleased\n\nprivate-fixture.invalid\n", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "metadata did not pass"):
            self.prepare()
        self.assertFalse(self.output.exists())
