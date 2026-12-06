"""Phase 6 server security review: hostile-input tests (docs/security/SECURITY_REVIEW_PHASE6_SERVER.md).

New file only; nothing here touches the real data folder (IsolatedState) or the network.
"""
import json
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from jarvis_core import chat_sessions, permissions, state  # noqa: E402
from tests.test_core import IsolatedState  # noqa: E402
from tests.test_local_only import device_patches  # noqa: E402

PHONE = {"X-Jarvis-Device": "phone"}


class Routes(IsolatedState):
    def setUp(self):
        super().setUp()
        import voice_call_server as server
        from starlette.testclient import TestClient

        self.client = TestClient(server.build_app(), client=("127.0.0.1", 50123), raise_server_exceptions=False)
        for patch in device_patches():
            patch.start()
            self.addCleanup(patch.stop)

    def raw(self, url, body, content_type, headers=None):
        headers = {**(headers or {})}
        if content_type is not None:
            headers["content-type"] = content_type
        return self.client.post(url, content=body, headers=headers)


class BodyTypeCannotHideTheRequest(Routes):
    """check() read the body only for a JSON content type, while the handlers parse it whatever the type. A paired phone
    could therefore send {"on": true} as text/plain: the rule saw no body ("turn it off" = allowed from a phone), the
    handler saw "on": true and turned lock-screen viewing/control ON, which must need the PC itself and a confirmation."""

    def test_a_phone_cannot_turn_lock_screen_viewing_on_with_a_plain_text_body(self):
        for content_type in ("text/plain", None, "application/octet-stream", "application/x-www-form-urlencoded"):
            with self.subTest(content_type=content_type):
                state.save_settings({"secure_screen_view": False, "secure_screen_control": False})
                reply = self.raw("/api/v1/settings/secure-screen", json.dumps({"on": True, "confirmed": True}),
                                 content_type, PHONE)
                # A declared non-JSON type is refused outright (415); no type at all is read as JSON and judged on its real
                # content (403: a phone cannot turn it on). Either way the setting stays off.
                self.assertEqual(reply.status_code, 403 if content_type is None else 415, reply.text)
                self.assertFalse(state.load_settings().get("secure_screen_view"))

    def test_a_phone_cannot_turn_lock_screen_control_on_with_a_plain_text_body(self):
        state.save_settings({"secure_screen_view": True, "secure_screen_control": False})
        reply = self.raw("/api/v1/settings/secure-screen-control", json.dumps({"on": True, "confirmed": True}),
                         "text/plain", PHONE)
        self.assertEqual(reply.status_code, 415, reply.text)
        self.assertFalse(state.load_settings().get("secure_screen_control"))

    def test_a_phone_can_still_turn_them_off_with_a_json_body(self):
        for content_type in ("application/json", "application/json; charset=utf-8", None):
            state.save_settings({"secure_screen_view": True, "secure_screen_control": True})
            reply = self.raw("/api/v1/settings/secure-screen", json.dumps({"on": False}), content_type, PHONE)
            self.assertEqual(reply.status_code, 200, reply.text)
            self.assertFalse(state.load_settings().get("secure_screen_view"))
            self.assertFalse(state.load_settings().get("secure_screen_control"))

    def test_a_non_json_off_request_is_refused_not_guessed(self):
        # Before the shared reader a text/plain {"on": false} worked (the rule guessed "off" from no data). A body that
        # cannot be read as JSON is now refused (415) and nothing changes: refusing is the cautious answer.
        state.save_settings({"secure_screen_view": True})
        reply = self.raw("/api/v1/settings/secure-screen", json.dumps({"on": False}), "text/plain", PHONE)
        self.assertEqual(reply.status_code, 415, reply.text)
        self.assertTrue(state.load_settings().get("secure_screen_view"))

    def test_the_pc_itself_can_still_turn_viewing_on_when_it_confirms(self):
        from jarvis_server import web

        state.save_settings({"secure_screen_view": False})
        with mock.patch.object(web, "authorized", return_value=True), mock.patch.object(
                web, "caller", return_value=permissions.Caller("desktop", "", True)):
            self.assertEqual(self.client.post("/api/v1/settings/secure-screen", json={"on": True}).status_code, 400)
            reply = self.client.post("/api/v1/settings/secure-screen", json={"on": True, "confirmed": True})
        self.assertEqual(reply.status_code, 200)
        self.assertTrue(state.load_settings()["secure_screen_view"])


