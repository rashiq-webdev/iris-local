import hashlib
import io
import tarfile
import tempfile
import unittest
from pathlib import Path

from scripts.linux import make_tarball

FILES = [
    ("voice_call_server.py", "100644"),
    ("scripts/linux/install.sh", "100755"),
    ("scripts/linux/iris_server.py", "100644"),
    ("docs/README.md", "100644"),
]


def read(path):
    return f"content of {path}\n".encode()


def members(target):
    with tarfile.open(target, "r:gz") as archive:
        return {m.name: m for m in archive.getmembers()}


class BuildTests(unittest.TestCase):
    def build(self, files=FILES, out=None, release="9.9.9", mtime=1_700_000_000):
        out = out or tempfile.mkdtemp()
        self.addCleanup(lambda: __import__("shutil").rmtree(out, ignore_errors=True))
        return make_tarball.build(files, read, out, release, mtime)

    def test_same_input_gives_the_same_bytes(self):
        first, digest_a = self.build()
        second, digest_b = self.build()
        self.assertEqual(digest_a, digest_b)
        self.assertEqual(first.read_bytes(), second.read_bytes())

    def test_one_top_folder_and_neutral_owner(self):
        target, _ = self.build()
        found = members(target)
        self.assertEqual({name.split("/")[0] for name in found}, {"iris-9.9.9"})
        for member in found.values():
            self.assertEqual((member.uid, member.gid, member.mtime), (0, 0, 1_700_000_000))

    def test_install_script_is_executable_and_others_are_not(self):
        found = members(self.build()[0])
        self.assertEqual(found["iris-9.9.9/scripts/linux/install.sh"].mode, 0o755)
        self.assertEqual(found["iris-9.9.9/docs/README.md"].mode, 0o644)

    def test_checksum_file_matches_the_archive(self):
        target, digest = self.build()
        line = (target.parent / "SHA256SUMS").read_text(encoding="utf-8").strip()
        self.assertEqual(line, f"{hashlib.sha256(target.read_bytes()).hexdigest()}  {target.name}")
        self.assertEqual(digest, line.split()[0])

    def test_refuses_a_symbolic_link(self):
        with self.assertRaises(SystemExit):
            self.build(FILES + [("link", "120000")])

    def test_refuses_unsafe_paths(self):
        for bad in ("../evil", "/etc/passwd", "a/../../b", "C:/x"):
            with self.subTest(bad=bad), self.assertRaises(SystemExit):
                self.build(FILES + [(bad, "100644")])

    def test_refuses_an_archive_without_the_installer(self):
        with self.assertRaises(SystemExit):
            self.build([f for f in FILES if f[0] != "scripts/linux/install.sh"])

    def test_safe_helper(self):
        self.assertTrue(make_tarball.safe("docs/a.md"))
        self.assertFalse(make_tarball.safe(""))
        self.assertFalse(make_tarball.safe("..\\x"))


class SelectionTests(unittest.TestCase):
    def test_repo_selection_leaves_out_apps_and_private_files(self):
        rows = make_tarball.tracked()
        paths = [path for path, _ in rows]
        self.assertTrue(paths)
        for path in paths:
            self.assertFalse(path.startswith(make_tarball.LEFT_OUT), path)
            self.assertFalse(path.endswith((".apk", ".exe", ".pt", ".onnx")), path)
            self.assertNotIn(".claude/", path)
        for required in make_tarball.REQUIRED:
            self.assertIn(required, paths)
        self.assertNotIn("120000", {mode for _, mode in rows})

    def test_version_comes_from_pyproject(self):
        self.assertRegex(make_tarball.version(), r"^\d+\.\d+\.\d+")


if __name__ == "__main__":
    unittest.main()
