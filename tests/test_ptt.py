import array
import math
import unittest
from concurrent.futures import Future

from jarvis_core import input_watch, ptt
from jarvis_core.ptt import ChordTracker, EarlyTranscriber, PttController, parse_hotkey

CTRL, LCTRL, ALT, SHIFT, SPACE, KEY_A = 0x11, 0xA2, 0x12, 0x10, 0x20, 0x41
RATE = 16_000


class Clock:
    def __init__(self):
        self.t = 100.0

    def __call__(self):
        return self.t


def pcm(seconds, amplitude=0.0):
    n = int(RATE * seconds)
    return array.array("h", [int(32767 * amplitude * math.sin(i / 7)) for i in range(n)]).tobytes()


class HotkeyTests(unittest.TestCase):
    def test_parse(self):
        self.assertEqual(parse_hotkey("Ctrl+Space"), (frozenset({"ctrl"}), 0x20))
        self.assertEqual(parse_hotkey("control + alt + f9"), (frozenset({"ctrl", "alt"}), 0x78))
        self.assertEqual(parse_hotkey("win+j"), (frozenset({"win"}), ord("J")))

    def test_bad_chords_are_refused(self):
        for bad in ("", "space", "a", "ctrl", "ctrl+ctrl+a", "ctrl+banana", "foo+a", "ctrl+f99"):
            with self.assertRaises(ValueError, msg=bad):
                parse_hotkey(bad)
        self.assertEqual(ptt.hotkey_or_default("nonsense"), parse_hotkey("ctrl+space"))
        self.assertEqual(parse_hotkey("f8")[0], frozenset())  # a function key alone is allowed


class ChordTests(unittest.TestCase):
    def setUp(self):
        self.events = []
        self.tracker = ChordTracker("ctrl+space", self.events.append)

    def test_exact_chord_down_up_and_swallowing(self):
        self.assertFalse(self.tracker.key(LCTRL, True))  # modifiers are never swallowed
        self.assertTrue(self.tracker.key(SPACE, True))
        self.assertTrue(self.tracker.key(SPACE, True))   # auto-repeat is eaten, no second "down"
        self.assertTrue(self.tracker.key(SPACE, False))
        self.assertFalse(self.tracker.key(LCTRL, False))
        self.assertEqual(self.events, ["down", "up"])

    def test_space_alone_or_with_extra_modifier_is_not_swallowed(self):
        self.assertFalse(self.tracker.key(SPACE, True))
        self.assertFalse(self.tracker.key(SPACE, False))
        self.tracker.key(LCTRL, True)
        self.tracker.key(ALT, True)
        self.assertFalse(self.tracker.key(SPACE, True))
        self.assertFalse(self.tracker.key(SPACE, False))
        self.assertEqual(self.events, [])

    def test_injected_keys_are_ignored(self):
        self.tracker.key(LCTRL, True, injected=True)
        self.assertFalse(self.tracker.key(SPACE, True, injected=True))
        self.assertEqual(self.events, [])
        self.tracker.key(LCTRL, True)
        self.assertFalse(self.tracker.key(SPACE, True, injected=True))
        self.assertEqual(self.events, [])

    def test_releasing_ctrl_first_ends_the_press_and_space_stays_eaten_until_released(self):
        self.tracker.key(CTRL, True)
        self.tracker.key(SPACE, True)
        self.tracker.key(CTRL, False)
        self.assertEqual(self.events, ["down", "up"])
        self.assertTrue(self.tracker.key(SPACE, True))   # repeat after Ctrl came up: still not typed
        self.assertTrue(self.tracker.key(SPACE, False))
        self.assertFalse(self.tracker.key(SPACE, True))  # a later plain Space types normally

    def test_another_key_joining_cancels(self):
        self.tracker.key(CTRL, True)
        self.tracker.key(SPACE, True)
        self.assertFalse(self.tracker.key(KEY_A, True))
        self.assertEqual(self.events, ["down", "cancel"])
        self.assertTrue(self.tracker.key(SPACE, False))
        self.assertEqual(self.events, ["down", "cancel"])  # no "up" after a cancel

    def test_a_missed_modifier_release_is_corrected_by_the_live_key_state(self):
        down = {LCTRL: False}
        tracker = ChordTracker("ctrl+space", self.events.append, lambda vk: down.get(vk, False))
        tracker.key(LCTRL, True)          # its key-up is then missed ...
        self.assertFalse(tracker.key(SPACE, True))  # ... Windows says Ctrl is up, so Space is ordinary
        self.assertEqual(self.events, [])

    def test_sink_errors_never_escape(self):
        def boom(_):
            raise RuntimeError("x")

        tracker = ChordTracker("ctrl+space", boom)
        tracker.key(CTRL, True)
        self.assertTrue(tracker.key(SPACE, True))
        self.assertFalse(tracker.key("not a key", True))  # garbage in: False, no exception


