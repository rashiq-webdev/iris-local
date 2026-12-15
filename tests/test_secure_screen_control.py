"""Stage 2 of lock-screen control: the PC server relays ONE phone-signed input to the SYSTEM helper, behind its own gates."""
import sys as _sys
import unittest as _unittest

if _sys.platform != "win32":
    raise _unittest.SkipTest("Windows-only feature: not available on Linux yet (see docs/linux/LINUX_SUPPORT.md)")
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from jarvis_core import app_devices, permissions, secure_screen, state  # noqa: E402
from tests.test_core import IsolatedState  # noqa: E402
from tests.test_local_only import device_patches  # noqa: E402
from tests.test_secure_screen import FakeHelper  # noqa: E402

URL = "/api/v1/screen/secure/input"
SETTING = "/api/v1/settings/secure-screen-control"
SIGNED = {"device": "3F2A-91C0-AAAA-BBBB-CCCC", "nonce": "n" * 22, "time": 1796470000, "action": "click", "sig": "MEUCIQ", "x": 500, "y": 400}
SECRET = "S3cretPIN-9"


def as_phone():
    return permissions.Caller("phone", "791956b6a7bb", False)


class Client(IsolatedState):
    def test_the_signed_blob_is_relayed_unchanged_and_the_answer_comes_back(self):
        seen = []

        def answer(nonce, home):
            return {"ok": True, "detail": "clicked"}

        with tempfile.TemporaryDirectory() as folder:
            helper = FakeHelper(Path(folder), answer=answer)
            self.addCleanup(helper.close)
            original = Path(folder, "requests")
            real_write = Path.write_text

            def spy(self_path, text, *args, **kwargs):
                if self_path.suffix == ".tmp":
                    seen.append(json.loads(text))
                return real_write(self_path, text, *args, **kwargs)

            with mock.patch.object(Path, "write_text", spy):
                result = secure_screen.request_input(dict(SIGNED), 5, Path(folder))
        self.assertEqual((result["ok"], result["detail"]), (True, "clicked"))
        self.assertEqual(seen[0]["control"], SIGNED)  # byte for byte what the phone signed
        self.assertEqual(seen[0]["action"], "input")
        self.assertEqual(helper.seen, [("input", True)])  # the outer HMAC verified too

    def test_not_installed_and_no_answer_are_explained(self):
        with tempfile.TemporaryDirectory() as folder:
            self.assertIn("isn't set up", secure_screen.request_input(SIGNED, 1, Path(folder))["detail"])
            for name in ("requests", "results", "shots"):
                Path(folder, name).mkdir()
            Path(folder, "key").write_bytes(b"k" * 32)
            result = secure_screen.request_input(SIGNED, 0.3, Path(folder))
            self.assertFalse(result["ok"])
            self.assertEqual(list(Path(folder, "requests").glob("*")), [])  # the unanswered request is withdrawn

    def test_a_free_form_helper_answer_is_clipped_and_typed_text_is_not_added(self):
        with tempfile.TemporaryDirectory() as folder:
            helper = FakeHelper(Path(folder), answer=lambda n, h: {"ok": False, "detail": "x" * 500, "reason": "y" * 99})
            self.addCleanup(helper.close)
            result = secure_screen.request_input(SIGNED, 5, Path(folder))
        self.assertEqual((len(result["detail"]), len(result["reason"])), (80, 20))

    def test_status_reports_control_only_with_viewing_on(self):
        self.assertEqual(secure_screen.status()["control"], False)
        state.save_settings({"secure_screen_control": True})
        self.assertEqual(secure_screen.status()["control"], False)  # viewing is still off
        state.save_settings({"secure_screen_view": True})
        self.assertEqual(secure_screen.status()["control"], True)


