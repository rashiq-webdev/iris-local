import json
import unittest
from unittest.mock import patch

from starlette.requests import Request

from jarvis_core import permissions
from jarvis_server import audio


class PcAudioSettingsTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.authorized = self.enterContext(patch.object(audio.web, "authorized", return_value=True))
        local = permissions.Caller(channel="desktop", this_pc=True)
        self.caller = self.enterContext(patch.object(audio.web, "caller", return_value=local))
        self.paused = self.enterContext(patch.object(audio.state, "paused", return_value=False))
        self.enterContext(patch.object(audio.state, "audit"))
        self.load_settings = self.enterContext(patch.object(audio.state, "load_settings", return_value={}))
        save_settings = self.enterContext(patch.object(audio.state, "save_settings"))
        self.addCleanup(save_settings.assert_not_called)

    async def get_settings(self):
        request = Request({
            "type": "http",
            "method": "GET",
            "path": "/api/v1/connect/audio/settings",
            "headers": [],
        })
        return await audio.audio_settings(request)

    async def test_get_requires_sign_in(self):
        self.authorized.return_value = False
        response = await self.get_settings()
        self.assertEqual(response.status_code, 401)
        self.load_settings.assert_not_called()

    async def test_get_requires_this_pc(self):
        for caller in (permissions.Caller(channel="web"), permissions.Caller(channel="phone", device="phone-1")):
            with self.subTest(caller=caller):
                self.caller.return_value = caller
                response = await self.get_settings()
                self.assertEqual(response.status_code, 403)
        self.load_settings.assert_not_called()

    async def test_get_uses_shared_pause_check(self):
        self.paused.return_value = True
        response = await self.get_settings()
        self.assertEqual(response.status_code, 409)
        self.load_settings.assert_not_called()

    async def test_get_reports_the_effective_setting(self):
        for settings, enabled in (
            ({"connect_pc_audio": True}, True),
            ({"connect_pc_audio": False}, False),
            ({}, False),
            ({"connect_pc_audio": 1}, False),
        ):
            with self.subTest(settings=settings):
                self.load_settings.return_value = settings
                response = await self.get_settings()
                self.assertEqual(response.status_code, 200)
                payload = json.loads(response.body)
                self.assertEqual(payload, {"enabled": enabled})
                self.assertIs(payload["enabled"], enabled)