class ChatSessionsHostile(IsolatedState):
    def test_ids_that_are_paths_are_refused(self):
        for bad in ("../x", "..\\x", "a/b", "C:\\x", "x" * 33, "short", "UPPERCASE12", "abc\x00defgh", "abcdefgh.json",
                    "abcdefgh/../../settings", None, 5, ["abcdefgh"]):
            self.assertFalse(chat_sessions.valid_id(bad), bad)
            self.assertIsNone(chat_sessions.get(bad))
            self.assertFalse(chat_sessions.delete(bad))
        self.assertIsNone(chat_sessions.resume("../../settings"))

    def test_a_hostile_chat_id_from_a_client_never_writes_outside_the_folder(self):
        state.save_settings({"chat_history": True})
        outside = state.ROOT / "evil.json"
        sid = chat_sessions.record("../../evil", "web", "hi", "there")  # not a valid id: becomes an ordinary new session
        self.assertTrue(chat_sessions.valid_id(sid))
        self.assertFalse(outside.exists())
        self.assertEqual({p.parent for p in chat_sessions.folder().glob("*.json")}, {chat_sessions.folder()})

    def test_a_session_file_with_a_mismatched_id_is_not_served(self):
        folder = chat_sessions.folder()
        folder.mkdir(parents=True)
        (folder / "aaaaaaaa.json").write_text(json.dumps({"id": "bbbbbbbb", "messages": []}), encoding="utf-8")
        self.assertIsNotNone(chat_sessions.get("aaaaaaaa"))  # returns the file's own data (id inside is validated only)
        (folder / "cccccccc.json").write_text(json.dumps({"id": "../../x", "messages": []}), encoding="utf-8")
        self.assertIsNone(chat_sessions.get("cccccccc"))

    def test_history_off_keeps_nothing(self):
        state.save_settings({"chat_history": False})
        self.assertIsNone(chat_sessions.record(None, "web", "secret", "reply"))
        self.assertFalse(chat_sessions.folder().exists())

    def test_the_30_minute_continuation_stays_inside_one_channel(self):
        state.save_settings({"chat_history": True})
        first = chat_sessions.record(None, "phone", "phone question", "phone answer", owner="phone:p1")
        other = chat_sessions.record(None, "web", "web question", "web answer", owner="web")
        self.assertNotEqual(first, other)
        self.assertEqual([m["text"] for m in chat_sessions.get(first)["messages"]], ["phone question", "phone answer"])

    def test_resume_seeds_only_the_session_given(self):
        state.save_settings({"chat_history": True})
        a = chat_sessions.record("aaaaaaaa1", "web", "alpha", "one")
        chat_sessions.record("bbbbbbbb1", "web", "beta", "two")
        with mock.patch("jarvis_core.storage.add_turn") as add:
            self.assertEqual(chat_sessions.resume(a), 1)
        self.assertEqual(add.call_args[0][0]["user"], "alpha")
        self.assertEqual(add.call_args[0][0]["brain"], "local")  # never a cloud brain's history


