"""Talk through this PC: the phone's voice on the PC's speakers, with safeguards (owner's request 2026-12-01)."""
import asyncio
import inspect
import json
import unittest
from unittest.mock import patch

from jarvis_core import app_devices, permissions, speak_worker
from jarvis_server import speak


class Phone:
    def __init__(self, messages=()):
        self.messages = list(messages)
        self.code = self.reason = None
        self.accepted = False

    async def accept(self):
        self.accepted = True

    async def receive(self):
        if self.messages:
            return self.messages.pop(0)
        await asyncio.sleep(3600)

    async def close(self, code=1000, reason=""):
        self.code, self.reason = code, reason


class FakeWorker:
    def __init__(self):
        self.written = []
        self.returncode = None
        outer = self

        class Stdin:
            def write(self, data):
                outer.written.append(bytes(data))

            def flush(self):
                pass

            def close(self):
                outer.returncode = 0

        self.stdin = Stdin()

    def poll(self):
        return self.returncode

    def wait(self, timeout=None):
        return self.returncode

    def kill(self):
        self.returncode = -9


CONFIG = {"type": "websocket.receive", "text": json.dumps(
    {"type": "config", "codec": "opus", "sampleRate": 48000, "numberOfChannels": 1})}


def packet(seq, body=b"opus-frame"):
    return {"type": "websocket.receive", "bytes": seq.to_bytes(4, "big") + body}


class SpeakTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.audit = self.enterContext(patch.object(speak.state, "audit"))
        self.enterContext(patch.object(speak.web, "authorized", return_value=True))
        self.enterContext(patch.object(speak.web, "caller",
                                       return_value=permissions.Caller("phone", "pixel", False)))
        self.enterContext(patch.object(speak.permissions, "authorize", return_value=None))
        self.environment = self.enterContext(patch.object(speak, "_environment", return_value=""))
        # Never the real Windows mute state (this PC's speakers really were muted, 2026-12-02).
        self.speakers_muted = self.enterContext(patch.object(speak.audio_endpoints, "muted", return_value=False))
        self.allowed = self.enterContext(patch.object(speak.app_devices, "allowed", return_value=True))
        self.enterContext(patch.object(speak.app_devices, "info", return_value={"name": "Kitchen phone"}))
        self.worker = FakeWorker()
        self.spawn = self.enterContext(patch.object(speak, "_spawn", return_value=self.worker))

    def outcomes(self):
        return [c.args[1] for c in self.audit.call_args_list if c.args[0] == "connect_speak"]

    def test_the_grant_is_off_by_default_and_has_its_own_rule(self):
        self.assertIn("pc_speak", app_devices.CAPABILITIES)
        self.assertNotIn("pc_speak", app_devices.DEFAULT_GRANTS)
        self.assertEqual(permissions.ACTIONS["connect.speak"].capability, "pc_speak")

    async def test_packets_reach_the_worker_in_order_and_old_ones_are_skipped(self):
        phone = Phone([CONFIG, packet(0, b"a"), packet(1, b"b"), packet(0, b"late"), packet(2, b"c"),
                       {"type": "websocket.disconnect"}])
        await speak.pc_speak(phone)
        self.spawn.assert_called_once_with("Kitchen phone")
        bodies = [w[4:] for w in self.worker.written]  # write_record adds a 4-byte length
        self.assertEqual(bodies, [b"a", b"b", b"c"])
        self.assertEqual(self.outcomes(), ["start", "end"])

    async def test_refused_without_the_grant_or_in_an_unsafe_state(self):
        for setup, why in ((lambda: setattr(self.allowed, "return_value", False), speak.GRANT),
                           (lambda: setattr(self.environment, "return_value", "Jarvis is paused."), "paused")):
            self.allowed.return_value, self.environment.return_value = True, ""
            setup()
            phone = Phone([CONFIG])
            await speak.pc_speak(phone)
            self.assertEqual(phone.code, 4403)
            self.assertIn(why if why != "paused" else "paused", phone.reason)
        self.spawn.assert_not_called()
        self.assertEqual(self.outcomes(), ["refused", "refused"])

    async def test_muted_pc_speakers_are_named_instead_of_playing_into_silence(self):
        self.speakers_muted.return_value = True
        phone = Phone([CONFIG])
        await speak.pc_speak(phone)
        self.assertEqual((phone.code, phone.reason), (4403, speak.SPEAKERS_MUTED))
        self.speakers_muted.assert_called_with(speak.audio_endpoints.RENDER)
        self.spawn.assert_not_called()

    async def test_only_one_phone_at_a_time(self):
        self.assertTrue(speak._talker.acquire(blocking=False))
        try:
            phone = Phone([CONFIG])
            await speak.pc_speak(phone)
        finally:
            speak._talker.release()
        self.assertEqual(phone.code, 1013)
        self.spawn.assert_not_called()

    async def test_a_bad_config_never_starts_the_worker(self):
        phone = Phone([{"type": "websocket.receive", "text": json.dumps({"type": "config", "codec": "pcm"})}])
        await speak.pc_speak(phone)
        self.assertEqual(phone.code, 4400)
        self.spawn.assert_not_called()
        self.assertEqual(self.outcomes(), ["failed"])

    async def test_the_grant_taken_away_mid_session_ends_it(self):
        phone = Phone([CONFIG, packet(0)])

        async def revoke_later():
            await asyncio.sleep(0.05)
            self.allowed.return_value = False
            phone.messages.extend([packet(1)] * 3)

        with patch.object(speak.time, "monotonic", side_effect=[0, 0, 0, 2, 2, 2, 4, 4, 4, 6, 6, 6] + [8] * 50):
            await asyncio.gather(speak.pc_speak(phone), revoke_later())
        self.assertEqual(phone.reason, speak.GRANT)

    def test_worker_loads_native_libraries_and_needs_the_notice(self):
        source = inspect.getsource(speak_worker.main)
        self.assertLess(source.index("import numpy"), source.index("threading.Thread"))
        self.assertIn("Notice(", source)
        self.assertIn("return 21", source)  # no notice: nothing plays
        self.assertIn("OpenJarvisLocal.PcSpeak", source)  # one talker system-wide

    def test_talk_and_pc_microphone_notices_never_share_a_corner(self):
        # Each notice must stay uncovered; in one spot the second covered the first and the PC microphone stopped
        # whenever Talk through PC started (owner, 2026-12-02: "need to use both at a time").
        from jarvis_core import mic_worker

        self.assertIn('corner="right"', inspect.getsource(speak_worker.main))
        self.assertNotIn("corner=", inspect.getsource(mic_worker.main))  # the PC microphone keeps the default
        self.assertEqual(inspect.signature(mic_worker.Notice).parameters["corner"].default, "left")


