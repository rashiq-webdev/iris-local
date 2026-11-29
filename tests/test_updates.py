"""Manual release checks against canned GitHub replies and isolated sessions."""

import time
import unittest
from unittest import mock

import httpx
from starlette.testclient import TestClient

from jarvis_core import updates
from tests.test_core import IsolatedState


def reply(status=200, **data):
    return httpx.Response(status, json=data, request=httpx.Request("GET", updates.LATEST))


class UpdateTests(unittest.TestCase):
    def test_versions_are_compared_numerically(self):
        for tag, newer in (("v2.10.0", True), ("2.9.0", False), ("v2.8.9", False)):
            with self.subTest(tag=tag), mock.patch.object(updates, "current", return_value="2.9.0"):
                url = updates.RELEASES + "/tag/" + tag
                result = updates.check(lambda: reply(tag_name=tag, html_url=url))
                self.assertEqual(result, {
                    "current": "2.9.0", "latest": tag.removeprefix("v"),
                    "newer": newer, "url": url, "assets": [],
                })

    def test_no_release(self):
        self.assertEqual(updates.check(lambda: reply(404)), {
            "current": updates.current(), "latest": None, "newer": False, "url": None, "assets": [],
        })

    def test_network_error(self):
        fetch = mock.Mock(side_effect=httpx.ConnectError("offline"))
        result = updates.check(fetch)
        self.assertEqual(result["error"], "Couldn't reach GitHub.")
        self.assertIsNone(result["latest"])
        self.assertFalse(result["newer"])

    def test_prerelease_tags_and_unpublished_releases_are_ignored(self):
        for data in ({"tag_name": "v2.1.0-beta"}, {"tag_name": "v2.1.0", "draft": True},
                     {"tag_name": "v2.1.0", "prerelease": True}):
            for installed in ("2.0.0", "2.1.0"):
                with self.subTest(data=data, installed=installed):
                    with mock.patch.object(updates, "current", return_value=installed):
                        result = updates.check(lambda: reply(**data))
                    self.assertFalse(result["newer"])
                    self.assertIsNone(result["latest"])

    def test_only_supported_assets_with_trusted_urls_and_digests(self):
        base = updates.RELEASES + "/download/v2.0.1/"
        names = ("Jarvis_x64-setup.exe", "Jarvis.apk")
        digest = "a" * 64
        accepted = [{"name": name, "size": 123, "browser_download_url": base + name,
                     "digest": "sha256:" + digest} for name in names]
        assets = [
            *accepted,
            {**accepted[0], "browser_download_url": "https://example.com/Jarvis_x64-setup.exe"},
            {**accepted[0], "name": "Jarvis.zip"},
            {**accepted[1], "digest": "sha256:invalid"},
        ]
        result = updates.check(lambda: reply(tag_name="v2.0.1", assets=assets))
        self.assertEqual(result["assets"], [
            {"name": name, "size": 123, "sha256": digest, "url": base + name} for name in names
        ])


class UpdateRouteTests(IsolatedState):
    def setUp(self):
        super().setUp()
        import voice_call_server as server

        token_file = self.root / "local-hud-token"
        token_file.write_text("t0ken", encoding="utf-8")
        sessions = server._SessionStore(self.root / "web-sessions.json")
        for patch in (
            mock.patch.object(server, "LOCAL_TOKEN", token_file),
            mock.patch.object(server, "_sessions", sessions),
            mock.patch.object(server, "pc_locked", return_value=False),
        ):
            patch.start()
            self.addCleanup(patch.stop)
        app = server.build_app()
        self.desk = TestClient(app, client=("127.0.0.1", 50123))
        self.remote = TestClient(app, client=("100.101.102.103", 50123))
        self.addCleanup(self.desk.close)
        self.addCleanup(self.remote.close)
        session = self.desk.post("/api/v1/session", json={"token": "t0ken"}).json()["session"]
        self.auth = {"Authorization": f"Bearer {session}"}
        sessions.add("remote-browser", time.time() + 60, "")
        self.remote.cookies.set("jarvis_call", "remote-browser")

    def test_local_desktop_gets_the_update_shape(self):
        expected = {"current": updates.current(), "latest": None, "newer": False, "url": None, "assets": []}
        with mock.patch.object(updates, "check", return_value=expected) as check:
            response = self.desk.get("/api/v1/updates", headers=self.auth)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), expected)
        check.assert_called_once_with()

    def test_remote_session_is_refused_before_checking_github(self):
        with mock.patch.object(updates, "check") as check:
            response = self.remote.get("/api/v1/updates")
        self.assertEqual(response.status_code, 403)
        check.assert_not_called()

    def test_head_does_not_check_github(self):
        with mock.patch.object(updates, "check") as check:
            response = self.desk.head("/api/v1/updates", headers=self.auth)
        self.assertEqual(response.status_code, 405)
        check.assert_not_called()
