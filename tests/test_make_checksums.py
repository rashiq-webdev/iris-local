"""scripts/make_checksums.py: create, verify, and round-trip through make_release_manifest's own verifier."""
import hashlib
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import make_checksums as mc  # noqa: E402
import make_release_manifest as mm  # noqa: E402


def sha(data):
    return hashlib.sha256(data).hexdigest()


class ChecksumsTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.folder = Path(self._tmp.name) / "rc"
        self.folder.mkdir()

    def put(self, name, data=b"x"):
        path = self.folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return path

    def test_create_lists_sorted_files_in_sha256sum_format(self):
        self.put("b.apk", b"phone")
        self.put("a.exe", b"installer")
        self.put("manifest.json", b"{}")
        out, entries = mc.create([self.folder])
        self.assertEqual(out, self.folder.resolve() / "SHA256SUMS.txt")
        self.assertEqual(out.read_bytes().decode(), f"{sha(b'installer')}  a.exe\n{sha(b'phone')}  b.apk\n")
        self.assertEqual([n for n, _ in entries], ["a.exe", "b.apk"])

    def test_rerun_ignores_its_own_output_and_is_stable(self):
        self.put("a.bin", b"1")
        first = mc.create([self.folder])[0].read_bytes()
        self.assertEqual(mc.create([self.folder])[0].read_bytes(), first)

    def test_round_trips_through_release_manifest_verifier(self):
        self.put("a.exe", b"installer")
        self.put("b.apk", b"phone")
        mc.create([self.folder])
        files, problems = mm.verify(self.folder)
        self.assertEqual(problems, [])
        self.assertEqual([f["name"] for f in files], ["a.exe", "b.apk"])
        self.assertEqual(mc.verify(self.folder), [])

    def test_create_from_a_file_list(self):
        a, b = self.put("a.bin", b"1"), self.put("b.bin", b"2")
        self.put("c.bin", b"3")
        out, entries = mc.create([a, b])
        self.assertEqual([n for n, _ in entries], ["a.bin", "b.bin"])
        self.assertEqual(out.parent, self.folder.resolve())

    def test_subfolders_need_recursive(self):
        self.put("top.bin", b"1")
        self.put("sub/inner.bin", b"2")
        self.assertEqual([n for n, _ in mc.create([self.folder])[1]], ["top.bin"])
        self.assertEqual([n for n, _ in mc.create([self.folder], recursive=True)[1]], ["sub/inner.bin", "top.bin"])

    def test_create_then_verify_agree_on_a_folder_with_subfolders(self):
        self.put("top.bin", b"1")
        self.put("sub/inner.bin", b"2")
        mc.create([self.folder])  # flat: inner.bin is not listed
        self.assertEqual(mc.verify(self.folder), [])  # and verify does not call it an extra
        self.assertTrue(any("sub/inner.bin" in p for p in mc.verify(self.folder, recursive=True)))
        mc.create([self.folder], recursive=True)
        self.assertEqual(mc.verify(self.folder, recursive=True), [])
        self.assertEqual(mc.verify(self.folder), [])

    def test_create_refuses_files_outside_the_base_and_empty_lists(self):
        outside = Path(self._tmp.name) / "elsewhere.bin"
        outside.write_bytes(b"z")
        with self.assertRaises(ValueError):
            mc.create([outside], base=self.folder)
        with self.assertRaises(ValueError):
            mc.create([self.folder])  # empty folder
        with self.assertRaises(ValueError):
            mc.create([self.folder / "missing.bin"])

    def test_verify_ok_then_each_failure(self):
        self.put("a.bin", b"1")
        self.put("b.bin", b"2")
        mc.create([self.folder])
        self.assertEqual(mc.verify(self.folder), [])
        self.assertEqual(mc.verify(self.folder / "SHA256SUMS.txt"), [])

        self.put("a.bin", b"changed")
        self.assertTrue(any(p.startswith("a.bin: SHA-256 is") for p in mc.verify(self.folder)))
        self.put("a.bin", b"1")

        (self.folder / "b.bin").unlink()
        self.assertTrue(any("b.bin: listed but not found" in p for p in mc.verify(self.folder)))
        self.put("b.bin", b"2")

        self.put("extra.bin", b"e")
        self.assertTrue(any("extra.bin: in the folder but not listed" in p for p in mc.verify(self.folder)))
        self.assertEqual(mc.verify(self.folder, allow_extra=True), [])

    def test_verify_missing_sums_file_and_malformed_and_duplicates(self):
        self.assertEqual(mc.verify(self.folder), ["SHA256SUMS.txt is missing"])
        self.put("SHA256SUMS.txt", f"nonsense\n{sha(b'1')}  a.bin\n{sha(b'1')}  a.bin\n".encode())
        self.put("a.bin", b"1")
        problems = mc.verify(self.folder)
        self.assertIn("line 1: not '<sha256>  <name>'", problems)
        self.assertIn("a.bin: listed twice", problems)

    def test_verify_rejects_unsafe_names_without_opening_them(self):
        secret = Path(self._tmp.name) / "outside.txt"
        secret.write_bytes(b"outside")
        good = sha(b"outside")
        lines = [f"{good}  ../outside.txt", f"{good}  /etc/passwd", f"{good}  C:/Windows/win.ini",
                 f"{good}  sub\\file.bin", f"{good}  ./a.bin"]
        self.put("SHA256SUMS.txt", ("\n".join(lines) + "\n").encode())
        problems = mc.verify(self.folder)
        self.assertEqual(sum("unsafe name" in p for p in problems), 5, problems)
        self.assertFalse(any("SHA-256 is" in p for p in problems))

    def test_verify_binary_flag_star_name_is_accepted(self):
        self.put("a.bin", b"1")
        self.put("SHA256SUMS.txt", f"{sha(b'1')} *a.bin\n".encode())
        self.assertEqual(mc.verify(self.folder), [])

    def test_cli_exit_codes(self):
        self.put("a.bin", b"1")
        self.assertEqual(mc.main(["create", str(self.folder)]), 0)
        self.assertEqual(mc.main(["verify", str(self.folder)]), 0)
        self.put("a.bin", b"2")
        self.assertEqual(mc.main(["verify", str(self.folder)]), 1)
        self.assertEqual(mc.main(["verify", str(self.folder), "--recursive"]), 1)


if __name__ == "__main__":
    unittest.main()
