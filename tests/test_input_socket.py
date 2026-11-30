import asyncio
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

from jarvis_core import connect_input as protocol
from jarvis_core import device_commands as commands
from jarvis_server import input_share as routes


def move(seq, x):
    return protocol.pack_event(seq, protocol.Kind.MOVE, x, 0)


class InputSocketTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.enterContext(patch.object(commands, "_inputs", {}))
        self.enterContext(patch.object(commands.app_devices, "online_period", return_value=1))
        self.allowed = self.enterContext(patch.object(commands.app_devices, "allowed", return_value=True))
        self.enterContext(patch.object(commands.app_devices, "wake"))
        self.enterContext(patch.object(commands.state, "paused", return_value=False))
        self.enterContext(patch.object(commands.state, "load_settings", return_value={"mode": "normal"}))
        self.enterContext(patch.object(commands.state, "audit"))
        self.clock = self.enterContext(patch.object(commands, "time"))
        self.clock.monotonic.return_value = 100.0
        self.session = routes.Session("phone", "right")
        self.enterContext(patch.object(routes, "_active", self.session))
        self.channel = self.session.channel

    def attach(self):
        self.channel.expect_socket()
        self.assertTrue(self.channel.attach(Mock()))

    def test_coalescing_preserves_click_positions_and_feed_is_quiet(self):
        self.attach()
        down = protocol.pack_event(2, protocol.Kind.BUTTON, 1, 1)
        up = protocol.pack_event(3, protocol.Kind.BUTTON, 1, 0)
        for x in range(30):
            self.assertTrue(self.channel.send_frames([move(1, x)]))
        self.assertTrue(self.channel.send_frames([down, move(2, 42), up, move(3, 70)]))
        self.assertFalse(commands.has("phone"))
        self.assertEqual(commands.take("phone"), [])
        self.assertEqual(self.channel.next_packet(), move(1, 29) + down)
        self.assertEqual(self.channel.next_packet(), move(2, 42) + up)
        self.assertEqual(self.channel.next_packet(), move(3, 70))
        self.assertIsNone(self.channel.next_packet())

    def test_window_bounds_even_a_writable_socket_until_phone_applies(self):
        self.attach()
        for x in range(self.channel.WINDOW):
            self.channel.send_frames([move(1, x)])
            self.assertEqual(self.channel.next_packet(), move(1, x))
        for x in range(100):
            self.channel.send_frames([move(1, x)])
            self.assertIsNone(self.channel.next_packet())
        self.assertFalse(self.channel.acknowledge(self.channel.WINDOW + 1))
        self.assertTrue(self.channel.acknowledge(1))
        self.assertFalse(self.channel.acknowledge(0))
        self.assertEqual(self.channel.next_packet(), move(1, 99))

    def test_queued_and_sent_discrete_deadlines_survive_heartbeats(self):
        self.attach()
        key = protocol.pack_event(2, protocol.Kind.KEY, 4, 1)
        self.channel.send_frames([move(1, 0), key])
        self.clock.monotonic.return_value = 100.75
        self.assertTrue(self.channel.acknowledge(0))
        self.clock.monotonic.return_value = 101
        self.assertFalse(self.channel.ready())
        self.clock.monotonic.return_value = 100.99
        self.assertEqual(self.channel.next_packet(), move(1, 0) + key)
        self.clock.monotonic.return_value = 101
        self.assertFalse(self.channel.acknowledge(1))
        self.assertFalse(self.channel.ready())

    def test_socket_open_and_peer_silence_deadlines(self):
        self.channel.expect_socket()
        self.clock.monotonic.return_value = 101.5
        self.assertFalse(self.channel.attach(Mock()))
        self.clock.monotonic.return_value = 100
        self.attach()
        self.clock.monotonic.return_value = 101
        self.assertTrue(self.channel.acknowledge(0))
        self.clock.monotonic.return_value = 102.499
        self.assertTrue(self.channel.ready())
        self.clock.monotonic.return_value = 102.5
        self.assertFalse(self.channel.acknowledge(0))
        self.assertFalse(self.channel.ready())

    def test_receiver_allows_replaced_moves_but_requires_every_transition(self):
        applied, releases = [], []
        receiver = protocol.Receiver(protocol.Screen(100, 100), lambda *e: applied.append(e),
                                     lambda: releases.append(True))
        receiver.receive(move(1, 10), 0)
        receiver.receive(move(1, 99), 50)
        receiver.receive(protocol.pack_event(2, protocol.Kind.BUTTON, 1, 1), 60)
        with self.assertRaises(ValueError):
            receiver.receive(protocol.pack_event(4, protocol.Kind.BUTTON, 1, 0), 70)
        receiver.receive(move(2, 15), 80)
        self.assertEqual(len(applied), 3)
        self.assertEqual(releases, [True])

    def mock_ws(self):
        ws = Mock(headers={"x-jarvis-device": "test-key"}, query_params={"session": self.session.id})
        ws.close = AsyncMock()
        ws.accept = AsyncMock()
        ws.receive = AsyncMock(return_value={"type": "websocket.disconnect"})
        ws.send_text = AsyncMock()
        self.enterContext(patch.object(routes.web, "bearer", return_value=""))
        self.auth = self.enterContext(patch.object(routes.web, "authorized", return_value=True))
        self.who = self.enterContext(patch.object(routes.web, "caller",
                                                  return_value=SimpleNamespace(channel="phone", device="phone")))
        self.rule = self.enterContext(patch.object(routes.permissions, "authorize", return_value=None))
        return ws

    async def test_upgrade_requires_key_permission_owner_ready_and_single_socket(self):
        ws = self.mock_ws()
        async def refused():
            await routes.input_ws(ws)
            ws.accept.assert_not_awaited()
            self.assertIs(routes._active, self.session)
        ws.headers = {}
        await refused()
        ws.headers = {"x-jarvis-device": "test-key"}
        self.auth.return_value = False
        await refused()
        self.auth.return_value = True
        await refused()  # HTTP ready report has not arrived
        self.session.remote = protocol.Screen(400, 800)
        self.channel.expect_socket()
        self.rule.return_value = ("refused", 403)
        await refused()
        self.rule.return_value = None
        self.who.return_value.device = "other"
        await refused()
        self.who.return_value.device = "phone"
        ws.query_params["session"] = "other"
        await refused()
        ws.query_params["session"] = self.session.id
        self.allowed.return_value = False
        await refused()
        self.allowed.return_value = True
        self.assertTrue(self.channel.attach(Mock()))
        await refused()

    async def test_disconnect_finishes_owner_and_only_close_uses_feed(self):
        ws = self.mock_ws()
        self.session.remote = protocol.Screen(400, 800)
        self.channel.expect_socket()
        await asyncio.wait_for(routes.input_ws(ws), 2)
        ws.accept.assert_awaited_once()
        self.assertIsNone(routes._active)
        self.assertEqual([item["op"] for item in commands.take("phone")], ["close"])


if __name__ == "__main__":
    unittest.main()