class Rig:
    def __init__(self, **kw):
        self.clock = Clock()
        self.log = []
        self.pcm = pcm(1.0, 0.3)
        self.text = "open notepad"
        self.flags = {"busy": False, "paused": False, "muted": False}
        self.events = []

        def capture_stop():
            self.log.append("capture_stop")
            return self.pcm

        def transcribe(data):
            self.log.append("transcribe")
            return self.text

        self.controller = PttController(
            lambda: self.log.append("capture_start"), capture_stop, transcribe,
            lambda text: self.log.append(("submit", text)),
            busy=lambda: self.flags["busy"], paused=lambda: self.flags["paused"], muted=lambda: self.flags["muted"],
            interrupt_speech=lambda: self.log.append("barge_in"), on_event=lambda *a: self.events.append(a),
            now=self.clock, rate=RATE, **kw)

    def hold(self, seconds):
        down = self.controller.chord_down()
        self.clock.t += seconds
        return down, self.controller.chord_up()


class ControllerTests(unittest.TestCase):
    def test_hold_and_release_submits_the_transcript(self):
        rig = Rig()
        down, up = rig.hold(2.0)
        self.assertEqual((down, up), ("started", "submitted"))
        self.assertEqual(rig.log, ["barge_in", "capture_start", "capture_stop", "transcribe", ("submit", "open notepad")])

    def test_short_tap_is_discarded_without_transcribing(self):
        rig = Rig()
        self.assertEqual(rig.hold(0.1)[1], "discarded:tap")
        self.assertNotIn("transcribe", rig.log)
        self.assertIn("capture_stop", rig.log)  # the microphone is closed again

    def test_minimum_clip_length(self):
        rig = Rig()
        rig.pcm = pcm(0.1, 0.3)
        self.assertEqual(rig.hold(1.0)[1], "discarded:clip_too_short")
        self.assertNotIn("transcribe", rig.log)

    def test_too_long_hold_is_discarded_on_release(self):
        rig = Rig()
        self.assertEqual(rig.hold(31)[1], "discarded:too_long")
        self.assertNotIn("transcribe", rig.log)

    def test_tick_drops_a_stuck_key_and_closes_the_microphone(self):
        rig = Rig()
        rig.controller.chord_down()
        rig.clock.t += 10
        self.assertIsNone(rig.controller.tick())
        rig.clock.t += 21
        self.assertEqual(rig.controller.tick(), "discarded:too_long")
        self.assertEqual(rig.log.count("capture_stop"), 1)
        self.assertEqual(rig.controller.chord_up(), "ignored:not holding")

    def test_cooldown_after_a_press(self):
        rig = Rig(cooldown_s=0.5)
        rig.hold(1.0)
        self.assertEqual(rig.controller.chord_down(), "ignored:cooldown")
        rig.clock.t += 0.6
        self.assertEqual(rig.controller.chord_down(), "started")

    def test_busy_paused_and_muted_never_open_the_microphone(self):
        for flag in ("busy", "paused", "muted"):
            rig = Rig()
            rig.flags[flag] = True
            self.assertEqual(rig.controller.chord_down(), f"ignored:{flag}")
            self.assertNotIn("capture_start", rig.log)
            self.assertEqual(rig.controller.chord_up(), "ignored:not holding")

    def test_paused_while_holding_discards_the_clip(self):
        rig = Rig()
        rig.controller.chord_down()
        rig.clock.t += 2
        rig.flags["paused"] = True
        self.assertEqual(rig.controller.chord_up(), "discarded:paused_or_muted")
        self.assertNotIn("transcribe", rig.log)

    def test_stop_during_hold_discards_and_closes_the_microphone(self):
        rig = Rig()
        rig.controller.chord_down()
        self.assertEqual(rig.controller.stop("emergency"), "stopped:emergency")
        self.assertEqual(rig.log.count("capture_stop"), 1)
        self.assertEqual(rig.controller.chord_up(), "ignored:not holding")
        self.assertNotIn(("submit", "open notepad"), rig.log)

    def test_stop_while_transcribing_drops_the_transcript(self):
        rig = Rig()
        original = rig.controller.transcribe

        def slow(data):
            rig.controller.stop()
            return original(data)

        rig.controller.transcribe = slow
        rig.controller.chord_down()
        rig.clock.t += 2
        self.assertEqual(rig.controller.chord_up(), "discarded:stopped")
        self.assertFalse([entry for entry in rig.log if isinstance(entry, tuple)])

    def test_empty_transcript_and_failures_submit_nothing(self):
        rig = Rig()
        rig.text = "   "
        self.assertEqual(rig.hold(1)[1], "discarded:nothing_heard")
        rig = Rig()
        rig.controller.transcribe = lambda data: 1 / 0
        self.assertEqual(rig.hold(1)[1], "discarded:transcribe_failed")
        self.assertEqual(rig.controller.state, ptt.IDLE)

    def test_capture_failure_leaves_it_idle(self):
        rig = Rig()
        rig.controller.capture_start = lambda: 1 / 0
        self.assertEqual(rig.controller.chord_down(), "error:capture_start")
        self.assertEqual(rig.controller.state, ptt.IDLE)

    def test_second_down_while_holding_is_ignored_and_cancel_discards(self):
        rig = Rig()
        rig.controller.chord_down()
        self.assertEqual(rig.controller.chord_down(), "ignored:already holding")
        self.assertEqual(rig.controller.cancel("other key"), "discarded:other key")
        self.assertNotIn("transcribe", rig.log)

    def test_events_carry_no_text(self):
        rig = Rig()
        rig.hold(1)
        self.assertNotIn("open notepad", repr(rig.events))

    def test_tracker_drives_the_controller_end_to_end(self):
        rig = Rig()
        tracker = ChordTracker("ctrl+space", rig.controller.sink)
        tracker.key(CTRL, True)
        tracker.key(SPACE, True)
        rig.clock.t += 1.5
        tracker.key(SPACE, False)
        self.assertIn(("submit", "open notepad"), rig.log)


