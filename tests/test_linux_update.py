"""scripts/linux/check_update.py and the installer's --update / --rollback options.

No internet: file:// and a loopback http server only. The bash checks need Linux (WSL) and only dry-run or syntax-check;
no install is performed. Evidence: unit tests."""
import contextlib
import hashlib
import http.server
import importlib.util
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
import unittest.mock
from pathlib import Path

LINUX = Path(__file__).resolve().parents[1] / "scripts" / "linux"
spec = importlib.util.spec_from_file_location("check_update", LINUX / "check_update.py")
cu = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cu)

BODY = b"pretend tarball bytes"
GOOD = hashlib.sha256(BODY).hexdigest()


def run(*argv):
    out, err = io.StringIO(), io.StringIO()
    code = cu.main(list(argv), out=out, err=err)
    return code, out.getvalue(), err.getvalue()


class Fixture(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir, True)
        (self.dir / "iris-2.1.0.tar.gz").write_bytes(BODY)
        self.dest = self.dir / "out"

    def manifest(self, sha=GOOD, version="2.1.0", url="iris-2.1.0.tar.gz", name="manifest.json"):
        path = self.dir / name
        path.write_text(json.dumps({"version": version, "url": url, "sha256": sha, "notes": "n"}), encoding="utf-8")
        return path.as_uri()


class NoSource(unittest.TestCase):
    def test_default_does_nothing(self):
        with unittest.mock.patch.dict(os.environ, {"IRIS_DATA_DIR": tempfile.mkdtemp()}, clear=False):
            os.environ.pop("IRIS_UPDATE_MANIFEST", None)
            code, out, _ = run("download")
        self.assertEqual(code, 0)
        self.assertIn("Nothing to do", out)

    def test_setting_and_env_precedence(self):
        data = Path(tempfile.mkdtemp())
        (data / "settings.json").write_text('{"linux_update_manifest_url": "https://s.example/m.json"}', encoding="utf-8")
        self.assertEqual(cu.manifest_url(None, {}, data), "https://s.example/m.json")
        self.assertEqual(cu.manifest_url(None, {"IRIS_UPDATE_MANIFEST": "https://e/m"}, data), "https://e/m")
        self.assertEqual(cu.manifest_url("https://a/m", {"IRIS_UPDATE_MANIFEST": "https://e/m"}, data), "https://a/m")
        self.assertEqual(cu.manifest_url(None, {}, Path(tempfile.mkdtemp())), "")


class Download(Fixture):
    def test_check_reports_newer_and_downloads_nothing(self):
        code, out, _ = run("check", "--manifest", self.manifest(), "--current", "2.0.0")
        self.assertEqual(code, 0)
        self.assertIn("update available", out)
        self.assertFalse(self.dest.exists())

    def test_download_verifies_and_keeps_file(self):
        code, out, _ = run("download", "--manifest", self.manifest(), "--current", "2.0.0", "--dest", str(self.dest))
        self.assertEqual(code, 0, out)
        self.assertEqual((self.dest / "iris-2.1.0.tar.gz").read_bytes(), BODY)
        self.assertIn("SHA-256 ok", out)
        self.assertEqual(sorted(p.name for p in self.dest.iterdir()), ["iris-2.1.0.tar.gz"])  # no .part left

    def test_mismatch_refused_and_deleted(self):
        code, _, err = run("download", "--manifest", self.manifest(sha="0" * 64), "--current", "2.0.0", "--dest", str(self.dest))
        self.assertEqual(code, 3)
        self.assertIn("mismatch", err)
        self.assertEqual(list(self.dest.iterdir()), [])

    def test_up_to_date_downloads_nothing_unless_forced(self):
        code, out, _ = run("download", "--manifest", self.manifest(), "--current", "2.1.0", "--dest", str(self.dest))
        self.assertIn("up to date", out)
        self.assertFalse(self.dest.exists())
        code, _, _ = run("download", "--manifest", self.manifest(), "--current", "2.1.0", "--dest", str(self.dest), "--force")
        self.assertEqual(code, 0)

    def test_bad_manifests(self):
        for sha, version, url in (("zz", "2.1.0", "a.tar.gz"), (GOOD, "latest", "a.tar.gz"), (GOOD, "2.1.0", ""),
                                  (GOOD, "2.1.0", "a.zip")):
            code, _, err = run("download", "--manifest", self.manifest(sha=sha, version=version, url=url),
                               "--current", "1.0.0", "--dest", str(self.dest))
            self.assertEqual(code, 1, (sha, version, url))
            self.assertIn("ERROR", err)

    def test_url_schemes(self):
        for url in ("ftp://x/m", "http://example.com/m", "gopher://x"):
            with self.assertRaises(cu.UpdateError):
                cu.check_url(url)
        for url in ("https://example.com/m", "http://127.0.0.1:9/m", "http://localhost/m", "file:///tmp/m"):
            self.assertEqual(cu.check_url(url), url)

    def test_archive_name_sanitised(self):
        manifest = {"url": (self.dir / "iris-2.1.0.tar.gz").as_uri(), "sha256": GOOD}
        path = cu.download(manifest, self.dest)
        self.assertEqual(path.parent, self.dest)

    def test_version_compare(self):
        self.assertTrue(cu.newer("2.10.0", "2.9.0"))
        self.assertFalse(cu.newer("2.0.0", "2.0.0"))

    def test_betas_are_ordered_like_everywhere_else(self):
        rule = json.loads((Path(__file__).parent / "fixtures" / "update_rule.json").read_text(encoding="utf-8"))
        order = rule["order"]
        self.assertEqual(sorted(reversed(order), key=cu.parse_version), order)
        self.assertTrue(cu.newer("2.0.0-beta.6", "2.0.0-beta.5"))
        self.assertFalse(cu.newer("2.0.0-beta.6", "2.0.0"))
        for bad in ("2.0.0-rc.1", "2.0.0-beta", "2.0.0-beta.5\n", "2.0.0beta.5"):
            with self.assertRaises(cu.UpdateError):
                cu.parse_version(bad)

    def test_installed_version_is_the_full_one_and_an_old_beta_is_unknown(self):
        app = self.dir / "data" / "app"
        app.mkdir(parents=True)
        (app / "VERSION").write_text("2.0.0\n", encoding="utf-8")
        with unittest.mock.patch.dict(cu.os.environ, {"IRIS_DATA_DIR": str(self.dir / "data")}):
            self.assertEqual(cu.current_version(), "")
            (app / "PRERELEASE").write_text("beta.5\n", encoding="utf-8")
            self.assertEqual(cu.current_version(), "2.0.0-beta.5")
            (app / "PRERELEASE").write_text("final\n", encoding="utf-8")
            self.assertEqual(cu.current_version(), "2.0.0")


