"""Jarvis Live's one-step setup: verified download, separate venv, remove only what setup made. No network, no pip,
no real server: every download and subprocess is mocked, and every path is a temp folder."""
import hashlib
import io
import sys
import threading
import unittest
import zipfile
from contextlib import contextmanager
from pathlib import Path
from unittest import mock

from jarvis_core import livekit_server, livekit_setup as setup
from tests.test_core import IsolatedState

EXE = b"MZ fake livekit server"
REAL_HEALTH_CHECK = setup.health_check  # before any test patches it


def make_zip(entries=None):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name, data in (entries or {"LICENSE": b"licence", "livekit-server.exe": EXE}).items():
            archive.writestr(name, data)
    return buffer.getvalue()


class SetupBase(IsolatedState):
    def setUp(self):
        super().setUp()
        self.zip = make_zip()
        self.calls = []
        self.urls = []
        self.prepare_mock = mock.Mock(side_effect=self.prepare)
        for patch in (mock.patch.object(setup, "ZIP_SIZE", len(self.zip)),
                      mock.patch.object(setup, "ZIP_SHA256", hashlib.sha256(self.zip).hexdigest()),
                      mock.patch.object(setup, "EXE_SHA256", hashlib.sha256(EXE).hexdigest()),
                      mock.patch.object(setup, "_stream", self.stream),
                      mock.patch.object(setup, "_run_cancellable", self.run_command),
                      mock.patch.object(setup, "health_check", return_value=(True, "ok")),
                      mock.patch.object(livekit_server, "prepare", self.prepare_mock),
                      mock.patch.object(setup, "MIN_FREE_BYTES", 0)):
            patch.start()
            self.addCleanup(patch.stop)
        setup._digest_cache.clear()
        self.addCleanup(self.reset_job)

    def reset_job(self):
        setup.wait(5)
        setup._set(phase="idle", steps=[], error="", detail="")

    @contextmanager
    def stream(self, url):
        self.urls.append(url)
        yield 200, None, str(len(self.zip)), iter([self.zip[:10], self.zip[10:]])

    def prepare(self, folder):
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "livekit.yaml").write_text("keys: {}\n", encoding="utf-8")
        (folder / "agent-token").write_text("x\n", encoding="utf-8")

    def run_command(self, argv, timeout, cancel_event, *, cwd=None):
        self.calls.append([str(item) for item in argv])
        if argv[1:3] == ["-m", "venv"]:
            python = Path(argv[3]) / "Scripts" / "python.exe"
            python.parent.mkdir(parents=True)
            python.write_bytes(b"")
        return 0, ""

    def run_setup(self, cancel=None):
        steps = []
        setup.run(lambda step, percent, detail="": steps.append(step), cancel or threading.Event(), self.root)
        return steps


