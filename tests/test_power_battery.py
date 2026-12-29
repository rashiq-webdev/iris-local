"""Battery policy for local Ollama requests and Iris Live warm-up."""
import json
import sys
import threading
import types
import unittest
from unittest import mock

import ollama_runtime
from jarvis_core import livekit_server, models, power, state
from tests.test_core import IsolatedState
from tests.test_jarvis_live_warmup import FakeRecognizer, _Reply


class PowerTests(unittest.TestCase):
    def setUp(self):
        power._cache.clear()
        self.addCleanup(power._cache.clear)

    def test_ac_line_status(self):
        for status, expected in ((0, True), (1, False), (255, False)):
            with self.subTest(status=status):
                power._cache.clear()
                with mock.patch.object(power, "_read_ac_line", return_value=status):
                    self.assertIs(power.on_battery(), expected)

    def test_read_error_behaves_as_ac(self):
        with mock.patch.object(power, "_read_ac_line", side_effect=OSError):
            self.assertFalse(power.on_battery())

    def test_cache_expires_after_ten_seconds(self):
        with mock.patch.object(power.time, "monotonic", side_effect=[100, 109.9, 110]), \
                mock.patch.object(power, "_read_ac_line", side_effect=[0, 1]) as read_ac_line:
            self.assertTrue(power.on_battery())
            self.assertTrue(power.on_battery())
            read_ac_line.assert_called_once_with()
            self.assertFalse(power.on_battery())
            self.assertEqual(read_ac_line.call_count, 2)


class KeepAliveTests(unittest.TestCase):
    def test_battery_overrides_configured_keep_alive(self):
        with mock.patch.object(power, "on_battery", return_value=True), \
                mock.patch.dict(ollama_runtime.SETTINGS, {"OLLAMA_KEEP_ALIVE": "17m"}):
            self.assertEqual(ollama_runtime.request_keep_alive(), "2m")

    def test_ac_uses_configured_keep_alive(self):
        for configured, expected in (("17m", "17m"), ("45", 45)):
            with self.subTest(configured=configured):
                with mock.patch.object(power, "on_battery", return_value=False), \
                        mock.patch.dict(ollama_runtime.SETTINGS, {"OLLAMA_KEEP_ALIVE": configured}):
                    self.assertEqual(ollama_runtime.request_keep_alive(), expected)


class PowerWarmUpTests(IsolatedState):
    def test_warm_up_on_battery_and_ac(self):
        # Loaded before sys.modules is patched: the patch forgets what is first imported inside it, and a second import fails.
        import openjarvis.agents  # noqa: F401

        for battery in (True, False):
            with self.subTest(battery=battery):
                recognizer = FakeRecognizer()
                speech = types.SimpleNamespace(
                    _hear_lock=threading.RLock(), _lock=threading.RLock(),
                    recognizer=lambda: recognizer, english_wav=mock.Mock(),
                )
                opener = mock.Mock()
                opener.open.return_value = _Reply()
                with mock.patch.object(power, "on_battery", return_value=battery), \
                        mock.patch.dict(sys.modules, {"jarvis_core.speech": speech}), \
                        mock.patch("jarvis_core.speech", speech, create=True), \
                        mock.patch("urllib.request.build_opener", return_value=opener) as build_opener, \
                        mock.patch.object(models, "make_engine") as make_engine, \
                        mock.patch.object(livekit_server, "warm_hooks", []), \
                        mock.patch.object(state, "audit"):
                    timings = livekit_server.warm_up()
                make_engine.assert_called_once()
                self.assertEqual(recognizer.calls, 1)
                speech.english_wav.assert_called_once_with("Ready.")
                if battery:
                    self.assertEqual(timings["brain"], "skipped: on battery")
                    build_opener.assert_not_called()
                else:
                    opener.open.assert_called_once()
                    self.assertIsInstance(timings["brain"], float)
                    self.assertEqual(json.loads(opener.open.call_args.args[0].data)["keep_alive"], "10m")
