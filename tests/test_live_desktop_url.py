"""Jarvis Desktop's Live call reaches LiveKit (owner, 2026-12-02: "Cannot connect to Jarvis Live" on the PC): the
session gives it LiveKit's local address, and the app's content policy allows exactly that address."""
import asyncio
import json
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, patch

from jarvis_server import live_voice

ROOT = Path(__file__).resolve().parents[1]


class DesktopLiveUrlTests(unittest.TestCase):
    def call(self, channel, device=""):
        config = SimpleNamespace(address="100.64.0.9")
        request = SimpleNamespace(headers={"host": "pc.example.ts.net"})
        who = SimpleNamespace(channel=channel, device=device)
        with patch.object(live_voice.web, "authorized", return_value=True), \
                patch.object(live_voice.web, "check", AsyncMock(return_value=None)), \
                patch.object(live_voice.web, "caller", return_value=who), \
                patch.object(live_voice.web, "bearer", return_value="token"), \
                patch.object(live_voice.web, "transport", return_value="local"), \
                patch.object(live_voice, "_json", AsyncMock(return_value=({}, None))), \
                patch.object(live_voice.livekit_server, "enabled", return_value=True), \
                patch.object(live_voice.livekit_server.supervisor, "snapshot", return_value=config), \
                patch.object(live_voice.livekit_server, "create_session",
                             return_value={"url": "ws://100.64.0.9:7880", "token": "t"}), \
                patch.object(live_voice.livekit_server, "warm_for_call"):
            return json.loads(asyncio.run(live_voice.session(request)).body)

    def test_desktop_gets_the_local_livekit_address(self):
        self.assertEqual(self.call("desktop")["url"], "ws://127.0.0.1:7880")

    def test_a_phone_keeps_the_tailscale_address(self):
        self.assertEqual(self.call("phone", "dev1")["url"], "ws://100.64.0.9:7880")

    def test_the_desktop_content_policy_allows_that_address(self):
        conf = json.loads((ROOT / "desktop/src-tauri/tauri.conf.json").read_text(encoding="utf-8"))
        csp = conf["app"]["security"]["csp"]
        connect = next(d for d in csp.split(";") if d.strip().startswith("connect-src")).split()
        self.assertIn("ws://127.0.0.1:7880", connect)
        self.assertIn("http://127.0.0.1:7880", connect)  # LiveKit's validate check after a failed connect


if __name__ == "__main__":
    unittest.main()
