"""Network interruption, reconnect storms and slow consumers in the H.264 handler: bounded queues, every worker stopped,
every viewer slot given back. The worker is a mock except in the storm test, which runs real (synthetic) workers."""
import asyncio
import time
import unittest
from types import SimpleNamespace
from unittest import mock

import psutil
from starlette.websockets import WebSocketDisconnect

from jarvis_core import privacy_mode, sessions, video_stream
from jarvis_core.permissions import Caller
from jarvis_server import screen


class StormBase(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.paused = mock.Mock(return_value=False)
        self.audit = mock.Mock()
        self.session = mock.Mock()
        self.session.next.side_effect = lambda key: ({"type": "frame", "key": key}, b"x")
        self.session.timings.snapshot.return_value = {}
        self.factory = mock.Mock(return_value=self.session)
        self.patches = [
            mock.patch.object(screen.web, "authorized", return_value=True),
            mock.patch.object(screen.web, "capability_refused", return_value=None),
            mock.patch.object(screen.web, "caller", return_value=Caller("desktop", "", True)),
            mock.patch.object(screen.state, "paused", self.paused),
            mock.patch.object(screen.state, "load_settings", return_value={}),
            mock.patch.object(screen.state, "audit", self.audit),
            mock.patch.object(screen.srv, "pc_locked", return_value=False),
            mock.patch.object(screen.srv, "record_step"),
            mock.patch.object(sessions, "delegate", return_value=False),
            mock.patch.object(privacy_mode, "heartbeat"),
            mock.patch.object(video_stream, "monitors", return_value=[]),
            mock.patch.object(video_stream, "VideoSession", self.factory),
            mock.patch.object(screen, "_VIDEO_WRITE_TIMEOUT", 0.2),
            mock.patch.object(screen, "_VIDEO_STATS_INTERVAL", 0.01),
        ]
        for patch in self.patches:
            patch.start()
            self.addCleanup(patch.stop)

    def socket(self, **overrides):
        values = dict(query_params={}, accept=mock.AsyncMock(), close=mock.AsyncMock(),
                      receive_text=asyncio.Event().wait, send_bytes=mock.AsyncMock(), send_text=mock.AsyncMock())
        values.update(overrides)
        return SimpleNamespace(**values)


class SlowConsumer(StormBase):
    async def test_a_viewer_that_never_acknowledges_gets_at_most_one_window_of_frames(self):
        """No acks: capture waits at the ack window (default 3), it does not queue frames without bound."""
        socket = self.socket()
        window = screen._video_ack_window({}, None, screen._video_ladder("")[0])
        task = asyncio.create_task(screen.screen_video(socket))
        await asyncio.sleep(0.5)
        frames_sent = self.session.next.call_count
        self.assertEqual(frames_sent, window)                     # capture stopped at the window
        await asyncio.sleep(0.3)
        self.assertEqual(self.session.next.call_count, window)    # and stays stopped: nothing piles up
        self.paused.return_value = True
        await asyncio.wait_for(task, 3)
        self.session.close.assert_called_once_with()

    async def test_a_lost_ack_does_not_stall_the_stream_and_is_counted(self):
        socket = self.socket()
        with mock.patch.object(screen, "_LOST_ACK_SECONDS", 0.1):
            task = asyncio.create_task(screen.screen_video(socket))
            await asyncio.sleep(0.6)
            self.paused.return_value = True
            await asyncio.wait_for(task, 3)
        self.assertGreater(self.session.next.call_count, screen._video_ack_window({}, None, screen._video_ladder("")[0]))
        self.assertGreaterEqual(self.audit.call_args.args[2].get("lost_ack_resets", 0), 1)

    async def test_an_ack_flood_with_nothing_in_flight_is_harmless(self):
        acks = iter(["ack"] * 5000)

        async def receive():
            try:
                return next(acks)
            except StopIteration:
                await asyncio.Event().wait()

        socket = self.socket(receive_text=receive)
        task = asyncio.create_task(screen.screen_video(socket))
        await asyncio.sleep(0.3)
        self.paused.return_value = True
        await asyncio.wait_for(task, 3)
        self.session.close.assert_called_once_with()

    async def test_a_stalled_socket_write_ends_the_session_within_the_write_timeout(self):
        async def stall(packet):
            if socket.send_bytes.await_count > 1:
                await asyncio.Event().wait()

        socket = self.socket(send_bytes=mock.AsyncMock(side_effect=stall))
        started = time.monotonic()
        await asyncio.wait_for(screen.screen_video(socket), 3)
        self.assertLess(time.monotonic() - started, 1.5)
        self.session.close.assert_called_once_with()


class PrivacyMode(StormBase):
    """Privacy Mode keeps only the virtual monitor; the stream goes on, and the viewer's connection is its heartbeat."""

    async def test_the_stream_beats_for_privacy_mode_and_survives_a_failing_heartbeat(self):
        beats = []

        def beat():
            beats.append(time.monotonic())
            if len(beats) == 2:
                raise OSError("the disk is locked")

        socket = self.socket(receive_text=_acks_forever)
        with mock.patch.object(privacy_mode, "heartbeat", beat), mock.patch.object(screen, "time", SimpleNamespace(monotonic=_fast_clock(), time=time.time)):
            task = asyncio.create_task(screen.screen_video(socket))
            await asyncio.sleep(0.6)
            self.paused.return_value = True
            await asyncio.wait_for(task, 3)
        self.assertGreaterEqual(len(beats), 3)                     # beating continued after the failed beat
        self.assertEqual(self.audit.call_args.args[2]["why"], "paused")   # ended only because we paused it
        self.assertEqual(self.audit.call_args.args[2]["heartbeat_errors"], 1)
        self.session.close.assert_called_once_with()


def _fast_clock():
    """A monotonic clock that runs 20 times faster, so the 2 s heartbeat interval passes in 0.1 s of test time."""
    real = time.monotonic  # (the module's own clock is untouched: only screen.time is replaced)
    start = real()
    return lambda: start + (real() - start) * 20


class Interruption(StormBase):
    async def test_a_dropped_connection_stops_the_worker_and_records_the_end(self):
        async def drop():
            await asyncio.sleep(0.05)
            raise WebSocketDisconnect(1006)

        socket = self.socket(receive_text=drop)
        await asyncio.wait_for(screen.screen_video(socket), 3)
        self.session.close.assert_called_once_with()
        self.assertEqual(self.audit.call_args.args[1], "screen_video_end")

    async def test_a_send_that_fails_mid_stream_stops_the_worker(self):
        async def fail(packet):
            if socket.send_bytes.await_count > 2:
                raise RuntimeError("websocket closed")

        socket = self.socket(send_bytes=mock.AsyncMock(side_effect=fail))
        await asyncio.wait_for(screen.screen_video(socket), 3)
        self.session.close.assert_called_once_with()

    async def test_a_worker_that_fails_mid_stream_closes_to_tiles_and_still_closes_the_worker(self):
        calls = {"n": 0}

        def next_frame(key):
            calls["n"] += 1
            if calls["n"] > 2:
                raise EOFError("the video worker stopped")
            return {"type": "frame", "key": key}, b"x"

        self.session.next.side_effect = next_frame
        socket = self.socket(receive_text=_acks_forever)
        await asyncio.wait_for(screen.screen_video(socket), 3)
        self.assertEqual(socket.close.await_args.kwargs["code"], screen.TILES)
        self.session.close.assert_called_once_with()
        self.assertIn("worker stopped", self.audit.call_args.args[2]["why"])

    async def test_the_viewer_sees_why_when_the_native_worker_was_replaced(self):
        self.session.fallback_reason = "exit_midstream: the video worker stopped"
        self.session.backend = "python"
        socket = self.socket(receive_text=_acks_forever)
        task = asyncio.create_task(screen.screen_video(socket))
        await asyncio.sleep(0.15)
        self.paused.return_value = True
        await asyncio.wait_for(task, 3)
        reports = [__import__("json").loads(c.args[0]) for c in socket.send_text.await_args_list]
        stats = [r for r in reports if r.get("type") == "stats"]
        self.assertTrue(stats)
        self.assertEqual((stats[-1]["backend"], stats[-1]["fallback"]), ("python", "exit_midstream: the video worker stopped"))
        self.assertEqual(self.audit.call_args.args[2]["fallback"], "exit_midstream: the video worker stopped")


async def _acks_forever():
    while True:
        await asyncio.sleep(0.005)
        return "ack"


class ReconnectStorm(unittest.IsolatedAsyncioTestCase):
    """Real (synthetic) workers: many connects and drops in a row leave no worker process and no held viewer slot."""

    async def test_rapid_connect_and_drop_leaves_nothing_behind(self):
        children_before = {p.pid for p in psutil.Process().children(recursive=True)}
        original = video_stream.VideoSession
        sessions_made = []

        def synthetic(monitor, profile, **options):
            made = original(monitor, profile, synthetic=True, **options)
            sessions_made.append(made)
            return made

        base = StormBase("run")
        base.setUp()
        try:
            base.factory.side_effect = synthetic
            for _ in range(8):
                frames = {"n": 0}

                async def drop():
                    await asyncio.sleep(0.4)
                    raise WebSocketDisconnect(1006)

                async def count(packet):
                    frames["n"] += 1

                socket = base.socket(receive_text=drop, send_bytes=mock.AsyncMock(side_effect=count))
                await asyncio.wait_for(screen.screen_video(socket), 20)
        finally:
            for patch in reversed(base.patches):
                patch.stop()
        self.assertEqual(len(sessions_made), 8)
        for made in sessions_made:
            self.assertIsNotNone(made.process.poll(), "a worker is still running")
        for _ in range(video_stream.MAX_VIEWERS):                  # both slots are free again
            self.assertTrue(video_stream._viewers.acquire(blocking=False))
        for _ in range(video_stream.MAX_VIEWERS):
            video_stream._viewers.release()
        await asyncio.sleep(0.5)
        left = {p.pid for p in psutil.Process().children(recursive=True)} - children_before
        self.assertEqual([p for p in left if psutil.pid_exists(p) and psutil.Process(p).status() != psutil.STATUS_ZOMBIE], [])

    async def test_a_third_viewer_is_refused_and_a_slot_frees_when_one_leaves(self):
        a = video_stream.VideoSession(0, "low", synthetic=True)
        b = video_stream.VideoSession(0, "low", synthetic=True)
        try:
            with self.assertRaises(RuntimeError):
                video_stream.VideoSession(0, "low", synthetic=True)
            a.close()
            c = video_stream.VideoSession(0, "low", synthetic=True)
            c.close()
        finally:
            a.close()
            b.close()


if __name__ == "__main__":
    unittest.main()
