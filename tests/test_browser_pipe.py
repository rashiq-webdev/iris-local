"""Security audit M14: Jarvis's browser has no DevTools port. It is owned by one thread; every tool runs there; a
browser left from before is closed only when it uses Jarvis's own profile."""
import threading
import unittest
from unittest import mock

from jarvis_core import tools_browser


class BrowserThreadTests(unittest.TestCase):
    def test_work_runs_on_one_thread_and_errors_come_back(self):
        host = tools_browser._BrowserThread()
        names = {host.call(lambda: threading.current_thread().name) for _ in range(3)}
        self.assertEqual(names, {"jarvis-browser"})
        with self.assertRaises(LookupError):
            host.call(lambda: (_ for _ in ()).throw(LookupError("gone")))
        self.assertEqual(host.call(lambda: host.call(lambda: 7)), 7)   # a tool calling another doesn't deadlock

    def test_every_browser_tool_is_on_the_browser_thread(self):
        for tool in tools_browser.TOOLS:
            self.assertTrue(hasattr(tool.handler, "__wrapped__"), tool.name)

    def test_no_port_is_configured(self):
        self.assertFalse(hasattr(tools_browser, "PORT"))
        self.assertFalse(hasattr(tools_browser, "ENDPOINT"))


class StaleBrowserTests(unittest.TestCase):
    def test_only_chrome_with_jarvis_profile_is_closed(self):
        def process(name, cmdline):
            item = mock.Mock()
            item.info = {"name": name, "cmdline": cmdline}
            return item

        ours = process("chrome.exe", ["chrome.exe", f"--user-data-dir={tools_browser.PROFILE}", "--remote-debugging-port=9333"])
        personal = process("chrome.exe", ["chrome.exe", "--profile-directory=Default"])
        other = process("python.exe", ["python.exe", f"--user-data-dir={tools_browser.PROFILE}"])
        with mock.patch("psutil.process_iter", return_value=[ours, personal, other]), \
                mock.patch.object(tools_browser.time, "sleep"):
            tools_browser._close_stale_browsers()
        ours.kill.assert_called_once()
        personal.kill.assert_not_called()
        other.kill.assert_not_called()
