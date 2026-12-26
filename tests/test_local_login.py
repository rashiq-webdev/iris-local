"""The PC window's sign-in token never travels in an address (security review item 6)."""
import importlib.util
import json
import unittest
from unittest import mock

import voice_call_server as server
from jarvis_core import state
from tests.test_core import IsolatedState
from tests.web_client import TestClient

HERE = ("127.0.0.1", 50123)


class LocalLoginTests(IsolatedState):
    def setUp(self):
        super().setUp()
        token = self.root / "local-hud-token"
        token.write_text("local-secret", encoding="utf-8")
        for patch in (mock.patch.object(server, "LOCAL_TOKEN", token),
                      mock.patch.object(server, "_sessions", server._SessionStore(self.root / "web-sessions.json"))):
            patch.start()
            self.addCleanup(patch.stop)

    def client(self, **options):
        return TestClient(server.build_app(), client=HERE, **options)

    def test_the_token_in_the_body_signs_the_window_in(self):
        client = self.client()
        self.assertEqual(client.post("/local-login", json={"token": "local-secret"}).status_code, 200)
        self.assertTrue(client.get("/status").json()["authorized"])

    def test_a_token_in_the_address_is_never_accepted(self):
        client = self.client()
        self.assertIn(client.get("/local-login?token=local-secret", follow_redirects=False).status_code, (404, 405))
        self.assertEqual(client.post("/local-login?token=local-secret", json={}).status_code, 403)
        self.assertFalse(client.get("/status").json()["authorized"])

    def test_wrong_tokens_are_refused_and_audited(self):
        client = self.client()
        for token in ("", "wrong", "é", None, 5, ["local-secret"]):
            self.assertEqual(client.post("/local-login", json={"token": token}).status_code, 403, token)
        self.assertIn("local_login_denied", state.AUDIT.read_text(encoding="utf-8"))
        self.assertNotIn("local-secret", state.AUDIT.read_text(encoding="utf-8"))

    def test_no_token_file_signs_nobody_in(self):
        server.LOCAL_TOKEN.write_text("", encoding="utf-8")
        self.assertEqual(self.client().post("/local-login", json={"token": ""}).status_code, 403)
        server.LOCAL_TOKEN.unlink()
        self.assertEqual(self.client().post("/local-login", json={"token": ""}).status_code, 403)

    def test_only_this_pc_and_only_its_own_page_may_use_it(self):
        good = {"token": "local-secret"}
        for headers in ({"x-forwarded-for": "100.101.102.103"}, {"tailscale-user-login": "a@example.com"},
                        {"host": "jarvis-pc.example.ts.net"}, {"origin": "http://127.0.0.1:3000"}, {"sec-fetch-site": "cross-site"}):
            self.assertEqual(self.client().post("/local-login", json=good, headers=headers).status_code, 403, headers)
        self.assertEqual(TestClient(server.build_app()).post("/local-login", json=good).status_code, 403)
        self.assertEqual(self.client().post("/local-login", json=good, headers={
            "origin": "http://127.0.0.1:8765", "sec-fetch-site": "same-origin"}).status_code, 200)


@unittest.skipUnless(all(importlib.util.find_spec(name) for name in ("webview", "pystray")), "the PC window's packages are not installed")
class WindowTests(IsolatedState):
    def window(self, url):
        import dashboard

        desktop = dashboard.Desktop.__new__(dashboard.Desktop)
        desktop.smoke, desktop.signed_in = False, False
        desktop.window = mock.Mock(get_current_url=mock.Mock(return_value=url))
        patch = mock.patch.object(dashboard, "TOKEN", self.root / "local-hud-token")
        patch.start()
        self.addCleanup(patch.stop)
        return dashboard, desktop

    def test_the_window_opens_a_page_with_no_token_in_its_address(self):
        import inspect

        import dashboard

        source = inspect.getsource(dashboard)
        self.assertNotIn("local-login?", source)
        self.assertNotIn("?token=", source)

    def test_it_signs_in_once_from_its_own_page(self):
        dashboard, desktop = self.window("http://127.0.0.1:8765/")
        desktop.on_loaded()
        [script] = [call.args[0] for call in desktop.window.run_js.call_args_list]
        token = dashboard.TOKEN.read_text(encoding="utf-8")
        self.assertIn(json.dumps({"token": token}), json.loads(script[script.index("body: ") + 6:script.index("})", script.index("body: "))]))
        self.assertIn('fetch("/local-login"', script)
        desktop.on_loaded()  # the page it moves on to, and every later one
        self.assertEqual(desktop.window.run_js.call_count, 1)

    def test_the_token_is_never_given_to_another_page(self):
        for url in ("http://127.0.0.1:87650/", "http://evil.example/", "chrome-error://chromewebdata/", None, ""):
            dashboard, desktop = self.window(url)
            desktop.on_loaded()
            desktop.window.run_js.assert_not_called()
            self.assertFalse(dashboard.TOKEN.exists(), url)


if __name__ == "__main__":
    unittest.main()
