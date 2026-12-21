import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, Mock, patch

import psutil
from starlette.requests import Request

import voice_call_server as server
from jarvis_core import app_devices, connect_input, device_commands, state
from jarvis_server import input_share


class HotkeyTests(unittest.TestCase):
    def test_report_requires_fresh_registration_and_live_owner(self):
        with tempfile.TemporaryDirectory() as folder:
            self.enterContext(patch.object(state, "ROOT", Path(folder)))
            self.enterContext(patch.object(server.time, "time", return_value=1000))
            process = self.enterContext(patch.object(psutil, "Process"))
            path = Path(folder) / "emergency-hotkey.json"
            self.assertIsNone(server.emergency_hotkey_probe())
            for ok, at in ((False, 1000), (True, 980), (True, 1001)):
                path.write_text(json.dumps({"ok": ok, "pid": 123, "at": at}), encoding="utf-8")
                self.assertIsNone(server.emergency_hotkey_probe())
            process.assert_not_called()
            path.write_text('{"ok":true,"pid":123,"at":999}', encoding="utf-8")
            desktop = process.return_value
            desktop.name.return_value = "IRIS-DESKTOP.EXE"
            desktop.create_time.return_value = 998
            desktop.is_running.return_value = True
            self.assertIs(server.emergency_hotkey_probe(), server.assistant.emergency_stop)
            process.assert_called_once_with(123)
            desktop.name.return_value = "another.exe"
            self.assertIsNone(server.emergency_hotkey_probe())
            desktop.name.return_value = "jarvis-desktop.exe"  # the pre-rename name still counts
            desktop.create_time.return_value = 999.5
            self.assertIsNone(server.emergency_hotkey_probe())
            process.side_effect = psutil.NoSuchProcess(123)
            self.assertIsNone(server.emergency_hotkey_probe())


class ReadyTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.enterContext(patch.object(input_share, "_active", None))
        self.enterContext(patch.object(input_share, "_supported", return_value=True))  # the Linux "not yet" answer is tested apart
        self.enterContext(patch.object(input_share, "_emergency_probe", None))
        self.probe = Mock(return_value=server.assistant.emergency_stop)
        input_share.bind_emergency_hotkey(self.probe)
        self.enterContext(patch.object(input_share, "_watch", new_callable=AsyncMock))
        self.channel = self.enterContext(patch.object(device_commands, "InputChannel")).return_value
        self.channel.ready.return_value = True
        self.enterContext(patch.object(state, "audit"))
        self.paused = self.enterContext(patch.object(state, "paused", return_value=False))
        self.mode = self.enterContext(patch.object(state, "load_settings", return_value={"mode": "normal"}))
        self.enterContext(patch.object(server, "settings", return_value={}))
        sessions = self.enterContext(patch.object(server, "_sessions"))
        sessions.entry.return_value = {"device": "desktop", "exp": 1e12}
        keys = {"key-a": {"id": "a"}, "key-b": {"id": "b"}}
        self.enterContext(patch.object(app_devices, "check", side_effect=keys.__contains__))
        self.enterContext(patch.object(app_devices, "device", side_effect=keys.get))
        self.enterContext(patch.object(app_devices, "mark_seen"))
        self.enterContext(patch.object(app_devices, "online_period", return_value=1))
        self.allowed = self.enterContext(patch.object(app_devices, "allowed", return_value=True))

    async def post(self, op, data, key=None, desktop=False):
        body = json.dumps(data).encode()
        headers = [(b"content-type", b"application/json")]
        if key:
            headers.append((b"x-jarvis-device", key.encode()))
        if desktop:
            headers.append((b"authorization", b"Bearer desktop"))
        path = "/api/v1/connect/input/" + op
        scope = {"type": "http", "method": "POST", "path": path, "headers": headers,
                 "client": ("127.0.0.1", 1000)}

        async def receive():
            return {"type": "http.request", "body": body, "more_body": False}

        route = next(r for r in input_share.ROUTES if r.path == path and "POST" in r.methods)
        response = await route.endpoint(Request(scope, receive))
        return response.status_code, json.loads(response.body)

    async def start(self):
        return await self.post("start", {"device": "a", "edge": "right"}, desktop=True)

    async def test_missing_or_lost_hotkey(self):
        self.probe.return_value = None
        self.assertEqual(await self.start(), (409, {"error": input_share.HOTKEY_REQUIRED}))
        self.channel.send.assert_not_called()
        self.probe.return_value = server.assistant.emergency_stop
        code, view = await self.start()
        self.assertEqual(code, 200)
        self.probe.return_value = None
        screen = connect_input.Screen(640, 480)
        self.assertFalse(input_share.negotiate("a", view["session"], 1, screen, screen))
        self.assertIsNone(input_share._active)

    async def test_ready_requires_owner_grant_and_valid_measurements(self):
        code, view = await self.start()
        self.assertEqual(code, 200)
        data = {"session": view["session"], "version": 1, "width": 240, "height": 8192}
        self.assertEqual(await self.post("ready", data, "key-b"), (200, {"ok": False}))
        self.assertEqual(await self.post("ready", {**data, "session": "old"}, "key-a"), (200, {"ok": False}))
        for key in (None, "key-a"):
            self.assertEqual((await self.post("ready", data, key, desktop=True))[0], 403)
        self.assertEqual((await self.post("ready", data, "invalid"))[0], 401)
        self.allowed.return_value = False
        self.assertEqual((await self.post("ready", data, "key-a"))[0], 403)
        self.allowed.assert_called_with("a", "input_share")
        self.allowed.return_value = True
        self.paused.return_value = True
        self.assertEqual((await self.post("ready", data, "key-a"))[0], 409)
        self.paused.return_value = False
        self.mode.return_value = {"mode": "safe"}
        self.assertEqual((await self.post("ready", data, "key-a"))[0], 403)
        self.mode.return_value = {"mode": "normal"}
        for field, value in (("width", 239), ("height", 8193), ("width", True),
                             ("height", 600.0), ("version", True), ("version", 2)):
            with self.subTest(field=field, value=value):
                self.assertEqual((await self.post("ready", {**data, field: value}, "key-a"))[0], 400)
        session = input_share._active
        self.assertIsNone(session.remote)
        self.assertEqual(await self.post("ready", data, "key-a"), (200, {"ok": True}))
        self.assertEqual(input_share._reply(session, ["ready", "1200", "800"]), b"arm 240 8192\n")
        self.assertIs(session.pause, server.assistant.emergency_stop)
        self.channel.expect_socket.assert_called_once_with()  # negotiation now waits for the phone's input socket (o1)
