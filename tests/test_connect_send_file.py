"""connect_send_file: the assistant offers a PC file to a paired phone (real files, broker, registry and routes; no phone)."""
import sys
import unittest

if sys.platform != "win32":
    raise unittest.SkipTest("Windows-only feature: not available on Linux yet (see docs/linux/LINUX_SUPPORT.md)")
from unittest import mock

from jarvis_core import (app_devices, broker, connect_continuity, connect_files, device_commands, runtime, state, taint,
                         tools_connect, tools_files)
from tests.test_connect_files import Base as FilesBase, junction


class SendFileTests(FilesBase):
    def setUp(self):
        super().setUp()
        for clear in (device_commands.clear, connect_continuity._outbox.clear):  # noqa: SLF001
            clear()
            self.addCleanup(clear)
        for patch in (mock.patch.object(app_devices, "FILE", self.root / "app-devices.json"),
                      mock.patch.object(tools_files, "WORKSPACE", self.data / "workspace"),
                      mock.patch.object(tools_files, "known_folder", return_value=self.shared)):
            patch.start()
            self.addCleanup(patch.stop)
        self.key = app_devices.register("Pixel")
        self.device = app_devices.devices()[0]["id"]
        app_devices.update(self.device, grants=["continuity"])
        self.report = self.shared / "docs" / "report.pdf"
        self.report.write_bytes(b"%PDF-1.4 test")
        self.asked = []

    def broker(self, answer=True, channel="dashboard", **more):
        return broker.Broker(tools_connect.TOOLS, channel, confirmer=lambda text: self.asked.append(text) or answer, **more)

    def allowed(self, guard, path, device=None):
        return guard.before_tool_call("connect_send_file", {"device": device or self.device, "path": str(path)})

    def nothing_offered(self):
        self.assertEqual(connect_continuity._outbox, {})  # noqa: SLF001
        self.assertFalse(device_commands.has(self.device))

    def test_the_approved_file_reaches_the_phones_feed_and_downloads(self):
        from starlette.testclient import TestClient

        import voice_call_server as server

        guard = self.broker()
        self.assertTrue(self.allowed(guard, "documents/docs/report.pdf"), guard.last_denial)
        for shown in (str(connect_files.canon(self.report)), "Pixel", self.device, "13 bytes"):
            self.assertIn(shown, self.asked[0])
        self.nothing_offered()  # asking makes no download address: only the approved call does
        result = tools_connect.send_file(self.device, "documents/docs/report.pdf")
        self.assertEqual((result["name"], result["size"], result["expires_in_minutes"]), ("report.pdf", 13, 10))
        self.assertIn("not received yet", result["note"])
        self.assertNotIn("outbox", repr(result))  # the address is a permission: the model never sees it
        with mock.patch.object(server, "_sessions", server._SessionStore(self.root / "web-sessions.json")):  # noqa: SLF001
            phone = TestClient(server.build_app(), base_url="https://jarvis-pc.example.ts.net")
            command, = phone.get("/app/events?since=0", headers={"X-Jarvis-Device": self.key}).json()["commands"]
            self.assertEqual((command["type"], command["name"], command["size"]), ("file", "report.pdf", 13))
            self.assertEqual(phone.get(command["url"]).content, b"%PDF-1.4 test")
            app_devices.update(self.device, grants=[])
            self.assertEqual(phone.get(command["url"]).status_code, 403)  # permission removed: the address stops

    def test_private_and_outside_files_are_refused_without_asking(self):
        appdata = self.home / "AppData"
        appdata.mkdir()
        (self.data / "workspace").mkdir(exist_ok=True)
        (self.shared / ".ssh").mkdir()
        outside = self.root / "outside"
        outside.mkdir()
        junction(self.shared / "jump", outside)
        state.save_settings({"approved_roots": [str(self.home), str(self.data)]})  # even inside approved folders
        cases = {"app data": appdata / "x.txt", "dot-folder": self.shared / ".ssh" / "id", "dot-file": self.shared / ".env",
                 "own data": self.data / "local-hud-token", "workspace": self.data / "workspace" / "x.txt",
                 "protected": self.home / "Protected" / "x.txt", "outside": outside / "x.txt",
                 "junction": self.shared / "jump" / "x.txt"}
        for path in cases.values():
            path.write_text("secret", encoding="utf-8")
        cases |= {"folder": self.shared / "docs", "missing": self.shared / "none.txt", "network": r"\\server\share\x.txt",
                  "parent": str(self.shared / "docs") + r"\..\docs\report.pdf"}
        for label, path in cases.items():
            with self.subTest(label):
                self.assertFalse(self.allowed(self.broker(), path))
                with self.assertRaises((PermissionError, ValueError, FileNotFoundError)):
                    tools_connect.send_file(self.device, str(path))  # the handler checks again by itself
        self.assertEqual(self.asked, [])
        self.nothing_offered()

    def test_only_a_paired_phone_with_the_grant(self):
        self.assertFalse(self.allowed(self.broker(), self.report, "nope"))
        app_devices.update(self.device, grants=[])
        self.assertFalse(self.allowed(self.broker(), self.report))
        with self.assertRaises(PermissionError):
            tools_connect.send_file(self.device, str(self.report))
        app_devices.update(self.device, grants=["continuity"])  # so only the device type refuses it
        with mock.patch.object(app_devices, "info", return_value={"id": self.device, "type": "tablet", "name": "Tab"}):
            self.assertFalse(self.allowed(self.broker(), self.report))
        self.assertEqual(self.asked, [])
        self.nothing_offered()

    def test_every_file_is_asked_about_whatever_was_pre_approved(self):
        standing = self.broker(answer=False, grants=list(state.GRANTABLE))
        self.assertFalse(self.allowed(standing, self.report))
        self.assertEqual(len(self.asked), 1)
        for channel in ("voice", "unattended", "mcp"):  # nobody there can approve
            with self.subTest(channel):
                self.assertFalse(self.allowed(self.broker(channel=channel, grants=list(state.GRANTABLE)), self.report))
        self.assertFalse(self.allowed(self.broker(mode="safe"), self.report))
        self.assertEqual(len(self.asked), 1)
        self.nothing_offered()

    def test_after_untrusted_content_the_question_says_why(self):
        args = {"device": self.device, "path": str(self.report)}
        why = taint.needs_approval("connect_send_file", args, f"send {self.report} to Pixel", {"read_webpage"})
        self.assertIn("report.pdf", why)
        self.assertIsNone(taint.needs_approval("connect_send_file", args, "", set()))

    def offered(self, prompt, tool_index):
        state.save_settings({"tool_index": tool_index})
        with mock.patch.object(runtime, "make_engine", return_value=mock.Mock()):
            return set(runtime.build(prompt, runtime.MODELS[0], "json")[2].tools)

    def test_a_plain_request_offers_the_tool_with_either_router(self):
        for tool_index in (False, True):  # False is the default
            for prompt in ("send report.pdf from my downloads to my phone", "Send the budget file to my phone",
                           "find my resume in documents and send it to my phone",
                           "send the pdf in downloads to my android phone"):
                with self.subTest(prompt, tool_index=tool_index):
                    names = self.offered(prompt, tool_index)
                    self.assertLessEqual({"connect_phones", "connect_send_file", "search_files"}, names)
                    self.assertLessEqual(len(names), runtime.MAX_TOOLS + 2)     # one extra place, plus jarvis_status
        self.assertNotIn("connect_send_file", runtime.CLOUD_SAFE_TOOLS)

    def test_other_phone_requests_keep_the_tools_they_had(self):
        for prompt, needed in (("next song on my phone", "connect_media"), ("ring my phone", "connect_ring"),
                               ("send this link to my phone https://example.com", "connect_send_link"),
                               ("find a file in downloads, play music and ring my phone", "connect_ring"),
                               ("read notes.txt and send it to my phone, volume 20", "read_document"),
                               ("copy report.pdf to my phone and play music on the phone", "android_launch_app")):
            with self.subTest(prompt):
                self.assertIn(needed, self.offered(prompt, False))


if __name__ == "__main__":
    unittest.main()
