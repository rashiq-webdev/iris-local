"""In-process route and session checks for the phone call page."""
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from starlette.applications import Starlette
from starlette.testclient import TestClient

from jarvis_core import app_devices
from jarvis_server import live_page


class LivePageTests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(Starlette(routes=live_page.ROUTES))
        self.addCleanup(self.client.close)
        self.enterContext(patch.object(live_page.web.srv, "settings", return_value={}))
        self.enterContext(patch.object(
            live_page.web.srv._sessions, "entry",
            side_effect=lambda token: {"exp": float("inf"), "device": "phone-1"} if token == "paired" else None,
        ))
        self.device_exists = self.enterContext(patch.object(app_devices, "exists", return_value=True))
        self.snapshot = self.enterContext(patch.object(live_page.livekit_server.supervisor, "snapshot"))
        self.snapshot.return_value = SimpleNamespace(address="100.83.2.7")

    def test_signed_out(self):
        for path in ("/app/live", "/app/live.js"):
            with self.subTest(path=path):
                response = self.client.get(path)
                self.assertEqual(response.status_code, 401)
                self.assertEqual(response.headers["Cache-Control"], "no-store")
        self.snapshot.assert_not_called()

    def test_revoked_phone_cookie(self):
        self.client.cookies.set("jarvis_call", "paired")
        self.device_exists.return_value = False
        for path in ("/app/live", "/app/live.js"):
            self.assertEqual(self.client.get(path).status_code, 401)

    def test_paired_phone_page_and_script(self):
        self.client.cookies.set("jarvis_call", "paired")
        response = self.client.get("/app/live")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["Cache-Control"], "no-store")
        self.assertEqual(response.headers["X-Frame-Options"], "DENY")
        self.assertIn('src="/static/vendor/livekit-client.umd.js"', response.text)
        self.assertIn('src="/app/live.js"', response.text)
        directives = dict(item.strip().split(" ", 1)
                          for item in response.headers["Content-Security-Policy"].split(";") if item.strip())
        self.assertEqual(directives["connect-src"].split(),
                         ["'self'", "ws://100.83.2.7:7880", "wss://100.83.2.7:7880"])
        self.assertEqual(directives["script-src"], "'self'")
        self.assertEqual(directives["frame-ancestors"], "'none'")
        self.assertIn("blob:", directives["media-src"].split())
        script = self.client.get("/app/live.js")
        self.assertEqual(script.status_code, 200)
        self.assertEqual(script.headers["Cache-Control"], "no-store")
        self.assertEqual(script.headers["X-Content-Type-Options"], "nosniff")
        self.assertTrue(script.headers["Content-Type"].startswith("text/javascript"))

    def test_no_extra_websocket_origin_without_a_tailnet_listener(self):
        self.client.cookies.set("jarvis_call", "paired")
        for address in (None, "127.0.0.1", "192.168.1.8", "invalid"):
            with self.subTest(address=address):
                self.snapshot.return_value = SimpleNamespace(address=address) if address else None
                response = self.client.get("/app/live", headers={"X-Forwarded-Host": "external.example"})
                self.assertEqual(response.status_code, 200)
                self.assertIn("connect-src 'self';", response.headers["Content-Security-Policy"])


class NotUnderStatic(unittest.TestCase):
    def test_the_call_page_files_are_not_served_by_the_open_static_mount(self):
        import voice_call_server as srv
        from jarvis_server import live_page

        self.assertEqual([p for p in (srv.STATIC / "live").glob("*") if p.is_file()], [])  # git can leave the folder
        self.assertFalse(live_page.FILES.resolve().is_relative_to(srv.STATIC.resolve()))
        self.assertTrue((live_page.FILES / "live.html").is_file())
