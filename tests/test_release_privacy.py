"""The release privacy check: finds listed values in folders, archives and UTF-16 text, and never prints them."""
import io
import sys
import tempfile
import unittest
import zipfile
from contextlib import redirect_stdout
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import check_release_privacy as check  # noqa: E402


class ReleasePrivacyTests(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(__import__("shutil").rmtree, self.dir, True)
        self.list = self.dir / "private.txt"
        self.list.write_text("# owner values\nAlice-PC.example-net.ts.net\n\nsecret-proxy-port-4242\n", encoding="utf-8")
        self.out = self.dir / "release"
        self.out.mkdir()

    def run_check(self, *paths):
        buffer = io.StringIO()
        with redirect_stdout(buffer):
            code = check.main(["--list", str(self.list), *map(str, paths)])
        return code, buffer.getvalue()

    def test_clean_release_passes(self):
        (self.out / "readme.txt").write_text("nothing personal here", encoding="utf-8")
        self.assertEqual(self.run_check(self.out)[0], 0)

    def test_finds_utf8_any_case_and_names_only_the_entry(self):
        (self.out / "config.json").write_text('{"url": "https://alice-pc.EXAMPLE-net.ts.net"}', encoding="utf-8")
        code, output = self.run_check(self.out)
        self.assertEqual(code, 1)
        self.assertIn("list entry 2", output)
        self.assertNotIn("example-net", output.lower())

    def test_finds_utf16_strings_in_binaries(self):
        (self.out / "app.exe").write_bytes(b"MZ\x00" + "secret-proxy-port-4242".encode("utf-16-le") + b"\x00")
        code, output = self.run_check(self.out / "app.exe")
        self.assertEqual(code, 1)
        self.assertIn("list entry 4", output)

    def test_looks_inside_apks(self):
        apk = self.out / "app.apk"
        with zipfile.ZipFile(apk, "w", zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("classes.dex", b"\x00https://alice-pc.example-net.ts.net\x00")
        code, output = self.run_check(apk)
        self.assertEqual(code, 1)
        self.assertIn("app.apk!classes.dex", output)

    def test_finds_non_ascii_values_in_both_encodings_and_mixed_case(self):
        self.list.write_text("Élodie\n", encoding="utf-8")
        path = self.out / "app.bin"
        for encoding in ("utf-8", "utf-16-le"):
            for value in ("élodie", "ÉLODIE", "éLoDiE", "ÉlOdIe"):
                with self.subTest(encoding=encoding, value=value):
                    path.write_bytes(value.encode(encoding))
                    code, output = self.run_check(path)
                    self.assertEqual(code, 1)
                    self.assertIn("FOUND list entry 1 in ", output)

    def test_finds_and_redacts_a_value_in_a_filename(self):
        self.list.write_text("Élodie\n", encoding="utf-8")
        path = self.out / "ÉLODIE.txt"
        path.write_text("clean", encoding="utf-8")
        code, output = self.run_check(self.out)
        self.assertEqual(code, 1)
        self.assertIn(f"FOUND list entry 1 in the name of {self.out / '***.txt'}", output)
        self.assertNotIn("élodie", output.casefold())

    def test_looks_inside_a_zip_inside_an_apk(self):
        nested = io.BytesIO()
        with zipfile.ZipFile(nested, "w", zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("config.txt", "secret-proxy-port-4242")
        apk = self.out / "app.apk"
        with zipfile.ZipFile(apk, "w", zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("assets/config.zip", nested.getvalue())
        code, output = self.run_check(apk)
        self.assertEqual(code, 1)
        self.assertIn("app.apk!assets/config.zip!config.txt", output)

    def test_no_list_is_an_error_not_a_pass(self):
        buffer = io.StringIO()
        with redirect_stdout(buffer):
            code = check.main(["--list", str(self.dir / "missing.txt"), str(self.out)])
        self.assertEqual(code, 2)
