"""H.264 WebSocket timings with a fake transport, clock and capture worker."""
import asyncio
import json
import unittest
from types import SimpleNamespace
from unittest import mock

from starlette.websockets import WebSocketDisconnect

from jarvis_core import privacy_mode, sessions, video_stream
from jarvis_core.permissions import Caller
from jarvis_server import screen


class ScreenVideoTests(unittest.IsolatedAsyncioTestCase):
    def start_video(self, *, settings=None, query_params=None, expected_window=3):
        self.expected_window = expected_window
        self.load_settings = mock.Mock(return_value=settings or {})
        self.now = 100.0
        self.incoming = asyncio.Queue()
        self.frames = asyncio.Queue()
        self.reports = asyncio.Queue()
        self.hold_report = asyncio.Event()
        self.session = mock.Mock()
        self.session.timings = mock.Mock(wraps=video_stream.VideoTimings())
        self.session.next.side_effect = lambda key: ({"type": "frame", "key": key}, b"x")

        socket = SimpleNamespace(query_params=query_params or {}, accept=mock.AsyncMock(), close=mock.AsyncMock(),
                                 receive_text=self.receive_text, send_bytes=self.send_bytes,
                                 send_text=self.send_text)
        self.socket = socket
        for patch in (
            mock.patch.object(screen.web, "authorized", return_value=True),
            mock.patch.object(screen.web, "capability_refused", return_value=None),
            mock.patch.object(screen.web, "caller", return_value=Caller("desktop", "", True)),
            mock.patch.object(screen.state, "paused", return_value=False),
            mock.patch.object(screen.state, "load_settings", self.load_settings),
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
        self.addAsyncCleanup(self.stop_video)

    async def stop_video(self):
        self.incoming.put_nowait(None)
        await asyncio.wait_for(self.handler, 3)
        self.session.close.assert_called_once_with()
        self.load_settings.assert_called_once_with()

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
        # Wait for a snapshot taken after the sender filled the window.
        if report["stages_ms"]["send"]["samples"] >= self.expected_window:
            self.reports.put_nowait(report)
            await self.hold_report.wait()  # backpressure on telemetry until disconnect

    async def full_window(self):
        for _ in range(self.expected_window):
            await self.frames.get()
        report = await self.reports.get()
        self.assertEqual(self.session.next.call_count, self.expected_window)
        self.assertEqual(self.session.timings.sent.call_count, self.expected_window)
        self.assertEqual(report["ack_window"], self.expected_window)
        return report

    async def test_report_and_fifo_ack_while_the_text_write_is_pending(self):
        self.start_video()
        async with asyncio.timeout(3):
            report = await self.full_window()
            self.assertEqual(set(report), {"type", "window_seconds", "fps", "stages_ms", "ack_window", "backend", "fallback"})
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

    async def test_setting_limits_capture_without_a_query(self):
        self.start_video(settings={"video_ack_window": 4}, expected_window=4)
        async with asyncio.timeout(3):
            await self.full_window()

    async def test_query_allows_six_frames_before_an_ack(self):
        self.start_video(settings={"video_ack_window": 4}, query_params={"ack_window": "6"}, expected_window=6)
        async with asyncio.timeout(3):
            await self.full_window()
            self.incoming.put_nowait("ack")
            await self.frames.get()
            self.assertEqual(self.session.next.call_count, 7)

    async def test_lost_ack_recovers_without_waiting_for_the_report(self):
        self.start_video()
        async with asyncio.timeout(3):
            await self.full_window()
            self.now += screen._LOST_ACK_SECONDS + 0.1
            recovered = await self.frames.get()
            self.assertTrue(recovered["key"])
            stages = self.session.timings.snapshot()["stages_ms"]
            self.assertEqual(stages["ack_wait"]["samples"], 0)
            self.assertEqual(stages["ack_window_wait"]["p50"], 2100)

    async def test_a_slow_ack_is_not_treated_as_lost(self):
        # 2 s, not 10: a viewer that dropped one ack crawled at ~3 frames per 10 s (owner's phone, 2026-12-01).
        self.assertEqual(screen._LOST_ACK_SECONDS, 2.0)
        self.start_video()
        async with asyncio.timeout(3):
            await self.full_window()
            self.now += 1.9
            await asyncio.sleep(0.05)
            self.assertTrue(self.frames.empty())  # still waiting for the viewer
            self.incoming.put_nowait("ack")
            await self.frames.get()
            # Counted as a (slow) ack, not cleared as lost. (The slow link may still step the quality down.)
            self.assertEqual(self.session.timings.snapshot()["stages_ms"]["ack_wait"]["samples"], 1)

    async def test_the_session_audit_says_how_the_link_did(self):
        self.start_video()
        async with asyncio.timeout(3):
            await self.full_window()
            self.now += screen._LOST_ACK_SECONDS + 0.1
            await self.frames.get()
        await self.stop_video()  # the cleanup's second stop finds it already finished
        end =[c.args[2] for c in screen.state.audit.call_args_list if c.args[1] == "screen_video_end"][-1]
        self.assertEqual(end["lost_ack_resets"], 1)
        for key in ("fps", "ack_p50_ms", "ack_p95_ms"):
            self.assertIn(key, end)

    async def test_a_viewer_that_never_acknowledges_a_frame_is_moved_to_pictures(self):
        """Owner's phone, 2026-12-08: frames went out, no ack ever came back (lost_ack_resets 5 to 9, ack_p50 null) and
        the feed stayed blank. A viewer that has not acknowledged a single frame after several resets gets the tile stream."""
        self.start_video()
        async with asyncio.timeout(3):
            await self.full_window()
            # Keep the fake clock moving until the handler gives up. A fixed number of steps raced the handler
            # (each reset refills the window through a worker thread); under load it needed more than three.
            for _ in range(400):
                if self.handler.done():
                    break
                self.now += screen._LOST_ACK_SECONDS + 0.1
                await asyncio.sleep(0.01)
            await asyncio.wait_for(self.handler, 2)
        self.socket.close.assert_awaited_with(code=screen.TILES, reason="tiles")
        end = [c.args[2] for c in screen.state.audit.call_args_list if c.args[1] == "screen_video_end"][-1]
        self.assertEqual(end["why"], "viewer never acknowledged a frame")
        self.assertEqual(end["lost_ack_resets"], screen._NEVER_ACKED_RESETS)
        self.incoming.put_nowait(None)  # cleanup's stop finds the handler done

    async def test_one_ack_keeps_the_video_stream_through_later_resets(self):
        self.start_video()
        async with asyncio.timeout(5):
            await self.full_window()
            self.incoming.put_nowait("ack")
            await self.frames.get()
            for _ in range(screen._NEVER_ACKED_RESETS + 2):
                self.now += screen._LOST_ACK_SECONDS + 0.1
                await asyncio.sleep(0.05)
            self.assertFalse(self.handler.done())
        self.socket.close.assert_not_awaited()

    def test_the_phone_viewer_never_waits_unbounded_for_its_decoder(self):
        from pathlib import Path

        page = (Path(__file__).resolve().parent.parent / "voice_call.html").read_text(encoding="utf-8")
        start = page.index("if (liveDecoder.decodeQueueSize > 4)")
        block = page[start:start + 300]
        self.assertIn("setTimeout(done, 120)", block)

    def test_the_phone_viewer_gives_up_on_a_silent_decoder(self):
        """2026-12-08: a decoder that accepts frames and says nothing blocked every ack. Each wait is bounded now."""
        import shutil
        import subprocess
        import tempfile
        from pathlib import Path

        page = (Path(__file__).resolve().parent.parent / "voice_call.html").read_text(encoding="utf-8")
        self.assertIn("const check = await withTimeout(VideoDecoder.isConfigSupported(config)", page)
        self.assertIn("liveChain = Promise.resolve();  // a step that hung", page)
        self.assertIn("videoWatchdog = setTimeout(", page)
        self.assertIn("clearTimeout(videoWatchdog); videoWatchdog = null;", page)
        if not shutil.which("node"):
            return
        start = page.index("function withTimeout(")
        helper = page[start:page.index("function stopDecoder()", start)]
        script = helper + """
const never = new Promise(() => {});
(async () => {
  const slow = await withTimeout(never, 30, { supported: false });
  const fast = await withTimeout(Promise.resolve({ supported: true }), 5000, { supported: false });
  console.log(JSON.stringify([slow, fast]));
})();
"""
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder, "t.js")
            path.write_text(script, encoding="utf-8")
            done = subprocess.run(["node", str(path)], capture_output=True, text=True, timeout=30,
                                  creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(json.loads(done.stdout), [{"supported": False}, {"supported": True}])


if __name__ == "__main__":
    unittest.main()
