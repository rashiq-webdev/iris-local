"""The Android side of lock-screen control (LockControlTest.kt) against the helper's own Python.

1. lock_control_fixtures.json was made by unlock_agent.control_message and signed in Python: its messages must still be what the
   helper builds today (so a change to the helper's format breaks this test, and tells you to change the phone too).
2. When the Android unit tests have run, they leave what the phone signs in the temp folder; the helper's check_control must accept it.
"""
import base64
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
FIXTURES = ROOT / "android" / "app" / "src" / "test" / "resources" / "lock_control_fixtures.json"

try:
    import unlock_agent
except (ImportError, AttributeError):  # private build only; and it needs the Windows DLLs, so it does not load on Linux
    unlock_agent = None


@unittest.skipUnless(unlock_agent and FIXTURES.exists(), "the unlock helper is in the owner's private build only")
class AndroidLockControl(unittest.TestCase):
    def setUp(self):
        unlock_agent._control_seen.clear()

    def test_the_fixture_messages_are_what_the_helper_builds_today(self):
        fixture = json.loads(FIXTURES.read_text(encoding="utf-8"))
        for case in fixture["cases"]:
            message = unlock_agent.control_message(fixture["device"], fixture["nonce"], fixture["time"], case["action"], case["payload"])
            self.assertEqual(message.hex(), case["message_hex"], case)

    def test_the_helper_accepts_the_python_signed_fixtures(self):
        fixture = json.loads(FIXTURES.read_text(encoding="utf-8"))
        spki = base64.b64decode(fixture["spki"])
        self.assertEqual(unlock_agent.fingerprint_of(spki), fixture["device"])
        for case in fixture["cases"]:
            control = {"device": fixture["device"], "nonce": fixture["nonce"], "time": fixture["time"], "action": case["action"],
                       "sig": case["sig"], **case["payload"]}
            self.assertEqual(unlock_agent.check_control(control, {fixture["device"]: spki}, now=fixture["time"] + 1)[1], "ok", case)
            unlock_agent._control_seen.clear()

    @unittest.skipUnless(Path(tempfile.gettempdir(), "lock_control_kotlin_signed.json").exists(), "run the Android unit tests first")
    def test_the_helper_accepts_what_the_android_code_signs(self):
        produced = json.loads(Path(tempfile.gettempdir(), "lock_control_kotlin_signed.json").read_text(encoding="utf-8"))
        spki = base64.b64decode(produced["spki"])
        self.assertEqual(unlock_agent.fingerprint_of(spki), produced["device"])
        for body in produced["bodies"]:
            result, why = unlock_agent.check_control(body, {produced["device"]: spki}, now=body["time"] + 1)  # the file may be older than the 10 s window
            self.assertEqual(why, "ok", body["action"])
            self.assertIsNotNone(result)


if __name__ == "__main__":
    unittest.main()
