"""Phone access status (public launch): read from the user's own Tailscale; never changes anything. Tailscale is
replaced by canned JSON (made-up names), so the suite never runs the real one."""
import json
from unittest import mock

from jarvis_core import remote_access
from tests.test_core import IsolatedState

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
        found = self.check()
        self.assertEqual((found["running"], found["certificates"], found["serving"], found["address"]),
                         (True, True, True, f"https://{HOST}"))
        self.assertEqual(found["next"], [remote_access.STEPS["phone"]])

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