class Inline:
    """A synchronous executor: the early run finishes at once (or not, for `hold`)."""

    def __init__(self, hold=False):
        self.hold, self.futures, self.calls = hold, [], []

    def submit(self, fn, *args):
        future = Future()
        self.calls.append(args[0])
        if not self.hold:
            try:
                future.set_result(fn(*args))
            except Exception as error:  # noqa: BLE001
                future.set_exception(error)
        self.futures.append(future)
        return future


class EarlyTests(unittest.TestCase):
    def make(self, executor=None, text="close the window"):
        self.snapshots = []

        def transcribe(data):
            self.snapshots.append(len(data))
            return text

        return EarlyTranscriber(transcribe, rate=RATE, executor=executor or Inline())

    def feed(self, early, audio, chunk):
        audio += chunk
        early.feed(chunk, audio)

    def test_pause_after_speech_starts_an_early_run_that_take_uses(self):
        early, audio = self.make(), bytearray()
        self.feed(early, audio, pcm(0.2, 0.0005))   # the room
        self.feed(early, audio, pcm(0.6, 0.3))      # speech
        self.assertEqual(early.started, 0)
        self.feed(early, audio, pcm(0.3, 0.0005))   # 300 ms of quiet >= 250 ms
        self.assertEqual(early.started, 1)
        self.assertEqual(early.take(), "close the window")
        self.assertEqual((early.used, early.discarded), (1, 0))

    def test_no_early_run_before_any_speech_or_for_a_short_pause(self):
        early, audio = self.make(), bytearray()
        self.feed(early, audio, pcm(2.0, 0.0005))
        self.assertEqual(early.started, 0)
        early, audio = self.make(), bytearray()
        self.feed(early, audio, pcm(0.5, 0.3))
        self.feed(early, audio, pcm(0.15, 0.0005))
        self.assertEqual(early.started, 0)

    def test_speech_after_the_pause_discards_the_early_text(self):
        early, audio = self.make(), bytearray()
        self.feed(early, audio, pcm(0.5, 0.3))
        self.feed(early, audio, pcm(0.3, 0.0005))
        self.feed(early, audio, pcm(0.4, 0.3))
        self.assertEqual(early.discarded, 1)
        self.assertIsNone(early.take())
        self.assertEqual(early.used, 0)

    def test_a_soft_last_word_after_the_pause_also_discards(self):
        early, audio = self.make(), bytearray()
        self.feed(early, audio, pcm(0.5, 0.3))
        self.feed(early, audio, pcm(0.3, 0.0005))
        self.feed(early, audio, pcm(0.2, 0.006))   # about -47 dBFS: under the voice threshold (-45), well over the room
        self.assertIsNone(early.take())

    def test_a_second_pause_after_more_speech_makes_a_new_snapshot(self):
        early, audio = self.make(), bytearray()
        self.feed(early, audio, pcm(0.5, 0.3))
        self.feed(early, audio, pcm(0.3, 0.0005))
        self.feed(early, audio, pcm(0.4, 0.3))
        self.feed(early, audio, pcm(0.3, 0.0005))
        self.assertEqual(early.started, 2)
        self.assertGreater(self.snapshots[1], self.snapshots[0])
        self.assertEqual(early.take(), "close the window")

    def test_chunks_are_not_aligned_to_windows(self):
        early, audio = self.make(), bytearray()
        whole = pcm(0.5, 0.3) + pcm(0.4, 0.0005)
        for i in range(0, len(whole), 1001 * 2):
            self.feed(early, audio, whole[i:i + 1001 * 2])
        self.assertEqual(early.started, 1)

    def test_take_with_nothing_or_failure_or_empty_text_is_none(self):
        early = self.make()
        self.assertIsNone(early.take())
        early = EarlyTranscriber(lambda data: 1 / 0, rate=RATE, executor=Inline())
        audio = bytearray()
        self.feed(early, audio, pcm(0.5, 0.3))
        self.feed(early, audio, pcm(0.3, 0.0005))
        self.assertIsNone(early.take())
        early, audio = self.make(text="  "), bytearray()
        self.feed(early, audio, pcm(0.5, 0.3))
        self.feed(early, audio, pcm(0.3, 0.0005))
        self.assertIsNone(early.take())

    def test_no_second_run_while_one_is_still_running(self):
        executor = Inline(hold=True)
        early, audio = self.make(executor), bytearray()
        self.feed(early, audio, pcm(0.5, 0.3))
        self.feed(early, audio, pcm(0.3, 0.0005))
        self.feed(early, audio, pcm(0.3, 0.0005))
        self.assertEqual(len(executor.calls), 1)

    def test_cancel_drops_the_run(self):
        executor = Inline(hold=True)
        early, audio = self.make(executor), bytearray()
        self.feed(early, audio, pcm(0.5, 0.3))
        self.feed(early, audio, pcm(0.3, 0.0005))
        early.cancel()
        self.assertTrue(executor.futures[0].cancelled())
        self.assertIsNone(early.take())

    def test_audio_may_be_a_function_copied_only_when_a_run_starts(self):
        early, audio, copies = self.make(), bytearray(), []

        def snapshot():
            copies.append(1)
            return bytes(audio)

        for chunk in (pcm(0.5, 0.3), pcm(0.3, 0.0005)):
            audio += chunk
            early.feed(chunk, snapshot)
        self.assertEqual(len(copies), 1)

    def test_gating(self):
        self.assertTrue(ptt.early_enabled({"ptt": True, "ptt_early_stt": True}, True))
        self.assertFalse(ptt.early_enabled({"ptt": True, "ptt_early_stt": True}, False))   # cloud STT: never
        self.assertFalse(ptt.early_enabled({"ptt": True}, True))
        self.assertFalse(ptt.early_enabled({"ptt_early_stt": True}, True))

    def test_level_of_silence_and_a_loud_tone(self):
        self.assertEqual(ptt.rms_dbfs(b""), -100.0)
        self.assertEqual(ptt.rms_dbfs(pcm(0.03, 0.0)), -100.0)
        self.assertGreater(ptt.rms_dbfs(pcm(0.03, 0.5)), -12)


class HookIntegrationTests(unittest.TestCase):
    def test_defaults_are_off(self):
        from jarvis_core import state

        self.assertFalse(state.DEFAULTS["ptt"])
        self.assertFalse(state.DEFAULTS["ptt_early_stt"])
        self.assertEqual(state.DEFAULTS["ptt_hotkey"], "ctrl+space")

    def test_watcher_accepts_a_chord_and_an_optional_arbiter(self):
        tracker = ChordTracker("ctrl+space", lambda what: None)
        watcher = input_watch.Watcher(None, tracker)
        self.assertIs(watcher.chord, tracker)
        self.assertIsNone(watcher.arbiter)


if __name__ == "__main__":
    unittest.main()
