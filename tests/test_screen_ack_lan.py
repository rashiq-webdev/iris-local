"""The phone's acks reach the video handler through the home-network listener's websocket wrapper (LanGuard).
Found 2026-12-08 while a phone showed a blank feed with every ack missing: the wrapper is not where they get lost."""
import asyncio
import unittest
from types import SimpleNamespace
from unittest import mock

from starlette.websockets import WebSocket

from jarvis_core import app_devices, connect_identity, connect_lan, privacy_mode, sessions, video_stream
from jarvis_server import screen
from tests.test_connect_pairing import new_key, sign2

LOCAL = "192.168.1.5"


class AcksThroughTheLanWrapper(unittest.IsolatedAsyncioTestCase):
    async def test_acks_sent_upstream_reach_the_handler_and_keep_frames_flowing(self):
        private, public = new_key()
        path = "/screen/video"
        scope = {"type": "websocket", "path": path, "query_string": b"", "client": ("192.168.1.20", 50555),
                 "server": (LOCAL, 8766), "subprotocols": [],
                 "headers": [(b"x-jarvis-device", b"token"), (b"x-jarvis-sig2", sign2(private, "GET", path).encode())]}
        session = mock.Mock()
        session.timings = mock.Mock(wraps=video_stream.VideoTimings())
        session.next.side_effect = lambda key: ({"type": "frame", "key": key}, b"x")
        for patch in (
            mock.patch.object(app_devices, "device", return_value={"id": "phone", "public_key": public, "sig": 2}),
            mock.patch.object(connect_lan, "home_addresses", return_value=[LOCAL]),
            mock.patch.object(app_devices, "mark_seen"),
            mock.patch.object(connect_identity, "_seen", {}),
            mock.patch.object(screen.web, "authorized", return_value=True),
            mock.patch.object(screen.web, "capability_refused", return_value=None),
            mock.patch.object(screen.web, "caller", return_value=SimpleNamespace(device=None)),
            mock.patch.object(screen.state, "paused", return_value=False),
            mock.patch.object(screen.state, "load_settings", return_value={}),
            mock.patch.object(screen.state, "audit"),
            mock.patch.object(screen.srv, "pc_locked", return_value=False),
            mock.patch.object(screen.srv, "record_step"),
            mock.patch.object(sessions, "delegate", return_value=False),
            mock.patch.object(privacy_mode, "heartbeat"),
            mock.patch.object(video_stream, "monitors", return_value=[]),
            mock.patch.object(video_stream, "VideoSession", return_value=session),
        ):
            patch.start()
            self.addCleanup(patch.stop)

        incoming, frames, closed = asyncio.Queue(), [], asyncio.Event()
        incoming.put_nowait({"type": "websocket.connect"})

        async def send(message):
            if message["type"] == "websocket.send" and message.get("bytes"):
                frames.append(message["bytes"])
                incoming.put_nowait({"type": "websocket.receive", "text": "ack"})  # the viewer acks each frame
            elif message["type"] == "websocket.close":
                closed.set()

        async def app(scope, receive, send):
            await screen.screen_video(WebSocket(scope, receive, send))

        task = asyncio.create_task(connect_lan.LanGuard(app)(scope, incoming.get, send))
        async with asyncio.timeout(5):
            while len(frames) < 12:  # far past the 3-frame window: only possible when acks arrive
                await asyncio.sleep(0.01)
        incoming.put_nowait({"type": "websocket.disconnect", "code": 1000})
        await asyncio.wait_for(task, 5)
        self.assertGreaterEqual(session.timings.snapshot()["stages_ms"]["ack_wait"]["samples"], 10)


if __name__ == "__main__":
    unittest.main()
