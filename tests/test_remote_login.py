"""Only the owner's Tailscale login gets in once Iris is on the tailnet (security review item 3)."""
import contextlib
import io
import json
import time
import unittest
from pathlib import Path
from unittest import mock

from tests.web_client import TestClient

import voice_call_server as server
from jarvis_core import remote_access, state
from tests.test_core import IsolatedState

ROOT = Path(__file__).resolve().parents[1]
STATUS = {"BackendState": "Running", "Self": {"UserID": 42, "DNSName": "jarvis-pc.example.ts.net."},
          "User": {"42": {"LoginName": "Owner@Example.com"}, "7": {"LoginName": "other@example.com"}}}
HERE = ("127.0.0.1", 50123)


class OwnerLoginTests(unittest.TestCase):
    def read(self, status):
        with mock.patch.object(remote_access, "_tailscale", return_value="tailscale"), \
                mock.patch.object(remote_access, "_json", return_value=status):
            return remote_access.owner_login()

    def test_the_login_of_this_pcs_own_user_is_read(self):
        self.assertEqual(self.read(STATUS), "Owner@Example.com")

    def test_nothing_is_guessed_when_the_owner_is_not_clear(self):
        for change in ({"BackendState": "NeedsLogin"}, {"User": {}}, {"User": None}, {"Self": None},
                       {"Self": {"UserID": 42, "Tags": ["tag:server"]}}, {"User": {"42": {"LoginName": "tagged-devices"}}},
                       {"User": {"42": {"LoginName": " "}}}):
            with self.assertRaises(RuntimeError, msg=change):
                self.read({**STATUS, **change})

    def test_no_tailscale_is_an_error_too(self):
        with mock.patch.object(remote_access, "_tailscale", return_value=None), self.assertRaises(RuntimeError):
            remote_access.owner_login()


class RestrictLoginCommandTests(IsolatedState):
    def run_it(self, owner):
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(remote_access, "owner_login", **owner), mock.patch("sys.argv", ["x", "--restrict-login"]), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = server.main()
        return code, out.getvalue(), err.getvalue()

    def test_it_sets_the_owner_when_nobody_is_set(self):
        code, out, _ = self.run_it({"return_value": "owner@example.com"})
        self.assertEqual((code, json.loads(out)), (0, {"tailscale_login": "owner@example.com", "changed": True}))
        self.assertEqual(state.load_settings()["call_tailscale_login"], "owner@example.com")

    def test_a_login_the_owner_chose_is_kept(self):
        state.save_settings({"call_tailscale_login": "chosen@example.com"})
        code, out, _ = self.run_it({"side_effect": AssertionError("not needed")})
        self.assertEqual((code, json.loads(out)), (0, {"tailscale_login": "chosen@example.com", "changed": False}))

    def test_it_fails_and_sets_nothing_when_the_login_cannot_be_read(self):
        code, _, err = self.run_it({"side_effect": RuntimeError("Tailscale is not signed in.")})
        self.assertEqual(code, 1)
        self.assertIn("not signed in", err)
        self.assertFalse(state.load_settings().get("call_tailscale_login"))


class EnableScriptTests(unittest.TestCase):
    def test_enable_restricts_the_login_before_it_publishes_anything(self):
        """Read as text: running Enable would publish this PC."""
        text = (ROOT / "scripts" / "remote-call.ps1").read_text(encoding="utf-8")
        enable = text[text.index("    'Enable' {"):text.index("    'Disable' {")]
        restrict, stop, serve = (enable.index(part) for part in ("--restrict-login", 'throw "Iris was not published', "serve --bg"))
        self.assertTrue(restrict < stop < serve)
        self.assertIn("AllowLogin -Login", enable[serve:])


class RestrictedServerTests(IsolatedState):
    def setUp(self):
        super().setUp()
        from jarvis_core.login_guard import LoginGuard

        state.save_settings({"call_pin": "48291637", "call_tailscale_login": "owner@example.com"})
        store = server._SessionStore(self.root / "web-sessions.json")
        store.add("cookie-token", time.time() + 60)
        for patch in (mock.patch.object(server, "_sessions", store),
                      mock.patch.object(server, "_login_guard", LoginGuard(self.root / "login-failures.json"))):
            patch.start()
            self.addCleanup(patch.stop)

    def client(self, **headers):
        client = TestClient(server.build_app(), client=HERE, headers={k.replace("_", "-"): v for k, v in headers.items()})
        client.cookies.set("jarvis_call", "cookie-token")
        return client

    def test_the_window_on_this_pc_still_works(self):
        """It has no Tailscale login, and was signed out as soon as a login was set."""
        self.assertEqual(self.client().get("/live").status_code, 200)
        self.assertEqual(self.client().post("/login", json={"pin": "48291637"}).status_code, 200)

    def test_other_logins_and_forwarded_requests_without_a_login_are_refused(self):
        for headers in ({"tailscale_user_login": "other@example.com"}, {"x_forwarded_for": "100.101.102.103"}):
            away = self.client(**headers)
            self.assertEqual(away.get("/live").status_code, 401, headers)
            self.assertEqual(away.post("/login", json={"pin": "48291637"}).status_code, 403, headers)
            refused = away.post("/connect/pair", json={"code": "123456"})
            self.assertEqual((refused.status_code, refused.json()["reason"]), (403, "account"), headers)
            self.assertIn("different account", refused.json()["error"])     # not "wrong code": the code was fine

    def test_the_owner_gets_in_from_the_tailnet(self):
        away = self.client(tailscale_user_login="Owner@example.com", x_forwarded_for="100.101.102.103")
        self.assertEqual(away.get("/live").status_code, 200)
        self.assertNotEqual(away.post("/connect/pair", json={"code": "123456"}).status_code, 401)


class StatusHintTests(IsolatedState):
    def test_an_install_already_published_to_everyone_is_told_how_to_restrict_it(self):
        serve = {"Web": {"jarvis-pc.example.ts.net:443": {"Handlers": {"/": {"Proxy": "http://127.0.0.1:8765"}}}}}
        with mock.patch.object(remote_access, "_tailscale", return_value="tailscale"), \
                mock.patch.object(remote_access, "_json", side_effect=lambda exe, *args: serve if args[0] == "serve" else STATUS):
            self.assertIn(remote_access.STEPS["restrict"], remote_access.status()["next"])
            state.save_settings({"call_tailscale_login": "owner@example.com"})
            self.assertNotIn(remote_access.STEPS["restrict"], remote_access.status()["next"])


if __name__ == "__main__":
    unittest.main()
