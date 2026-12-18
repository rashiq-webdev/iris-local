"""Hold-to-talk wiring with a fake audio stream, fake speech-to-text and a fake clock. No audio device is ever opened."""
import array
import math
import unittest
from concurrent.futures import Future
from unittest import mock

from jarvis_core import guide, ptt, ptt_wiring

RATE = 16_000


def tone(seconds, amplitude=0.3):
    n = int(RATE * seconds)
    return array.array("h", [int(32767 * amplitude * math.sin(i / 7)) for i in range(n)]).tobytes()


class SyncExecutor:
    def submit(self, fn, *args):
        future = Future()
        future.set_result(fn(*args))
        return future


class Clock:
    t = 100.0

    def __call__(self):
        return self.t


class FakeStream:
    def __init__(self, log, fail_start=False):
        self.log, self.fail_start = log, fail_start
        self.open = False

    def start(self):
        if self.fail_start:
            raise OSError("no device")
        self.open = True
        self.log.append("start")

    def stop(self):
        self.log.append("stop")

    def close(self):
        self.open = False
        self.log.append("close")


class Rig:
    """Everything faked; `speak(seconds)` feeds audio into the stream the capture opened."""

    def __init__(self, test, text="open notepad", early=False, fail_start=False, **flags):
        self.log, self.clock, self.store = [], Clock(), guide.Store()
        self.submitted, self.audits, self.stt_calls = [], [], []
        self.flags = {"busy": False, "paused": False, "muted": False, **flags}
        self.text = text
        self.deliver = None
        self.stream = None

        def open_stream(rate, deliver):
            self.deliver = deliver
            self.stream = FakeStream(self.log, fail_start)
            return self.stream

        def stt(pcm):
            self.stt_calls.append(len(pcm))
            return self.text, "en"

        self.runtime = ptt_wiring.PttRuntime(
            stt, lambda text, language: self.submitted.append((text, language)), store=self.store,
            capture=ptt_wiring.MicCapture(open_stream), early=early, now=self.clock, spawn=lambda fn: fn(),
            busy=lambda: self.flags["busy"], paused=lambda: self.flags["paused"], muted=lambda: self.flags["muted"],
            audit=lambda *a: self.audits.append(a), early_executor=SyncExecutor())
        test.addCleanup(self.runtime.sink.close)
        self.c = self.runtime.controller

    def speak(self, seconds):
        self.deliver(tone(seconds))
        self.clock.t += seconds


class CaptureTests(unittest.TestCase):
    def test_mic_open_only_while_held_and_closed_on_release(self):
        rig = Rig(self)
        self.assertEqual(rig.log, [])  # nothing opened before a press
        rig.c.chord_down()
        self.assertEqual(rig.log, ["start"])
        self.assertTrue(rig.runtime.capture.is_open)
        self.assertTrue(rig.store.mic_in_use())
        rig.speak(1.0)
        rig.c.chord_up()
        self.assertFalse(rig.runtime.capture.is_open)
        self.assertEqual(rig.log, ["start", "stop", "close"])
        self.assertFalse(rig.store.mic_in_use())
        self.assertEqual(rig.stt_calls, [RATE * 2])  # 1 s of 16 kHz int16 mono
        self.assertEqual(rig.submitted, [("open notepad", "en")])

    def test_no_audio_is_kept_after_release(self):
        rig = Rig(self)
        rig.c.chord_down()
        rig.speak(0.5)
        rig.c.chord_up()
        self.assertEqual(rig.runtime.capture.snapshot(), b"")

    def test_open_failure_releases_and_reports(self):
        rig = Rig(self, fail_start=True)
        self.assertTrue(rig.c.chord_down().startswith("error"))
        self.assertFalse(rig.runtime.capture.is_open)
        self.assertEqual(rig.log, ["stop", "close"])
        self.assertEqual(rig.c.state, ptt.IDLE)

    def test_buffer_is_capped(self):
        rig = Rig(self)
        rig.runtime.capture.max_bytes = 1000
        rig.c.chord_down()
        rig.deliver(b"\0" * 5000)
        self.assertEqual(len(rig.runtime.capture.snapshot()), 1000)
        rig.c.cancel()


class ReleaseTests(unittest.TestCase):
    def held(self, rig):
        rig.c.chord_down()
        rig.speak(1.0)

    def test_pause_while_holding_releases_the_mic_and_sends_nothing(self):
        rig = Rig(self)
        self.held(rig)
        rig.flags["paused"] = True
        self.assertFalse(rig.runtime.poll())
        self.assertFalse(rig.runtime.capture.is_open)
        self.assertEqual((rig.submitted, rig.stt_calls), ([], []))
        self.assertEqual(rig.store.feed()["mic"], "off")

    def test_mute_while_holding_releases_the_mic(self):
        rig = Rig(self)
        self.held(rig)
        rig.flags["muted"] = True
        rig.runtime.poll()
        self.assertFalse(rig.runtime.capture.is_open)
        self.assertEqual(rig.submitted, [])

    def test_capture_error_releases_the_mic(self):
        rig = Rig(self)
        self.held(rig)
        rig.runtime.capture.failed = True
        rig.runtime.poll()
        self.assertFalse(rig.runtime.capture.is_open)
        self.assertEqual(rig.submitted, [])

    def test_stop_button_releases_and_drops_the_transcript(self):
        rig = Rig(self)
        self.held(rig)
        rig.runtime.stop("Stop")
        self.assertFalse(rig.runtime.capture.is_open)
        self.assertEqual(rig.store.feed()["mic"], "off")
        self.assertEqual(rig.c.chord_up(), "ignored:not holding")
        self.assertEqual(rig.submitted, [])

    def test_stuck_key_is_closed_by_the_poll(self):
        rig = Rig(self)
        self.held(rig)
        rig.clock.t += 31
        self.assertFalse(rig.runtime.poll())
        self.assertFalse(rig.runtime.capture.is_open)
        self.assertEqual(rig.submitted, [])

    def test_module_stop_is_a_noop_when_off_and_stops_when_on(self):
        ptt_wiring.stop("x")  # no runtime: nothing happens
        rig = Rig(self)
        self.held(rig)
        with mock.patch.object(ptt_wiring, "_runtime", rig.runtime):
            ptt_wiring.stop("emergency stop")
        self.assertFalse(rig.runtime.capture.is_open)

    def test_busy_paused_muted_never_open_the_mic(self):
        for flag in ("busy", "paused", "muted"):
            rig = Rig(self, **{flag: True})
            self.assertTrue(rig.c.chord_down().startswith("ignored"), flag)
            self.assertEqual(rig.log, [], flag)