class DownloadTests(SetupBase):
    def test_a_good_download_installs_the_server_and_records_manifests(self):
        steps = self.run_setup()
        self.assertEqual(self.urls, [setup.ZIP_URL])
        self.assertEqual(setup.exe_path(self.root).read_bytes(), EXE)
        manifest = setup._read_json(setup._exe_manifest(self.root))
        self.assertTrue(manifest["created_by_setup"])
        self.assertEqual(manifest["exe_sha256"], hashlib.sha256(EXE).hexdigest())
        self.assertEqual(steps[0], "download")
        self.assertEqual(setup.components(self.root)["server"], {"state": "verified", "origin": "setup"})
        self.assertTrue(setup.status(self.root)["ready"])

    def test_a_wrong_digest_is_refused_before_anything_is_extracted(self):
        with mock.patch.object(setup, "ZIP_SHA256", "0" * 64), mock.patch.object(setup, "extract_exe") as extract:
            with self.assertRaises(setup.SetupError) as raised:
                self.run_setup()
        extract.assert_not_called()
        self.assertIn("fingerprint", str(raised.exception))
        self.assertFalse(setup.exe_path(self.root).exists())

    def test_a_redirect_to_http_is_refused(self):
        @contextmanager
        def redirect(url):
            yield 302, "http://example.com/x.zip", None, iter(())

        with mock.patch.object(setup, "_stream", redirect), self.assertRaises(setup.SetupError) as raised:
            self.run_setup()
        self.assertIn("HTTPS", str(raised.exception))

    def test_an_https_redirect_is_followed(self):
        hops = []

        @contextmanager
        def redirect(url):
            hops.append(url)
            if len(hops) == 1:
                yield 302, "https://release-assets.example.net/a.zip", None, iter(())
            else:
                yield 200, None, None, iter([self.zip])

        with mock.patch.object(setup, "_stream", redirect):
            self.run_setup()
        self.assertEqual(hops[1], "https://release-assets.example.net/a.zip")

    def test_more_bytes_than_the_cap_stop_the_download(self):
        @contextmanager
        def endless(url):
            yield 200, None, None, iter([b"x" * 1_000_000] * 30)

        with mock.patch.object(setup, "_stream", endless), self.assertRaises(setup.SetupError):
            self.run_setup()

    def test_the_wall_clock_limit_stops_the_download(self):
        with mock.patch.object(setup, "DOWNLOAD_SECONDS", -1), self.assertRaises(setup.SetupError) as raised:
            self.run_setup()
        self.assertIn("too long", str(raised.exception))

    def test_a_server_error_is_explained(self):
        @contextmanager
        def broken(url):
            yield 503, None, None, iter(())

        with mock.patch.object(setup, "_stream", broken), self.assertRaises(setup.SetupError) as raised:
            self.run_setup()
        self.assertIn("503", str(raised.exception))

    def test_cancel_during_the_download_raises_cancelled(self):
        cancelled = threading.Event()
        cancelled.set()
        with self.assertRaises(setup.Cancelled):
            self.run_setup(cancelled)
        self.assertFalse(setup.exe_path(self.root).exists())


class ExtractTests(SetupBase):
    def extract(self, entries):
        archive = self.root / "a.zip"
        archive.write_bytes(make_zip(entries))
        return setup.extract_exe(archive, self.root / "out" / "livekit-server.exe")

    def test_only_the_exact_member_is_extracted(self):
        self.extract({"../evil.txt": b"x", "sub/livekit-server.exe": b"nested", "livekit-server.exe": EXE,
                      "C:/evil.dll": b"y"})
        self.assertEqual([item.name for item in (self.root / "out").iterdir()], ["livekit-server.exe"])
        self.assertFalse((self.root / "evil.txt").exists())
        self.assertEqual((self.root / "out" / "livekit-server.exe").read_bytes(), EXE)

    def test_a_zip_without_the_server_is_refused(self):
        with self.assertRaises(setup.SetupError):
            self.extract({"../livekit-server.exe": b"x"})

    def test_an_oversized_member_is_refused(self):
        with mock.patch.object(setup, "EXE_CAP", 3), self.assertRaises(setup.SetupError):
            self.extract({"livekit-server.exe": EXE})
        self.assertFalse((self.root / "out" / "livekit-server.exe").exists())

    def test_a_corrupt_archive_is_refused(self):
        archive = self.root / "bad.zip"
        archive.write_bytes(b"not a zip")
        with self.assertRaises(setup.SetupError):
            setup.extract_exe(archive, self.root / "o" / "livekit-server.exe")


