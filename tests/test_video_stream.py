"""Jarvis Connect C3: remote desktop v2 (H.264 video). The encoder round trip, the worker process protocol, and the
WebSocket route's rules, using a synthetic picture (libx264), so they run on any PC."""
import sys as _sys
import unittest as _unittest

if _sys.platform != "win32":
    raise _unittest.SkipTest("Windows-only feature: not available on Linux yet (see docs/linux/LINUX_SUPPORT.md)")
from pathlib import Path
import sys
import unittest
from unittest import mock

PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT))

from jarvis_core import app_devices, state, video_stream  # noqa: E402
from jarvis_core.video_worker import Synthetic, Worker  # noqa: E402
from tests.test_core import IsolatedState  # noqa: E402


def decode_from(packets):
    """Decode Annex B packets with a fresh decoder; the frames it produced."""
    import av

    decoder = av.CodecContext.create("h264", "r")
    frames = []
    for data in list(packets) + [None]:  # None flushes the parser (it holds the last frame back)
        for packet in decoder.parse(data):
            frames.extend(decoder.decode(packet))
    frames.extend(decoder.decode(None))
    return frames


class EncoderTests(unittest.TestCase):
    def test_a_viewer_can_start_at_any_forced_keyframe_and_after_a_restart(self):
        source = Synthetic(320, 180, "yuv420p")
        encoder = video_stream.Encoder("libx264", 320, 180, 30, 1_000_000)
        stream = [b"".join(bytes(p) for p in encoder.encode(source.read(), key=(i == 0))) for i in range(10)]
        key = b"".join(bytes(p) for p in encoder.encode(source.read(), key=True))
        tail = [b"".join(bytes(p) for p in encoder.encode(source.read())) for _ in range(5)]
        encoder.close()
        self.assertEqual(video_stream.codec_string(key)[:5], "avc1.")
        self.assertIn(7, [kind for kind, _ in video_stream.nal_units(key)])        # SPS with every keyframe
        self.assertEqual(len(decode_from([key] + tail)), 6)                         # a new viewer joins here
        self.assertGreaterEqual(len(decode_from(stream)), 10)
        restarted = video_stream.Encoder("libx264", 320, 180, 30, 1_000_000)        # a new profile or a reopen
        first = b"".join(bytes(p) for p in restarted.encode(source.read(), key=True))
        restarted.close()
        self.assertEqual(len(decode_from([first])), 1)

    def test_sizes_and_codec_strings(self):
        self.assertEqual(video_stream.scaled_size(3840, 2160, 1920), (1920, 1080))
        self.assertEqual(video_stream.scaled_size(1366, 768, 1280), (1280, 718))   # even
        self.assertIsNone(video_stream.codec_string(b"\x00\x00\x01\x65abc"))
        self.assertEqual(video_stream.codec_string(b"\x00\x00\x00\x01\x67\x4d\x40\x28xx"), "avc1.4D4028")

    def test_an_unchanged_screen_is_not_encoded(self):
        worker = Worker(0, "low", synthetic=True)
        frame = Synthetic(320, 180, "yuv420p").read()
        self.assertFalse(worker.unchanged(frame))
        self.assertTrue(worker.unchanged(frame))


