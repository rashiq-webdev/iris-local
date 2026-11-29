"""Jarvis Connect C10: calls and replies from the PC (no real calls or messages: the phone side is simulated)."""
import json
from pathlib import Path
import sys
import threading
import time
import unittest
from unittest import mock

PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT))

from jarvis_core import app_devices, connect_calls as calls, device_commands, state  # noqa: E402
from tests.test_core import IsolatedState  # noqa: E402

LOCAL = ("127.0.0.1", 50123)


class NumberTests(unittest.TestCase):
    def test_only_plain_numbers_are_dialled(self):
        for good in ("+91 98765 43210", "100", "044 2345 6789"):
            self.assertEqual(calls.check_number(good), good)
        for bad in ("*#06#", "**21*9876543210#", "*99#", "12", "abc", "+1+2", "98765#", "", "1" * 25):
            with self.assertRaises(ValueError, msg=bad):
                calls.check_number(bad)

    def test_ringing_ends_by_itself(self):
        calls.clear()
        calls.report_state("d", "ringing", now=time.time() - calls.RINGING_SECONDS - 1)
        self.assertFalse(calls.ringing("d"))
        calls.report_state("d", "ringing")
        self.assertTrue(calls.ringing("d"))
        calls.clear()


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
        calls.clear()
        device_commands.clear()
        self.addCleanup(device_commands.clear)
        self.key = app_devices.register("Pixel")
        self.device = app_devices.devices()[0]["id"]
        self.phone = TestClient(server.build_app(), base_url="https://jarvis-pc.example.ts.net")
        self.headers = {"X-Jarvis-Device": self.key}
        token_file = self.root / "local-hud-token"
        token_file.write_text("t0ken", encoding="utf-8")
        patch = mock.patch.object(server, "LOCAL_TOKEN", token_file)
        patch.start()
        self.addCleanup(patch.stop)
        self.desk = TestClient(server.build_app(), client=LOCAL)
        self.auth = {"Authorization": "Bearer " + self.desk.post("/api/v1/session", json={"token": "t0ken"}).json()["session"]}

    def command(self, **body):
        return self.desk.post("/api/v1/connect/calls", json={"device": self.device, **body}, headers=self.auth)

    def test_dialling_needs_the_grant_and_a_confirmation_and_only_from_the_pc(self):
        self.assertEqual(self.command(kind="dial", number="100", confirmed=True).status_code, 409)   # no grant
        app_devices.update(self.device, grants=["calls"])
        self.assertGreaterEqual(self.command(kind="dial", number="100").status_code, 400)            # not confirmed
        self.assertEqual(self.command(kind="dial", number="**21*123#", confirmed=True).status_code, 400)
        self.assertIn(self.phone.post("/api/v1/connect/calls", json={"device": self.device, "kind": "dial", "number": "100",
                                                                      "confirmed": True}, headers=self.headers).status_code, (401, 403))
        lines = []
        with mock.patch.object(state, "audit", side_effect=lambda *a, **k: lines.append(json.dumps(a))):
            self.assertEqual(self.command(kind="dial", number="+91 98765 43210", confirmed=True).status_code, 200)
        self.assertFalse(any("98765" in line for line in lines))                                    # never the number
        feed = self.phone.get("/app/events?since=0", headers=self.headers).json()
        self.assertEqual(feed["commands"], [{"type": "dial", "number": "+91 98765 43210"}])          # calls grant alone

    def test_answer_only_while_ringing_and_pause_allows_only_ending(self):
        app_devices.update(self.device, grants=["calls"])
        self.assertEqual(self.command(kind="answer").status_code, 409)                              # not ringing
        self.assertEqual(self.phone.post("/app/calls", json={"state": "ringing"}, headers=self.headers).status_code, 200)
        self.assertEqual(self.command(kind="answer").status_code, 200)
        state.pause()
        self.addCleanup(state.resume)
        self.assertEqual(self.command(kind="decline").status_code, 200)                             # ending works paused
        self.assertEqual(self.command(kind="hangup").status_code, 200)
        self.assertGreaterEqual(self.command(kind="dial", number="100", confirmed=True).status_code, 400)
        self.assertEqual(self.phone.post("/app/calls", json={"command": "answer", "result": "switch_off"},
                                         headers=self.headers).status_code, 200)
        overview = self.desk.get("/api/v1/connect/calls", headers=self.auth).json()["devices"][self.device]
        self.assertEqual((overview["call"]["state"], overview["last"]["result"]), ("ringing", "switch_off"))
        self.assertEqual(self.phone.get("/api/v1/connect/calls", headers=self.headers).status_code, 403)

    def test_a_reply_names_the_notification_it_answers(self):
        app_devices.update(self.device, grants=["calls"])
        self.assertEqual(self.command(kind="reply", key="", text="hi").status_code, 400)
        lines = []
        with mock.patch.object(state, "audit", side_effect=lambda *a, **k: lines.append(json.dumps(a))):
            ok = self.command(kind="reply", key="0|com.whatsapp|1", title="Amma", text="Coming at 8")
        self.assertEqual(ok.status_code, 200)
        self.assertFalse(any("Coming at 8" in line for line in lines))
        feed = self.phone.get("/app/events?since=0", headers=self.headers).json()
        self.assertEqual(feed["commands"][0], {"type": "reply", "key": "0|com.whatsapp|1", "title": "Amma", "text": "Coming at 8"})


if __name__ == "__main__":
    unittest.main()
