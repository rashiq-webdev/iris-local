import unittest
from unittest.mock import patch

from jarvis_core import app_devices, connect_continuity, device_commands, sessions, tools_connect
from jarvis_core.tooling import validate


class ConnectToolsTest(unittest.TestCase):
    def setUp(self):
        self.phone = {"id": "phone1", "type": "phone", "name": "Pixel", "online": False,
                      "status": {"battery": 0, "charging": False, "at": "last-report"}}
        self.info = self.enterContext(patch.object(app_devices, "info", return_value=self.phone))
        self.allowed = self.enterContext(patch.object(app_devices, "allowed", return_value=True))
        self.queue = self.enterContext(patch.object(device_commands, "queue"))
        self.check_url = self.enterContext(patch.object(connect_continuity, "check_url"))
        self.enterContext(patch.object(sessions, "delegate", return_value=False))
        self.tools = {tool.name: tool for tool in tools_connect.TOOLS}

    def invoke(self, name, **args):
        tool = self.tools[f"connect_{name}"]
        return tool.handler(**validate(tool, args))

    def test_lists_only_paired_phones_with_presence(self):
        online = {**self.phone, "id": "phone2", "name": "Other", "online": True}
        tablet = {**self.phone, "id": "tablet1", "type": "tablet"}
        with patch.object(app_devices, "devices", return_value=[self.phone, tablet, online]):
            self.assertEqual(self.invoke("phones"), {"phones": [
                {"id": "phone1", "name": "Pixel", "online": False},
                {"id": "phone2", "name": "Other", "online": True},
            ]})
        self.queue.assert_not_called()

    def test_battery_returns_last_report_and_preserves_zero(self):
        self.assertEqual(self.invoke("battery", device="phone1"), {
            "device": "phone1", "online": False, "battery": 0,
            "charging": False, "reported_at": "last-report",
        })
        self.phone["status"] = {}
        self.assertIsNone(self.invoke("battery", device="phone1")["battery"])
        self.queue.assert_not_called()

    def test_send_link_queues_checked_url_and_reports_queued_while_offline(self):
        self.check_url.return_value = ("https://example.com/path", "example.com")
        result = self.invoke("send_link", device="phone1", url="https://EXAMPLE.COM/path")
        self.check_url.assert_called_once_with("https://EXAMPLE.COM/path")
        self.allowed.assert_called_with("phone1", "continuity")
        self.queue.assert_called_once_with("phone1", "link", url="https://example.com/path")
        self.assertEqual(result, {"ok": True, "queued": True, "device": "phone1"})

    def test_rejected_link_is_never_queued(self):
        self.check_url.side_effect = ValueError("Blocked link")
        with self.assertRaisesRegex(ValueError, "Blocked link"):
            self.invoke("send_link", device="phone1", url="http://127.0.0.1/")
        self.queue.assert_not_called()

    def test_text_ring_and_media_use_connect_command_payloads(self):
        cases = [
            ("send_text", {"text": "Hello\nthere"}, "text", {"text": "Hello\nthere"}),
            ("ring", {"action": "start"}, "ring", {}),
            ("ring", {"action": "stop"}, "ring_stop", {}),
            *[("media", {"action": action}, "media", {"action": action})
              for action in ("play_pause", "next", "previous")],
        ]
        for name, args, kind, data in cases:
            with self.subTest(name=name, args=args):
                self.queue.reset_mock()
                self.allowed.reset_mock()
                self.invoke(name, device="phone1", **args)
                self.allowed.assert_called_once_with("phone1", "continuity")
                self.queue.assert_called_once_with("phone1", kind, **data)

    def test_refuses_missing_non_phone_and_ungranted_targets(self):
        for target, error in ((None, LookupError), ({**self.phone, "type": "pc"}, LookupError),
                              (self.phone, PermissionError)):
            with self.subTest(target=target):
                self.info.return_value = target
                self.allowed.return_value = False
                with self.assertRaises(error):
                    self.invoke("send_link", device="phone1", url="https://example.com/")
        self.check_url.assert_not_called()
        self.queue.assert_not_called()

    def test_broker_assessments_and_strict_schema(self):
        for name in ("phones", "battery"):
            self.assertEqual(self.tools[f"connect_{name}"].assess({"device": "phone1"}).risk, "routine")
        for name, args, grant in (
            ("send_link", {"url": "https://example.com/"}, "connect_send"),
            ("send_text", {"text": "Hello"}, "connect_send"),
            ("ring", {"action": "stop"}, "connect_ring"),
            ("media", {"action": "next"}, "connect_media"),
        ):
            with self.subTest(name=name):
                tool = self.tools[f"connect_{name}"]
                assessment = tool.assess(validate(tool, {"device": "phone1", **args}))
                self.assertEqual((assessment.risk, assessment.grant), ("consequential", grant))
                self.assertIn("phone1", assessment.summary)
                self.assertIn(next(iter(args.values())), assessment.summary.lower() if name == "ring" else assessment.summary)
        with self.assertRaises(ValueError):
            self.invoke("media", device="phone1", action="volume_up")
