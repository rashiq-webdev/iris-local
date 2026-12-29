"""Iris Connect C9: continuity (links, text, files, ringing and media between the phone and the PC; battery)."""
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import unittest
from unittest import mock

PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT))

from jarvis_core import app_devices, connect_continuity as cc, device_commands, state, tools_files  # noqa: E402
from tests.test_core import IsolatedState  # noqa: E402

LOCAL = ("127.0.0.1", 50123)


def opener():
    """What opens a link on this system, replaced: no test opens a browser."""
    if sys.platform.startswith("linux"):
        from jarvis_core import linux_system

        return mock.patch.object(linux_system, "open_link")
    return mock.patch.object(cc.os, "startfile", create=True)


class UrlTests(unittest.TestCase):
    def test_only_plain_web_links_open_on_the_pc(self):
        public_dns = [(2, 1, 6, "", ("93.184.215.14", 0))]
        with mock.patch.object(cc.socket, "getaddrinfo", return_value=public_dns), \
                mock.patch.object(cc.time, "sleep"):
            self.assertEqual(cc.check_url("https://Example.com/a?b=1#c")[0], "https://example.com/a?b=1#c")
            self.assertEqual(cc.check_url("https://cdn.example.com/x")[1], "cdn.example.com")
        self.assertEqual(cc.check_url("http://[2606:4700::1111]:80/x")[0], "http://[2606:4700::1111]:80/x")
        self.assertEqual(cc.check_url("https://[2606:4700::1111]:443/x")[0], "https://[2606:4700::1111]:443/x")
        refused = ["javascript:alert(1)", "file:///C:/Windows", "ftp://x.com", "https://user:pw@example.com",
                   "https://example.com/\x07", "http://localhost:8765/", "http://127.0.0.1:8765/", "http://[::1]/",
                   "https://iris-pc.tailnet-0000.ts.net/", "http://100.101.102.103/", "http://169.254.1.1/",
                   "https://" + "a" * 3000 + ".com", "", "notaurl",
                   "http://2130706433:8765/", "http://127.1/", "http://0x7f.0.0.1/", "http://017700000001/",
                   "http://[::ffff:127.0.0.1]/", "https://[2606:4700::1111]:8080/x"]
        for url in refused:
            with self.assertRaises(ValueError, msg=url):
                cc.check_url(url)
        import socket

        with self.assertRaises(ValueError):
            cc.check_url(f"http://{socket.gethostname()}/")                          # this PC by name

    def test_a_public_name_that_points_at_this_pc_is_refused(self):
        answers = {"localtest.me": "127.0.0.1", "evil.example": "::ffff:127.0.0.1", "tail.example": "100.101.102.103",
                   "router.example": "192.168.1.1", "news.example": "93.184.215.14"}

        def fake_dns(host, *args, **kwargs):
            if host not in answers:
                import socket

                raise socket.gaierror("not found")
            return [(2, 1, 6, "", (answers[host], 0))]

        with mock.patch.object(cc.socket, "getaddrinfo", side_effect=fake_dns), \
                mock.patch.object(cc.time, "sleep"):
            for host in ("localtest.me", "evil.example", "tail.example", "nowhere.example"):
                with self.assertRaises(ValueError, msg=host):
                    cc.check_url(f"https://{host}/")
            self.assertEqual(cc.check_url("https://news.example/a")[1], "news.example")

    def test_both_dns_answers_must_be_public_and_have_matching_address_families(self):
        public = [(2, 1, 6, "", ("93.184.215.14", 0))]
        private = [(2, 1, 6, "", ("127.0.0.1", 0))]   # rebinding to this PC
        ipv6 = [(cc.socket.AF_INET6, 1, 6, "", ("2606:4700::1111", 0, 0, 0))]
        rotated_public = [(2, 1, 6, "", ("1.1.1.1", 0))]
        url = "https://news.example/a"
        for second, allowed in ((private, False), (ipv6, False), ([], False),
                                (public, True), (rotated_public, True)):
            with self.subTest(second=second), \
                    mock.patch.object(cc.socket, "getaddrinfo", side_effect=[public, second]) as resolve, \
                    mock.patch.object(cc.time, "sleep"):
                if allowed:
                    self.assertEqual(cc.check_url(url), (url, "news.example"))
                else:
                    with self.assertRaises(ValueError):
                        cc.check_url(url)
                self.assertEqual(resolve.call_args_list, [mock.call("news.example", None)] * 2)

    def test_local_suffixes_are_refused_before_resolution(self):
        with mock.patch.object(cc, "_own_names", return_value={"localhost"}), \
                mock.patch.object(cc.socket, "getaddrinfo") as resolve:
            for suffix in ("local", "internal", "lan", "home", "arpa", "localhost"):
                with self.assertRaises(ValueError, msg=suffix):
                    cc.check_url(f"https://printer.{suffix.upper()}./")
        resolve.assert_not_called()

    def test_opening_is_rate_limited_and_never_through_a_shell(self):
        cc._opened.clear()  # noqa: SLF001
        public_dns = [(2, 1, 6, "", ("93.184.215.14", 0))]
        with opener() as start, \
                mock.patch.object(cc.socket, "getaddrinfo", return_value=public_dns), \
                mock.patch.object(cc.time, "sleep"):
            for _ in range(cc.OPEN_PER_MINUTE):
                cc.open_on_pc("https://example.com/")
            with self.assertRaises(ValueError):
                cc.open_on_pc("https://example.com/")
        start.assert_called_with("https://example.com/")
        cc._opened.clear()  # noqa: SLF001

    def test_media_keys_are_a_fixed_set(self):
        import ctypes

        with mock.patch.object(ctypes, "windll", create=True) as windll:  # absent on Linux
            cc.press_media("play_pause")
        key = windll.user32.keybd_event
        self.assertEqual(key.call_args_list[0][0][0], 0xB3)
        with self.assertRaises(ValueError):
            cc.press_media("shutdown")


