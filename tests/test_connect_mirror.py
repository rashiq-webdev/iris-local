"""Jarvis Connect C8: the phone screen on the PC. A fake phone (C3's synthetic picture encoded with x264) goes through
the real routes; the viewer decodes what it gets with PyAV."""
import sys as _sys
import unittest as _unittest

if _sys.platform != "win32":
    raise _unittest.SkipTest("Windows-only feature: not available on Linux yet (see docs/linux/LINUX_SUPPORT.md)")
import asyncio
import json
from pathlib import Path
import sys
import time
import unittest
from unittest import mock

PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT))

from jarvis_core import app_devices, connect_mirror, remote_screen, state, video_stream  # noqa: E402
from jarvis_core.video_worker import Synthetic  # noqa: E402
from tests.test_core import IsolatedState  # noqa: E402
from tests.test_video_stream import decode_from  # noqa: E402

LOCAL = ("127.0.0.1", 50123)


class FakePhone:
    def __init__(self):
        self.source = Synthetic(320, 640, "yuv420p")
        self.encoder = video_stream.Encoder("libx264", 320, 640, 30, 800_000)

    def frame(self, key=False):
        data = b"".join(bytes(p) for p in self.encoder.encode(self.source.read(), key=key))
        header = {"key": key, "w": 320, "h": 640}
        if key:
            header["codec"] = video_stream.codec_string(data)
        return remote_screen.pack(header, data)


def command(phone):
    """The next command the PC sent the phone, past the frame acks."""
    while True:
        message = json.loads(phone.receive_text())
        if message.get("type") != "ack":
            return message


def unpack(data):
    import struct

    size = struct.unpack(">I", data[:4])[0]
    return json.loads(data[4:4 + size]), data[4 + size:]


class RelayTests(unittest.TestCase):
    def test_a_viewer_that_falls_behind_waits_for_a_fresh_keyframe(self):
        sent = []

        async def phone_send(command):
            sent.append(command)

        async def run():
            stream = connect_mirror.open_stream("dev1", phone_send, False)
            queue = await connect_mirror.attach_viewer(stream)
            self.assertEqual(sent, [{"type": "key"}])                       # asked at once
            await connect_mirror.frame_from_phone(stream, {"key": False}, b"delta")
            self.assertTrue(queue.empty())                                   # nothing before the keyframe
            await connect_mirror.frame_from_phone(stream, {"key": True, "w": 1, "h": 2}, b"key")
            for _ in range(connect_mirror.QUEUE_MAX + 2):
                await connect_mirror.frame_from_phone(stream, {"key": False}, b"d")
            self.assertTrue(stream.waiting_key)                             # it fell behind: dropped, asked again
            self.assertEqual(sent[-1], {"type": "key"})
            await connect_mirror.frame_from_phone(stream, {"key": False}, b"d")
            self.assertTrue(queue.empty())
            connect_mirror.close_stream(stream)
            self.assertIsNone(await queue.get())                             # the viewer hears the end

        asyncio.run(run())

    def test_control_input_is_checked(self):
        self.assertEqual(connect_mirror.clean_input({"type": "tap", "x": 2, "y": -1}), {"type": "tap", "x": 1.0, "y": 0.0})
        self.assertIsNone(connect_mirror.clean_input({"type": "shell", "cmd": "rm"}))
        self.assertIsNone(connect_mirror.clean_input({"type": "tap", "x": "a"}))
        self.assertEqual(connect_mirror.clean_input({"type": "swipe", "x1": 0, "y1": 0, "x2": 1, "y2": 1, "ms": 99999})["ms"], 2000)