class Routes(IsolatedState):
    def setUp(self):
        super().setUp()
        import voice_call_server as server
        from starlette.testclient import TestClient

        self.client = TestClient(server.build_app(), client=("127.0.0.1", 50123), raise_server_exceptions=False)
        for patch in device_patches():
            patch.start()
            self.addCleanup(patch.stop)
        self.relayed = mock.Mock(return_value={"ok": True, "detail": "clicked"})
        for patch in (mock.patch.object(secure_screen, "request_input", self.relayed),
                      mock.patch.object(secure_screen, "available", return_value=True)):
            patch.start()
            self.addCleanup(patch.stop)

    def as_caller(self, caller):
        from jarvis_server import web

        for patch in (mock.patch.object(web, "authorized", return_value=True), mock.patch.object(web, "caller", return_value=caller)):
            patch.start()
            self.addCleanup(patch.stop)

    def both_on(self):
        state.save_settings({"secure_screen_view": True, "secure_screen_control": True})

    def send(self, body=None, **kw):
        return self.client.post(URL, json=SIGNED if body is None else body, **kw)

    def test_the_grant_exists_and_is_off_by_default(self):
        self.assertIn("screen.secure.control", app_devices.CAPABILITIES)
        self.assertNotIn("screen.secure.control", app_devices.DEFAULT_GRANTS)
        self.assertFalse(state.load_settings()["secure_screen_control"])

    def test_signed_out_is_401(self):
        self.assertEqual(self.send().status_code, 401)
        self.relayed.assert_not_called()

    def test_only_a_paired_phone_may_send_input(self):
        self.both_on()
        self.as_caller(permissions.Caller("desktop", "", True))
        self.assertEqual(self.send().status_code, 403)
        self.as_caller(permissions.Caller("web", "", False))
        self.assertEqual(self.send().status_code, 403)
        self.relayed.assert_not_called()

    def test_off_by_default_even_for_a_fully_granted_phone(self):
        self.as_caller(as_phone())
        reply = self.send()
        self.assertEqual((reply.status_code, reply.json()["reason"]), (403, "off"))
        state.save_settings({"secure_screen_control": True})  # control on but viewing off
        self.assertEqual(self.send().json()["reason"], "off")
        state.save_settings({"secure_screen_control": False, "secure_screen_view": True})  # viewing on but control off
        self.assertEqual(self.send().json()["reason"], "off")
        self.relayed.assert_not_called()

    def test_each_of_the_three_grants_is_needed(self):
        self.both_on()
        self.as_caller(as_phone())
        for missing in ("screen.view", "screen.secure", "screen.secure.control"):
            with mock.patch.object(app_devices, "allowed", side_effect=lambda d, grant, m=missing: grant != m):
                self.assertEqual(self.send().status_code, 403, missing)
        self.relayed.assert_not_called()
        self.assertEqual(self.send().status_code, 200)

    def test_paused_and_safe_mode_refuse(self):
        self.both_on()
        self.as_caller(as_phone())
        with mock.patch.object(state, "paused", return_value=True):
            self.assertIn(self.send().status_code, (403, 409))
        state.save_settings({"mode": "safe"})
        self.assertIn(self.send().status_code, (403, 409))
        self.relayed.assert_not_called()

    def test_the_body_must_be_small_json_object(self):
        self.both_on()
        self.as_caller(as_phone())
        self.assertEqual(self.client.post(URL, content=b"x=1", headers={"content-type": "text/plain"}).status_code, 415)
        self.assertEqual(self.client.post(URL, content=b"{not json", headers={"content-type": "application/json"}).status_code, 400)
        self.assertEqual(self.client.post(URL, json=[1, 2]).status_code, 400)
        self.assertEqual(self.client.post(URL, json={"hex": "41" * 3000}).status_code, 413)
        self.relayed.assert_not_called()

    def test_not_installed_is_503(self):
        self.both_on()
        self.as_caller(as_phone())
        with mock.patch.object(secure_screen, "available", return_value=False):
            reply = self.send()
        self.assertEqual((reply.status_code, reply.json()["reason"]), (503, "not_installed"))

    def test_a_good_request_is_relayed_with_exactly_the_body(self):
        self.both_on()
        self.as_caller(as_phone())
        reply = self.send()
        self.assertEqual((reply.status_code, reply.json()), (200, {"ok": True, "detail": "clicked"}))
        self.relayed.assert_called_once_with(SIGNED)

    def test_helper_answers_map_to_plain_statuses(self):
        self.both_on()
        self.as_caller(as_phone())
        for answer, status in (({"ok": False, "detail": "not authorised"}, 403),
                               ({"ok": False, "detail": "x", "reason": "not_locked"}, 409),
                               ({"ok": False, "detail": "input failed"}, 502)):
            self.relayed.return_value = answer
            self.assertEqual(self.send().status_code, status, answer)

    def test_typed_text_never_reaches_the_audit_log(self):
        self.both_on()
        self.as_caller(as_phone())
        secret_hex = SECRET.encode().hex()
        self.send({**SIGNED, "action": "text", "hex": secret_hex})
        audit = state.AUDIT.read_text(encoding="utf-8")
        self.assertNotIn(secret_hex, audit)
        self.assertNotIn(SECRET, audit)
        self.assertNotIn("MEUCIQ", audit)  # nor the signature
        self.assertIn("secure_screen", audit)

    def test_audit_is_one_line_per_ten_seconds_not_one_per_event(self):
        from jarvis_server import api_v1

        self.both_on()
        self.as_caller(as_phone())
        api_v1._control_audit["at"], api_v1._control_audit["count"] = 0.0, 0
        for _ in range(8):
            self.send()
        lines = [line for line in state.AUDIT.read_text(encoding="utf-8").splitlines() if '"outcome": "control"' in line]
        self.assertEqual(len(lines), 1)

    def test_allowed_keystrokes_are_not_audited_one_by_one_but_refusals_are(self):
        self.both_on()
        self.as_caller(as_phone())
        for _ in range(5):
            self.send({**SIGNED, "action": "key", "key": "enter"})
        audit = state.AUDIT.read_text(encoding="utf-8") if state.AUDIT.exists() else ""
        self.assertEqual(audit.count('"kind": "direct_action"'), 0, audit)  # no "allowed" line per keystroke
        with mock.patch.object(state, "paused", return_value=True):
            self.send()
        self.assertIn('"outcome": "refused"', state.AUDIT.read_text(encoding="utf-8"))  # a refusal is always recorded

    # ------------------------------------------------------------------ the setting
    def test_turning_viewing_off_turns_control_off_and_it_stays_off(self):
        state.save_settings({"secure_screen_view": True, "secure_screen_control": True})
        self.as_caller(permissions.Caller("desktop", "", True))
        self.assertEqual(self.client.post("/api/v1/settings/secure-screen", json={"on": False, "confirmed": True}).status_code, 200)
        self.assertFalse(state.load_settings()["secure_screen_control"])
        self.client.post("/api/v1/settings/secure-screen", json={"on": True, "confirmed": True})
        self.assertTrue(state.load_settings()["secure_screen_view"])
        self.assertFalse(state.load_settings()["secure_screen_control"])  # coming back needs its own confirmation

    def test_turning_control_on_needs_this_pc_a_confirmation_and_viewing_on(self):
        self.as_caller(as_phone())
        self.assertEqual(self.client.post(SETTING, json={"on": True, "confirmed": True}).status_code, 403)  # not this PC
        self.as_caller(permissions.Caller("desktop", "", True))
        self.assertEqual(self.client.post(SETTING, json={"on": True}).status_code, 400)  # not confirmed
        self.assertEqual(self.client.post(SETTING, json={"on": True, "confirmed": True}).status_code, 409)  # viewing is off
        state.save_settings({"secure_screen_view": True})
        reply = self.client.post(SETTING, json={"on": True, "confirmed": True})
        self.assertEqual((reply.status_code, reply.json()["on"]), (200, True))
        self.assertTrue(state.load_settings()["secure_screen_control"])

    def test_a_phone_can_turn_control_off_even_while_paused(self):
        state.save_settings({"secure_screen_view": True, "secure_screen_control": True})
        self.as_caller(as_phone())
        with mock.patch.object(state, "paused", return_value=True):
            self.assertEqual(self.client.post(SETTING, json={"on": False}).status_code, 200)
        self.assertFalse(state.load_settings()["secure_screen_control"])

    def test_the_value_must_be_a_real_boolean(self):
        self.as_caller(permissions.Caller("desktop", "", True))
        for bad in ({"on": "yes", "confirmed": True}, {"on": 1, "confirmed": True}, {}, []):
            self.assertEqual(self.client.post(SETTING, json=bad).status_code, 400, bad)


