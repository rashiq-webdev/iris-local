"""Jarvis Connect C6: phone notifications on the PC (redaction shared with the Android app, memory only, who may
read them, dismiss commands, toasts)."""
import json
from pathlib import Path
import sys
import threading
import time
import unittest
from unittest import mock

PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT))

from jarvis_core import app_devices, connect_notifications as cn, state  # noqa: E402
from tests.test_core import IsolatedState  # noqa: E402

LOCAL = ("127.0.0.1", 50123)
FIXTURES = json.loads((PROJECT / "tests" / "fixtures" / "redaction.json").read_text(encoding="utf-8"))["cases"]


def note(key="k1", package="com.whatsapp", title="Amma", text="Dinner at 8?", **extra):
    return {"key": key, "package": package, "app": "WhatsApp", "title": title, "text": text, **extra}


class Clean(IsolatedState):
    def setUp(self):
        super().setUp()
        cn.clear()
        cn._sent.clear()  # noqa: SLF001
        from jarvis_core import device_commands

        device_commands.clear()
        cn._last_toast.clear()  # noqa: SLF001
        self.addCleanup(cn.clear)


class RedactionTests(unittest.TestCase):
    def test_the_shared_cases(self):
        for case in FIXTURES:
            self.assertEqual(cn.redact(case["in"]), case["out"], case["in"])


class StoreTests(Clean):
    def test_what_is_kept_and_what_is_dropped(self):
        result = cn.receive("dev1", [note(), note("k2", package="com.x8bit.bitwarden", title="Vault"),
                                     note("k3", title="Bank", text="Your OTP is 482913."),
                                     note("k4", hidden=True, title="Secret chat", text="hi")])
        self.assertEqual(result, {"stored": 3, "dropped": 1})              # the password manager never arrives
        items = {i["key"]: i for i in cn.listing()["dev1"]}
        self.assertNotIn("k2", items)
        self.assertEqual(items["k3"]["text"], "Your OTP is ••••.")          # redacted again here
        self.assertEqual((items["k4"]["title"], items["k4"]["text"]), ("", ""))   # hidden on the phone: no content
        cn.receive("dev1", [note(text="Dinner at 9 now")])                 # an update replaces the old one
        self.assertEqual([i["text"] for i in cn.listing()["dev1"] if i["key"] == "k1"], ["Dinner at 9 now"])
        cn.receive("dev1", removed=["k1"])
        self.assertNotIn("k1", {i["key"] for i in cn.listing()["dev1"]})

    def test_muting_an_app_drops_and_forgets_it(self):
        cn.receive("dev1", [note()])
        cn.set_muted("com.whatsapp", True)
        self.assertEqual(cn.listing(), {})
        self.assertEqual(cn.receive("dev1", [note("k9")])["stored"], 0)

    def test_rate_and_size_limits(self):
        burst = [note(f"k{i}") for i in range(cn.MAX_BATCH)]
        for _ in range(4):
            cn.receive("dev1", burst)
        self.assertLessEqual(len(cn._sent["dev1"]), cn.RATE_PER_MINUTE)  # noqa: SLF001
        cn.receive("dev2", [note(title="x" * 5000)])
        self.assertEqual(len(cn.listing()["dev2"][0]["title"]), cn.FIELD["title"])

    def test_memory_only_and_never_in_the_audit(self):
        lines = []
        with mock.patch.object(state, "audit", side_effect=lambda *a, **k: lines.append(json.dumps(a))):
            cn.receive("dev1", [note(title="Very private title", text="very private text")])
            cn.dismiss("dev1", "k1")
        self.assertFalse(any("private" in line for line in lines))
        self.assertEqual(sorted(p.name for p in self.root.rglob("*") if "notif" in p.name.lower()), [])

    def test_retention(self):
        cn.receive("dev1", [note()], now=time.time() - cn.RETENTION_SECONDS - 10)
        self.assertEqual(cn.listing(), {})

    def test_toasts_off_by_default_never_while_locked_and_coalesced(self):
        import voice_call_server as srv

        shown = []
        fake = type(sys)("notify")
        fake.toast = lambda title, body: shown.append((title, body))
        with mock.patch.dict(sys.modules, {"notify": fake}), mock.patch.object(srv, "pc_locked", return_value=False):
            cn.receive("dev1", [note()])
            time.sleep(0.2)
            self.assertEqual(shown, [])                                     # off by default
            cn.set_toast(True)
            cn.receive("dev1", [note("a"), note("b")])
            cn.receive("dev1", [note("c")])                                 # within 5 s: coalesced away
            time.sleep(0.3)
            self.assertEqual(len(shown), 1)
            self.assertIn("+1 more", shown[0][1])
        with mock.patch.dict(sys.modules, {"notify": fake}), mock.patch.object(srv, "pc_locked", return_value=True):
            cn._last_toast.clear()  # noqa: SLF001
            cn.receive("dev1", [note("d")])
            time.sleep(0.2)
            self.assertEqual(len(shown), 1)                                 # locked: no toast