class CaptureIdentityTests(unittest.TestCase):
    def setUp(self):
        from contextlib import ExitStack
        from jarvis_core import extended_display

        stack = ExitStack()
        self.addCleanup(stack.close)
        self.screen = {"index": 0, "x": 1280, "y": 0, "w": 1280, "h": 720, "device": "VDD"}
        stack.enter_context(mock.patch.object(video_stream, "monitors", return_value=[self.screen]))
        self.outputs = stack.enter_context(mock.patch.object(video_stream, "_dxgi_outputs",
                                           return_value=[(0, "LCD"), (1, "vdd")]))
        self.generation = stack.enter_context(mock.patch.object(video_stream, "_display_generation", return_value=4))
        self.path = stack.enter_context(mock.patch.object(extended_display, "capture_path", return_value="ccd-vdd"))

        def open_dxgi(capture, ordinal):
            capture.kind = "dxgi"
            capture._pending = object()

        self.dxgi = stack.enter_context(mock.patch.object(video_stream.Capture, "_open_dxgi",
                                        autospec=True, side_effect=open_dxgi))
        self.gdi = stack.enter_context(mock.patch.object(video_stream, "_GdiOutput"))
        self.gdi.return_value.device = "VDD"
        stack.enter_context(mock.patch("jarvis_core.remote_screen._DpiAware"))

    def test_dxgi_uses_output_desc_and_invalidates_on_change(self):
        capture = video_stream.Capture(0, identify=True)
        self.dxgi.assert_called_once_with(capture, 1)
        self.path.assert_called_once_with("vdd", self.screen)
        self.assertEqual(capture.capture_target, "ccd-vdd")
        self.generation.return_value += 1
        with self.assertRaises(RuntimeError):
            capture.read()
        self.assertIsNone(capture.capture_target)
        self.path.assert_called_once()
        capture.close()

    def test_ambiguous_dxgi_ordinal_falls_back_to_named_gdi(self):
        self.outputs.return_value = [(0, "LCD"), (0, "VDD")]
        capture = video_stream.Capture(0, identify=True)
        self.dxgi.assert_called_once_with(capture, 0)
        self.gdi.assert_called_once_with("VDD", 1280, 720)
        self.path.assert_called_once_with(self.gdi.return_value.device, self.screen)
        self.assertEqual((capture.kind, capture.capture_target), ("gdi", "ccd-vdd"))
        capture.close()
        self.gdi.return_value.close.assert_called_once_with()

    def test_unresolved_ccd_path_and_mid_open_mode_switch_omit_identity(self):
        self.path.return_value = None
        capture = video_stream.Capture(0, identify=True)
        self.assertIsNone(capture.capture_target)
        capture.close()
        self.path.return_value = "ccd-vdd"
        self.generation.side_effect = [4, 5]
        capture = video_stream.Capture(0, identify=True)
        self.assertIsNone(capture.capture_target)
        capture.close()

    def test_normal_capture_skips_identity(self):
        capture = video_stream.Capture(0)
        self.dxgi.assert_called_once_with(capture, 0)
        self.outputs.assert_not_called()
        self.generation.assert_not_called()
        self.path.assert_not_called()
        capture.close()

    def test_worker_header_round_trip_with_and_without_identity(self):
        from io import BytesIO
        from jarvis_core import video_worker

        worker = Worker(0, "low")
        worker.capture = mock.Mock(width=100, height=100, kind="dxgi", timing_ms={})
        worker.encoder = mock.Mock()
        worker.encoder.name = "fake"
        worker.encoder.encode.return_value = [b"pixels"]
        worker.unchanged = mock.Mock(return_value=False)
        for target in ("ccd-vdd", None):
            with self.subTest(target=target):
                worker.capture.capture_target = target
                out = BytesIO()
                video_worker._send(out, *worker.frame(False))
                out.seek(0)
                session = object.__new__(video_stream.VideoSession)
                session._ask = mock.Mock()
                session.process = mock.Mock(stdout=out)
                session.timings = video_stream.VideoTimings()
                header, payload = session._next(False)
                self.assertEqual(payload, b"pixels")
                self.assertEqual("capture_target" in header, target is not None)
                self.assertEqual(header.get("capture_target"), target)


class TimingTests(unittest.TestCase):
    def test_rolling_percentiles_and_sent_fps_expire(self):
        with mock.patch.object(video_stream.time, "monotonic", return_value=100) as clock:
            timing = video_stream.VideoTimings()
            clock.return_value = 101
            for duration in range(1, 21):
                timing.record(capture=duration)
            timing.record(encode=3, send=2, ack_wait=70, ack_window_wait=20)
            timing.sent()
            clock.return_value = 102
            result = timing.snapshot()
            self.assertEqual(result["fps"], .5)
            self.assertEqual(result["stages_ms"]["capture"], {"samples": 20, "p50": 10, "p95": 19})
            self.assertEqual(result["stages_ms"]["encode"]["samples"], 1)
            self.assertEqual(result["stages_ms"]["ack_wait"]["p95"], 70)
            self.assertIsNone(result["stages_ms"]["pacing"]["p95"])
            clock.return_value = 111
            self.assertEqual(timing.snapshot()["fps"], 0)
            self.assertEqual(timing.snapshot()["stages_ms"]["capture"]["samples"], 0)


