import json
import time
import unittest
from unittest.mock import patch

from starlette.applications import Starlette

from jarvis_core import app_devices, connect_input, device_commands, state
from jarvis_server import input_share, web


class InputSharingTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.app = Starlette(routes=input_share.ROUTES)
        self.phone = {"id": "phone", "grants": ["input_share"]}
        self.enterContext(patch.object(app_devices, "_active", return_value=[self.phone]))
        self.enterContext(patch.object(app_devices, "_presence", {}))
        self.enterContext(patch.object(device_commands, "_inputs", {}))
        self.enterContext(patch.object(device_commands, "_queues", {}))
        self.enterContext(patch.object(input_share, "_active", None))
        self.enterContext(patch.object(input_share, "_supported", return_value=True))  # the Linux "not yet" answer is tested apart
        self.paused = self.enterContext(patch.object(state, "paused", return_value=False))
        self.settings = self.enterContext(patch.object(state, "load_settings", return_value={"mode": "normal"}))
        self.audit = self.enterContext(patch.object(state, "audit"))
        self.enterContext(patch.object(web.srv, "settings", return_value={}))
        sessions = self.enterContext(patch.object(web.srv, "_sessions"))
        sessions.entry.side_effect = lambda token: {"desktop": {"device": "desktop", "exp": time.time() + 60},
                                                    "cookie": {"exp": time.time() + 60}}.get(token)
        app_devices.mark_seen("phone", "lan")
        # A healthy emergency hotkey (Jarvis Desktop running with Ctrl+Alt+Shift+J registered): sharing needs one.
        self.pause_dispatcher = lambda: None
        self.enterContext(patch.object(input_share, "_emergency_probe", lambda: self.pause_dispatcher))
        self.addCleanup(input_share.emergency_stop)

    async def call(self, suffix="", data=None, token="desktop", extra=()):
        body = json.dumps(data or {}).encode()
        headers = [(b"content-type", b"application/json"), *extra]
        if token:
            headers.append((b"authorization", b"Bearer " + token.encode()))
        path = "/api/v1/connect/input" + suffix
        scope = {"type": "http", "http_version": "1.1", "scheme": "http", "path": path,
                 "query_string": b"", "client": ("127.0.0.1", 1000), "headers": headers,
                 "method": "POST" if suffix else "GET", "server": ("127.0.0.1", 80)}
        output = []

        async def receive():
            return {"type": "http.request", "body": body, "more_body": False}

        async def send(message):
            output.append(message)

        await self.app(scope, receive, send)
        return output[0]["status"], json.loads(output[-1]["body"])

    async def start(self):
        return await self.call("/start", {"device": "phone", "edge": "right"})

    async def test_target_grant_presence_and_single_owner(self):
        self.assertNotIn("input_share", app_devices.grants_of({}))
        self.phone["grants"] = []
        self.assertEqual((await self.start())[0], 403)
        self.phone["grants"] = ["input_share"]
        app_devices._presence.clear()
        self.assertEqual((await self.start())[0], 409)
        app_devices.mark_seen("phone", "lan")
        self.assertFalse(device_commands.has("phone"))
        self.assertEqual((await self.start())[0], 200)
        self.assertEqual((await self.start())[0], 409)

    async def test_sign_in_desktop_scope_pause_and_safe_mode(self):
        data = {"device": "phone", "edge": "left"}
        for suffix in ("", "/start", "/stop"):
            self.assertEqual((await self.call(suffix, data, token=""))[0], 401)
        cookie = [(b"cookie", b"jarvis_call=cookie")]
        self.assertEqual((await self.call("/start", data, token="", extra=cookie))[0], 403)
        mixed = [(b"x-jarvis-device", b"device-key")]
        self.assertEqual((await self.call("/start", data, extra=mixed))[0], 403)
        self.assertEqual((await self.call("/start", {**data, "edge": []}))[0], 400)
        self.settings.return_value = {"mode": "safe"}
        self.assertEqual((await self.start())[0], 403)
        self.settings.return_value = {"mode": "normal"}
        self.paused.return_value = True
        self.assertEqual((await self.start())[0], 409)
        self.assertEqual(await self.call("/stop"), (200, {"phase": "idle"}))

    async def test_stream_and_immediate_emergency_stop(self):
        code, started = await self.start()
        self.assertEqual(code, 200)
        hello, = device_commands.take("phone")
        sid = started["session"]
        self.assertEqual((hello["type"], hello["op"], hello["session"]), ("input", "start", sid))
        screen = connect_input.Screen(20, 10)
        self.assertFalse(input_share.negotiate("other", sid, 1, screen, screen))
        channel = device_commands._inputs["phone"]  # the phone's input socket attaches first (o1)
        channel.expect_socket()
        self.assertTrue(channel.attach(lambda: None))
        self.assertTrue(input_share.negotiate("phone", sid, 1, screen, screen))
        with patch.object(input_share, "_millis", side_effect=[0, 250, 251]):
            self.assertTrue(input_share.capture(sid, "local_point", 19, 3))
            self.assertTrue(input_share.capture(sid, "local_point", 19, 3))
            # Since o1 "ready" and the frames travel on the input socket (tests/test_input_socket.py), not the feed.
            self.assertEqual(device_commands.take("phone"), [])
            self.assertTrue(input_share.capture(sid, "input", connect_input.Kind.KEY, 4, 1))
        self.paused.return_value = True
        input_share.emergency_stop()
        close, = device_commands.take("phone")
        self.assertEqual((close["session"], close["op"]), (sid, "close"))
        self.assertEqual(bytes.fromhex(close["frames"][0]), connect_input.pack_event(3, 5))
        self.paused.return_value = False
        self.assertFalse(input_share.capture(sid, "local_point", 19, 3))
        self.assertEqual(await self.call(), (200, {"phase": "idle"}))
        self.audit.assert_any_call("input_share", "stopped", {"device": "phone", "reason": "paused"})

    async def test_stop_route_discards_waiting_input_while_paused(self):
        self.assertEqual((await self.start())[0], 200)
        self.paused.return_value = True
        self.assertEqual(await self.call("/stop"), (200, {"phase": "idle"}))
        self.assertEqual([item["op"] for item in device_commands.take("phone")], ["close"])
        self.assertEqual(await self.call("/stop"), (200, {"phase": "idle"}))

    async def test_expiry_drops_whole_batch_and_preserves_other_commands(self):
        self.phone["grants"].append("continuity")
        device_commands.queue("phone", "ring")
        await self.start()
        channel = device_commands._inputs["phone"]
        with patch.object(device_commands, "time", wraps=time) as clock:
            clock.monotonic.return_value = channel.deadline
            self.assertEqual([item["type"] for item in device_commands.take("phone")], ["ring"])
        self.assertEqual(await self.call(), (200, {"phase": "idle"}))
        with self.assertRaises(ValueError):
            device_commands.queue("phone", "input")

    async def test_delivery_rechecks_target_grant_and_connection(self):
        for change in ("revoke", "reconnect"):
            self.phone["grants"] = ["input_share"]
            self.assertEqual((await self.start())[0], 200)
            self.assertEqual(device_commands.take("other"), [])
            if change == "revoke":
                self.phone["grants"].clear()
            else:
                app_devices._presence["phone"]["at"] -= app_devices.ONLINE_SECONDS + 1
                app_devices.mark_seen("phone", "lan")
            self.assertEqual(device_commands.take("phone"), [])
            self.assertEqual(await self.call(), (200, {"phase": "idle"}))