class PackagesTests(SetupBase):
    def test_pip_only_ever_runs_in_the_livekit_venv(self):
        main_python = str(Path(sys.executable))
        self.run_setup()
        venv_python = str(setup.venv_python(self.root))
        self.assertEqual(self.calls[0][1:3], ["-m", "venv"])
        self.assertEqual(self.calls[0][3], str(setup.venv_folder(self.root)))
        pip_calls = [call for call in self.calls if "pip" in call]
        self.assertEqual(len(pip_calls), 1)
        for call in pip_calls:
            self.assertEqual(call[0], venv_python)
            self.assertNotEqual(call[0], main_python)
            self.assertEqual(call[1:4], ["-m", "pip", "install"])
            self.assertIn("--only-binary=:all:", call)
            self.assertIn("--no-input", call)
            self.assertTrue(set(setup.PINS) <= set(call))
        self.assertTrue(all("==" in pin for pin in setup.PINS))
        self.assertIn("onnxruntime==1.32.0", setup.PINS)
        self.assertFalse(any("onnxruntime-gpu" in item for call in self.calls for item in call))

    def test_the_clean_environment_drops_pip_and_python_overrides(self):
        with mock.patch.dict("os.environ", {"PIP_INDEX_URL": "http://x", "PYTHONPATH": "y", "VIRTUAL_ENV": "z"}):
            env = setup._clean_env()
        self.assertEqual([key for key in env if key.upper().startswith("PIP_")], ["PIP_DISABLE_PIP_VERSION_CHECK"])
        self.assertNotIn("PYTHONPATH", env)
        self.assertNotIn("VIRTUAL_ENV", env)

    def test_the_system_python_is_a_python_interpreter(self):
        self.assertTrue(setup.system_python().name.lower().startswith("python"))

    def test_an_existing_voice_environment_is_left_alone(self):
        python = setup.venv_python(self.root)
        python.parent.mkdir(parents=True)
        python.write_bytes(b"")
        self.run_setup()
        self.assertFalse(any("pip" in call or "venv" in call for call in self.calls))
        self.assertEqual(setup.components(self.root)["packages"], {"state": "present", "origin": "other"})

    def test_a_failed_pip_gives_a_plain_message(self):
        def failing(argv, timeout, cancel_event, *, cwd=None):
            if argv[1:3] == ["-m", "venv"]:
                return self.run_command(argv, timeout, cancel_event)
            return 1, "ERROR: no matching distribution"

        with mock.patch.object(setup, "_run_cancellable", failing), self.assertRaises(setup.SetupError) as raised:
            self.run_setup()
        self.assertIn("voice packages failed", str(raised.exception))


class ConfigAndVerifyTests(SetupBase):
    def test_the_config_comes_from_prepare_and_is_recorded(self):
        self.run_setup()
        manifest = setup._read_json(setup._manifest_path(self.root))
        self.assertTrue(manifest["config_created"] and manifest["venv_created"] and manifest["token_created"])
        self.prepare_mock.assert_called_once_with(setup.config_folder(self.root))

    def test_an_existing_config_is_not_claimed(self):
        folder = setup.config_folder(self.root)
        folder.mkdir(parents=True)
        (folder / "livekit.yaml").write_text("keys: {a: b}\n", encoding="utf-8")
        self.run_setup()
        self.assertNotIn("config_created", setup._read_json(setup._manifest_path(self.root)))

    def test_the_import_check_runs_in_the_livekit_venv(self):
        self.run_setup()
        check = [call for call in self.calls if "import livekit.agents" in call]
        self.assertEqual(check[0][0], str(setup.venv_python(self.root)))
        self.assertIn("-I", check[0])

    def test_a_failed_check_fails_setup_with_the_reason(self):
        with mock.patch.object(setup, "health_check", return_value=(False, "did not answer")), \
                self.assertRaises(setup.SetupError) as raised:
            self.run_setup()
        self.assertIn("did not answer", str(raised.exception))

    def test_the_health_check_uses_spare_ports_and_a_temp_config(self):
        launched = {}

        class Child:
            def poll(self):
                return None

            def terminate(self):
                launched["terminated"] = True

            def wait(self, timeout=None):
                return 0

        def popen(argv, **kwargs):
            import yaml

            launched["argv"] = argv
            launched["config"] = yaml.safe_load(Path(argv[2]).read_text(encoding="utf-8"))
            return Child()

        class Reply:
            status = 200

            def read(self, n=None):
                return b"OK"

        class Conn:
            def __init__(self, host, port, timeout=None):
                launched["probe"] = (host, port)

            def request(self, *args):
                pass

            def getresponse(self):
                return Reply()

            def close(self):
                pass

        with mock.patch("subprocess.Popen", popen), mock.patch("http.client.HTTPConnection", Conn):
            ok, _ = REAL_HEALTH_CHECK(self.root / "livekit-server.exe", threading.Event())
        self.assertTrue(ok)
        config = launched["config"]
        self.assertNotEqual(config["port"], 7880)
        self.assertNotEqual(config["rtc"]["tcp_port"], 7881)
        self.assertFalse(50100 <= config["rtc"]["port_range_start"] <= 50200)
        self.assertEqual(config["bind_addresses"], ["127.0.0.1"])
        self.assertFalse(str(Path(launched["argv"][2]).parent).startswith(str(self.root)))
        self.assertEqual(launched["probe"], ("127.0.0.1", config["port"]))
        self.assertTrue(launched["terminated"])