class TypedTextFolder(unittest.TestCase):
    """Typed text (a PIN) waits in requests\ as hex: the server refuses to type while other accounts can read that folder."""

    def test_an_unreadable_or_missing_folder_counts_as_not_private(self):
        with tempfile.TemporaryDirectory() as folder:
            self.assertFalse(secure_screen.requests_private(Path(folder)))  # no requests folder
            Path(folder, "requests").mkdir()
            with mock.patch.dict(sys.modules, {"win32security": None}):
                self.assertFalse(secure_screen.requests_private(Path(folder)))  # cannot check, so no

    def test_typing_is_off_until_it_can_be_encrypted_and_taps_still_work(self):
        self.assertFalse(secure_screen.TEXT_ENABLED)
        with tempfile.TemporaryDirectory() as folder:
            helper = FakeHelper(Path(folder), answer=lambda n, h: {"ok": True, "detail": "ok"})
            self.addCleanup(helper.close)
            text = secure_screen.request_input({**SIGNED, "action": "text", "hex": "41"}, 2, Path(folder))
            click = secure_screen.request_input(dict(SIGNED), 2, Path(folder))
            self.assertEqual((text["ok"], text["reason"]), (False, "text_off"))
            self.assertTrue(click["ok"])
            self.assertEqual(len(helper.seen), 1)  # only the click reached the helper

    def test_when_typing_is_on_it_is_refused_while_the_folder_is_not_private(self):
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(secure_screen, "TEXT_ENABLED", True):
            helper = FakeHelper(Path(folder), answer=lambda n, h: {"ok": True, "detail": "ok"})
            self.addCleanup(helper.close)
            with mock.patch.object(secure_screen, "requests_private", return_value=False):
                text = secure_screen.request_input({**SIGNED, "action": "text", "hex": "41"}, 2, Path(folder))
            self.assertEqual((text["ok"], text["reason"]), (False, "unsafe_folder"))
            self.assertEqual(helper.seen, [])
            with mock.patch.object(secure_screen, "requests_private", return_value=True):
                self.assertTrue(secure_screen.request_input({**SIGNED, "action": "text", "hex": "41"}, 2, Path(folder))["ok"])

    def test_a_request_does_not_wait_forever_for_the_one_before_it(self):
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(secure_screen, "LOCK_WAIT", 0.2):
            Path(folder, "key").write_bytes(b"k" * 32)
            secure_screen._lock.acquire()  # noqa: SLF001 - another request is in progress
            try:
                result = secure_screen.request_input(dict(SIGNED), 5, Path(folder))
            finally:
                secure_screen._lock.release()  # noqa: SLF001
        self.assertEqual((result["ok"], result["reason"]), (False, "busy"))

    @unittest.skipUnless(sys.platform == "win32", "Windows ACLs")
    def test_a_real_folder_is_private_only_without_inherited_user_read(self):
        import subprocess

        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder, "requests")
            target.mkdir()
            flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            # Make it explicitly readable by Users (S-1-5-32-545) and check that is noticed.
            subprocess.run(["icacls", str(target), "/grant", "*S-1-5-32-545:(OI)(CI)R"], capture_output=True, creationflags=flags, check=True)
            self.assertFalse(secure_screen.requests_private(Path(folder)))
            subprocess.run(["icacls", str(target), "/grant", "*S-1-5-4:(OI)(CI)R"], capture_output=True, creationflags=flags, check=True)  # INTERACTIVE
            subprocess.run(["icacls", str(target), "/remove", "*S-1-5-32-545"], capture_output=True, creationflags=flags)
            self.assertFalse(secure_screen.requests_private(Path(folder)))  # any other account counts, not just Users
            subprocess.run(["icacls", str(target), "/remove", "*S-1-5-4"], capture_output=True, creationflags=flags)
            # No inheritance, only the current user: private.
            subprocess.run(["icacls", str(target), "/inheritance:r"], capture_output=True, creationflags=flags, check=True)
            me = __import__("os").environ["USERNAME"]
            subprocess.run(["icacls", str(target), "/grant:r", f"{me}:(OI)(CI)F"], capture_output=True, creationflags=flags, check=True)
            subprocess.run(["icacls", str(target), "/remove", "*S-1-5-32-545"], capture_output=True, creationflags=flags)
            self.assertTrue(secure_screen.requests_private(Path(folder)))


@unittest.skipUnless(__import__("importlib").util.find_spec("unlock_agent"), "the unlock helper is in the owner's private build only")
class HelperIds(unittest.TestCase):
    def test_the_helpers_fingerprint_is_the_one_the_server_and_phone_show(self):
        import base64

        import unlock_agent
        from cryptography.hazmat.primitives import serialization
        from cryptography.hazmat.primitives.asymmetric import ec

        from jarvis_core import connect_identity

        spki = ec.generate_private_key(ec.SECP256R1()).public_key().public_bytes(
            serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
        self.assertEqual(unlock_agent.fingerprint_of(spki), connect_identity.fingerprint(base64.b64encode(spki).decode()))


if __name__ == "__main__":
    unittest.main()