class RouteTests(IsolatedState):
    def setUp(self):
        super().setUp()
        from starlette.testclient import TestClient

        import voice_call_server as server

        for patch in (mock.patch.object(app_devices, "FILE", self.root / "app-devices.json"),
                      mock.patch.object(server, "_sessions", server._SessionStore(self.root / "web-sessions.json")),
                      mock.patch.object(server, "pc_locked", return_value=False)):
            patch.start()
            self.addCleanup(patch.stop)
        connect_mirror._streams.clear()  # noqa: SLF001
        self.server = server
        self.key = app_devices.register("Pixel")
        self.device_id = app_devices.devices()[0]["id"]
        self.phone = TestClient(server.build_app(), base_url="https://jarvis-pc.example.ts.net")
        self.headers = {"X-Jarvis-Device": self.key}
        token_file = self.root / "local-hud-token"
        token_file.write_text("t0ken", encoding="utf-8")
        patch = mock.patch.object(server, "LOCAL_TOKEN", token_file)
        patch.start()
        self.addCleanup(patch.stop)
        self.desk = TestClient(server.build_app(), client=LOCAL)
        self.session = self.desk.post("/api/v1/session", json={"token": "t0ken"}).json()["session"]

    def grant(self, *grants):
        app_devices.update(self.device_id, grants=list(grants))

    def test_a_phone_needs_the_mirror_grant(self):
        from starlette.websockets import WebSocketDisconnect

        with self.assertRaises(WebSocketDisconnect) as refused:
            with self.phone.websocket_connect("/app/mirror", headers=self.headers) as ws:
                ws.receive_text()
        self.assertEqual(refused.exception.code, 4403)

    def test_the_pc_sees_the_phone_from_a_fresh_keyframe_and_control_needs_both_switches(self):
        self.grant("mirror")
        fake = FakePhone()
        with self.phone.websocket_connect("/app/mirror", headers=self.headers) as phone:
            phone.send_text(json.dumps({"control": False}))
            phone.send_bytes(fake.frame(key=True))                          # before anyone watches
            for _ in range(3):
                phone.send_bytes(fake.frame())
            for _ in range(20):
                if connect_mirror.get(self.device_id):
                    break
                time.sleep(0.05)
            status = self.desk.get("/api/v1/connect/mirror", headers={"Authorization": f"Bearer {self.session}"}).json()
            self.assertEqual(status["streams"][0]["name"], "Pixel")
            with self.desk.websocket_connect("/api/v1/connect/mirror/view") as viewer:
                viewer.send_text(json.dumps({"session": self.session, "device": self.device_id}))
                self.assertEqual(command(phone), {"type": "key"})  # a fresh keyframe is asked for
                phone.send_bytes(fake.frame())                              # a delta first: not shown
                phone.send_bytes(fake.frame(key=True))
                phone.send_bytes(fake.frame())
                header, payload = unpack(viewer.receive_bytes())
                self.assertTrue(header["key"])
                second_header, second = unpack(viewer.receive_bytes())
                self.assertEqual(len(decode_from([payload, second])), 2)     # it decodes from there
                viewer.send_text(json.dumps({"type": "tap", "x": 0.5, "y": 0.5}))
                self.assertIn("My devices", json.loads(viewer.receive_text())["why"])    # no control grant
                self.grant("mirror", "phone.control")
                viewer.send_text(json.dumps({"type": "tap", "x": 0.5, "y": 0.5}))
                self.assertIn("off on the phone", json.loads(viewer.receive_text())["why"])  # the phone's switch
                phone.send_text(json.dumps({"control": True}))
                time.sleep(0.2)
                viewer.send_text(json.dumps({"type": "tap", "x": 0.25, "y": 0.75}))
                self.assertEqual(command(phone), {"type": "tap", "x": 0.25, "y": 0.75})

    def test_a_frame_before_the_hello_doesnt_break_the_stream(self):
        self.grant("mirror")
        fake = FakePhone()
        with self.phone.websocket_connect("/app/mirror", headers=self.headers) as phone:
            phone.send_bytes(fake.frame(key=True))                          # the race seen on the phone
            phone.send_bytes(fake.frame())
            for _ in range(20):
                stream = connect_mirror.get(self.device_id)
                if stream and stream.frames >= 2:
                    break
                time.sleep(0.05)
            self.assertIsNotNone(stream)
            self.assertGreaterEqual(stream.frames, 2)
            self.assertFalse(stream.control_allowed)                         # no hello: no control

    def test_the_phone_hears_how_many_frames_arrived(self):
        from jarvis_server import mirror

        self.grant("mirror")
        fake = FakePhone()
        with self.phone.websocket_connect("/app/mirror", headers=self.headers) as phone:
            phone.send_text(json.dumps({"control": False}))
            for index in range(mirror.ACK_EVERY * 2):
                phone.send_bytes(fake.frame(key=index == 0))
            self.assertEqual(json.loads(phone.receive_text()), {"type": "ack", "frames": mirror.ACK_EVERY})
            self.assertEqual(json.loads(phone.receive_text()), {"type": "ack", "frames": mirror.ACK_EVERY * 2})

    def test_pause_ends_the_stream(self):
        from starlette.websockets import WebSocketDisconnect

        self.grant("mirror")
        with self.phone.websocket_connect("/app/mirror", headers=self.headers) as phone:
            phone.send_text(json.dumps({"control": False}))
            state.pause()
            self.addCleanup(state.resume)
            with self.assertRaises(WebSocketDisconnect) as ended:
                for _ in range(40):
                    phone.receive_text()
            self.assertEqual(ended.exception.code, 4000)

    def test_only_jarvis_desktop_watches(self):
        from starlette.websockets import WebSocketDisconnect

        self.grant("mirror", "screen.view", "assistant")
        with self.assertRaises(WebSocketDisconnect) as refused:
            with self.phone.websocket_connect("/api/v1/connect/mirror/view", headers=self.headers) as ws:
                ws.send_text(json.dumps({"session": "x", "device": self.device_id}))
                ws.receive_bytes()
        self.assertIn(refused.exception.code, (4401, 4403))
        self.assertEqual(self.phone.get("/api/v1/connect/mirror", headers=self.headers).status_code, 403)


if __name__ == "__main__":
    unittest.main()