class ChatSessionRoutes(Routes):
    def test_signed_out_gets_nothing(self):
        for method, url in (("get", "/api/v1/chat/sessions"), ("get", "/api/v1/chat/sessions/aaaaaaaa"),
                            ("post", "/api/v1/chat/sessions/aaaaaaaa/delete"), ("post", "/api/v1/chat/sessions/delete-all"),
                            ("post", "/api/v1/chat/sessions/aaaaaaaa/resume"), ("get", "/api/v1/diag/client-stats")):
            reply = getattr(self.client, method)(url)  # no cookie, no device header, no token
            self.assertEqual(reply.status_code, 401, (url, reply.status_code))

    def test_a_paired_phone_cannot_delete_history_or_read_client_stats(self):
        state.save_settings({"chat_history": True})
        sid = chat_sessions.record("aaaaaaaa1", "web", "private", "text")
        for url, body in (("/api/v1/chat/sessions/aaaaaaaa1/delete", {}),
                          ("/api/v1/chat/sessions/delete-all", {"confirmed": True})):
            reply = self.client.post(url, json=body, headers=PHONE)
            self.assertEqual(reply.status_code, 403, url)
        self.assertIsNotNone(chat_sessions.get(sid))
        self.assertEqual(self.client.get("/api/v1/diag/client-stats", headers=PHONE).status_code, 403)

    def test_a_phone_without_the_assistant_grant_cannot_read_history(self):
        from jarvis_core import app_devices

        state.save_settings({"chat_history": True})
        chat_sessions.record("aaaaaaaa1", "web", "private", "text")
        with mock.patch.object(app_devices, "allowed", return_value=False):
            self.assertEqual(self.client.get("/api/v1/chat/sessions", headers=PHONE).status_code, 403)
            self.assertEqual(self.client.get("/api/v1/chat/sessions/aaaaaaaa1", headers=PHONE).status_code, 403)

    def test_delete_all_needs_confirmation_even_on_the_pc(self):
        from jarvis_server import web

        state.save_settings({"chat_history": True})
        chat_sessions.record("aaaaaaaa1", "web", "x", "y")
        with mock.patch.object(web, "authorized", return_value=True), mock.patch.object(
                web, "caller", return_value=permissions.Caller("desktop", "", True)):
            self.assertEqual(self.client.post("/api/v1/chat/sessions/delete-all", json={}).status_code, 400)
            self.assertEqual(self.client.post("/api/v1/chat/sessions/delete-all", json={"confirmed": True}).json()["deleted"], 1)

    def test_a_traversal_id_in_the_url_is_a_404_not_a_read(self):
        from jarvis_server import web

        (state.ROOT / "secret.json").write_text(json.dumps({"id": "aaaaaaaa1", "messages": []}), encoding="utf-8")
        with mock.patch.object(web, "authorized", return_value=True), mock.patch.object(
                web, "caller", return_value=permissions.Caller("desktop", "", True)):
            for bad in ("..%2Fsecret", "..%5Csecret", "%2e%2e/secret", "aaaaaaaa1.json"):
                self.assertIn(self.client.get(f"/api/v1/chat/sessions/{bad}").status_code, (404, 405), bad)

    @unittest.skipUnless(sys.platform != "win32", "POSIX file modes (Windows uses the folder's ACL: see the review)")
    def test_session_files_are_not_world_readable(self):
        state.save_settings({"chat_history": True})
        chat_sessions.record("aaaaaaaa1", "web", "x", "y")
        mode = (chat_sessions.folder() / "aaaaaaaa1.json").stat().st_mode & 0o077
        self.assertEqual(mode, 0)


class PermissionsFailClosed(IsolatedState):
    def test_unreadable_rule_input_counts_as_turning_the_lock_screen_on(self):
        phone = permissions.Caller("phone", "dev1", False)
        with mock.patch("jarvis_core.app_devices.allowed", return_value=True):
            for action in ("settings.secure_screen", "settings.secure_screen_control"):
                self.assertEqual(permissions.authorize(action, {}, phone)[1], 403)  # no body read: judged as "on"
                self.assertEqual(permissions.authorize(action, {"on": True, "confirmed": True}, phone)[1], 403)
                self.assertIsNone(permissions.authorize(action, {"on": False}, phone))  # off stays open to a phone
                self.assertIsNone(permissions.authorize(action, {"on": False}, phone))


class FilePathsHostile(unittest.TestCase):
    def test_windows_spellings_of_device_names_are_refused(self):
        from jarvis_core import connect_files as cf

        for bad in ("nul ", "NUL", "nul.txt", "NUL .txt", "con ", "aux", "com1 ", "lpt1.log", "conin$", "CONOUT$",
                    "a/nul /b", "docs/trailing.", "docs/trailing ", r"x\..\y", "../x", "a/../b", "C:/x", "a:b", "//server/share",
                    r"\\server\share", "file.txt::$DATA", "a/./b"):
            with self.assertRaises(ValueError, msg=repr(bad)):
                cf._clean_rel(bad)
        with self.assertRaises(ValueError):
            cf.check_name("nul ")
        for good in ("notes.txt", "my folder/sub", "a.b.c", "console.log"):
            cf._clean_rel(good)
        self.assertEqual(cf._clean_rel("a/b"), ["a", "b"])
        self.assertEqual(cf._clean_rel(""), [])


