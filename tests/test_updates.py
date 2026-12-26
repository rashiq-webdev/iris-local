"""Manual release checks against canned GitHub replies and isolated sessions."""

import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import httpx
from tests.web_client import TestClient

from jarvis_core import updates, version
from tests.test_core import IsolatedState


RULE = json.loads((Path(__file__).parent / "fixtures" / "update_rule.json").read_text(encoding="utf-8"))


def reply(*releases, status=200):
    return httpx.Response(status, json=list(releases), request=httpx.Request("GET", updates.LIST))


def release(tag, flags="wa", base=updates.RELEASES, **more):
    """One GitHub release in the short form of update_rule.json: d draft, p pre-release, w Windows installer, a APK."""
    names = [name for flag, name in (("w", "Iris_2.0.0_x64-setup.exe"), ("a", "app-release.apk")) if flag in flags]
    return {"tag_name": tag, "draft": "d" in flags, "prerelease": "p" in flags, "html_url": f"{base}/tag/{tag}",
            "assets": [{"name": name, "size": 5, "digest": "sha256:" + "b" * 64,
                        "browser_download_url": f"{base}/download/{tag}/{name}"} for name in names], **more}


def installed(text, known=True):
    return mock.patch.object(version, "current", return_value=(text, known))


class RuleTests(unittest.TestCase):
    """tests/fixtures/update_rule.json, which the Android app follows too."""

    def test_order(self):
        keys = [version.key(text) for text in RULE["order"]]
        self.assertEqual(keys, sorted(set(keys)))
        self.assertEqual(version.key("v2.0.0-beta.4.1"), version.key("2.0.0-beta.4.1"))

    def test_other_texts_are_not_versions(self):
        for text in RULE["not_versions"]:
            with self.subTest(text=text):
                self.assertIsNone(version.key(text))

    def test_cases_for_windows(self):
        for case in RULE["cases"]:
            with self.subTest(case["why"]), installed(case["installed"], case["known"]):
                result = updates.check(lambda: reply(*(release(*item) for item in case["releases"])))
                tag, newer = case["windows"]
                self.assertEqual((result["latest"], result["newer"]), (tag and tag.removeprefix("v"), newer))
                self.assertEqual((result["current"], result["known"]), (case["installed"], case["known"]))

    def test_cases_for_android(self):
        def has_apk(item):
            return any(asset["name"].endswith(".apk") for asset in item["assets"])

        for case in RULE["cases"]:
            with self.subTest(case["why"]):
                found, newer = version.pick([release(*item) for item in case["releases"]], case["installed"], case["known"], has_apk)
                self.assertEqual([found and found["tag_name"], newer], case["android"])


class VersionFilesTests(unittest.TestCase):
    def read(self, base, pre):
        with tempfile.TemporaryDirectory() as folder:
            for name, text in (("VERSION", base), ("PRERELEASE", pre)):
                if text is not None:
                    (Path(folder) / name).write_text(text, encoding="utf-8")
            try:
                release_version = version.for_release(folder)
            except ValueError:
                release_version = None
            return *version.current(folder), release_version

    def test_the_full_version(self):
        self.assertEqual(self.read("2.0.0\n", "beta.5\n"), ("2.0.0-beta.5", True, "2.0.0-beta.5"))
        self.assertEqual(self.read("2.0.0\n", "beta.4.1\n"), ("2.0.0-beta.4.1", True, "2.0.0-beta.4.1"))
        self.assertEqual(self.read("2.0.0\n", "final\n"), ("2.0.0", True, "2.0.0"))

    def test_unset_is_unknown_and_never_a_finished_release(self):
        for pre in (None, "", "beta", "beta.", "rc.1", "Final"):  # Betas 1 to 4 installed no PRERELEASE file
            with self.subTest(pre=pre):
                self.assertEqual(self.read("2.0.0\n", pre), ("2.0.0", False, None))
        self.assertEqual(self.read(None, "beta.5")[1:], (False, None))


