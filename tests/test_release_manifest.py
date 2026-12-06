"""scripts/make_release_manifest.py: a manifest from a release-candidate folder and the SHA256SUMS.txt check, with
temporary files only (no build output, no network)."""
import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import make_release_manifest as mm  # noqa: E402


def sha(data):
    return hashlib.sha256(data).hexdigest()


class ManifestTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.folder = Path(self._tmp.name)

    def put(self, name, data):
        (self.folder / name).write_bytes(data)

    def sums(self, *lines):
        (self.folder / mm.SUMS).write_text("\n".join(lines) + "\n", encoding="utf-8")

    def test_matching_folder_verifies_and_is_recorded(self):
        self.put("a.exe", b"installer")
        self.put("b.apk", b"phone")
        self.sums(f"{sha(b'installer')}  a.exe", f"{sha(b'phone')} *b.apk")
        manifest = mm.make_manifest(self.folder, commit="abc123")
        self.assertTrue(manifest["checksums_verified"])
        self.assertEqual(manifest["problems"], [])
        self.assertEqual(manifest["build_commit"], "abc123")
        self.assertEqual([f["name"] for f in manifest["files"]], ["a.exe", "b.apk"])
        self.assertEqual(manifest["files"][0], {"name": "a.exe", "size": 9, "sha256": sha(b"installer")})
        self.assertIn("python", manifest["tools"])
        self.assertRegex(manifest["build_time_utc"], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$")

    def test_changed_file_is_a_problem(self):
        self.put("a.exe", b"installer")
        self.sums(f"{sha(b'something else')}  a.exe")
        manifest = mm.make_manifest(self.folder, commit="x")
        self.assertFalse(manifest["checksums_verified"])
        self.assertIn("a.exe: SHA-256 is", manifest["problems"][0])

    def test_missing_and_unlisted_files_are_problems(self):
        self.put("extra.bin", b"x")
        self.sums(f"{sha(b'gone')}  gone.apk")
        problems = mm.make_manifest(self.folder, commit="x")["problems"]
        self.assertTrue(any("gone.apk" in p and "not found" in p for p in problems))
        self.assertTrue(any("extra.bin" in p and "not listed" in p for p in problems))

    def test_missing_or_malformed_sums_file(self):
        self.assertEqual(mm.verify(self.folder)[1], [f"{mm.SUMS} is missing"])
        (self.folder / mm.SUMS).write_text("not a checksum line\n", encoding="utf-8")
        self.assertIn("line 1", mm.verify(self.folder)[1][0])

    def test_name_with_a_path_is_refused(self):
        self.sums(f"{sha(b'x')}  ../outside.txt")
        files, problems = mm.verify(self.folder)
        self.assertEqual(files, [])
        self.assertEqual(len(problems), 1)

    def test_main_writes_manifest_and_sets_exit_code(self):
        self.put("a.exe", b"installer")
        self.sums(f"{sha(b'installer')}  a.exe")
        self.assertEqual(mm.main([str(self.folder), "--commit", "abc"]), 0)
        written = json.loads((self.folder / mm.MANIFEST).read_text(encoding="utf-8"))
        self.assertTrue(written["checksums_verified"])
        # the manifest itself is never an "unlisted file" on the next run
        self.assertEqual(mm.main([str(self.folder), "--commit", "abc"]), 0)
        self.put("a.exe", b"tampered")
        self.assertEqual(mm.main([str(self.folder), "--commit", "abc"]), 1)
        self.assertFalse(json.loads((self.folder / mm.MANIFEST).read_text(encoding="utf-8"))["checksums_verified"])
        self.assertEqual(mm.main([str(self.folder / "nope")]), 2)


if __name__ == "__main__":
    unittest.main()