class SessionTests(unittest.TestCase):
    def test_the_worker_process_sends_a_keyframe_first_and_frames_after(self):
        session = video_stream.VideoSession(0, "low", synthetic=True)
        try:
            header, payload = session.next(key=True)
            self.assertEqual((header["type"], header["key"], header["encoder"]), ("frame", True, "libx264"))
            self.assertTrue(header["codec"].startswith("avc1."))
            self.assertNotIn("timing_ms", header)
            stages = session.timings.snapshot()["stages_ms"]
            for stage in ("capture", "convert_scale", "change_check", "encode"):
                self.assertEqual(stages[stage]["samples"], 1)
                self.assertGreaterEqual(stages[stage]["p50"], 0)
            kinds = [session.next()[0]["type"] for _ in range(5)]
            self.assertEqual(kinds, ["frame"] * 5)                                  # it keeps moving
            self.assertEqual(len(decode_from([payload])), 1)
        finally:
            session.close()
        self.assertIsNotNone(session.process.poll())                                 # the worker is gone

    def test_a_hung_worker_is_killed_and_frees_its_place(self):
        session = video_stream.VideoSession(0, "low", synthetic=True, extra=("--stall",))
        try:
            session.next(key=True)
            import time

            started = time.monotonic()
            with self.assertRaises(EOFError):
                session.next(timeout=2)
            self.assertLess(time.monotonic() - started, 6)
        finally:
            session.close()
        others = [video_stream.VideoSession(0, "low", synthetic=True) for _ in range(video_stream.MAX_VIEWERS)]
        for other in others:
            other.close()

    def test_the_worker_never_runs_windowless(self):
        with mock.patch.object(video_stream.sys, "executable", r"C:\venv\Scripts\pythonw.exe"), \
                mock.patch("pathlib.Path.is_file", return_value=True):
            self.assertTrue(video_stream.console_python().lower().endswith("python.exe"))
            self.assertFalse(video_stream.console_python().lower().endswith("pythonw.exe"))

    def test_at_most_two_viewers(self):
        first = video_stream.VideoSession(0, "low", synthetic=True)
        second = video_stream.VideoSession(0, "low", synthetic=True)
        try:
            with self.assertRaises(RuntimeError):
                video_stream.VideoSession(0, "low", synthetic=True)
        finally:
            first.close()
            second.close()
        third = video_stream.VideoSession(0, "low", synthetic=True)                  # freed again
        third.close()


class MonitorPointTests(unittest.TestCase):
    def test_a_position_on_one_monitor_is_a_position_on_the_desktop(self):
        from jarvis_server.screen import monitor_point

        screens = [{"x": 0, "y": 0, "w": 1920, "h": 1080}, {"x": 1920, "y": 0, "w": 1280, "h": 1024}]
        virtual = (0, 0, 3200, 1080)
        x, y = monitor_point(0.0, 0.0, 1, screens, virtual)
        self.assertAlmostEqual(x * 3199, 1920, delta=1)
        x, y = monitor_point(1.0, 0.5, 0, screens, virtual)
        self.assertAlmostEqual(x * 3199, 1919, delta=1)
        self.assertAlmostEqual(y * 1079, 539.5, delta=1)