class RouteTests(Clean):
    def setUp(self):
        super().setUp()
        from starlette.testclient import TestClient

        import voice_call_server as server

        for patch in (mock.patch.object(app_devices, "FILE", self.root / "app-devices.json"),
                      mock.patch.object(server, "_sessions", server._SessionStore(self.root / "web-sessions.json")),
                      mock.patch.object(server, "pc_locked", return_value=False)):
            patch.start()
            self.addCleanup(patch.stop)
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
        self.auth = {"Authorization": "Bearer " + self.desk.post("/api/v1/session", json={"token": "t0ken"}).json()["session"]}

    def test_a_phone_needs_the_grant_to_send(self):
        refused = self.phone.post("/app/notifications", json={"posted": [note()]}, headers=self.headers)
        self.assertEqual(refused.status_code, 403)
        app_devices.update(self.device_id, grants=["notifications"])
        ok = self.phone.post("/app/notifications", json={"posted": [note()]}, headers=self.headers)
        self.assertEqual(ok.json()["stored"], 1)
        state.pause()
        self.addCleanup(state.resume)
        paused = self.phone.post("/app/notifications", json={"posted": [note("k2")]}, headers=self.headers)
        self.assertEqual((paused.json()["stored"], paused.json().get("paused")), (0, True))

    def test_only_this_pc_reads_them(self):
        app_devices.update(self.device_id, grants=["notifications", "assistant"])
        self.phone.post("/app/notifications", json={"posted": [note()]}, headers=self.headers)
        self.assertEqual(self.phone.get("/api/v1/connect/notifications", headers=self.headers).status_code, 403)
        listed = self.desk.get("/api/v1/connect/notifications", headers=self.auth).json()
        self.assertEqual((listed["devices"][0]["name"], listed["devices"][0]["items"][0]["title"]), ("Pixel", "Amma"))
        self.assertFalse(listed["toast"])
        live = self.phone.get("/live", headers=self.headers).text
        self.assertNotIn("Amma", live)                                      # never in the live status

    def test_dismiss_reaches_the_phone_quickly_even_without_the_assistant_grant(self):
        app_devices.update(self.device_id, grants=["notifications"])
        self.phone.post("/app/notifications", json={"posted": [note()]}, headers=self.headers)
        latest = self.phone.get("/app/events?since=-1", headers=self.headers).json()["latest"]
        threading.Timer(0.5, lambda: self.desk.post("/api/v1/connect/notifications", headers=self.auth,
                                                    json={"op": "dismiss", "device": self.device_id, "key": "k1"})).start()
        started = time.monotonic()
        feed = self.phone.get(f"/app/events?since={latest}", headers=self.headers).json()
        self.assertLess(time.monotonic() - started, 5)                     # woken, not the 25 s timeout
        self.assertEqual(feed["commands"], [{"type": "dismiss", "key": "k1"}])
        self.assertEqual((feed["events"], feed["approvals"]), ([], []))    # no Jarvis alerts without that grant

    def test_only_the_pc_manages_them(self):
        app_devices.update(self.device_id, grants=["notifications", "assistant"])
        refused = self.phone.post("/api/v1/connect/notifications", json={"op": "toast", "on": True}, headers=self.headers)
        self.assertIn(refused.status_code, (401, 403))
        ok = self.desk.post("/api/v1/connect/notifications", json={"op": "mute", "package": "com.whatsapp", "muted": True},
                            headers=self.auth)
        self.assertEqual(ok.json()["muted"], ["com.whatsapp"])


if __name__ == "__main__":
    unittest.main()
