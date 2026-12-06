"""The owner's switch for the PC-sound worker (GET/POST /api/v1/settings/audio-engine)."""
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from jarvis_core import permissions, state, audio_stream  # noqa: E402
from tests.test_core import IsolatedState  # noqa: E402
from tests.test_local_only import device_patches  # noqa: E402

URL = "/api/v1/settings/audio-engine"


class AudioEngineRoute(IsolatedState):
    def setUp(self):
        super().setUp()
        import voice_call_server as server
        from starlette.testclient import TestClient

        self.client = TestClient(server.build_app(), client=("127.0.0.1", 50123), raise_server_exceptions=False)
        for patch in device_patches():
            patch.start()
            self.addCleanup(patch.stop)

    def desktop(self):
        from jarvis_server import web

        for patch in (mock.patch.object(web, "authorized", return_value=True),
                      mock.patch.object(web, "caller", return_value=permissions.Caller("desktop", "", True))):
            patch.start()
            self.addCleanup(patch.stop)

    def test_signed_out_is_401_for_read_and_write(self):
        self.assertEqual(self.client.get(URL).status_code, 401)
        self.assertEqual(self.client.post(URL, json={"engine": "rust", "confirmed": True}).status_code, 401)
        self.assertEqual(state.load_settings()["audio_engine"], "python")

    def test_a_phone_cannot_change_it(self):
        reply = self.client.post(URL, json={"engine": "rust", "confirmed": True}, headers={"X-Jarvis-Device": "phone"})
        self.assertEqual(reply.status_code, 403)
        self.assertEqual(state.load_settings()["audio_engine"], "python")

    def test_status_reports_python_by_default(self):
        self.desktop()
        data = self.client.get(URL).json()
        self.assertEqual((data["engine"], data["accepted"], data["using"]), ("python", False, "python"))

    def test_native_needs_a_confirmation_and_auto_records_acceptance(self):
        self.desktop()
        self.assertEqual(self.client.post(URL, json={"engine": "auto"}).status_code, 400)
        self.assertEqual(state.load_settings()["audio_engine"], "python")
        with mock.patch.object(audio_stream, "native_worker_path", return_value=None):
            reply = self.client.post(URL, json={"engine": "auto", "confirmed": True})
        self.assertEqual(reply.status_code, 200)
        settings = state.load_settings()
        self.assertEqual((settings["audio_engine"], settings["audio_engine_native_accepted"]), ("auto", True))
        self.assertEqual((reply.json()["using"], reply.json()["installed"]), ("python", False))  # no exe: still Python

    def test_rust_does_not_record_acceptance_and_python_needs_no_confirmation(self):
        self.desktop()
        self.assertEqual(self.client.post(URL, json={"engine": "rust", "confirmed": True}).status_code, 200)
        self.assertFalse(state.load_settings()["audio_engine_native_accepted"])
        self.assertEqual(self.client.post(URL, json={"engine": "python"}).status_code, 200)
        self.assertEqual(state.load_settings()["audio_engine"], "python")

    def test_only_the_three_engines_are_accepted(self):
        self.desktop()
        for bad in ({}, {"engine": "gpu"}, {"engine": None}, {"engine": 1}, [], "rust"):
            self.assertEqual(self.client.post(URL, json=bad).status_code, 400, bad)
        self.assertEqual(state.load_settings()["audio_engine"], "python")

    def test_the_choice_is_audited(self):
        self.desktop()
        self.client.post(URL, json={"engine": "rust", "confirmed": True})
        self.assertIn("chosen", state.AUDIT.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
