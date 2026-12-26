"""The one-button phone access set-up. Tailscale, winget and the browser are always fakes: a real run would change this PC."""
import sys
import threading
import unittest
from unittest import mock

from jarvis_core import permissions, phone_access, phone_addresses, remote_access, state
from jarvis_core.permissions import Caller
from tests.test_core import IsolatedState

HOST = "my-pc.example-tailnet.ts.net"
OURS = {"Web": {f"{HOST}:443": {"Handlers": {"/": {"Proxy": remote_access.SERVER}}}}}
LINK = "https://login.tailscale.com/a/abc123"


class FakePc(IsolatedState):
    """A PC whose Tailscale changes as the set-up runs commands."""

    def setUp(self):
        super().setUp()
        self.installed, self.backend, self.serve, self.ran, self.opened = False, "NeedsLogin", {}, [], []
        self.failing, self.health = "", ["timeout", "ok"]
        self.winget, self.shields = "winget.exe", False
        phone_access._job = {}
        # The PC in these tests is a Windows one wherever they run; the Linux test below says so itself.
        for patch in (mock.patch.object(remote_access, "LINUX", False),
                      mock.patch.object(remote_access, "TAILSCALE_UP", "tailscale up"),
                      mock.patch.object(remote_access, "_tailscale", side_effect=lambda: "tailscale.exe" if self.installed else None),
                      mock.patch.object(remote_access, "_json", side_effect=self.json),
                      mock.patch.object(phone_access, "_run", side_effect=self.run_command),
                      mock.patch.object(phone_access.shutil, "which", side_effect=lambda name: self.winget),
                      mock.patch.object(phone_access.webbrowser, "open", side_effect=self.opened.append),
                      mock.patch.object(phone_access.time, "sleep"),
                      mock.patch.object(phone_addresses, "fetch_health",
                                        side_effect=lambda *a, **k: self.health.pop(0) if len(self.health) > 1 else self.health[0])):
            patch.start()
            self.addCleanup(patch.stop)

    def json(self, exe, *args):
        if args[0] == "serve":
            return self.serve
        if args[0] == "get":
            if self.shields is None:
                raise RuntimeError("unknown subcommand: get")      # an older Tailscale
            return {"shields-up": self.shields}
        return {"BackendState": self.backend, "Self": {"DNSName": HOST + ".", "UserID": 7}, "CertDomains": [HOST],
                "User": {"7": {"LoginName": "owner@example.com"}}}

    def run_command(self, job, arguments, seconds, on_link=None):
        name = arguments[1]
        self.ran.append(name)
        if name == self.failing:
            return 1, "it said no"
        if on_link:
            on_link(LINK)
        if name == "install":
            self.installed = True
        elif name == "up":
            self.backend = "Running"
        elif name == "serve":
            self.assertTrue(state.load_settings().get("call_tailscale_login"), "published before the login was limited")
            self.assertNotIn("funnel", arguments)
            self.serve = OURS
        return 0, ""

    def go(self):
        with mock.patch.object(phone_access.threading, "Thread") as thread:
            self.assertTrue(phone_access.start())
            self.assertFalse(phone_access.start())        # one at a time
        thread.call_args.kwargs["target"](*thread.call_args.kwargs["args"])
        return phone_access.view()

    def test_a_new_pc_from_nothing_to_an_address_that_answers(self):
        end = self.go()
        self.assertEqual((end["done"], end["error"], end["running"]), (True, "", False))
        self.assertEqual(self.ran, ["install", "up", "serve"])
        self.assertEqual(self.opened, [LINK, LINK])
        self.assertEqual(state.load_settings()["call_tailscale_login"], "owner@example.com")

    def test_what_is_ready_is_left_alone(self):
        self.installed, self.backend, self.serve = True, "Running", OURS
        self.assertTrue(self.go()["done"])
        self.assertEqual(self.ran, [])

    def test_each_failure_stops_there_says_why_and_the_next_press_carries_on(self):
        for fail, step in (("install", "install"), ("up", "sign_in"), ("serve", "publish")):
            self.failing = fail
            end = self.go()
            self.assertEqual((end["done"], end["step"]), (False, step))
            self.assertIn("it said no", end["error"])
        self.failing = ""
        self.ran.clear()
        self.assertTrue(self.go()["done"])
        self.assertEqual(self.ran, ["serve"])

    def test_without_winget_it_points_to_the_download_page(self):
        self.winget = None
        self.assertEqual(self.go()["link"], phone_access.DOWNLOAD)
        self.assertEqual(self.opened, [phone_access.DOWNLOAD])      # "the page that opens" does open

    def test_on_linux_each_stop_names_a_command_that_works_there(self):
        with mock.patch.object(remote_access, "LINUX", True), mock.patch.object(remote_access, "TAILSCALE_UP", "sudo tailscale up"):
            self.installed, self.failing = True, "up"
            self.assertIn("run: sudo tailscale up", self.go()["error"])
            self.backend, self.shields = "Running", True
            self.assertIn("sudo tailscale set --shields-up=false", self.go()["error"])
            self.shields = False
            with mock.patch.object(phone_access, "_run", return_value=(1, "Access denied: serve config denied\n\nUse 'sudo tailscale serve'.")):
                self.assertIn("sudo tailscale serve --bg --https=443", self.go()["error"])
            self.serve = {"Web": {f"{HOST}:443": {"Handlers": {"/": {"Proxy": "http://127.0.0.1:3000"}}}}}
            self.assertIn("sudo tailscale serve --https=443 off", self.go()["error"])

    def test_another_programs_page_is_never_replaced(self):
        self.installed, self.backend = True, "Running"
        self.serve = {"Web": {f"{HOST}:443": {"Handlers": {"/": {"Proxy": "http://127.0.0.1:3000"}}}}}
        self.assertIn("Another program", self.go()["error"])
        self.assertEqual(self.ran, [])

    def test_a_login_saved_for_another_account_is_replaced_or_the_owners_phone_is_refused(self):
        self.installed, self.backend = True, "Running"
        state.save_settings({"call_tailscale_login": "old@example.com"})
        self.assertTrue(self.go()["done"])
        self.assertEqual(state.load_settings()["call_tailscale_login"], "owner@example.com")
        state.save_settings({"call_tailscale_login": "chosen@example.com"})
        with mock.patch.object(remote_access, "owner_login", side_effect=RuntimeError("a tagged device")):
            self.assertTrue(self.go()["done"])
        self.assertEqual(state.load_settings()["call_tailscale_login"], "chosen@example.com")
        self.assertEqual(remote_access.restrict_login(), ("chosen@example.com", False))      # the script asks for no change

    def test_a_pc_that_blocks_incoming_connections_is_not_called_ready(self):
        self.installed, self.backend, self.shields = True, "Running", True
        self.assertIn("Allow incoming connections", self.go()["error"])
        self.assertEqual(self.ran, [])
        self.shields = None
        self.assertTrue(self.go()["done"])

    def test_an_unclear_login_publishes_nothing(self):
        self.installed, self.backend = True, "Running"
        with mock.patch.object(remote_access, "owner_login", side_effect=RuntimeError("a tagged device")):
            self.assertIn("tagged device", self.go()["error"])
        self.assertEqual(self.ran, [])

    def test_an_address_that_never_answers_is_not_called_ready(self):
        self.installed, self.backend, self.serve, self.health = True, "Running", OURS, ["cert"]
        with mock.patch.object(phone_access, "CERT_SECONDS", -1):
            end = self.go()
        self.assertFalse(end["done"])
        self.assertIn("does not answer yet", end["error"])


