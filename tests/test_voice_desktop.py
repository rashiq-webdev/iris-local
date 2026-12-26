"""The PC microphone's own voiceprint for Jarvis Desktop (parity follow-up to v2 6.6: voice-lock enrolment)."""
import json
import os
from pathlib import Path
import sys
import unittest
from unittest import mock

import numpy

PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT))

from jarvis_core import speech, state, voiceprint  # noqa: E402
from tests.test_core import IsolatedState  # noqa: E402

LOCAL = ("127.0.0.1", 50123)


def unit(*values):
    vector = numpy.zeros(192, dtype="float32")
    vector[: len(values)] = values
    return (vector / numpy.linalg.norm(vector)).tolist()


PHONE_VOICE = [unit(1, 0.1, 0), unit(1, 0.12, 0.02), unit(1, 0.09, -0.01)]   # the main print (taught on the phone)
PC_VOICE = [unit(0.1, 1, 0), unit(0.12, 1, 0.02), unit(0.09, 1, -0.02)]     # the same person through the PC mic


class DesktopVoiceprintTests(IsolatedState):
    def setUp(self):
        super().setUp()
        patch = mock.patch.object(voiceprint, "PRINT_FILE", self.root / "voiceprint.json")
        patch.start()
        self.addCleanup(patch.stop)

    def speak(self, vector, source):
        speech = numpy.ones(int(1.5 * voiceprint.RATE), dtype="float32")
        with mock.patch.object(voiceprint, "embed", return_value=numpy.asarray(vector, dtype="float32")):
            return voiceprint.verify(speech, speech, source=source)

    def test_the_pc_print_sits_next_to_the_main_one(self):
        voiceprint.enroll(PHONE_VOICE)
        main_before = json.loads(voiceprint.PRINT_FILE.read_text())["embedding"]
        voiceprint.enroll_desktop(PC_VOICE)
        saved = json.loads(voiceprint.PRINT_FILE.read_text())
        self.assertEqual(saved["embedding"], main_before)                        # the main print is untouched
        self.assertEqual(saved["desktop"]["clips"], 3)
        self.assertEqual(voiceprint.status()["desktop"]["clips"], 3)
        # Through the PC mic the user matches the PC print; the call page still uses the main print.
        self.assertTrue(self.speak(PC_VOICE[0], "desktop")["ok"])
        self.assertFalse(self.speak(PC_VOICE[0], "web")["ok"])
        self.assertTrue(self.speak(PHONE_VOICE[0], "web")["ok"])
        voiceprint.reset_desktop()
        self.assertIsNone(voiceprint.status()["desktop"])
        self.assertTrue(voiceprint.status()["enrolled"])                         # only the PC print went

    def test_without_a_pc_print_desktop_uses_the_main_one(self):
        voiceprint.enroll(PHONE_VOICE)
        self.assertTrue(self.speak(PHONE_VOICE[1], "desktop")["ok"])

    def test_the_first_print_can_come_from_the_pc(self):
        voiceprint.enroll_desktop(PC_VOICE)
        self.assertTrue(voiceprint.status()["enrolled"])
        self.assertTrue(state.load_settings()["voice_lock"])
        with self.assertRaises(ValueError):
            voiceprint.enroll_desktop(PC_VOICE[:2])                              # too few phrases

    def test_desktop_app_teaches_only_the_pc_print(self):
        from tests.web_client import TestClient

        import voice_call_server as server

        token_file = self.root / "local-hud-token"
        token_file.write_text("t0ken", encoding="utf-8")
        with mock.patch.object(server, "_sessions", server._SessionStore(self.root / "web-sessions.json")), \
                mock.patch.object(server, "LOCAL_TOKEN", token_file):
            client = TestClient(server.build_app(), client=LOCAL)
            session = client.post("/api/v1/session", json={"token": "t0ken"}).json()["session"]
            headers = {"Authorization": f"Bearer {session}"}
            voiceprint.enroll(PHONE_VOICE)
            main_before = json.loads(voiceprint.PRINT_FILE.read_text())["embedding"]
            clips = iter(PC_VOICE)
            with mock.patch.object(voiceprint, "clip_embedding", lambda audio: (next(clips), 2.0)):
                for index in range(3):
                    reply = client.post(f"/api/v1/voice/enroll?index={index}", content=b"\x01\x00" * 16000,
                                        headers=headers)
                    self.assertEqual(reply.status_code, 200, reply.text)
            status = client.post("/api/v1/voice/save", headers=headers).json()
            self.assertEqual(status["desktop"]["clips"], 3)
            self.assertEqual(json.loads(voiceprint.PRINT_FILE.read_text())["embedding"], main_before)
            reset = client.post("/api/v1/voice/lock", json={"action": "reset_desktop"}, headers=headers).json()
            self.assertIsNone(reset["desktop"])
            self.assertTrue(reset["enrolled"])

    def test_voice_that_was_left_out_at_set_up_says_where_to_add_it(self):
        from tests.web_client import TestClient

        import voice_call_server as server

        token_file = self.root / "local-hud-token"
        token_file.write_text("t0ken", encoding="utf-8")
        missing = ModuleNotFoundError("No module named 'faster_whisper'", name="faster_whisper")
        broken = ImportError("DLL load failed while importing _ext: The specified module could not be found.")
        other = ModuleNotFoundError("No module named 'openjarvis'", name="openjarvis")
        with mock.patch.object(server, "_sessions", server._SessionStore(self.root / "web-sessions.json")), \
                mock.patch.object(server, "LOCAL_TOKEN", token_file):
            client = TestClient(server.build_app(), client=LOCAL)
            session = client.post("/api/v1/session", json={"token": "t0ken"}).json()["session"]
            headers = {"Authorization": f"Bearer {session}"}
            empty = self.root / "Windows"
            with mock.patch.dict("os.environ", {"SystemRoot": str(empty)}):
                self.assertIn("Visual C++", speech.problem(broken))
            (empty / "System32").mkdir(parents=True)
            for name in ("msvcp140.dll", "msvcp140_1.dll"):
                (empty / "System32" / name).write_bytes(b"")
            self.enterContext(mock.patch.object(speech.os, "environ", {**os.environ, "SystemRoot": str(empty)}))
            for error, says in ((missing, "Settings, Voice"), (broken, "Repair Iris"), (other, "openjarvis")):
                for path, name in (("/api/v1/voice/enroll?index=0", "clip_embedding"), ("/api/v1/voice", "gate")):
                    with self.subTest(path=path, error=str(error)), mock.patch.object(voiceprint, name, side_effect=error):
                        reply = client.post(path, content=b"\x01\x00" * 16000, headers=headers)
                    self.assertEqual(reply.status_code, 500, reply.text)
                    self.assertIn(says, reply.json()["error"])
                    self.assertEqual("No module" in reply.json()["error"], error is other)


if __name__ == "__main__":
    unittest.main()