class RouteTests(IsolatedState):
    def setUp(self):
        super().setUp()
        from tests.web_client import TestClient

        import voice_call_server as server

        real = video_stream.VideoSession
        for patch in (mock.patch.object(app_devices, "FILE", self.root / "app-devices.json"),
                      mock.patch.object(server, "_sessions", server._SessionStore(self.root / "web-sessions.json")),
                      mock.patch.object(server, "pc_locked", return_value=False),
                      mock.patch.object(video_stream, "VideoSession",
                                        lambda monitor, profile: real(monitor, profile, synthetic=True)),
                      mock.patch.object(video_stream, "monitors", return_value=[
                          {"index": 0, "x": 0, "y": 0, "w": 1920, "h": 1080, "primary": True}])):
            patch.start()
            self.addCleanup(patch.stop)
        self.key = app_devices.register("Pixel", grants=["assistant", "screen.view", "screen.input"])
        self.device_id = app_devices.devices()[0]["id"]
        self.phone = TestClient(server.build_app(), base_url="https://jarvis-pc.example.ts.net")
        self.headers = {"X-Jarvis-Device": self.key}

    @staticmethod
    def unpack(data):
        import json
        import struct

        size = struct.unpack(">I", data[:4])[0]
        return json.loads(data[4:4 + size]), data[4 + size:]

    def receive_packet(self, socket):
        from starlette.websockets import WebSocketDisconnect
        import json

        while True:
            message = socket.receive()
            if message["type"] == "websocket.close":
                raise WebSocketDisconnect(message["code"], message.get("reason", ""))
            if message.get("bytes") is not None:
                return self.unpack(message["bytes"])
            self.assertEqual(json.loads(message["text"])["type"], "stats")

    def test_hello_then_a_keyframe_paced_by_acks(self):
        with self.phone.websocket_connect("/screen/video?q=low", headers=self.headers) as socket:
            hello, _ = self.receive_packet(socket)
            self.assertEqual((hello["type"], hello["profile"], len(hello["monitors"])), ("hello", "low", 1))
            first, payload = self.receive_packet(socket)
            self.assertEqual((first["type"], first["key"]), ("frame", True))
            self.assertTrue(first["codec"].startswith("avc1."))
            self.assertEqual(len(decode_from([payload])), 1)
            self.receive_packet(socket)
            self.receive_packet(socket)                                             # three in flight, then it waits
            socket.send_text("ack")
            following, _ = self.receive_packet(socket)
            self.assertEqual((following["type"], following["key"]), ("frame", False))
            socket.send_text("key")
            for _ in range(3):
                socket.send_text("ack")
            keys = [self.receive_packet(socket)[0].get("key") for _ in range(3)]
            self.assertIn(True, keys)                                                # asked for: a keyframe comes

    def test_a_device_without_the_grant_gets_nothing(self):
        app_devices.update(self.device_id, grants=["assistant"])
        from starlette.websockets import WebSocketDisconnect

        with self.assertRaises(WebSocketDisconnect) as refused:
            with self.phone.websocket_connect("/screen/video", headers=self.headers) as socket:
                socket.receive_bytes()
        self.assertEqual(refused.exception.code, 4403)

    def test_taking_the_grant_away_ends_the_stream(self):
        from starlette.websockets import WebSocketDisconnect

        import time

        with self.phone.websocket_connect("/screen/video?q=low", headers=self.headers) as socket:
            socket.receive_bytes()
            app_devices.update(self.device_id, grants=["assistant"])
            ended = time.monotonic() + 6
            with self.assertRaises(WebSocketDisconnect) as stopped:
                while time.monotonic() < ended:
                    self.receive_packet(socket)
                    socket.send_text("ack")
            self.assertEqual(stopped.exception.code, 4000)

    def test_paused_and_the_other_account_use_the_old_rules(self):
        from starlette.websockets import WebSocketDisconnect

        from jarvis_core import sessions

        state.pause()
        self.addCleanup(state.resume)
        with self.assertRaises(WebSocketDisconnect) as paused:
            with self.phone.websocket_connect("/screen/video", headers=self.headers) as socket:
                socket.receive_bytes()
        self.assertEqual(paused.exception.code, 4000)
        state.resume()
        with mock.patch.object(sessions, "delegate", return_value=True), self.assertRaises(WebSocketDisconnect) as other:
            with self.phone.websocket_connect("/screen/video", headers=self.headers) as socket:
                socket.receive_bytes()
        self.assertEqual(other.exception.code, 4010)                                 # the viewer uses tiles
        with mock.patch.object(sessions, "delegate", return_value=True), self.assertRaises(WebSocketDisconnect) as tagged:
            with self.phone.websocket_connect("/screen/video?extended_session=x", headers=self.headers) as socket:
                socket.receive_bytes()
        self.assertEqual(tagged.exception.code, 4000)


if __name__ == "__main__":
    unittest.main()
