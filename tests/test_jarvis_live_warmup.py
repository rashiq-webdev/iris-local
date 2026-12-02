"""Jarvis Live warms its voice models once at start, best effort, timings only in the audit (2026-11-30)."""
import sys
import threading
import types
import unittest
from unittest import mock

import numpy  # noqa: F401 - loaded before sys.modules is patched (numpy cannot be loaded twice)

from jarvis_core import livekit_server, state
from tests.test_core import IsolatedState


class FakeRecognizer:
    def __init__(self):
        self.calls = 0

    def transcribe(self, audio, **options):
        self.calls += 1
        return iter([]), None


class _Reply:
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def read(self):
        return b"{}"


class WarmUpTests(IsolatedState):
    def setUp(self):
        super().setUp()
        ac_power = mock.patch.object(livekit_server.power, "on_battery", return_value=False)
        ac_power.start()
        self.addCleanup(ac_power.stop)

    def fakes(self, tts_error=None):
        recognizer = FakeRecognizer()
        speech = types.SimpleNamespace(_hear_lock=threading.RLock(), _lock=threading.RLock(),
                                       recognizer=lambda: recognizer, english_wav=mock.Mock(side_effect=tts_error))
        opener = mock.Mock()
        opener.open.return_value = _Reply()
        return recognizer, speech, opener

    def run_warm_up(self, speech, opener):
        from jarvis_core import models

        with mock.patch.dict(sys.modules, {"jarvis_core.speech": speech}), \
                mock.patch("jarvis_core.speech", speech, create=True), \
                mock.patch("urllib.request.build_opener", return_value=opener), \
                mock.patch.object(models, "make_engine") as self.make_engine, \
                mock.patch.object(livekit_server, "warm_hooks", []), \
                mock.patch.object(state, "audit") as audit:
            timings = livekit_server.warm_up()
        return timings, audit

    def test_every_step_is_timed_and_audited_without_content(self):
        recognizer, speech, opener = self.fakes()
        timings, audit = self.run_warm_up(speech, opener)
        self.assertEqual(set(timings), {"brain", "turn", "stt", "tts"})
        self.make_engine.assert_called_once()
        self.assertTrue(all(isinstance(value, float) for value in timings.values()), timings)
        self.assertEqual(recognizer.calls, 1)
        speech.english_wav.assert_called_once()
        self.assertEqual(opener.open.call_count, 1)
        audit.assert_called_once_with("jarvis_live", "warmed", timings)

    def test_hooks_run_after_the_voice_is_warm(self):
        recognizer, speech, opener = self.fakes()
        order = []
        speech.english_wav.side_effect = lambda text: order.append("tts")
        with mock.patch.object(livekit_server, "warm_hooks", [lambda: order.append("hook")]):
            from jarvis_core import models

            with mock.patch.dict(sys.modules, {"jarvis_core.speech": speech}), \
                    mock.patch("jarvis_core.speech", speech, create=True), \
                    mock.patch("urllib.request.build_opener", return_value=opener), \
                    mock.patch.object(models, "make_engine"), mock.patch.object(state, "audit"):
                livekit_server.warm_up()
        self.assertEqual(order, ["tts", "hook"])

    def test_a_failing_step_is_skipped_and_the_rest_still_run(self):
        recognizer, speech, opener = self.fakes(tts_error=RuntimeError("no voice"))
        timings, _ = self.run_warm_up(speech, opener)
        self.assertEqual(timings["tts"], "skipped: RuntimeError")
        self.assertIsInstance(timings["stt"], float)
        self.assertIsInstance(timings["brain"], float)

    def test_the_supervisor_warms_once_in_the_background(self):
        supervisor = livekit_server.Supervisor()
        with mock.patch.object(livekit_server.threading, "Thread") as thread:
            supervisor._warm_once()
            supervisor._warm_once()
        thread.assert_called_once()
        self.assertTrue(thread.call_args.kwargs["daemon"])
        thread.return_value.start.assert_called_once()



class CallWarmTests(unittest.TestCase):
    def test_a_call_warms_again_at_most_every_two_minutes(self):
        with mock.patch.dict(livekit_server._call_warm, {"at": float("-inf")}), \
                mock.patch.object(livekit_server.threading, "Thread") as thread, \
                mock.patch.object(livekit_server, "time") as clock:
            clock.monotonic.return_value = 1000.0
            self.assertTrue(livekit_server.warm_for_call())
            clock.monotonic.return_value = 1100.0
            self.assertFalse(livekit_server.warm_for_call())
            clock.monotonic.return_value = 1121.0
            self.assertTrue(livekit_server.warm_for_call())
        self.assertEqual(thread.call_count, 2)
        self.assertIs(thread.call_args.kwargs["target"], livekit_server.warm_up)
        self.assertTrue(thread.call_args.kwargs["daemon"])


if __name__ == "__main__":
    unittest.main()
