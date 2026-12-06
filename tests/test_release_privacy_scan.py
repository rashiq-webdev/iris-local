"""scripts/release_privacy_scan.py. Every fake secret is assembled at run time so this file does not itself trip
the scanner, and every test asserts the raw value never appears in the report."""
import io
import json
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import release_privacy_scan as rps  # noqa: E402

# Fake values, built from pieces.
ANTHROPIC = "sk-" + "ant-" + "api03-" + "Zq8" + "Kd2LmN9" + "xW4vR7tYp3Hs"
GITHUB = "gh" + "p_" + "A1b2C3d4E5f6G7h8I9j0" + "K1l2M3n4O5p6Q7r8S9t0"
AWS = "AK" + "IA" + "ABCDEFGH" + "IJKLMNOP"
PEM = "-----" + "BEGIN " + "RSA PRIVATE" + " KEY-----"
TS_IP = ".".join(["100", "70", "12", "34"])
LAN_IP = ".".join(["10", "77", "0", "6"])
USER_PATH = "C:" + "\\" + "Users" + "\\" + "zed" + "wick"
EMAIL = "jane" + "." + "doe" + "@" + "acme-corp" + ".io"
HOST = "pc-1." + "tail" + "9abc." + "ts" + ".net"
CRED_VALUE = "k9Xv2" + "Lm8Qr4" + "Tz7Wp1"


class ScanTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)

    def put(self, name, data):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data if isinstance(data, bytes) else data.encode("utf-8"))
        return path

    def scan(self, allowlist=None, private=None, **kwargs):
        return rps.scan_paths([self.root], allowlist or [], private, **kwargs)

    def rules(self, findings):
        return sorted({f["rule"] for f in findings})

    def test_clean_tree_has_no_findings(self):
        self.put("README.md", "Jarvis runs locally. Contact: noreply@example.com or user@localhost.\nSee C:\\Users\\Public\\x\n")
        self.put("app.py", "API_KEY = os.environ['API_KEY']\ntoken = 'changeme-token-value'\nip = '127.0.0.1'\n")
        findings, allowed, notes = self.scan()
        self.assertEqual((findings, allowed, notes), ([], [], []))

    def test_vendor_secrets_are_found_and_masked(self):
        text = f"a = '{ANTHROPIC}'\nb = '{GITHUB}'\nc = '{AWS}'\n{PEM}\n"
        self.put("cfg.py", text)
        findings, _a, _n = self.scan()
        self.assertEqual(self.rules(findings), ["anthropic-key", "aws-access-key", "github-token", "private-key-block"])
        out = rps.report(findings, [], [], [])
        for secret in (ANTHROPIC, GITHUB, AWS, PEM, ANTHROPIC[:12], GITHUB[:10], AWS[:8]):
            self.assertNotIn(secret, out)
        self.assertIn("[anthropic-key]", out)
        self.assertNotIn(ANTHROPIC, json.dumps(json.loads(rps.report(findings, [], [], [], as_json=True))))

    def test_personal_data_rules(self):
        self.put("notes.md", f"phone {TS_IP}\nlan {LAN_IP}\npath {USER_PATH}\\Documents\nmail {EMAIL}\nhost {HOST}\n")
        findings, _a, _n = self.scan()
        self.assertEqual(self.rules(findings), ["email", "lan-10-77", "tailscale-hostname", "tailscale-ip",
                                                "user-profile-path"])
        out = rps.report(findings, [], [], [])
        for value in (TS_IP, LAN_IP, USER_PATH, "zedwick", EMAIL, HOST):
            self.assertNotIn(value, out)

    def test_tailscale_range_is_cgnat_only(self):
        hits = lambda ip: bool(rps.scan_text(f"x {ip} y"))  # noqa: E731
        for inside in ("100" + ".64.0.1", "100" + ".100.5.5", "100" + ".127.255.254", "100" + ".101.102.103"):
            self.assertTrue(hits(inside), inside)
        for outside in ("100.63.0.1", "100.128.0.1", "100.200.1.1", "1100.64.0.1", "100.64.0.1.5", "100.64.0.1234",
                        "v100.64", "100.5.5.5"):
            self.assertFalse(hits(outside), outside)

    def test_public_constants_and_placeholders_are_not_flagged(self):
        text = ("dns 100.100.100.100\nC:\\Users\\Public\\\nC:\\Users\\%USERNAME%\\x\nC:\\Users\\<you>\\x\n"
                "/home/runner/work\nhttps://user:pass@host.example/x\nlogo@2x.png\nmail a@example.org b@x.invalid\n")
        self.assertEqual(rps.scan_text(text), [])

    def test_user_paths_in_three_styles(self):
        users = "Us" + "ers"
        samples = ["C:" + chr(92) + users + chr(92) + "zedwick" + chr(92) + "x", "c:/" + users.lower() + "/zedwick/x",
                   "D:" + chr(92) * 2 + users + chr(92) * 2 + "zedwick", "/" + users + "/zedwick/x", "/ho" + "me/zedwick/x"]
        for sample in samples:
            self.assertEqual([f[0] for f in rps.scan_text(sample)], ["user-profile-path"], sample)

    def test_quoted_credentials_need_entropy_and_no_placeholder(self):
        self.assertEqual([f[0] for f in rps.scan_text(f'password = "{CRED_VALUE}"')], ["quoted-credential"])
        for benign in ('password = "changeme12345678"', 'token = "your-token-goes-here1"', 'api_key = "aaaaaaaaaaaaaaaa"',
                       'secret = os.environ["APP_SECRET_VALUE_123"]', 'token = "abcdefghijklmnop"',
                       'password = "${DB_PASSWORD_VALUE}"', 'passwd = "foo.bar(baz)12345"'):
            self.assertEqual(rps.scan_text(benign), [], benign)

    def test_file_name_rules(self):
        for name in (".env", "prod.env", "release.jks", "my.keystore", "cert.pem", "id_rsa", "unlock_agent.py",
                     "backup/settings.json", "client-key.txt", "android/local.properties"):
            self.put(name, "x")
        self.put(".env.example", "A=1")
        findings, _a, _n = self.scan()
        flagged = {f["path"] for f in findings}
        self.assertEqual(flagged, {".env", "prod.env", "release.jks", "my.keystore", "cert.pem", "id_rsa",
                                   "unlock_agent.py", "backup/settings.json", "client-key.txt",
                                   "android/local.properties"})

    def test_binary_files_only_use_structural_rules(self):
        self.put("blob.bin", b"\x00\x01" + f"{ANTHROPIC}".encode() + b"\x00" + f" mail {EMAIL} ".encode())
        findings, _a, _n = self.scan()
        self.assertEqual(self.rules(findings), ["anthropic-key"])
        self.assertEqual(findings[0]["excerpt"], "(binary)")

    def test_utf16_user_path_in_a_windows_binary(self):
        self.put("tool.exe", b"MZ\x00\x00" + (USER_PATH + "\\x").encode("utf-16-le"))
        findings, _a, _n = self.scan()
        self.assertEqual(self.rules(findings), ["user-profile-path"])

    def test_archives_are_read_one_level_deep(self):
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as archive:
            archive.writestr("assets/config.txt", f"key {GITHUB}")
            archive.writestr("release.jks", "k")
        self.put("app.apk", buffer.getvalue())
        findings, _a, _n = self.scan()
        self.assertEqual({(f["rule"], f["path"]) for f in findings},
                         {("github-token", "app.apk!assets/config.txt"), ("keystore", "app.apk!release.jks")})

    def test_git_and_dependency_folders_are_skipped_unless_asked(self):
        self.put(".git/config", f"{TS_IP}")
        self.put("node_modules/x/a.js", f"{TS_IP}")
        self.assertEqual(self.scan()[0], [])
        self.assertEqual(len(self.scan(include_git=True)[0]), 1)

    def test_private_list_reports_line_numbers_not_values(self):
        self.put("doc.md", "hello Zedwick Fakeperson here\n")
        private = [(3, "zedwick fakeperson")]
        findings, _a, _n = self.scan(private=private)
        self.assertEqual([f["rule"] for f in findings], ["private-list-line-3"])
        out = rps.report(findings, [], [], [])
        self.assertNotIn("zedwick", out.lower())
        self.assertIn("private-list-line-3", out)

    def test_private_list_file_is_loaded_and_never_echoed(self):
        listing = self.put("lists/private.txt", "# comment\n\nZedwick Fakeperson\n")
        self.assertEqual(rps.load_private(listing), [(3, "zedwick fakeperson")])
        self.assertIsNone(rps.load_private(self.root / "nope.txt"))

    def test_secret_deep_in_a_very_long_line_is_found(self):
        line = "x" * 5000 + " " + ANTHROPIC + " " + "y" * 5000
        found = rps.scan_text(line)
        self.assertEqual([f[0] for f in found], ["anthropic-key"])
        self.assertLess(len(found[0][3]), 200)  # the excerpt stays short and masked
        self.assertNotIn(ANTHROPIC, found[0][3])
        self.put("min.js", line)
        self.assertEqual(self.rules(self.scan()[0]), ["anthropic-key"])

    def test_multiple_matches_on_one_line_are_all_masked(self):
        self.put("m.txt", f"{TS_IP} and {EMAIL} and {ANTHROPIC}\n")
        out = rps.report(self.scan()[0], [], [], [])
        for value in (TS_IP, EMAIL, ANTHROPIC, "acme-corp"):
            self.assertNotIn(value, out)

    def test_allowlist_needs_a_reason_and_matches_narrowly(self):
        bad = self.put("al.toml", '[[allow]]\nrule = "email"\npath = "*"\n')
        with self.assertRaises(ValueError):
            rps.load_allowlist(bad)
        self.put("notes.md", f"mail {EMAIL}\nphone {TS_IP}\n")
        good = self.put("good.toml", f"""[[allow]]
rule = "email"
path = "notes.md"
match = '@acme-corp\\.io$'
reason = "fixture"
[[allow]]
rule = "tailscale-ip"
path = "other.md"
reason = "wrong file, must not apply"
""")
        allowlist = rps.load_allowlist(good)
        findings, allowed, _n = self.scan(allowlist=allowlist)
        self.assertEqual([f["rule"] for f in findings], ["tailscale-ip"])
        self.assertEqual([f["rule"] for f in allowed], ["email"])
        self.assertIn("never used", rps.report(findings, allowed, [], allowlist))

    def test_shipped_allowlist_covers_placeholder_hostnames_inside_built_apk_and_aab(self):
        # The phone app's help text names "pc.example.ts.net" and "your-pc.your-tailnet.ts.net"; a built release
        # archive holds them in a dex file (path "app.apk!classes6.dex"), where the source-path entries cannot match.
        # A real tailnet name in the same dex must still be reported.
        entries = rps.load_allowlist(rps.DEFAULT_ALLOWLIST)
        placeholders = b"https://pc.example.ts.net https://your-pc.your-tailnet.ts.net"
        dex = b"dex 035" + bytes(1) + placeholders
        for name, member in (("app.apk", "classes6.dex"), ("app.aab", "base/dex/classes6.dex")):
            buffer = io.BytesIO()
            with zipfile.ZipFile(buffer, "w") as archive:
                archive.writestr(member, dex)
            self.put(name, buffer.getvalue())
        self.assertEqual(self.scan(allowlist=entries)[0], [])
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as archive:
            archive.writestr("classes.dex", dex + b" laptop-7f3.tailnet-9a1b.ts.net")
        self.put("real.apk", buffer.getvalue())
        findings, _a, _n = self.scan(allowlist=rps.load_allowlist(rps.DEFAULT_ALLOWLIST))
        self.assertEqual({(f["rule"], f["path"]) for f in findings}, {("tailscale-hostname", "real.apk!classes.dex")})

    def test_shipped_allowlist_loads_and_every_entry_has_a_reason(self):
        entries = rps.load_allowlist(rps.DEFAULT_ALLOWLIST)
        self.assertTrue(entries)
        for entry in entries:
            self.assertTrue(entry["reason"].strip())
            self.assertNotEqual(entry["path"], "")

    def test_cli_exit_codes_and_no_secret_in_output(self):
        self.put("a.txt", f"{AWS}\n")
        capture = io.StringIO()
        real = sys.stdout
        sys.stdout = capture
        try:
            code = rps.main([str(self.root), "--allowlist", str(self.root / "none.toml"), "--private-list", str(
                self.put("empty-private.txt", "# nothing\n"))])
        finally:
            sys.stdout = real
        self.assertEqual(code, 1)
        self.assertNotIn(AWS, capture.getvalue())
        clean = self.root / "clean"
        clean.mkdir()
        (clean / "ok.txt").write_text("fine", encoding="utf-8")
        sys.stdout = io.StringIO()
        try:
            empty = str(self.root / "empty-private.txt")  # never the real private list
            self.assertEqual(rps.main([str(clean), "--allowlist", str(self.root / "none.toml"),
                                       "--private-list", empty]), 0)
            self.assertEqual(rps.main([str(self.root / "missing")]), 2)
        finally:
            sys.stdout = real


if __name__ == "__main__":
    unittest.main()
