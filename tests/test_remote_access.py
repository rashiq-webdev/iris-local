"""Phone access status (public launch): read from the user's own Tailscale; never changes anything. Tailscale is
replaced by canned JSON (made-up names), so the suite never runs the real one."""
import json
import subprocess
import sys
from pathlib import Path
from unittest import mock

from jarvis_core import remote_access, state
from tests.test_core import IsolatedState

ROOT = Path(__file__).resolve().parents[1]
HOST = "my-pc.example-tailnet.ts.net"
RUNNING = {"BackendState": "Running", "Self": {"DNSName": HOST + "."}, "CertDomains": [HOST]}
SERVING = {"TCP": {"443": {"HTTPS": True}}, "Web": {f"{HOST}:443": {"Handlers": {"/": {"Proxy": "http://127.0.0.1:8765"}}}}}


class RemoteAccessTests(IsolatedState):
    def check(self, status=RUNNING, serve=SERVING, exe="tailscale.exe"):
        def fake(found, *args):
            return {"status": status, "serve": serve}[args[0]]

        with mock.patch.object(remote_access, "_tailscale", return_value=exe), \
                mock.patch.object(remote_access, "_json", side_effect=fake):
            return remote_access.status()

    def test_not_installed(self):
        found = self.check(exe=None)
        self.assertEqual((found["installed"], found["address"]), (False, ""))
        self.assertIn(remote_access.STEPS["install"], found["next"])

    def test_ready_gives_the_address_for_the_phone(self):
        state.save_settings({"call_tailscale_login": "owner@example.com"})  # without one, the first step is to set it
        found = self.check()
        self.assertEqual((found["running"], found["certificates"], found["serving"], found["address"]),
                         (True, True, True, f"https://{HOST}"))
        self.assertEqual(found["next"], [remote_access.STEPS["phone"]])
        self.assertNotIn("open_to_tailnet", found)

    def test_published_without_a_chosen_login_is_flagged_so_the_app_can_offer_its_button(self):
        found = self.check()
        self.assertIs(found["open_to_tailnet"], True)
        self.assertEqual(found["next"], [remote_access.STEPS["restrict"], remote_access.STEPS["phone"]])

    def test_a_login_of_another_account_is_named_because_the_owners_phone_is_refused(self):
        me = {**RUNNING, "Self": {"DNSName": HOST + ".", "UserID": 7}, "User": {"7": {"LoginName": "Owner@example.com"}}}
        state.save_settings({"call_tailscale_login": "owner@example.com"})
        self.assertNotIn("other_login", self.check(status=me))
        state.save_settings({"call_tailscale_login": "old@example.com"})
        self.assertEqual(self.check(status=me)["other_login"], "old@example.com")

    def test_a_linux_pc_is_never_told_to_use_powershell(self):
        code = ("import sys; sys.platform = 'linux'\nfrom jarvis_core import remote_access as r, phone_access as p, connect_pairing as c\n"
                "print(*r.STEPS.values(), p.DOWNLOAD, c.NOT_OPEN, sep='\\n')")
        said = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, cwd=ROOT, check=True).stdout
        self.assertNotIn("powershell", said.lower())
        self.assertIn("sudo tailscale up", said)
        self.assertIn('iris.py" pair', said)
        self.assertIn("download/linux", said)
        self.assertIn("or run iris.py pair", said)

    def test_nothing_ever_published_reads_as_empty(self):
        done = mock.Mock(returncode=0, stdout="null\n", stderr="")
        with mock.patch.object(remote_access.subprocess, "run", return_value=done):
            self.assertEqual(remote_access._json("tailscale.exe", "serve", "status"), {})

    def test_signed_out_or_not_published_gives_no_address(self):
        self.assertEqual(self.check(status={"BackendState": "NeedsLogin"})["address"], "")
        found = self.check(serve={})
        self.assertEqual((found["serving"], found["address"]), (False, ""))
        self.assertIn(remote_access.STEPS["serve"], found["next"])

    def test_serve_pointing_elsewhere_is_not_jarvis(self):
        other = json.loads(json.dumps(SERVING).replace("8765", "3000"))
        self.assertFalse(self.check(serve=other)["serving"])

    def test_no_certificates_says_so(self):
        found = self.check(status={**RUNNING, "CertDomains": []})
        self.assertIn(remote_access.STEPS["certificates"], found["next"])

    def test_a_failing_tailscale_is_reported_not_raised(self):
        with mock.patch.object(remote_access, "_tailscale", return_value="tailscale.exe"), \
                mock.patch.object(remote_access, "_json", side_effect=RuntimeError("backend down")):
            found = remote_access.status()
        self.assertEqual((found["error"], found["address"]), ("backend down", ""))
