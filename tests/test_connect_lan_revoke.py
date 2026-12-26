"""Revocation of an authenticated LAN websocket at a poll boundary."""
import asyncio
import unittest
from unittest import mock

from jarvis_core import app_devices, connect_identity, connect_lan
from tests.test_connect_pairing import new_key, sign2

LOCAL = "192.168.1.5"
ACCEPT = {"type": "websocket.accept"}
ECHO = {"type": "websocket.send", "text": "ping"}
CLOSE = {"type": "websocket.close", "code": 1000}
REVOKED = {"type": "websocket.close", "code": 4403}


class LanRevocationTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        private, public = new_key()
        path = "/app/stream"
        self.scope = {"type": "websocket", "path": path, "query_string": b"",
                      "client": ("192.168.1.20", 50555), "server": (LOCAL, 8766),
                      "headers": [(b"x-jarvis-device", b"token"),
                                  (b"x-jarvis-sig2", sign2(private, "GET", path).encode())]}
        self.device = {"id": "phone", "public_key": public, "sig": 2}
        self.lookup = self.enterContext(mock.patch.object(app_devices, "device", return_value=self.device))
        self.home = self.enterContext(mock.patch.object(connect_lan, "home_addresses", return_value=[LOCAL]))
        self.mark_seen = self.enterContext(mock.patch.object(app_devices, "mark_seen"))
        self.enterContext(mock.patch.object(connect_identity, "_seen", {}))
        self.sent = []
        self.polled = asyncio.Event()

    async def serve(self, app, send=None):
        wait = asyncio.wait

        async def poll(tasks, *, timeout):
            self.assertEqual(timeout, 1)
            result = await wait(tasks, timeout=0.01)
            self.polled.set()
            return result

        async def record(message):
            self.sent.append(message)

        receive = mock.AsyncMock(side_effect=[{"type": "websocket.connect"}] +
                                            [{"type": "websocket.receive", "text": "ping"}] * 8)
        with mock.patch.object(connect_lan.asyncio, "wait", new=poll):
            await asyncio.wait_for(connect_lan.LanGuard(app)(self.scope, receive, send or record), timeout=3)

    async def stream(self, scope, receive, send):
        await receive()
        await send(ACCEPT)
        for _ in range(8):
            incoming = await receive()
            await send({"type": "websocket.send", "text": incoming["text"]})
        self.lookup.assert_called_once_with("token")
        self.home.assert_called_once_with()
        await asyncio.Future()

    async def test_socket_is_bound_to_the_key_verified_before_mark_seen(self):
        replacement = new_key()[1]

        def replace_key(device_id, transport):
            self.device["public_key"] = replacement

        self.mark_seen.side_effect = replace_key
        await self.serve(self.stream)
        self.assertEqual(self.sent, [ACCEPT] + [ECHO] * 8 + [REVOKED])
        self.assertEqual(self.lookup.call_count, 2)

    async def test_listener_leaves_private_network(self):
        self.home.side_effect = [[LOCAL], ["192.168.1.6"]]
        await self.serve(self.stream)
        self.assertEqual(self.sent, [ACCEPT] + [ECHO] * 8 + [REVOKED])
        self.assertEqual(self.home.call_count, 2)

    async def test_unchanged_pin_survives_poll(self):
        async def app(scope, receive, send):
            await receive()
            await send(ACCEPT)
            await self.polled.wait()
            await send(ECHO)
            await send(CLOSE)

        await self.serve(app)
        self.assertEqual(self.sent, [ACCEPT, ECHO, CLOSE])
        self.assertEqual(self.lookup.call_count, 2)

    async def test_revocation_joins_cleanup_and_owns_close(self):
        async def app(scope, receive, send):
            await receive()
            await send(ACCEPT)
            self.lookup.return_value = None
            try:
                await asyncio.Future()
            finally:
                await asyncio.sleep(0)
                self.assertEqual(asyncio.current_task().cancelling(), 1)
                await send(ECHO)
                await send(CLOSE)
                self.sent.append("cleanup complete")

        await self.serve(app)
        self.assertEqual(self.sent, [ACCEPT, "cleanup complete", REVOKED])

    async def test_application_close_in_progress_keeps_ownership(self):
        async def app(scope, receive, send):
            await receive()
            await send(ACCEPT)
            await send(CLOSE)

        async def transport(message):
            self.sent.append(message)
            if message == CLOSE:
                self.lookup.return_value = None
                await self.polled.wait()
                self.sent.append("close complete")

        await self.serve(app, transport)
        self.assertEqual(self.sent, [ACCEPT, CLOSE, "close complete"])