class LanGuardDuplicateHeaders(unittest.TestCase):
    """The LAN guard verifies the device key it reads from the headers; the app must read the same one. A repeated
    X-Jarvis-Device / X-Jarvis-Sig header showed the guard one value and the app another (the VPN guard refuses repeats)."""

    def test_repeated_device_or_signature_headers_are_refused(self):
        from jarvis_core import connect_lan

        base = [(b"host", b"x"), (b"x-jarvis-device", b"A"), (b"x-jarvis-sig", b"1.2.3")]
        for extra in ((b"x-jarvis-device", b"B"), (b"x-jarvis-sig", b"4.5.6"), (b"host", b"y")):
            scope = {"type": "http", "method": "GET", "path": "/api/v1/status", "client": ("192.168.1.9", 5000),
                     "server": ("192.168.1.2", 8766), "headers": [*base, extra]}
            with mock.patch.object(connect_lan, "home_addresses", return_value=["192.168.1.2"]):
                why = connect_lan.LanGuard.refusal(scope)
            self.assertEqual(why[0], 400, extra)


class ExportKeepsUnlockPrivate(unittest.TestCase):
    ROOT = Path(__file__).resolve().parents[1]
    PRIVATE_NAMES = ("unlock_agent.py", "setup-unlock.ps1", "setup-boot-start.ps1", "trust-phone.ps1",
                     "secure_desktop_probe.py", "run-secure-desktop-probe.ps1")

    def test_no_public_file_is_the_unlock_helper_or_its_installers(self):
        from scripts import export_public_repo

        listed = ["unlock_agent.py", "scripts/setup-unlock.ps1", "scripts/setup-boot-start.ps1", "scripts/trust-phone.ps1",
                  "scripts/secure_desktop_probe.py", "scripts/run-secure-desktop-probe.ps1", "backup/x.json",
                  "jarvis_core/unlock.py", "docs/v2/MORNING_REPORT_2026.md"]
        with mock.patch.object(export_public_repo, "git", return_value="\n".join(listed)):
            kept = export_public_repo.public_files()
        self.assertEqual(kept, ["jarvis_core/unlock.py"])  # the client side only: it needs the helper to do anything

    def test_the_real_export_list_has_no_copy_of_the_helper_anywhere(self):
        from scripts import export_public_repo

        for path in export_public_repo.public_files():
            self.assertNotIn(Path(path).name, self.PRIVATE_NAMES, path)

    def test_no_public_source_imports_the_helper(self):
        from scripts import export_public_repo

        for path in export_public_repo.public_files():
            if path.endswith(".py") and not path.startswith("tests/"):
                text = (self.ROOT / path).read_text(encoding="utf-8", errors="replace")
                self.assertNotRegex(text, r"(?m)^\s*(import|from)\s+unlock_agent\b", path)

    def test_a_build_without_the_helper_cannot_use_lock_screen_control(self):
        from jarvis_core import secure_screen, unlock

        with mock.patch.object(secure_screen, "HOME", self.ROOT / "no-such-folder"):
            self.assertFalse(secure_screen.available())
            self.assertFalse(secure_screen.request_input({"action": "tap"})["ok"])
        self.assertFalse(unlock.request_unlock(0.1, self.ROOT / "no-such-folder")["ok"])
        self.assertFalse(unlock.request_switch("a", 0.1, self.ROOT / "no-such-folder")["ok"])

    def test_the_payload_stager_never_stages_the_helper(self):
        from scripts import stage_payload

        files = ["unlock_agent.py", "scripts/setup-unlock.ps1", "scripts/setup-boot-start.ps1", "scripts/trust-phone.ps1",
                 "voice_call_server.py", "jarvis_core/unlock.py"]
        chosen = stage_payload.selected(files)
        self.assertIn("voice_call_server.py", chosen)
        for private in files[:4]:
            self.assertNotIn(private, chosen)


if __name__ == "__main__":
    unittest.main()
