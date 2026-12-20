"""2026-12-18: the PC live screen went blank while a UAC prompt was up. Windows draws it on a protected desktop that
normal capture cannot see, and every live-view route simply ended when the PC counted as locked. With the owner's
secure-view setting, the installed SYSTEM helper and the device's screen.secure grant, the stream now carries the
helper's pictures instead (view only); anything less ends the stream as before."""
import types
import unittest
from unittest import mock

import anyio

from jarvis_core import app_devices, privacy_mode, secure_screen, state
from jarvis_server import screen, web
import voice_call_server as srv

JPEG = b"\xff\xd8\xff\xe0secure-frame\xff\xd9"


def caller(device="phone1", this_pc=False, unpaired=False):
    return types.SimpleNamespace(device=device, this_pc=this_pc, unpaired=unpaired, channel="phone")


class Gate:
    """Patches everything secure_view_ok and the routes consult."""

    def __init__(self, who=None, enabled=True, available=True, paused=False, grants=("screen.view", "screen.secure"), locked=True):
        self.patches = [
            mock.patch.object(web, "caller", lambda _c: who or caller()),
            mock.patch.object(web, "authorized", lambda _c: True),
            mock.patch.object(web, "capability_refused", lambda _c, _cap: None),
            mock.patch.object(state, "paused", lambda: paused),
            mock.patch.object(secure_screen, "enabled", lambda: enabled),
            mock.patch.object(secure_screen, "available", lambda home=None: available),
            mock.patch.object(app_devices, "allowed", lambda _d, cap: cap in grants),
            mock.patch.object(srv, "pc_locked", lambda: locked),
            mock.patch.object(screen, "secure_jpeg", lambda: JPEG),
            mock.patch.object(privacy_mode, "heartbeat", lambda: None),
            mock.patch.object(screen, "_SECURE_PAUSE", 0.01),
            mock.patch.object(state, "audit", lambda *a, **k: None),
            mock.patch.object(srv, "record_step", lambda *a, **k: None),
        ]

    def __enter__(self):
        for p in self.patches:
            p.start()
        return self

    def __exit__(self, *exc):
        for p in self.patches:
            p.stop()


class GateTests(unittest.TestCase):
    def check(self, **kwargs):
        with Gate(**kwargs):
            return screen.secure_view_ok(object())

    def test_allowed_only_with_everything_in_place(self):
        self.assertTrue(self.check())
        self.assertTrue(self.check(who=caller(device="", this_pc=True), grants=()))   # Iris on this PC needs no grant

    def test_each_missing_piece_refuses(self):
        self.assertFalse(self.check(enabled=False))
        self.assertFalse(self.check(available=False))
        self.assertFalse(self.check(paused=True))
        self.assertFalse(self.check(grants=("screen.view",)))           # no screen.secure
        self.assertFalse(self.check(grants=("screen.secure",)))         # no screen.view
        self.assertFalse(self.check(who=caller(device="", this_pc=False)))   # a PIN browser: no device, no grants
        self.assertFalse(self.check(who=caller(unpaired=True)))


class MjpegTests(unittest.TestCase):
    def run_stream(self, frames_wanted=2, **kwargs):
        async def go():
            seen = {"n": 0}

            class Request:
                query_params = {}

                async def is_disconnected(self):
                    seen["n"] += 1
                    return seen["n"] > frames_wanted + 1

            response = await screen.screen_stream(Request())
            if not hasattr(response, "body_iterator"):
                return response
            parts = []
            async for chunk in response.body_iterator:
                parts.append(chunk)
            return parts

        with Gate(**kwargs):
            return anyio.run(go)

    def test_a_permission_prompt_streams_the_helpers_pictures(self):
        parts = self.run_stream()
        self.assertGreaterEqual(len(parts), 2)
        for chunk in parts:
            self.assertIn(JPEG, chunk)
            self.assertIn(b"Content-Type: image/jpeg", chunk)

    def test_without_the_secure_view_the_stream_is_refused_as_before(self):
        response = self.run_stream(enabled=False)
        self.assertEqual(response.status_code, 423)

    def test_a_missing_screen_secure_grant_ends_the_stream(self):
        response = self.run_stream(grants=("screen.view",))
        self.assertEqual(response.status_code, 423)


class FakeSocket:
    def __init__(self, stop_after=2):
        self.query_params, self.cookies, self.headers = {}, {}, {}
        self.sent, self.closed, self.accepted, self.stop_after = [], None, False, stop_after

    async def accept(self):
        self.accepted = True

    async def close(self, code=1000, reason=""):
        self.closed = (code, reason)

    async def send_bytes(self, data):
        self.sent.append(data)
        if len(self.sent) >= self.stop_after:
            raise RuntimeError("viewer went away")

    async def receive_text(self):
        await anyio.sleep_forever()


class TileSocketTests(unittest.TestCase):
    def run_ws(self, **kwargs):
        socket = FakeSocket()

        async def go():
            with anyio.fail_after(20):
                await screen.screen_ws(socket)

        with Gate(**kwargs):
            anyio.run(go)
        return socket

    def test_the_tile_stream_carries_the_secure_pictures(self):
        socket = self.run_ws()
        self.assertTrue(socket.accepted)
        self.assertGreaterEqual(len(socket.sent), 2)
        self.assertTrue(all(JPEG in message for message in socket.sent))   # whole pictures, packed like the other-account path

    def test_a_fresh_view_gets_the_pictures_real_size_so_it_can_draw(self):
        """The phone makes its canvas from the first message's w x h; 0 x 0 left a view opened during a UAC prompt blank."""
        import io
        import json

        from PIL import Image

        buffer = io.BytesIO()
        Image.new("RGB", (64, 48), "blue").save(buffer, "JPEG")
        real = buffer.getvalue()
        with mock.patch.object(screen, "secure_jpeg", lambda: real):
            socket = FakeSocket()

            async def go():
                with anyio.fail_after(20):
                    await screen.screen_ws(socket)

            with Gate():
                with mock.patch.object(screen, "secure_jpeg", lambda: real):
                    anyio.run(go)
        size = int.from_bytes(socket.sent[0][:4], "big")
        head = json.loads(socket.sent[0][4:4 + size])
        self.assertEqual((head["w"], head["h"]), (64, 48))
        self.assertEqual(head["tiles"][0][2:4], [64, 48])
        self.assertTrue(head["secure"])  # tells the phone to sign its taps

    def test_it_refuses_at_the_start_without_the_secure_view(self):
        socket = self.run_ws(enabled=False)
        self.assertEqual(socket.closed[0], 4000)
        self.assertEqual(socket.sent, [])


class VideoHandoffTests(unittest.TestCase):
    def run_video(self, **kwargs):
        socket = FakeSocket()

        async def go():
            with anyio.fail_after(20):
                await screen.screen_video(socket)

        with Gate(**kwargs):
            anyio.run(go)
        return socket

    def test_video_hands_over_to_the_tile_stream_while_a_prompt_is_up(self):
        socket = self.run_video()
        self.assertEqual(socket.closed[0], screen.TILES)

    def test_video_is_refused_as_before_without_the_secure_view(self):
        socket = self.run_video(enabled=False)
        self.assertEqual(socket.closed[0], 4000)


if __name__ == "__main__":
    unittest.main()