class RemoveTests(SetupBase):
    def test_remove_deletes_only_what_setup_created(self):
        self.run_setup()
        other = setup.config_folder(self.root) / "server.log"
        other.write_text("log", encoding="utf-8")
        unrelated = self.root / "engines" / "other-engine" / "x.exe"
        unrelated.parent.mkdir(parents=True)
        unrelated.write_bytes(b"x")
        result = setup.remove(self.root)
        self.assertEqual(sorted(result["removed"]), ["LiveKit server", "server configuration", "voice packages"])
        self.assertFalse(setup.exe_path(self.root).exists())
        self.assertFalse(setup.venv_folder(self.root).exists())
        self.assertFalse((setup.config_folder(self.root) / "livekit.yaml").exists())
        self.assertTrue(other.exists())
        self.assertTrue(unrelated.exists())

    def test_remove_leaves_what_it_did_not_create(self):
        exe = setup.exe_path(self.root)
        exe.parent.mkdir(parents=True)
        exe.write_bytes(EXE)
        python = setup.venv_python(self.root)
        python.parent.mkdir(parents=True)
        python.write_bytes(b"")
        (setup.config_folder(self.root) / "livekit.yaml").write_text("keys: {}\n", encoding="utf-8")
        result = setup.remove(self.root)
        self.assertEqual(result["removed"], [])
        self.assertEqual(len(result["kept"]), 3)
        self.assertTrue(exe.exists() and python.exists())
        self.assertTrue((setup.config_folder(self.root) / "livekit.yaml").exists())

    def test_an_existing_server_with_the_expected_digest_is_not_overwritten(self):
        exe = setup.exe_path(self.root)
        exe.parent.mkdir(parents=True)
        exe.write_bytes(EXE)
        self.run_setup()
        self.assertEqual(self.urls, [])
        self.assertFalse(setup._exe_manifest(self.root).exists())

    def test_a_different_exe_not_made_by_setup_is_refused_and_kept(self):
        exe = setup.exe_path(self.root)
        exe.parent.mkdir(parents=True)
        exe.write_bytes(b"something else")
        with self.assertRaises(setup.SetupError):
            self.run_setup()
        self.assertEqual(exe.read_bytes(), b"something else")

    def test_a_tampered_exe_made_by_setup_is_reported_as_mismatch(self):
        self.run_setup()
        setup.exe_path(self.root).write_bytes(b"tampered")
        setup._digest_cache.clear()
        self.assertEqual(setup.components(self.root)["server"]["state"], "mismatch")

    def test_remove_refuses_while_live_is_switched_on(self):
        self.run_setup()
        with mock.patch.object(livekit_server, "enabled", return_value=True), self.assertRaises(RuntimeError):
            setup.remove(self.root)
        self.assertTrue(setup.exe_path(self.root).exists())