class Loopback(Fixture):
    def test_http_loopback_fixture_server(self):
        root = self.dir

        class Handler(http.server.SimpleHTTPRequestHandler):
            def __init__(self, *a, **k):
                super().__init__(*a, directory=str(root), **k)

            def log_message(self, *a):
                pass

        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.manifest()
        url = f"http://127.0.0.1:{server.server_address[1]}/manifest.json"
        code, out, _ = run("download", "--manifest", url, "--current", "2.0.0", "--dest", str(self.dest))
        self.assertEqual(code, 0, out)
        self.assertEqual((self.dest / "iris-2.1.0.tar.gz").read_bytes(), BODY)


@unittest.skipUnless(sys.platform.startswith("linux") and shutil.which("bash"), "installer checks need Linux (WSL)")
class Installer(unittest.TestCase):
    def test_syntax_and_options_documented(self):
        script = LINUX / "install.sh"
        self.assertEqual(subprocess.run(["bash", "-n", str(script)]).returncode, 0)
        text = script.read_text(encoding="utf-8")
        for word in ("--update", "--rollback", "--manifest", "app.prev"):
            self.assertIn(word, text)

    def test_update_without_source_refuses(self):
        data = tempfile.mkdtemp()
        env = {**os.environ, "IRIS_DATA_DIR": data, "IRIS_TEST_OS": "Linux", "IRIS_TEST_ARCH": "x86_64"}
        release = Path(data) / "os-release"
        release.write_text('ID=ubuntu\nVERSION_ID="24.04"\n', encoding="utf-8")
        env["IRIS_OS_RELEASE"] = str(release)
        result = subprocess.run(["bash", str(LINUX / "install.sh"), "--update", "--dry-run", "--yes"], env=env,
                                capture_output=True, text=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("--update needs", result.stderr)
        shutil.rmtree(data, True)

    def test_manifest_without_update_refuses(self):
        env = {**os.environ, "IRIS_TEST_OS": "Linux", "IRIS_TEST_ARCH": "x86_64"}
        tmp = tempfile.mkdtemp()
        release = Path(tmp) / "os-release"
        release.write_text('ID=ubuntu\nVERSION_ID="24.04"\n', encoding="utf-8")
        env.update(IRIS_OS_RELEASE=str(release), IRIS_DATA_DIR=tmp)
        result = subprocess.run(["bash", str(LINUX / "install.sh"), "--manifest", "https://x/m", "--dry-run"], env=env,
                                capture_output=True, text=True)
        self.assertIn("--manifest only goes with --update", result.stderr)
        shutil.rmtree(tmp, True)

    def test_rollback_without_previous_refuses(self):
        tmp = tempfile.mkdtemp()
        release = Path(tmp) / "os-release"
        release.write_text('ID=ubuntu\nVERSION_ID="24.04"\n', encoding="utf-8")
        env = {**os.environ, "IRIS_TEST_OS": "Linux", "IRIS_TEST_ARCH": "x86_64", "IRIS_OS_RELEASE": str(release),
               "IRIS_DATA_DIR": tmp}
        result = subprocess.run(["bash", str(LINUX / "install.sh"), "--rollback"], env=env, capture_output=True, text=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("no previous version", result.stderr)
        shutil.rmtree(tmp, True)


if __name__ == "__main__":
    import unittest.mock  # noqa: F401
    unittest.main()