class Base(IsolatedState):
    def setUp(self):
        super().setUp()
        device_commands.clear()
        self.addCleanup(device_commands.clear)
        cc._battery.clear()  # noqa: SLF001
        cc._outbox.clear()  # noqa: SLF001
        for patch in (mock.patch.object(app_devices, "FILE", self.root / "app-devices.json"),
                      mock.patch.object(tools_files, "protected_dirs", return_value=[self.root / "Protected"])):
            patch.start()
            self.addCleanup(patch.stop)


class CommandTests(Base):
    def test_commands_expire_and_need_their_grant_at_delivery(self):
        key = app_devices.register("Pixel")
        device = app_devices.devices()[0]["id"]
        app_devices.update(device, grants=["continuity"])
        device_commands.queue(device, "ring")
        device_commands.queue(device, "link", url="https://example.com/")
        self.assertEqual([c["type"] for c in device_commands.take(device, now=time.time() + 120)], ["link"])  # ring expired
        device_commands.queue(device, "ring")
        app_devices.update(device, grants=[])
        self.assertEqual(device_commands.take(device), [])                         # the grant went away
        with self.assertRaises(ValueError):
            device_commands.queue(device, "format_phone")
        self.assertTrue(key)


class OutboxTests(Base):
    def test_files_follow_the_path_rules(self):
        (self.root / "Protected").mkdir()
        (self.root / "Protected" / "secret.txt").write_text("x", encoding="utf-8")
        state.ROOT.mkdir(parents=True, exist_ok=True)
        (state.ROOT / "local-hud-token").write_text("t", encoding="utf-8")
        for bad in (self.root / "Protected" / "secret.txt", state.ROOT / "local-hud-token", self.root / "missing.txt"):
            with self.assertRaises((PermissionError, FileNotFoundError), msg=str(bad)):
                cc.outbox_add("dev1", str(bad))
        import tempfile

        outside = Path(tempfile.mkdtemp(prefix="iris-outbox-"))  # not under Iris's (test) data folder
        self.addCleanup(lambda: __import__("shutil").rmtree(outside, ignore_errors=True))
        real = outside / "Docs"
        real.mkdir()
        (real / "report.pdf").write_bytes(b"%PDF-1.4 test")
        if sys.platform == "win32":
            subprocess.run(["cmd", "/c", "mklink", "/J", str(outside / "jump"), str(real)], check=True, capture_output=True,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        else:  # a symbolic link is the Linux way to redirect a path
            os.symlink(real, outside / "jump", target_is_directory=True)
        with self.assertRaises(PermissionError):
            cc.outbox_add("dev1", str(outside / "jump" / "report.pdf"))
        sent = cc.outbox_add("dev1", str(real / "report.pdf"))
        self.assertEqual((sent["name"], sent["size"]), ("report.pdf", 13))
        self.assertEqual(cc.outbox_get(sent["token"])["device"], "dev1")
        self.assertIsNone(cc.outbox_get(sent["token"], now=time.time() + cc.OUTBOX_SECONDS + 1))


class BatteryTests(Base):
    def test_one_toast_per_drop_then_re_armed(self):
        shown = []
        fake = type(sys)("notify")
        fake.toast = lambda title, body: shown.append(title)
        saved = sys.modules.get("notify")
        sys.modules["notify"] = fake
        self.addCleanup(lambda: sys.modules.__setitem__("notify", saved) if saved else sys.modules.pop("notify", None))
        self.assertTrue(cc.battery_check("d", "Pixel", {"battery": 19, "charging": False}))
        self.assertFalse(cc.battery_check("d", "Pixel", {"battery": 15, "charging": False}))   # not again
        self.assertFalse(cc.battery_check("d", "Pixel", {"battery": 25, "charging": False}))   # not re-armed yet
        cc.battery_check("d", "Pixel", {"battery": 40, "charging": False})                     # re-armed
        self.assertTrue(cc.battery_check("d", "Pixel", {"battery": 18, "charging": False}))
        self.assertFalse(cc.battery_check("d", "Pixel", {"battery": 10, "charging": True}))    # charging: no alert
        time.sleep(0.2)
        self.assertEqual(len(shown), 2)


class RouteTests(Base):
    def setUp(self):
        super().setUp()
        from tests.web_client import TestClient

        import voice_call_server as server

        for patch in (mock.patch.object(server, "_sessions", server._SessionStore(self.root / "web-sessions.json")),
                      mock.patch.object(server, "pc_locked", return_value=False)):
            patch.start()
            self.addCleanup(patch.stop)
        cc._opened.clear()  # noqa: SLF001
        self.server = server
        self.key = app_devices.register("Pixel")
        self.device = app_devices.devices()[0]["id"]
        self.phone = TestClient(server.build_app(), base_url="https://iris-pc.example.ts.net")
        self.headers = {"X-Jarvis-Device": self.key}
        token_file = self.root / "local-hud-token"
        token_file.write_text("t0ken", encoding="utf-8")
        patch = mock.patch.object(server, "LOCAL_TOKEN", token_file)
        patch.start()
        self.addCleanup(patch.stop)
        self.desk = TestClient(server.build_app(), client=LOCAL)
        self.auth = {"Authorization": "Bearer " + self.desk.post("/api/v1/session", json={"token": "t0ken"}).json()["session"]}

    def test_sending_to_the_phone_and_the_file_download(self):
        refused = self.desk.post("/api/v1/connect/continuity/send", json={"device": self.device, "kind": "ring"}, headers=self.auth)
        self.assertEqual(refused.status_code, 409)                                  # no continuity grant yet
        app_devices.update(self.device, grants=["continuity"])
        self.assertIn(self.phone.post("/api/v1/connect/continuity/send", json={"device": self.device, "kind": "ring"},
                                      headers=self.headers).status_code, (401, 403))  # only the PC sends
        import tempfile

        outside = Path(tempfile.mkdtemp(prefix="iris-outbox-"))
        self.addCleanup(lambda: __import__("shutil").rmtree(outside, ignore_errors=True))
        (outside / "notes.txt").write_text("from the PC", encoding="utf-8")
        for body in ({"kind": "link", "url": "https://example.com/x"}, {"kind": "text", "text": "hello"},
                     {"kind": "file", "path": str(outside / "notes.txt")}, {"kind": "ring"}):
            ok = self.desk.post("/api/v1/connect/continuity/send", json={"device": self.device, **body}, headers=self.auth)
            self.assertEqual(ok.status_code, 200, ok.text)
        feed = self.phone.get("/app/events?since=0", headers=self.headers).json()
        kinds = [c["type"] for c in feed["commands"]]
        self.assertEqual(kinds, ["link", "text", "file", "ring"])
        file_command = feed["commands"][2]
        got = self.phone.get(file_command["url"])                                   # the token is the permission
        self.assertEqual((got.status_code, got.content), (200, b"from the PC"))
        self.assertIn("notes.txt", got.headers["content-disposition"])
        self.assertEqual(self.phone.get("/app/outbox/not-a-token").status_code, 404)

    def test_the_phone_opens_links_and_presses_media_keys_on_the_pc(self):
        url = "https://example.com/private/path?q=secret"
        self.assertEqual(self.phone.post("/api/v1/connect/continuity/pc", json={"kind": "open_link", "url": url},
                                         headers=self.headers).status_code, 403)
        app_devices.update(self.device, grants=["continuity"])
        lines = []
        public_dns = [(2, 1, 6, "", ("93.184.215.14", 0))]
        with opener() as start, \
                mock.patch.object(cc.socket, "getaddrinfo", return_value=public_dns), \
                mock.patch.object(cc.time, "sleep"), \
                mock.patch.object(state, "audit", side_effect=lambda *a, **k: lines.append(json.dumps(a))):
            ok = self.phone.post("/api/v1/connect/continuity/pc", json={"kind": "open_link", "url": url}, headers=self.headers)
            self.assertEqual(ok.status_code, 200, ok.text)
            bad = self.phone.post("/api/v1/connect/continuity/pc", json={"kind": "open_link", "url": "http://localhost:8765/"},
                                  headers=self.headers)
            self.assertEqual(bad.status_code, 400)
        start.assert_called_once()
        self.assertFalse(any("private/path" in line or "secret" in line for line in lines))   # host only
        state.save_settings({"mode": "safe"})
        safe = self.phone.post("/api/v1/connect/continuity/pc", json={"kind": "media", "action": "play_pause"}, headers=self.headers)
        self.assertGreaterEqual(safe.status_code, 400)                              # safe mode: no driving the PC
        state.save_settings({"mode": "assistant"})
        with mock.patch.object(self.server, "pc_locked", return_value=True):
            locked = self.phone.post("/api/v1/connect/continuity/pc", json={"kind": "media", "action": "play_pause"},
                                     headers=self.headers)
        self.assertEqual(locked.status_code, 423)


if __name__ == "__main__":
    unittest.main()


class HomeNetworkLinksTests(unittest.TestCase):
    """The home network stays reachable from the phone on purpose (router page, printer); this PC and the tailnet don't."""

    def test_home_network_addresses_and_names_still_open(self):
        self.assertEqual(cc.check_url("http://192.168.1.1/")[1], "192.168.1.1")
        home = [(2, 1, 6, "", ("192.168.1.1", 0))]
        with mock.patch.object(cc.socket, "getaddrinfo", return_value=home), mock.patch.object(cc.time, "sleep"):
            self.assertEqual(cc.check_url("http://router.example/")[1], "router.example")