class Running(unittest.TestCase):
    """_run with real, harmless child processes."""

    def job(self):
        return {"cancel": threading.Event()}

    def test_each_tailscale_link_is_passed_on_once_and_no_other(self):
        found, approve = [], "https://login.tailscale.com/admin/machines"
        script = (f"print('see https://evil.example/a'); print('visit: {LINK} now'); print('{LINK}'); print('{approve}'); "
                  "raise SystemExit(3)")
        code, text = phone_access._run(self.job(), [sys.executable, "-c", script], 30, found.append)
        self.assertEqual((code, found), (3, [LINK, approve]))
        self.assertIn("evil", text)

    def test_stop_and_a_time_limit_end_the_command(self):
        wait = [sys.executable, "-c", "import time; print('x', flush=True); time.sleep(60)"]
        with self.assertRaisesRegex(phone_access.SetupStopped, "too long"):
            phone_access._run(self.job(), wait, 1)
        job = self.job()
        threading.Timer(1, lambda: (job["cancel"].set(), phone_access._process.kill())).start()
        with self.assertRaisesRegex(phone_access.SetupStopped, "Stopped"):
            phone_access._run(job, wait, 30)


class Who(IsolatedState):
    def test_only_this_pc_confirmed_and_stopping_always_works(self):
        action = "connect.remote.setup"
        self.assertIsNotNone(permissions.authorize(action, {"confirmed": True}, Caller("web", "", False)))
        here = Caller("desktop", "", True)
        self.assertEqual(permissions.authorize(action, {}, here)[1], 400)
        self.assertIsNone(permissions.authorize(action, {"confirmed": True}, here))
        state.pause()
        self.assertIsNotNone(permissions.authorize(action, {"confirmed": True}, here))
        self.assertIsNone(permissions.authorize(action, {"stop": True}, here))


if __name__ == "__main__":
    unittest.main()