class IndicatorAndPrivacyTests(unittest.TestCase):
    def test_indicator_goes_listening_transcribing_done(self):
        rig = Rig(self)
        seen = []
        original = rig.store.set_mic
        rig.store.set_mic = lambda v: (seen.append(v), original(v))[1]
        rig.c.chord_down()
        rig.speak(1.0)
        rig.c.chord_up()
        self.assertEqual(seen, ["listening", "transcribing", "done"])

    def test_short_tap_ends_off(self):
        rig = Rig(self)
        rig.c.chord_down()
        rig.speak(0.05)
        rig.c.chord_up()
        self.assertEqual(rig.store.feed()["mic"], "off")
        self.assertEqual(rig.stt_calls, [])

    def test_mic_state_rejects_junk(self):
        with self.assertRaises(guide.GuideError):
            guide.Store().set_mic("recording")

    def test_transcript_text_never_reaches_audit(self):
        rig = Rig(self, text="my secret password hunter2")
        rig.c.chord_down()
        rig.speak(1.0)
        rig.c.chord_up()
        self.assertTrue(rig.submitted)
        self.assertNotIn("hunter2", repr(rig.audits))
        self.assertIn(("ptt", "submitted", {"chars": len("my secret password hunter2")}), rig.audits)


class EarlyTests(unittest.TestCase):
    def test_early_text_is_used_when_only_silence_followed(self):
        rig = Rig(self, early=True)
        rig.c.chord_down()
        rig.speak(1.0)
        rig.deliver(b"\0" * RATE)  # half a second of silence: the pause rule starts the early run
        rig.clock.t += 0.5
        self.assertEqual(len(rig.stt_calls), 1)
        rig.c.chord_up()
        self.assertEqual(len(rig.stt_calls), 1)  # the release reused it: no second transcription
        self.assertEqual(rig.submitted, [("open notepad", "en")])

    def test_early_run_is_dropped_when_sound_follows(self):
        rig = Rig(self, early=True)
        rig.c.chord_down()
        rig.speak(1.0)
        rig.deliver(b"\0" * RATE)
        rig.speak(0.5)  # they kept talking
        rig.c.chord_up()
        self.assertEqual(len(rig.stt_calls), 2)  # early run + the full clip

    def test_early_off_by_default_and_for_non_local_stt(self):
        self.assertFalse(ptt.early_enabled({"ptt": True, "ptt_early_stt": True}, False))
        self.assertFalse(ptt.early_enabled({"ptt": True}, True))
        self.assertIsNone(Rig(self).runtime.early)


class StartTests(unittest.TestCase):
    def test_flag_off_installs_nothing(self):
        hook = mock.Mock()
        self.assertIsNone(ptt_wiring.start({"ptt": False}, stt=None, submit=None, busy=lambda: False, input_watch_start=hook))
        hook.assert_not_called()

    def test_flag_on_installs_the_chord_sink_and_never_opens_the_mic(self):
        hook = mock.Mock(return_value=object())
        with mock.patch.object(ptt_wiring, "_runtime", None), mock.patch.object(ptt_wiring, "default_open_stream") as opener:
            runtime = ptt_wiring.start({"ptt": True}, stt=lambda p: ("", "en"), submit=lambda t, l: None,
                                       busy=lambda: False, store=guide.Store(), audit=lambda *a: None,
                                       input_watch_start=hook)
            self.addCleanup(runtime.close)
            hook.assert_called_once_with(ptt_sink=runtime.sink)
            opener.assert_not_called()

    def test_hook_failure_closes_the_runtime(self):
        with mock.patch.object(ptt_wiring, "_runtime", None):
            result = ptt_wiring.start({"ptt": True}, stt=None, submit=None, busy=lambda: False, store=guide.Store(),
                                      audit=lambda *a: None, input_watch_start=lambda ptt_sink: None)
        self.assertIsNone(result)

    def test_server_submit_uses_the_voice_channel(self):
        import voice_call_server as srv

        with mock.patch.object(srv.assistant, "run_request", return_value=("ok", [], [])) as run:
            srv.submit_ptt_request("open notepad", "en")
        self.assertEqual(run.call_args.args[2], "voice")
        self.assertIsNone(run.call_args.kwargs.get("confirmer"))
        self.assertFalse(srv._turn_lock.locked())


if __name__ == "__main__":
    unittest.main()
