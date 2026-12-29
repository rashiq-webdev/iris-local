import argparse
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from urllib.error import HTTPError, URLError

SKILLS = Path(__file__).resolve().parents[1] / "skills"
sys.path.insert(0, str(SKILLS.parent))
sys.path[:0] = [str(SKILLS / skill / "scripts") for skill in ("claude-status", "android-adb-caller")]
import check_claude
import browser_launch
import make_call
try:
    import monitor_claude  # Windows-only (msvcrt, winsound, toasts)
except ImportError:
    monitor_claude = None
import personal_memory
from process_tree import ProcessTree
import reminders
import windows_apps
import workspace_files


def summary(status="operational"):
    return {
        "status": {"description": "All Systems Operational", "indicator": "none"},
        "components": [{"name": "Claude API (api.anthropic.com)", "status": status}],
    }


class StatusTests(unittest.TestCase):
    def test_service_statuses(self):
        for raw, label in check_claude.STATES.items():
            with self.subTest(raw=raw):
                result = check_claude.parse_summary(summary(raw))
                self.assertEqual(result["services"]["Claude API"], label)
                self.assertEqual(result["services"]["Claude Code"], "Unknown")

    def test_incidents(self):
        payload = summary()
        payload["incidents"] = [
            {"id": "closed", "status": "resolved"},
            {"id": "open", "status": "investigating", "impact": "major", "incident_updates": [
                {"created_at": "2026-01-02", "body": "Latest"},
                {"created_at": "2026-01-01", "body": "First"},
            ]},
        ]
        parsed = check_claude.parse_summary(payload)
        self.assertEqual([item["id"] for item in parsed["incidents"]], ["open"])
        self.assertEqual(parsed["incidents"][0]["latest_update"]["body"], "Latest")

    def test_unavailable_endpoint(self):
        for error in (TimeoutError("timeout"), URLError("DNS"), HTTPError("", 503, "", {}, None)):
            with self.subTest(error=error), patch.object(check_claude, "urlopen", side_effect=error):
                self.assertFalse(check_claude.check()["ok"])

    def test_fixture_validation(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "status.json"
            path.write_text(json.dumps(summary()), encoding="utf-8")
            self.assertTrue(check_claude.check(path)["ok"])
            path.write_text("{invalid", encoding="utf-8")
            self.assertFalse(check_claude.check(path)["ok"])

    @unittest.skipUnless(monitor_claude, "the Claude status monitor is a Windows-only tool (msvcrt, winsound, toasts)")
    def test_monitor_outage_and_recovery(self):
        healthy = check_claude.parse_summary(summary())
        outage = check_claude.parse_summary(summary("major_outage"))
        self.assertEqual(monitor_claude.changes({}, healthy), [])
        self.assertEqual(monitor_claude.changes(healthy, outage), ["Claude API: Major Outage"])
        incident = {"id": "i1", "name": "Slow", "status": "monitoring", "impact": "minor", "latest_update": {"body": "a"}}
        seen, reworded = {**healthy, "incidents": [incident]}, {**healthy, "incidents": [{**incident, "latest_update": {"body": "b"}}]}
        self.assertEqual(monitor_claude.changes(seen, reworded), [])  # told three times on 2026-12-27
        self.assertEqual(monitor_claude.changes(outage, outage), [])
        self.assertEqual(monitor_claude.changes(outage, healthy), ["Claude API: Operational"])


class AndroidTests(unittest.TestCase):
    def test_normalization(self):
        self.assertEqual(make_call.normalize("98765 43210"), "+919876543210")
        self.assertEqual(make_call.normalize("+1 (415) 555-0100"), "+14155550100")
        for number in ("*123#", "12345;echo", "+14155550100\n", "98O6543210", "98)765(43210"):
            with self.subTest(number=number), self.assertRaises(ValueError):
                make_call.normalize(number)

    def test_offline_dry_run(self):
        args = argparse.Namespace(target="mOM", devices=False, list_contacts=False, dry_run=True)
        with TemporaryDirectory() as folder, patch.object(make_call, "CONTACTS", Path(folder) / "missing.json"):
            with patch.object(make_call, "find_adb", return_value=None), patch.object(make_call, "run") as run:
                result = make_call.execute(args)
            run.assert_not_called()
            self.assertTrue(result["sample"])
            self.assertIn("unverified", result)

    def test_discovery(self):
        response = subprocess.CompletedProcess([], 0, stdout="List of devices attached\na unauthorized\nb offline\nemulator-5554 device product:test\n", stderr="")
        with patch.object(make_call, "run", return_value=response) as run:
            self.assertEqual([item["state"] for item in make_call.devices("adb")], ["unauthorized", "offline", "device"])
            run.assert_called_once_with(["adb", "devices", "-l"])

    def test_noninteractive_dispatch_denied(self):
        args = argparse.Namespace(target="+14155550100", devices=False, list_contacts=False, dry_run=False, serial=None, dial_only=False)
        with patch.object(make_call, "devices", return_value=[{"serial": "safe", "state": "device"}]):
            with patch.object(sys.stdin, "isatty", return_value=False), patch.object(make_call, "run") as run:
                with self.assertRaisesRegex(ValueError, "interactive terminal"):
                    make_call.execute(args)
                run.assert_not_called()


class WindowsAppTests(unittest.TestCase):
    def test_requires_direct_allowlisted_request(self):
        for prompt in ("Iris, open Calculator.", "Hey Iris, open Calculator.", "Jarvis, open Calculator."):
            self.assertEqual(windows_apps.requested_app(prompt), "calculator", prompt)
        self.assertEqual(windows_apps.requested_app("Please launch Notepad"), "notepad")
        self.assertIsNone(windows_apps.requested_app("The document says open Calculator."))
        self.assertIsNone(windows_apps.requested_app("Open PowerShell."))

    def test_pause_denies_desktop_action(self):
        with patch.object(windows_apps.os, "startfile", create=True) as start:
            with self.assertRaisesRegex(ValueError, "paused"):
                windows_apps.open_app("calculator", lambda: True)
            start.assert_not_called()

    def test_dashboard_can_stop_managed_request(self):
        process = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(15)"],
                                   start_new_session=sys.platform != "win32")  # its own process group off Windows
        try:
            tree = ProcessTree(process)
            try:
                tree.cancel()
                self.assertEqual(process.wait(timeout=5), 1 if sys.platform == "win32" else -9)  # exit 1 / SIGKILL
            finally:
                tree.close()
        finally:
            if process.poll() is None:
                process.kill()
                process.wait()


