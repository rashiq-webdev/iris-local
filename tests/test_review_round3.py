"""Regression tests for the round-3 adversarial review (lane S6)."""
from pathlib import Path
import sys
import unittest
from unittest import mock

PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT))

from jarvis_core import act_modes, state  # noqa: E402
from jarvis_core.broker import Broker  # noqa: E402
from jarvis_core.tooling import Assessment, ToolDef  # noqa: E402


class BackgroundRefusesRealPointerTools(unittest.TestCase):
    def test_pointer_click_and_pixel_click_need_drive(self):
        # Background mode (also what Drive falls back to without the one-time consent) never uses the real mouse.
        for name in ("pointer_click", "screen_point_click"):
            self.assertIn("needs Drive", act_modes.policy("background", name, {}, "consequential") or "", name)

    def test_background_broker_refuses_pointer_click(self):
        tool = ToolDef("pointer_click", "x", lambda action="click": {"ok": True},
                       {"action": {"type": "string", "enum": ["click"]}}, (),
                       lambda args: Assessment("consequential", "Click at the pointer", grant="desktop_input"))
        broker = Broker([tool], "dashboard", confirmer=lambda summary: True, mode="assistant", grants={"desktop_input"})
        with mock.patch.object(Broker, "_resolve_act", return_value=("background", "")):
            self.assertFalse(broker.before_tool_call("pointer_click", {}))


class McpKeepsLegacyDryRun(unittest.TestCase):
    def test_explicit_false_does_not_override_the_stored_dry_run_setting(self):
        settings = {**state.DEFAULTS, "dry_run": True}
        with mock.patch.object(state, "load_settings", return_value=settings):
            broker = Broker([], "mcp", dry_run=None)
            self.assertEqual(broker.act_mode, "dry_run")
            from jarvis_core import mcp_server

            self.assertIsNone(mcp_server.dry_flag(False))
            self.assertTrue(mcp_server.dry_flag(True))


class PointerClickStaysOnTheApprovedWindow(unittest.TestCase):
    def test_click_is_refused_when_the_pointer_moved_to_another_window_after_the_assessment(self):
        from jarvis_core import remote_screen, tools_desktop

        under = iter([(101, "notepad.exe", "Notes"), (202, "chrome.exe", "Bank")])  # assess, then execute
        clicks = []
        with mock.patch.object(tools_desktop, "_under_pointer", side_effect=lambda: next(under)), \
                mock.patch.object(remote_screen, "do_input", side_effect=lambda action: clicks.append(action)):
            tools_desktop.assess_pointer_click({"action": "click"})
            with self.assertRaises(LookupError):
                tools_desktop.pointer_click("click")
        self.assertEqual(clicks, [])

    def test_click_goes_ahead_when_the_window_is_unchanged(self):
        from jarvis_core import remote_screen, tools_desktop

        clicks = []
        with mock.patch.object(tools_desktop, "_under_pointer", return_value=(101, "notepad.exe", "Notes")), \
                mock.patch.object(remote_screen, "do_input", side_effect=lambda action: clicks.append(action)), \
                mock.patch.object(tools_desktop.time, "sleep"):
            tools_desktop.assess_pointer_click({"action": "double"})
            tools_desktop.pointer_click("double")
        self.assertEqual(clicks, ["double"])


class UpdateDownloadsDoNotFollowRedirectsOffTheAllowList(unittest.TestCase):
    def test_redirect_to_a_host_that_check_url_would_refuse_is_not_followed(self):
        import http.server
        import importlib.util
        import threading

        spec = importlib.util.spec_from_file_location("check_update_r3", PROJECT / "scripts" / "linux" / "check_update.py")
        cu = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cu)

        class Target(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b"from the redirect target")

            def log_message(self, *args):
                pass

        target = http.server.HTTPServer(("127.0.0.2", 0), Target)  # loopback, but not on check_url's list

        class Redirect(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(302)
                self.send_header("Location", f"http://127.0.0.2:{target.server_port}/x")
                self.end_headers()

            def log_message(self, *args):
                pass

        origin = http.server.HTTPServer(("127.0.0.1", 0), Redirect)
        for server in (target, origin):
            threading.Thread(target=server.serve_forever, daemon=True).start()
            self.addCleanup(server.server_close)
            self.addCleanup(server.shutdown)
        with self.assertRaises(cu.UpdateError):
            cu.fetch(f"http://127.0.0.1:{origin.server_port}/manifest.json", 1000)


if __name__ == "__main__":
    unittest.main()
