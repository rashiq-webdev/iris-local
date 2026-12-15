"""Jarvis Connect C7: the clipboard between the phone and the PC. A fake Windows clipboard stands in for the real
one, so running the tests never touches the owner's clipboard."""
import sys as _sys
import unittest as _unittest

if _sys.platform != "win32":
    raise _unittest.SkipTest("Windows-only feature: not available on Linux yet (see docs/linux/LINUX_SUPPORT.md)")
import json
from pathlib import Path
import struct
import sys
import threading
import time
import unittest
from unittest import mock

PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT))

from jarvis_core import app_devices, connect_clipboard as cc, state  # noqa: E402
from tests.test_core import IsolatedState  # noqa: E402

LOCAL = ("127.0.0.1", 50123)


class FakeClipboard:
    """Just enough of pywin32's win32clipboard."""

    def __init__(self):
        self.data, self.formats, self.seq, self.open = {}, {}, 1, False

    def OpenClipboard(self):  # noqa: N802
        self.open = True

    def CloseClipboard(self):  # noqa: N802
        self.open = False

    def EmptyClipboard(self):  # noqa: N802
        self.data = {}
        self.seq += 1

    def RegisterClipboardFormat(self, name):  # noqa: N802
        return self.formats.setdefault(name, 0xC000 + len(self.formats))

    def IsClipboardFormatAvailable(self, fmt):  # noqa: N802
        return fmt in self.data

    def GetClipboardData(self, fmt):  # noqa: N802
        return self.data[fmt]

    def SetClipboardData(self, fmt, value):  # noqa: N802
        self.data[fmt] = value
        self.seq += 1

    def GetClipboardSequenceNumber(self):  # noqa: N802
        return self.seq

    def copy(self, text, private=False):
        """Something copied on the PC (by a person, or a password manager when private)."""
        self.EmptyClipboard()
        self.SetClipboardData(13, text)
        if private:
            self.SetClipboardData(self.RegisterClipboardFormat("ExcludeClipboardContentFromMonitorProcessing"), b"")


class Base(IsolatedState):
    def setUp(self):
        super().setUp()
        self.clip = FakeClipboard()
        # Swap only this one module (patch.dict would also drop modules imported meanwhile, like numpy).
        saved = sys.modules.get("win32clipboard")
        sys.modules["win32clipboard"] = self.clip
        self.addCleanup(lambda: sys.modules.__setitem__("win32clipboard", saved) if saved else sys.modules.pop("win32clipboard", None))
        cc.clear()
        self.addCleanup(cc.clear)


class FilterTests(unittest.TestCase):
    def test_what_is_held_back(self):
        held = ["Tr0ub4dor&3", "482913", "4111 1111 1111 1111", "https://example.com/reset?token=abc123",
                "https://accounts.example.com/login#code=xyz", "deploy-key-ABC12!"]
        passes = ["hello world", "4111 1111 1111 1112", "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
                  r"C:\Users\me\Report_2026.docx", "meeting at 10:30", "https://example.com/login", ""]
        for text in held:
            self.assertTrue(cc.sensitive(text), text)
        for text in passes:
            self.assertEqual(cc.sensitive(text), "", text)


class ClipboardTests(Base):
    def test_reading_the_pc(self):
        self.clip.copy("see you at 7")
        self.assertEqual(cc.read_pc(), {"text": "see you at 7"})
        self.clip.copy("hunter2!!Secret", private=True)                    # a password manager's copy
        self.assertIn("password manager", cc.read_pc()["held"])
        self.clip.copy("plain text")
        self.clip.SetClipboardData(self.clip.RegisterClipboardFormat("CanIncludeInClipboardHistory"), struct.pack("<I", 0))
        self.assertIn("password manager", cc.read_pc()["held"])
        self.clip.copy("x" * (cc.TEXT_MAX + 1))
        self.assertIn("longer", cc.read_pc()["held"])
        self.clip.copy("Tr0ub4dor&3")
        self.assertEqual(cc.read_pc(), {"held": "looks like a password"})
        self.clip.EmptyClipboard()
        self.clip.SetClipboardData(15, ("C:\\a.txt",))                     # copied files
        self.assertIn("Files", cc.read_pc()["held"])
        self.assertFalse(self.clip.open)                                    # never left open

    def test_a_phone_copy_stays_out_of_windows_history_and_doesnt_bounce(self):
        cc.write_pc("from the phone")
        f = self.clip.formats
        self.assertEqual(self.clip.data[13], "from the phone")
        self.assertEqual(self.clip.data[f["CanIncludeInClipboardHistory"]], struct.pack("<I", 0))
        self.assertEqual(self.clip.data[f["CanUploadToCloudClipboard"]], struct.pack("<I", 0))
        # Never empty: Windows refuses a zero-length value (error 158), which failed every send (2026-12-02).
        self.assertTrue(self.clip.data[f["ExcludeClipboardContentFromMonitorProcessing"]])
        self.assertEqual(cc._own["sequence"], self.clip.seq)  # noqa: SLF001 - the watcher skips this change

    def test_auto_send_is_latest_only_fresh_and_allowed(self):
        # Never the real watcher: its thread outlived the test and polled the real PC clipboard (2026-11-28).
        watch = mock.patch.object(cc, "start_watch")
        watch.start()
        self.addCleanup(watch.stop)
        with mock.patch.object(app_devices, "allowed", return_value=True), mock.patch.object(app_devices, "wake"):
            cc.set_auto("dev1", True)
            cc.offer("first", now=time.time() - 5)
            cc.offer("second")
            self.assertEqual(cc.take_pending("dev1"), [{"type": "clipboard", "text": "second"}])
            self.assertEqual(cc.take_pending("dev1"), [])                    # taken once
            cc.offer("old", now=time.time() - cc.PENDING_SECONDS - 1)
            self.assertEqual(cc.take_pending("dev1"), [])                    # stale: never delivered
            cc.offer("fresh")
            cc.set_auto("dev1", False)
            self.assertEqual(cc.take_pending("dev1"), [])                    # switched off: dropped
        with mock.patch.object(app_devices, "allowed", return_value=False), mock.patch.object(app_devices, "wake"):
            cc.set_auto("dev1", True)
            cc.offer("not for you")
            self.assertEqual(cc.take_pending("dev1"), [])                    # grant gone at delivery