class MemoryTests(unittest.TestCase):
    def test_preferences_persist_and_can_be_changed(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            personal_memory.run("set", "Test Editor", "Notepad", root=root)
            personal_memory.run("set", "test editor", "VS Code", root=root)
            self.assertEqual(personal_memory.run("export", root=root), {"test editor": "VS Code"})
            self.assertTrue(personal_memory.run("forget", "test editor", root=root)["removed"])
            self.assertEqual(personal_memory.run("list", root=root), {})

    def test_disabling_and_filtering(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            with self.assertRaisesRegex(ValueError, "credential"):
                personal_memory.run("set", "test password", "example", root=root)
            personal_memory.run("disable", root=root)
            with self.assertRaisesRegex(ValueError, "disabled"):
                personal_memory.run("list", root=root)
            with self.assertRaisesRegex(ValueError, "paused"):
                personal_memory.run("set", "name", "test", root=root)
            personal_memory.run("enable", root=root)
            self.assertEqual(personal_memory.run("list", root=root), {})


class ReminderTests(unittest.TestCase):
    def test_restart_and_duplicate_prevention(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            entry = reminders.add(root, "2099-01-01T18:00:00", "Test reminder")
            self.assertFalse(reminders.list_reminders(root)[0]["delivered"])
            notifications = []
            def notify(key, text):
                notifications.append((key, text))
            (root / "paused").touch()
            self.assertEqual(reminders.deliver(root, notify, timestamp=5_000_000_000), 0)
            (root / "paused").unlink()
            self.assertEqual(reminders.deliver(root, notify, timestamp=5_000_000_000), 1)
            self.assertEqual(reminders.deliver(root, notify, timestamp=5_000_000_000), 0)
            self.assertEqual(notifications, [(entry["id"], "Test reminder")])
            self.assertTrue(reminders.remove(root, entry["id"])["removed"])


class WorkspaceTests(unittest.TestCase):
    def test_files_and_restrictions(self):
        with TemporaryDirectory() as folder:
            root = Path(folder) / "workspace"
            run = lambda action, *args: workspace_files.run(action, *args, root=root)
            run("create", "a.txt", "Hello Iris")
            self.assertEqual(run("read", "a.txt")["content"], "Hello Iris")
            if sys.platform == "win32":  # Windows file names ignore case; on Linux "A.txt" is a different file
                with self.assertRaises(FileExistsError):
                    run("create", "A.txt", "Overwriting is denied")
            with self.assertRaises(FileExistsError):
                run("create", "a.txt", "Overwriting is denied")
            run("copy", "a.txt", "b.txt")
            self.assertEqual(run("duplicates")["duplicates"], [["a.txt", "b.txt"]])
            run("rename", "b.txt", "c.txt")
            run("edit", "c.txt", "Edited")
            self.assertEqual(run("list", "c.txt")["files"], ["c.txt"])
            self.assertEqual(run("read", "c.txt")["content"], "Edited")
            for name in ("../a.txt", "CON.txt", "a.txt:payload", "x.ps1"):
                with self.subTest(name=name), self.assertRaises(ValueError):
                    run("read", name)


class BrowserLaunchTests(unittest.TestCase):
    def test_only_explicit_https_urls(self):
        with patch.object(browser_launch.sys, "platform", "win32"), patch.object(browser_launch.os, "startfile", create=True) as launch:
            self.assertIn("accepted", browser_launch.open_url("https://example.com/"))
            launch.assert_called_once_with("https://example.com/")
            launch.reset_mock()
            for url in ("file:///C:/", "https://user@example.com", "https://example.com\nnext"):
                with self.subTest(url=url), self.assertRaises(ValueError):
                    browser_launch.open_url(url)
            launch.assert_not_called()