if __name__ == "__main__":
    unittest.main()


class SampleScaleTests(unittest.TestCase):
    def test_a_tone_comes_out_at_the_right_pitch_and_level(self):
        import av
        import numpy as np

        enc = av.CodecContext.create("libopus", "w")
        enc.sample_rate, enc.layout, enc.format, enc.bit_rate = 48000, "mono", "s16", 32000
        tone = (0.3 * np.sin(2 * np.pi * 440 * np.arange(48000) / 48000) * 32767).astype("int16")
        packets = []
        for i in range(50):
            frame = av.AudioFrame.from_ndarray(tone[i * 960:(i + 1) * 960].reshape(1, -1), format="s16",
                                               layout="mono")
            frame.sample_rate, frame.pts = 48000, i * 960
            packets += list(enc.encode(frame))
        dec = av.CodecContext.create("libopus", "r")
        dec.sample_rate, dec.layout = 48000, "mono"
        out = np.concatenate([speak_worker.to_float(f.to_ndarray(), f.format.name)
                              for p in packets for f in dec.decode(av.Packet(bytes(p)))])
        spectrum = np.abs(np.fft.rfft(out[4800:28800]))
        self.assertAlmostEqual(np.fft.rfftfreq(24000, 1 / 48000)[spectrum.argmax()], 440, delta=4)
        self.assertLess(np.abs(out).max(), 0.5)  # ~0.3 sent: no 30,000x boost, no clipping
        self.assertGreater(np.abs(out).max(), 0.2)
