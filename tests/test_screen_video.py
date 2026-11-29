"""H.264 WebSocket timings with a fake transport, clock and capture worker."""
import asyncio
import json
import unittest
from types import SimpleNamespace
from unittest import mock

from starlette.websockets import WebSocketDisconnect

from jarvis_core import privacy_mode, sessions, video_stream
from jarvis_server import screen


class ScreenVideoTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.now = 100.0
        self.incoming = asyncio.Queue()
        self.frames = asyncio.Queue()
        self.reports = asyncio.Queue()
        self.hold_report = asyncio.Event()
        self.session = mock.Mock()
        self.session.timings = mock.Mock(wraps=video_stream.VideoTimings())
        self.session.next.side_effect = lambda key: ({"type": "frame", "key": key}, b"x")

        socket = SimpleNamespace(query_params={}, accept=mock.AsyncMock(), close=mock.AsyncMock(),
                                 receive_text=self.receive_text, send_bytes=self.send_bytes,
                                 send_text=self.send_text)
        for patch in (
            mock.patch.object(screen.web, "authorized", return_value=True),
            mock.patch.object(screen.web, "capability_refused", return_value=None),
            mock.patch.object(screen.web, "caller", return_value=SimpleNamespace(device=None)),
            mock.patch.object(screen.state, "paused", return_value=False),
            mock.patch.object(screen.state, "audit"),
            mock.patch.object(screen.srv, "pc_locked", return_value=False),
            mock.patch.object(screen.srv, "record_step"),
            mock.patch.object(sessions, "delegate", return_value=False),
            mock.patch.object(privacy_mode, "heartbeat"),
            mock.patch.object(video_stream, "monitors", return_value=[]),
            mock.patch.object(video_stream, "VideoSession", return_value=self.session),
            mock.patch.object(screen, "_VIDEO_STATS_INTERVAL", 0.02),
            mock.patch.object(screen, "time", SimpleNamespace(monotonic=lambda: self.now)),
        ):
            patch.start()
            self.addCleanup(patch.stop)
        self.handler = asyncio.create_task(screen.screen_video(socket))

    async def asyncTearDown(self):
        self.incoming.put_nowait(None)
        await asyncio.wait_for(self.handler, 3)
        self.session.close.assert_called_once_with()

    async def receive_text(self):
        message = await self.incoming.get()
        if message is None:
            raise WebSocketDisconnect()
        return message

    async def send_bytes(self, packet):
        size = int.from_bytes(packet[:4], "big")
        head = json.loads(packet[4:4 + size])
        if head["type"] == "frame":
            self.now += 0.010
            self.frames.put_nowait(head)

    async def send_text(self, text):
        report = json.loads(text)
        # The snapshot is taken in a worker thread before this write: wait for one that already has all 3 frames.
        if report["stages_ms"]["send"]["samples"] >= 3:
            self.reports.put_nowait(report)
            await self.hold_report.wait()  # backpressure on telemetry until disconnect

    async def full_window(self):
        for _ in range(3):
            await self.frames.get()
        report = await self.reports.get()
        self.assertEqual(self.session.next.call_count, 3)
        self.assertEqual(self.session.timings.sent.call_count, 3)
        return report

    async def test_report_and_fifo_ack_while_the_text_write_is_pending(self):
        async with asyncio.timeout(3):
            report = await self.full_window()
            self.assertEqual(set(report), {"type", "window_seconds", "fps", "stages_ms"})
            self.assertEqual(report["type"], "stats")
            self.assertEqual(report["window_seconds"], video_stream.VideoTimings.WINDOW_SECONDS)
            self.assertGreater(report["fps"], 0)
            stages = report["stages_ms"]
            self.assertEqual(set(stages), set(video_stream.VideoTimings.STAGES))
            self.assertEqual(stages["send"], {"samples": 3, "p50": 10, "p95": 10})
            self.assertEqual(stages["ack_wait"], {"samples": 0, "p50": None, "p95": None})

            self.now += 0.040
            self.incoming.put_nowait("ack")
            fourth = await self.frames.get()
            self.assertFalse(fourth["key"])
            stages = self.session.timings.snapshot()["stages_ms"]
            self.assertEqual(stages["ack_wait"], {"samples": 1, "p50": 70, "p95": 70})
            self.assertEqual(stages["ack_window_wait"], {"samples": 1, "p50": 40, "p95": 40})
            self.assertEqual(self.session.timings.sent.call_count, 4)

    async def test_lost_ack_recovers_without_waiting_for_the_report(self):
        async with asyncio.timeout(3):
            await self.full_window()
            self.now += 10.1
            recovered = await self.frames.get()
            self.assertTrue(recovered["key"])
            stages = self.session.timings.snapshot()["stages_ms"]
            self.assertEqual(stages["ack_wait"]["samples"], 0)
            self.assertEqual(stages["ack_window_wait"]["p50"], 10100)


if __name__ == "__main__":
    unittest.main()
