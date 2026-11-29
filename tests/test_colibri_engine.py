"""Colibri supervisor tests with isolated state and mocked I/O boundaries."""

import json
import subprocess
import sys
from unittest import mock

from jarvis_core import colibri_engine, state
from tests.test_core import IsolatedState


class ColibriEngineTests(IsolatedState):
    def setUp(self):
        super().setUp()
        self.app = state.ROOT / "engines" / "colibri-v2.2.0" / "app"
        self.app.mkdir(parents=True)
        (self.app / "coli").touch()
        self.model = state.ROOT / "models" / "example"
        self.model.mkdir(parents=True)
        self.settings = {
            "colibri_url": "http://127.0.0.1:11437",
            "colibri_model_dir": str(self.model),
            "colibri_model": "example",
        }
        self.secret = "test-secret"
        self._patch("_process", None)
        self._patch("_creation_time", return_value=12345)
        self.key = self.enterContext(mock.patch.object(colibri_engine.models, "colibri_key", return_value=self.secret))
        self.get = self.enterContext(mock.patch.object(colibri_engine.httpx, "get"))
        self.popen = self.enterContext(mock.patch.object(subprocess, "Popen"))
        self.run = self.enterContext(mock.patch.object(subprocess, "run"))
        self.process = self.popen.return_value
        self.process.pid = 4321
        self.process.poll.return_value = None

    def _patch(self, name, *args, **kwargs):
        return self.enterContext(mock.patch.object(colibri_engine, name, *args, **kwargs))

    def _health(self, *statuses):
        self.get.side_effect = [mock.Mock(status_code=status) for status in statuses]

    def test_command(self):
        argv = colibri_engine.command(self.settings)
        self.assertEqual(argv, [
            sys.executable, str(self.app / "coli"), "serve", "--model", str(self.model.resolve()),
            "--host", "127.0.0.1", "--port", "11437", "--gpu", "auto", "--vram", "5",
            "--auto-tier", "--kv-slots", "1", "--model-id", "example",
        ])
        self.assertNotIn(self.secret, argv)
        self.key.assert_not_called()

    def test_start_supplies_key_only_in_environment(self):
        self._health(503, 200)
        self.assertIs(colibri_engine.start(self.settings), self.process)
        self.key.assert_called_once_with(create=True)
        args, kwargs = self.popen.call_args
        self.assertNotIn(self.secret, args[0])
        self.assertEqual(kwargs["env"]["COLI_API_KEY"], self.secret)
        self.assertEqual(kwargs["cwd"], str(self.app))
        self.assertEqual(kwargs["stdin"], subprocess.DEVNULL)
        self.assertIs(kwargs["stdout"], kwargs["stderr"])
        self.get.assert_called_with("http://127.0.0.1:11437/health", timeout=2, trust_env=False)
        self.assertNotIn(self.secret, state.AUDIT.read_text(encoding="utf-8"))

    def test_start_rejects_invalid_configuration(self):
        for overrides, reason in (
            ({"colibri_url": "http://example.com:11437"}, "on this PC"),
            ({"colibri_url": ""}, "Colibri URL"),
            ({"colibri_dir": str(self.app / "missing")}, "engine folder"),
            ({"colibri_model_dir": str(self.model / "missing")}, "model folder"),
            ({"colibri_model": ""}, "model ID"),
        ):
            with self.subTest(overrides=overrides), self.assertRaisesRegex(RuntimeError, reason):
                colibri_engine.start({**self.settings, **overrides})
        self.popen.assert_not_called()
        self.get.assert_not_called()
        self.key.assert_not_called()

    def test_start_attaches_to_healthy_server(self):
        self._health(200)
        self.assertIsNone(colibri_engine.start(self.settings))
        self.popen.assert_not_called()
        self.key.assert_not_called()
        colibri_engine.stop()
        self.run.assert_not_called()

    def test_start_cleans_up_early_exit(self):
        self._health(503)
        self.process.poll.return_value = 1
        with self.assertRaisesRegex(RuntimeError, r"engines\\colibri-serve\.log"):
            colibri_engine.start(self.settings)
        self.run.assert_called_once_with(
            ["taskkill", "/PID", "4321", "/T", "/F"], capture_output=True,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        self.assertIsNone(colibri_engine._process)

    def test_stop_can_find_server_after_cli_exits(self):
        self._health(503, 200)
        colibri_engine.start(self.settings)
        self.assertEqual(json.loads(colibri_engine._owner_file().read_text(encoding="utf-8")), [4321, 12345])
        with mock.patch.object(colibri_engine, "_process", None):
            colibri_engine.stop()
            colibri_engine.stop()
        self.run.assert_called_once_with(
            ["taskkill", "/PID", "4321", "/T", "/F"], capture_output=True,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )

    def test_engine_dir_uses_numeric_version_and_requires_launcher(self):
        for version, has_launcher in (("2.10.0", True), ("3.0.0", False)):
            app = self.app.parents[1] / f"colibri-v{version}" / "app"
            app.mkdir(parents=True)
            if has_launcher:
                (app / "coli").touch()
        self.assertEqual(colibri_engine.engine_dir({}), self.app.parents[1] / "colibri-v2.10.0" / "app")