class UpdateTests(unittest.TestCase):
    def test_no_release(self):
        with installed("2.0.0"):
            for answer in (reply(status=404), reply()):
                self.assertEqual(updates.check(lambda: answer), {
                    "current": "2.0.0", "known": True, "latest": None, "newer": False, "url": None, "assets": [],
                })

    def test_network_error(self):
        fetch = mock.Mock(side_effect=httpx.ConnectError("offline"))
        result = updates.check(fetch)
        self.assertEqual(result["error"], "Couldn't reach GitHub.")
        self.assertIsNone(result["latest"])
        self.assertFalse(result["newer"])

    def test_a_reply_that_is_not_a_release_list_is_an_error(self):
        answer = httpx.Response(200, json={"message": "x"}, request=httpx.Request("GET", updates.LIST))
        self.assertIn("error", updates.check(lambda: answer))

    def test_broken_entries_are_skipped(self):
        good = release("v2.0.0-beta.5", "pw")
        with installed("2.0.0-beta.4"):
            result = updates.check(lambda: reply(None, "x", {}, {"tag_name": "v3.0.0"}, {"tag_name": "v3.0.0", "assets": [None, {}]}, good))
        self.assertEqual((result["latest"], result["url"]), ("2.0.0-beta.5", good["html_url"]))

    def test_an_installer_from_another_place_does_not_count(self):
        bad = release("v3.0.0", base="https://example.com/releases")
        with installed("2.0.0"):
            self.assertIsNone(updates.check(lambda: reply(bad))["latest"])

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
        result = updates.check(lambda: reply(release("v2.0.1", assets=assets)))
        self.assertEqual(result["assets"], [
            {"name": name, "size": 123, "sha256": digest, "url": base + name} for name in names
        ])


class RenameRedirectTests(unittest.TestCase):
    def fake_get(self, routes):
        calls = []

        def get(url, **kwargs):
            calls.append((url, kwargs))
            status, body, headers = routes[url]
            return httpx.Response(status, json=body, headers=headers, request=httpx.Request("GET", url))
        get.calls = calls
        return get

    def test_old_name_redirect_is_followed_to_api_github(self):
        moved = "https://api.github.com/repositories/42/releases?per_page=30"
        get = self.fake_get({updates.LIST: (301, {}, {"location": moved}),
                             moved: (200, [{"tag_name": "v9.0.0"}], {})})
        reply = updates._fetch(get)
        self.assertEqual(reply.json()[0]["tag_name"], "v9.0.0")
        self.assertEqual([url for url, _ in get.calls], [updates.LIST, moved])
        self.assertTrue(all(kw["follow_redirects"] is False and kw["trust_env"] is False for _, kw in get.calls))

    def test_redirect_to_another_host_or_http_is_refused(self):
        for target in ("https://example.org/x", "http://api.github.com/x", "https://api.github.com.evil.example/x", ""):
            with self.subTest(target=target):
                get = self.fake_get({updates.LIST: (302, {}, {"location": target})})
                with self.assertRaises(httpx.HTTPError):
                    updates._fetch(get)
                self.assertEqual(len(get.calls), 1)

    def test_redirect_loop_is_bounded(self):
        loop = "https://api.github.com/repositories/42/releases?per_page=30"
        get = self.fake_get({updates.LIST: (301, {}, {"location": loop}), loop: (301, {}, {"location": loop})})
        with self.assertRaises(httpx.HTTPError):
            updates._fetch(get)
        self.assertEqual(len(get.calls), updates.MAX_REDIRECTS + 1)

    def test_check_reports_error_not_crash_on_bad_redirect(self):
        get = self.fake_get({updates.LIST: (301, {}, {"location": "https://example.org/x"})})
        result = updates.check(lambda: updates._fetch(get))
        self.assertEqual(result["error"], "Couldn't reach GitHub.")

    def test_assets_and_page_from_the_legacy_repository_name_are_trusted(self):
        old = release("v9.0.0", base=updates.LEGACY_RELEASES)
        with installed("2.0.0"):
            result = updates.check(lambda: reply(old))
        self.assertTrue(result["newer"])
        self.assertEqual(result["url"], old["html_url"])
        self.assertEqual(len(result["assets"]), 2)

    def test_lookalike_repository_is_not_trusted(self):
        bad = "https://github.com/rashiq-webdev/jarvis-evil/releases/tag/v9.0.0"
        result = updates.check(lambda: reply(release("v9.0.0", html_url=bad)))
        self.assertEqual(result["url"], updates.RELEASES)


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
        expected = {"current": updates.current(), "known": True, "latest": None, "newer": False, "url": None, "assets": []}
        with mock.patch.object(updates, "check", return_value=expected) as check:
            response = self.desk.get("/api/v1/updates", headers=self.auth)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), expected)
        check.assert_called_once_with()

    def test_the_version_is_told_only_to_this_pc(self):
        self.assertEqual(self.desk.get("/api/v1/health").json()["version"], updates.current())
        self.assertNotIn("version", self.remote.get("/api/v1/health").json())
        for headers in ({"X-Forwarded-For": "100.101.102.103"}, {"Tailscale-User-Login": "x"}, {"Host": "my-pc.example.ts.net"}):
            with self.subTest(headers=headers):  # Tailscale Serve hands requests on from 127.0.0.1
                self.assertNotIn("version", self.desk.get("/api/v1/health", headers=headers).json())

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
