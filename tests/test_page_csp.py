"""Security audit L3: the HUD page runs no inline script. Its module script comes from /hud.js, and the
Content-Security-Policy allows scripts only from this server."""
import re

from starlette.testclient import TestClient

from tests.test_core import IsolatedState


class PageScriptTests(IsolatedState):
    def setUp(self):
        super().setUp()
        import voice_call_server as server

        self.client = TestClient(server.build_app(), client=("127.0.0.1", 50123))
        self.addCleanup(self.client.close)

    def test_the_page_has_no_inline_script_and_a_strict_policy(self):
        page = self.client.get("/")
        self.assertEqual(page.status_code, 200)
        policy = page.headers["content-security-policy"]
        script_src = re.search(r"script-src ([^;]+)", policy).group(1).split()
        self.assertEqual(script_src, ["'self'"])
        scripts = re.findall(r"<script\b([^>]*)>(.*?)</script>", page.text, re.S)
        self.assertEqual(len(scripts), 1)
        attributes, body = scripts[0]
        self.assertIn('src="/hud.js?v=', attributes)
        self.assertEqual(body.strip(), "")
        self.assertNotRegex(page.text, r"\son[a-z]+\s*=\s*[\"']")      # no inline event handlers either

    def test_the_script_is_served_as_javascript(self):
        script = self.client.get("/hud.js")
        self.assertEqual(script.status_code, 200)
        self.assertTrue(script.headers["content-type"].startswith("text/javascript"))
        self.assertEqual(script.headers["x-content-type-options"], "nosniff")
        self.assertIn('import * as THREE from "/static/vendor/three.module.min.js"', script.text)
        self.assertIn("const TAB_OF", script.text)
        self.assertNotIn("<script", script.text)
