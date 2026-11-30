"""Cancellation and socket backpressure in the H.264 handler."""
import asyncio
import unittest
from types import SimpleNamespace
from unittest import mock

from jarvis_core import privacy_mode, sessions, video_stream
from jarvis_server import screen


class ScreenVideoRobustTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.session = mock.Mock()
        self.session.next.side_effect = lambda key: ({"type": "frame", "key": key}, b"x")
        self.session.timings.snapshot.return_value = {}
        self.socket = SimpleNamespace(
            query_params={}, accept=mock.AsyncMock(), close=mock.AsyncMock(),
            receive_text=asyncio.Event().wait, send_bytes=mock.AsyncMock(), send_text=mock.AsyncMock(),
        )
        self.paused = mock.Mock(return_value=False)
        self.audit = mock.Mock()
        for patch in (
            mock.patch.object(screen.web, "authorized", return_value=True),
            mock.patch.object(screen.web, "capability_refused", return_value=None),
            mock.patch.object(screen.web, "caller", return_value=SimpleNamespace(device=None)),
            mock.patch.object(screen.state, "paused", self.paused),
            mock.patch.object(screen.state, "load_settings", return_value={}),
            mock.patch.object(screen.state, "audit", self.audit),
            mock.patch.object(screen.srv, "pc_locked", return_value=False),
            mock.patch.object(screen.srv, "record_step"),
            mock.patch.object(sessions, "delegate", return_value=False),
            mock.patch.object(privacy_mode, "heartbeat"),
            mock.patch.object(video_stream, "monitors", return_value=[]),
            mock.patch.object(video_stream, "VideoSession", return_value=self.session),
            mock.patch.object(screen, "_VIDEO_WRITE_TIMEOUT", 0.03),
            mock.patch.object(screen, "_VIDEO_STATS_INTERVAL", 0.01),
        ):
            patch.start()
            self.addCleanup(patch.stop)

    async def test_cancelling_hello_closes_worker_and_propagates(self):
        async def cancel_hello(packet):
            asyncio.current_task().cancel()
            await asyncio.sleep(0)

        self.socket.send_bytes.side_effect = cancel_hello
        handler = asyncio.create_task(screen.screen_video(self.socket))
        with self.assertRaises(asyncio.CancelledError):
            await asyncio.wait_for(handler, 3)
        self.session.close.assert_called_once_with()
        self.session.next.assert_not_called()

    async def test_stalled_frame_ends_session(self):
        async def stall_after_hello(packet):
            if self.socket.send_bytes.await_count > 1:
                await asyncio.Event().wait()

        self.socket.send_bytes.side_effect = stall_after_hello
        await asyncio.wait_for(screen.screen_video(self.socket), 3)
        self.socket.close.assert_awaited_once_with(code=4000, reason="Video send timed out.")
        self.session.close.assert_called_once_with()
        self.session.next.assert_called_once_with(True)
        self.session.timings.sent.assert_not_called()
        self.assertEqual(self.audit.call_args.args[2]["why"], "video write timed out")

    async def test_stalled_stats_report_is_dropped_and_pause_still_ends_session(self):
        async def stall_first_report(message):
            if self.socket.send_text.await_count == 1:
                await asyncio.Event().wait()
            self.paused.return_value = True

        self.socket.send_text.side_effect = stall_first_report
        await asyncio.wait_for(screen.screen_video(self.socket), 3)
        self.assertGreaterEqual(self.socket.send_text.await_count, 2)
        self.socket.close.assert_awaited_once_with(code=4000, reason="Jarvis is paused.")
        self.session.close.assert_called_once_with()
