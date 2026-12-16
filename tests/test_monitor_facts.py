"""Which display a window is on (additive keys for active_window and screen_elements)."""
import sys
import unittest
from unittest import mock

from jarvis_core import monitor_facts


class BuildTests(unittest.TestCase):
    def test_build(self):
        facts = monitor_facts.build("\\\\.\\DISPLAY2", -1920, 0, 0, 1080, 0, 2, "DELL U2415")["display"]
        self.assertEqual(facts, {"number": 2, "of": 2, "primary": False, "width": 1920, "height": 1080,
                                 "x": -1920, "y": 0, "name": "DELL U2415"})

    def test_primary_and_no_name(self):
        facts = monitor_facts.build("\\\\.\\DISPLAY1", 0, 0, 2560, 1440, 1, 1)["display"]
        self.assertTrue(facts["primary"])
        self.assertNotIn("name", facts)

    def test_unknown_device_number(self):
        self.assertIsNone(monitor_facts.number_from_gdi("weird"))

    def test_failure_is_empty(self):
        with mock.patch.object(monitor_facts._user32, "MonitorFromWindow", side_effect=OSError):
            self.assertEqual(monitor_facts.facts_for_window(1), {})


@unittest.skipUnless(sys.platform == "win32", "Windows only")
class ToolKeysTests(unittest.TestCase):
    def test_active_window_adds_display_and_keeps_old_keys(self):
        from jarvis_core import tools_desktop as td

        extra = {"display": {"number": 1}}
        with mock.patch.object(td.user32, "GetForegroundWindow", return_value=5), \
                mock.patch.object(td, "describe", return_value={"window_id": 5, "title": "t", "process": "p.exe"}), \
                mock.patch.object(td.monitor_facts, "facts_for_window", return_value=extra):
            result = td.active_window()
        self.assertEqual(result["window_id"], 5)
        self.assertEqual(result["display"], {"number": 1})

    def test_live_window_has_display_if_available(self):
        from jarvis_core import tools_desktop as td

        result = td.active_window()
        if result.get("ok") is not False and "display" in result:
            self.assertIn("primary", result["display"])


if __name__ == "__main__":
    unittest.main()
