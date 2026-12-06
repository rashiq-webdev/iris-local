"""Phase 6 security review of the native video engine: hostile or buggy worker output and the emergency stop.

No real worker, screen, camera, microphone or setting is touched: the session is built without __init__ (which would take
a viewer slot, write into the data folder and start a process) around a fake process.
"""
import asyncio
import io
import json
import struct
import unittest
from types import SimpleNamespace
from unittest import mock

from jarvis_core import privacy_mode, sessions, video_stream
from jarvis_server import screen


def _message(header, payload=b""):
    data = json.dumps(header).encode("utf-8") if not isinstance(header, bytes) else header
    return struct.pack(">I", len(data)) + data + payload


def _session(wire):
    """A VideoSession whose worker answers with `wire` (bytes) and swallows requests."""
    session = video_stream.VideoSession.__new__(video_stream.VideoSession)
    session.timings = video_stream.VideoTimings()
    session.process = SimpleNamespace(stdin=io.BytesIO(), stdout=io.BytesIO(wire))
    return session


class WorkerOutputIsUntrusted(unittest.TestCase):
    def test_a_good_frame_still_reads(self):
        header, payload = _session(_message({"type": "frame", "size": 3, "timing_ms": {"capture": 1.0}}, b"abc"))._next(False)
        self.assertEqual((header["type"], payload), ("frame", b"abc"))

    def test_wrong_shaped_headers_end_the_worker_the_same_way_as_a_bad_length(self):
        # EOFError is what next() treats as "the worker is broken" (fallback before the first frame, end of the stream after).
        hostile = {
            "a JSON array": [1, 2],
            "a JSON string": "frame",
            "null": None,
            "size null": {"type": "frame", "size": None},
            "size as a list": {"type": "frame", "size": [3]},
            "size as text": {"type": "frame", "size": "3"},
            "size true": {"type": "frame", "size": True},
            "size negative": {"type": "frame", "size": -1},
            "size over the parent's cap": {"type": "frame", "size": 20_000_001},
        }
        for name, header in hostile.items():
            with self.subTest(name):
                with self.assertRaises(EOFError):
                    _session(_message(header))._next(False)

    def test_other_malformed_messages_are_refused(self):
        for name, wire in {
            "length over the cap": struct.pack(">I", 1_000_001),
            "not JSON": _message(b"{nope"),
            "invalid UTF-8": _message(b"\xff\xfe"),
            "empty header": struct.pack(">I", 0),
            "truncated payload": _message({"type": "frame", "size": 10}, b"abc"),
            "truncated header": struct.pack(">I", 50) + b"{",
        }.items():
            with self.subTest(name):
                with self.assertRaises((EOFError, ValueError)):
                    _session(wire)._next(False)

    def test_a_bad_timing_value_never_breaks_the_frame(self):
        for timing in ([1, 2], "fast", 5, {"capture": "x"}, {"unknown": 1.0}, {"capture": None}):
            with self.subTest(repr(timing)):
                header, payload = _session(_message({"type": "idle", "size": 0, "timing_ms": timing}))._next(False)
                self.assertEqual(header["type"], "idle")
                self.assertNotIn("timing_ms", header)


class EmergencyStopBeatsAFrameInFlight(unittest.IsolatedAsyncioTestCase):
    async def test_a_frame_captured_after_the_stop_is_not_sent(self):
        paused = mock.Mock(return_value=False)
        sent = []

        async def send_bytes(packet):
            size = int.from_bytes(packet[:4], "big")
            sent.append(json.loads(packet[4:4 + size])["type"])

        session = mock.Mock()
        session.timings.snapshot.return_value = {}

        def frame_during_the_stop(key):
            paused.return_value = True  # the owner presses the emergency stop while the worker is capturing
            return {"type": "frame", "key": key}, b"pixels"

        session.next.side_effect = frame_during_the_stop
        socket = SimpleNamespace(query_params={}, accept=mock.AsyncMock(), close=mock.AsyncMock(),
                                 receive_text=asyncio.Event().wait, send_bytes=send_bytes, send_text=mock.AsyncMock())
        audit = mock.Mock()
        for patch in (
            mock.patch.object(screen.web, "authorized", return_value=True),
            mock.patch.object(screen.web, "capability_refused", return_value=None),
            mock.patch.object(screen.web, "caller", return_value=SimpleNamespace(device=None)),
            mock.patch.object(screen.state, "paused", paused),
            mock.patch.object(screen.state, "load_settings", return_value={}),
            mock.patch.object(screen.state, "audit", audit),
            mock.patch.object(screen.srv, "pc_locked", return_value=False),
            mock.patch.object(screen.srv, "record_step"),
            mock.patch.object(sessions, "delegate", return_value=False),
            mock.patch.object(privacy_mode, "heartbeat"),
            mock.patch.object(video_stream, "monitors", return_value=[]),
            mock.patch.object(video_stream, "VideoSession", return_value=session),
        ):
            patch.start()
            self.addCleanup(patch.stop)
        await asyncio.wait_for(screen.screen_video(socket), 3)
        self.assertEqual(sent, ["hello"], "a frame was sent after the emergency stop")
        socket.close.assert_awaited_once_with(code=4000, reason="Jarvis is paused.")
        session.close.assert_called_once_with()
        self.assertEqual(audit.call_args.args[2]["why"], "paused")


if __name__ == "__main__":
    unittest.main()
