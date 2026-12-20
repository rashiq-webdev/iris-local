"""Encrypted typing, the server's part: the helper's PUBLIC typing key for the phone to pin, and the relay of an `etext` request
(still never plaintext `text`)."""
import sys as _sys
import unittest as _unittest

if _sys.platform != "win32":
    raise _unittest.SkipTest("Windows-only feature: not available on Linux yet (see docs/linux/LINUX_SUPPORT.md)")
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from jarvis_core import app_devices, secure_screen, state
from tests.test_secure_screen import FakeHelper
from tests.test_secure_screen_control import SIGNED, URL, Routes, as_phone

KEY_URL = "/api/v1/screen/secure/key"
PUBLIC = "04" + "ab" * 64
ETEXT = {"device": SIGNED["device"], "nonce": SIGNED["nonce"], "time": SIGNED["time"], "action": "etext", "sig": "MEUCIQ",
         "eph": PUBLIC, "ct": "00" * 256, "tag": "11" * 32}


class TextKeyFile(unittest.TestCase):
    def test_a_good_public_key_is_returned_with_the_fingerprint_the_phone_shows(self):
        with tempfile.TemporaryDirectory() as folder:
            Path(folder, "enc.pub").write_text(PUBLIC + "\n", encoding="utf-8")
            found = secure_screen.text_key(Path(folder))
        self.assertEqual(found["public"], PUBLIC)
        self.assertRegex(found["fingerprint"], r"^[0-9A-F]{4}(-[0-9A-F]{4}){4}$")

    def test_missing_or_malformed_means_no_key(self):
        with tempfile.TemporaryDirectory() as folder:
            self.assertIsNone(secure_screen.text_key(Path(folder)))
            for bad in ("", "04" + "ab" * 63, "03" + "ab" * 64, "04" + "zz" * 64, "{}"):
                Path(folder, "enc.pub").write_text(bad, encoding="utf-8")
                self.assertIsNone(secure_screen.text_key(Path(folder)), bad)


class KeyRoute(Routes):
    def setUp(self):
        super().setUp()
        patch = mock.patch.object(secure_screen, "text_key", return_value={"public": PUBLIC, "fingerprint": "AAAA-BBBB-CCCC-DDDD-EEEE"})
        self.key = patch.start()
        self.addCleanup(patch.stop)

    def test_signed_out_is_401(self):
        self.assertEqual(self.client.get(KEY_URL).status_code, 401)

    def test_a_granted_phone_with_control_on_gets_the_key(self):
        self.both_on()
        self.as_caller(as_phone())
        reply = self.client.get(KEY_URL)
        self.assertEqual((reply.status_code, reply.json()["public"]), (200, PUBLIC))

    def test_not_for_a_pc_session_or_with_control_off_or_without_the_grants(self):
        from jarvis_core import permissions

        self.both_on()
        self.as_caller(permissions.Caller("desktop", "", True))
        self.assertEqual(self.client.get(KEY_URL).status_code, 403)
        self.as_caller(as_phone())
        for missing in ("screen.view", "screen.secure"):
            with mock.patch.object(app_devices, "allowed", side_effect=lambda d, grant, m=missing: grant != m):
                self.assertEqual(self.client.get(KEY_URL).status_code, 403, missing)
        state.save_settings({"secure_screen_control": False})
        self.assertEqual(self.client.get(KEY_URL).json()["reason"], "off")

    def test_an_older_helper_without_a_key_says_how_to_fix_it(self):
        self.both_on()
        self.as_caller(as_phone())
        self.key.return_value = None
        reply = self.client.get(KEY_URL)
        self.assertEqual((reply.status_code, reply.json()["reason"]), (503, "no_key"))

    def test_an_encrypted_text_is_relayed_unchanged_and_an_unreadable_one_is_422(self):
        self.both_on()
        self.as_caller(as_phone())
        self.assertEqual(self.client.post(URL, json=ETEXT).status_code, 200)
        self.assertEqual(self.relayed.call_args[0][0], ETEXT)
        self.relayed.return_value = {"ok": False, "reason": "bad_text", "detail": "couldn't read that"}
        self.assertEqual(self.client.post(URL, json=ETEXT).status_code, 422)


class Relay(unittest.TestCase):
    def test_encrypted_text_reaches_the_helper_but_plain_text_still_does_not(self):
        from tests.test_secure_screen_control import Client  # noqa: F401  (same fake helper folder layout)

        with tempfile.TemporaryDirectory() as folder:
            helper = FakeHelper(Path(folder), answer=lambda n, h: {"ok": True, "detail": "typed"})
            self.addCleanup(helper.close)
            plain = secure_screen.request_input({**SIGNED, "action": "text", "hex": "41"}, 2, Path(folder))
            encrypted = secure_screen.request_input(dict(ETEXT), 2, Path(folder))
            self.assertEqual((plain["ok"], plain["reason"]), (False, "text_off"))
            self.assertTrue(encrypted["ok"])
            self.assertEqual(len(helper.seen), 1)


if __name__ == "__main__":
    unittest.main()