class RouteTests(Base):
    def setUp(self):
        super().setUp()
        from starlette.testclient import TestClient

        import voice_call_server as server

        for patch in (mock.patch.object(app_devices, "FILE", self.root / "app-devices.json"),
                      mock.patch.object(server, "_sessions", server._SessionStore(self.root / "web-sessions.json")),
                      mock.patch.object(server, "pc_locked", return_value=False),
                      mock.patch.object(cc, "start_watch")):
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

    def test_a_windows_clipboard_error_is_a_clear_refusal_not_a_crash(self):
        # pywin32 raises its own error type (not OSError): it crashed the route with a 500, which the phone showed as
        # "Couldn't reach the PC" (2026-12-02).
        class Pywin32Error(Exception):
            strerror = "The segment is already unlocked."

        app_devices.update(self.device_id, grants=["clipboard"])
        with mock.patch.object(cc, "write_pc", side_effect=Pywin32Error(158)):
            reply = self.phone.post("/api/v1/connect/clipboard/pc", json={"text": "x"}, headers=self.headers)
        self.assertEqual(reply.status_code, 409)
        self.assertIn("segment is already unlocked", reply.json()["error"])

    def test_reading_and_writing_follow_the_grant_and_the_pc_state(self):
        self.clip.copy("hello from the PC")
        self.assertEqual(self.phone.get("/api/v1/connect/clipboard/pc", headers=self.headers).status_code, 403)
        self.assertEqual(self.phone.post("/api/v1/connect/clipboard/pc", json={"text": "x"}, headers=self.headers).status_code, 403)
        app_devices.update(self.device_id, grants=["clipboard"])
        self.assertEqual(self.phone.get("/api/v1/connect/clipboard/pc", headers=self.headers).json(), {"text": "hello from the PC"})
        self.assertEqual(self.phone.post("/api/v1/connect/clipboard/pc", json={"text": "from phone"}, headers=self.headers).status_code, 200)
        self.assertEqual(self.clip.data[13], "from phone")
        with mock.patch.object(self.server, "pc_locked", return_value=True):
            self.assertEqual(self.phone.get("/api/v1/connect/clipboard/pc", headers=self.headers).status_code, 423)
        from jarvis_core import sessions

        with mock.patch.object(sessions, "delegate", return_value=True):
            self.assertEqual(self.phone.get("/api/v1/connect/clipboard/pc", headers=self.headers).status_code, 409)
        state.pause()
        self.addCleanup(state.resume)
        self.assertEqual(self.phone.get("/api/v1/connect/clipboard/pc", headers=self.headers).status_code, 409)

    def test_a_pin_session_gets_nothing_and_content_never_reaches_the_audit(self):
        self.server._sessions.add("pin-session", time.time() + 600)
        self.phone.cookies.set("jarvis_call", "pin-session")
        self.assertEqual(self.phone.get("/api/v1/connect/clipboard/pc").status_code, 403)
        self.phone.cookies.clear()
        app_devices.update(self.device_id, grants=["clipboard"])
        lines = []
        with mock.patch.object(state, "audit", side_effect=lambda *a, **k: lines.append(json.dumps(a))):
            self.clip.copy("very private words")
            self.phone.get("/api/v1/connect/clipboard/pc", headers=self.headers)
            self.phone.post("/api/v1/connect/clipboard/pc", json={"text": "secret plans"}, headers=self.headers)
        self.assertFalse(any("private words" in line or "secret plans" in line for line in lines))

    def test_auto_send_needs_the_grant_and_is_set_only_at_the_pc(self):
        refused = self.desk.post("/api/v1/connect/clipboard", json={"device": self.device_id, "on": True}, headers=self.auth)
        self.assertEqual(refused.status_code, 409)                          # no clipboard grant yet
        app_devices.update(self.device_id, grants=["clipboard"])
        self.assertIn(self.phone.post("/api/v1/connect/clipboard", json={"device": self.device_id, "on": True},
                                      headers=self.headers).status_code, (401, 403))
        ok = self.desk.post("/api/v1/connect/clipboard", json={"device": self.device_id, "on": True}, headers=self.auth)
        self.assertEqual(ok.json()["auto"], [self.device_id])
        self.assertEqual(self.phone.get("/api/v1/connect/clipboard", headers=self.headers).status_code, 403)

    def test_a_pc_copy_reaches_a_clipboard_only_phone_quickly(self):
        app_devices.update(self.device_id, grants=["clipboard"])
        self.desk.post("/api/v1/connect/clipboard", json={"device": self.device_id, "on": True}, headers=self.auth)
        latest = self.phone.get("/app/events?since=-1", headers=self.headers).json()["latest"]
        threading.Timer(0.5, lambda: cc.offer("a link https://example.com/doc")).start()
        started = time.monotonic()
        feed = self.phone.get(f"/app/events?since={latest}", headers=self.headers).json()
        self.assertLess(time.monotonic() - started, 5)
        self.assertEqual(feed["commands"], [{"type": "clipboard", "text": "a link https://example.com/doc"}])
        self.assertEqual(feed["events"], [])


if __name__ == "__main__":
    unittest.main()
