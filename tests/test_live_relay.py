"""Jarvis Live signalling relay for the phone (HTTPS page -> wss on Jarvis's own address -> LiveKit on this PC)."""
import asyncio
import json
import threading
import unittest
from unittest.mock import patch

from starlette.applications import Starlette
from starlette.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from jarvis_core import livekit_server as lk
from jarvis_server import live_relay as relay, live_voice as live
from tests.test_jarvis_live_server import request


class FakeLiveKit:
    """A websocket server on a free local port that echoes with a prefix and records the path it was asked for."""

    def __init__(self):
        self.paths = []
        self.ready = threading.Event()
        self.loop = asyncio.new_event_loop()
        self.thread = threading.Thread(target=self.run, daemon=True)
        self.thread.start()
        self.ready.wait(5)

    def run(self):
        from websockets.asyncio.server import serve

        async def handler(ws):
            self.paths.append(ws.request.path)
            async for message in ws:
                await ws.send(b"lk:" + message if isinstance(message, bytes) else "lk:" + message)

        async def main():
            async with serve(handler, "127.0.0.1", 0) as server:
                self.port = server.sockets[0].getsockname()[1]
                self.ready.set()
                self.stop = asyncio.Event()
                await self.stop.wait()

        asyncio.set_event_loop(self.loop)
        self.loop.run_until_complete(main())

    def close(self):
        self.loop.call_soon_threadsafe(self.stop.set)
        self.thread.join(30)
        if not self.thread.is_alive():
            self.loop.close()


class Relay(unittest.TestCase):
    def setUp(self):
        self.app = Starlette(routes=relay.ROUTES)
        self.client = TestClient(self.app)
        self.authorized = self.enterContext(patch.object(relay.web, "authorized", return_value=True))
        self.enterContext(patch.object(relay, "_ready", return_value=True))
        self.caller = self.enterContext(patch.object(relay.web, "caller",
                                                     return_value=relay.permissions.Caller("phone", "pixel", False)))
        self.authorize = self.enterContext(patch.object(relay.permissions, "authorize", return_value=None))
        self.enterContext(patch.object(relay.state, "audit"))

    def test_refused_unless_signed_in(self):
        self.authorized.return_value = False
        with self.assertRaises(WebSocketDisconnect) as closed:
            with self.client.websocket_connect("/livekit/rtc?access_token=x") as ws:
                ws.receive_text()
        self.assertEqual(closed.exception.code, 1008)
        self.assertEqual(self.client.get("/livekit/rtc/validate").status_code, 401)

    def test_only_livekit_signalling_paths(self):
        self.assertEqual(relay._target("/rtc", [("access_token", "t")]), "/rtc?access_token=t")
        self.assertEqual(relay._target("/rtc/v1/validate", []), "/rtc/v1/validate")
        for path in ("/twirp/livekit.RoomService/ListRooms", "/rtc/../twirp", "/", "/rtc/v2"):
            self.assertIsNone(relay._target(path, []))

    def test_messages_pass_both_ways_to_the_local_livekit(self):
        fake = FakeLiveKit()
        try:
            with patch.object(relay, "UPSTREAM", ("127.0.0.1", fake.port)):
                with self.client.websocket_connect("/livekit/rtc/v1?access_token=abc&auto_subscribe=1") as ws:
                    ws.send_bytes(b"offer")
                    self.assertEqual(ws.receive_bytes(), b"lk:offer")
                    ws.send_text("ping")
                    self.assertEqual(ws.receive_text(), "lk:ping")
            self.assertEqual(fake.paths, ["/rtc/v1?access_token=abc&auto_subscribe=1"])
        finally:
            fake.close()

    def test_livekit_down_closes_the_client(self):
        with patch.object(relay, "UPSTREAM", ("127.0.0.1", 1)):
            with self.assertRaises(WebSocketDisconnect) as closed:
                with self.client.websocket_connect("/livekit/rtc") as ws:
                    ws.receive_text()
        self.assertEqual(closed.exception.code, 1011)


    def test_only_live_callers_with_the_grant(self):
        for who, reason in ((relay.permissions.Caller("web", "", False), None),  # a PIN browser session
                            (relay.permissions.Caller("phone", "pixel", False), ("No grant", 403))):
            self.caller.return_value, self.authorize.return_value = who, reason
            with self.subTest(channel=who.channel), self.assertRaises(WebSocketDisconnect) as closed:
                with self.client.websocket_connect("/livekit/rtc") as ws:
                    ws.receive_text()
            self.assertEqual(closed.exception.code, 1008)
        self.assertEqual(self.client.get("/livekit/rtc/validate").status_code, 401)

    def test_open_relays_are_capped(self):
        with patch.dict(relay._open, {"relays": relay.MAX_RELAYS}):
            with self.assertRaises(WebSocketDisconnect) as closed:
                with self.client.websocket_connect("/livekit/rtc") as ws:
                    ws.receive_text()
        self.assertEqual(closed.exception.code, 1008)

    def test_an_oversized_message_ends_the_relay(self):
        fake = FakeLiveKit()
        try:
            with patch.object(relay, "UPSTREAM", ("127.0.0.1", fake.port)), patch.object(relay, "MAX_MESSAGE", 8):
                with self.client.websocket_connect("/livekit/rtc") as ws:
                    ws.send_bytes(b"x" * 9)
                    with self.assertRaises(WebSocketDisconnect):
                        ws.receive_bytes()
            self.assertEqual(relay._open["relays"], 0)
        finally:
            fake.close()


class SessionUrl(unittest.IsolatedAsyncioTestCase):
    async def test_phone_over_tailscale_gets_the_relay_on_the_same_host(self):
        config = lk.Config("100.64.1.2", "key", "secret", "agent")
        made = {"url": "ws://100.64.1.2:7880", "token": "room-token"}
        with patch.object(live.web, "authorized", return_value=True), \
                patch.object(live.web, "check", return_value=None), \
                patch.object(live.web, "caller", return_value=live.permissions.Caller("phone", "pixel", False)), \
                patch.object(lk, "enabled", return_value=True), \
                patch.object(lk.supervisor, "snapshot", return_value=config), \
                patch.object(lk, "create_session", return_value=made), patch.object(lk, "warm_for_call"):
            async def check(*args, **kwargs):
                return None

            with patch.object(live.web, "check", new=check):
                for host, transport, expected in (
                        ("pc.example.ts.net", "tailscale", "wss://pc.example.ts.net/livekit"),
                        ("pc.example.ts.net", "lan", "ws://100.64.1.2:7880"),
                        ("evil.example/path", "tailscale", "ws://100.64.1.2:7880")):
                    with self.subTest(host=host, transport=transport), \
                            patch.object(live.web, "transport", return_value=transport):
                        reply = await live.session(request(b"{}", token="", headers={"host": host}))
                        self.assertEqual(json.loads(reply.body)["url"], expected)


if __name__ == "__main__":
    unittest.main()