class JobTests(SetupBase):
    def test_start_runs_to_a_done_status_and_audits_without_secrets(self):
        setup.start(self.root)
        setup.wait(10)
        job = setup.job_status()
        self.assertEqual(job["phase"], "done")
        self.assertTrue(all(step["state"] == "done" for step in job["steps"]))
        audit = (self.root / "audit.jsonl").read_text(encoding="utf-8")
        self.assertIn("livekit_setup", audit)
        self.assertNotIn("secret", audit)

    def test_one_job_at_a_time(self):
        gate = threading.Event()

        def slow(argv, timeout, cancel_event, *, cwd=None):
            gate.wait(5)
            return self.run_command(argv, timeout, cancel_event)

        with mock.patch.object(setup, "_run_cancellable", slow):
            setup.start(self.root)
            with self.assertRaises(RuntimeError):
                setup.start(self.root)
            with self.assertRaises(RuntimeError):  # and no removing while it runs
                setup.remove(self.root)
            gate.set()
            setup.wait(10)

    def test_cancel_ends_in_a_cancelled_status(self):
        started = threading.Event()

        def hang(argv, timeout, cancel_event, *, cwd=None):
            started.set()
            cancel_event.wait(5)
            raise setup.Cancelled()

        with mock.patch.object(setup, "_run_cancellable", hang):
            setup.start(self.root)
            self.assertTrue(started.wait(5))
            setup.cancel()
            setup.wait(10)
        self.assertEqual(setup.job_status()["phase"], "cancelled")

    def test_a_failure_ends_in_an_error_status_with_plain_text(self):
        with mock.patch.object(setup, "ZIP_SHA256", "1" * 64):
            setup.start(self.root)
            setup.wait(10)
        job = setup.job_status()
        self.assertEqual(job["phase"], "error")
        self.assertIn("fingerprint", job["error"])

    def test_an_unexpected_crash_still_sets_a_terminal_status(self):
        with mock.patch.object(setup, "run", side_effect=KeyError("boom")):
            setup.start(self.root)
            setup.wait(10)
        self.assertEqual(setup.job_status()["phase"], "error")
        self.assertNotIn("boom", setup.job_status()["error"])

    def test_cancel_without_a_job_is_an_error(self):
        with self.assertRaises(RuntimeError):
            setup.cancel()

    def test_the_plan_says_it_is_optional_and_lists_downloads_and_licences(self):
        plan = setup.plan()
        self.assertTrue(plan["optional"] and plan["removable"])
        self.assertEqual(plan["downloads"][0]["sha256"], setup.ZIP_SHA256)
        self.assertTrue(any("Model License" in text for text in plan["licences"]))
        self.assertTrue(any("not code-signed" in text for text in plan["notes"]))


class PinnedFactsTests(unittest.TestCase):
    def test_the_pinned_asset(self):
        self.assertEqual(setup.ZIP_URL, "https://github.com/livekit/livekit/releases/download/v1.13.11/"
                                        "livekit_1.13.11_windows_amd64.zip")
        self.assertEqual(setup.ZIP_SIZE, 19691002)
        self.assertEqual(setup.ZIP_SHA256, "5d071ea43339f0140d24a66f0b2ff8a7bf6c4d0dceb19b30abca835670213667")
        self.assertEqual(setup.EXE_SHA256, "7c63b07e78121edab0c81554af97754cc7abbaac05313cdb91c81f51287e16c2")

    def test_the_layout_matches_what_the_supervisor_expects(self):
        root = Path("R")
        supervisor = livekit_server.Supervisor(root)
        self.assertEqual(supervisor._agent_python(), setup.venv_python(root))
        self.assertEqual(setup.exe_path(root), root / "engines" / "livekit-1.13.11" / "livekit-server.exe")


if __name__ == "__main__":
    unittest.main()
