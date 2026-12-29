"""Spoken approvals from Iris Desktop's Live call: only the owner's clear yes/no answers the approval waiting."""
from pathlib import Path
import sys
import threading
import unittest
from unittest import mock

PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT))

from jarvis_core import app_devices, voice_answer, voiceprint  # noqa: E402
from tests.test_core import IsolatedState  # noqa: E402

LOCAL = ("127.0.0.1", 50123)
PCM = b"\x10\x00" * 16000  # 1 s; the voice checks are mocked


class MatchTests(unittest.TestCase):
    def test_only_a_whole_clear_answer_counts(self):
        for said in ("Yes.", "yes, Iris", "Iris, yes", "yes, Jarvis", "Allow it!", "Go ahead", "ஆமா"):
            self.assertEqual(voice_answer.classify(said), "yes", said)
        for said in ("No.", "Don't.", "No, don't", "Cancel", "வேண்டாம்"):
            self.assertEqual(voice_answer.classify(said), "no", said)
        for said in ("OK", "okay", "yes but first open chrome", "Iris", "say yes or no", "", "I guess", "no yes"):
            self.assertIsNone(voice_answer.classify(said), said)


class RouteTests(IsolatedState):
    def setUp(self):
        super().setUp()
        from tests.web_client import TestClient

        import voice_call_server as server

        token_file = self.root / "local-hud-token"
        token_file.write_text("t0ken", encoding="utf-8")
        for patch in (mock.patch.object(app_devices, "FILE", self.root / "app-devices.json"),
                      mock.patch.object(server, "_sessions", server._SessionStore(self.root / "web-sessions.json")),
                      mock.patch.object(server, "pc_locked", return_value=False),
                      mock.patch.object(server, "LOCAL_TOKEN", token_file)):
            patch.start()
            self.addCleanup(patch.stop)
        self.server = server
        self.desk = TestClient(server.build_app(), client=LOCAL)
        session = self.desk.post("/api/v1/session", json={"token": "t0ken"}).json()["session"]
        self.auth = {"Authorization": f"Bearer {session}"}
        self.pending = {"id": "abc123", "summary": "Open Chrome", "event": threading.Event(), "answer": False}
        server.LIVE["pending"] = self.pending
        self.addCleanup(server.LIVE.__setitem__, "pending", None)

    def say(self, heard, score=0.8, ok=True, enrolled=True, gate_ok=True, approval="abc123"):
        with mock.patch.object(voiceprint, "gate", return_value={"ok": gate_ok, "reason": "" if gate_ok else "no speech",
                                                                 "speech": None, "loudness": 0.2, "speech_seconds": 1}), \
             mock.patch.object(voiceprint, "load", return_value={"embedding": [1]} if enrolled else None), \
             mock.patch.object(voiceprint, "lock_on", return_value=enrolled), \
             mock.patch.object(voiceprint, "verify", return_value={"ok": ok, "score": score}), \
             mock.patch.object(self.server, "transcribe", return_value=(heard, "en")) as transcribe:
            reply = self.desk.post(f"/api/v1/approve/voice?id={approval}", content=PCM, headers=self.auth)
        return reply, transcribe

    def test_the_owners_yes_approves_and_no_denies(self):
        reply, _ = self.say("Yes.")
        self.assertEqual(reply.json()["answer"], "yes")
        self.assertTrue(self.pending["event"].is_set() and self.pending["answer"])
        self.pending["event"].clear()
        reply, _ = self.say("No, don't")
        self.assertEqual(reply.json()["answer"], "no")
        self.assertTrue(self.pending["event"].is_set())
        self.assertFalse(self.pending["answer"])

    def test_with_the_voice_lock_only_the_owners_voice_answers(self):
        reply, transcribe = self.say("Yes.", score=0.1, ok=False)              # someone else, or a video
        self.assertEqual(reply.json()["why"], "not_your_voice")
        transcribe.assert_not_called()                                        # never even transcribed
        reply, _ = self.say("Yes.", score=None, ok=True)
        self.assertEqual(reply.json()["why"], "not_your_voice")
        self.assertFalse(self.pending["event"].is_set())

    def test_without_the_voice_lock_a_clear_yes_answers_and_is_audited_unverified(self):
        from jarvis_core import state

        with mock.patch.object(voiceprint, "verify") as verify:
            reply, _ = self.say("Yes.", enrolled=False)
        verify.assert_not_called()
        self.assertEqual(reply.json()["answer"], "yes")
        self.assertTrue(self.pending["event"].is_set() and self.pending["answer"])
        import json

        entries = [json.loads(line) for line in state.AUDIT.read_text(encoding="utf-8").splitlines()]
        answer = [entry for entry in entries if entry["kind"] == "approval_voice"][-1]
        self.assertEqual(json.loads(answer["details"])["voice"], "unverified")

    def test_unclear_words_or_noise_leave_it_waiting(self):
        for heard, gate_ok in (("yes but first open chrome", True), ("OK", True), ("", False)):
            reply, _ = self.say(heard, gate_ok=gate_ok)
            self.assertIsNone(reply.json()["answer"], heard)
            self.assertEqual(reply.json()["why"], "unclear")
        self.assertFalse(self.pending["event"].is_set())

    def test_only_the_question_that_was_asked(self):
        reply, _ = self.say("Yes.", approval="other")
        self.assertEqual(reply.status_code, 409)
        self.assertFalse(self.pending["event"].is_set())

    def test_the_first_answer_wins(self):
        tapped = self.desk.post("/api/v1/approve", json={"id": "abc123", "allow": False}, headers=self.auth)
        self.assertEqual(tapped.status_code, 200)
        reply, _ = self.say("Yes.")                                         # a spoken yes that arrives later
        self.assertEqual(reply.status_code, 409)
        self.assertFalse(self.pending["answer"])                            # the tap's Deny stands
        again = self.desk.post("/api/v1/approve", json={"id": "abc123", "allow": True}, headers=self.auth)
        self.assertEqual(again.status_code, 409)
        self.assertFalse(self.pending["answer"])

    def test_odd_ids_and_oversized_audio_are_refused_cleanly(self):
        odd = self.desk.post("/api/v1/approve", json={"id": "é中", "allow": True}, headers=self.auth)
        self.assertEqual(odd.status_code, 409)                              # not a server error
        reply, _ = self.say("Yes.", approval="é中")
        self.assertEqual(reply.status_code, 409)
        big = self.desk.post("/api/v1/approve/voice?id=abc123", content=b"z" * (8 * 32000 + 2), headers=self.auth)
        self.assertEqual(big.status_code, 413)
        self.assertFalse(self.pending["event"].is_set())

    def test_only_iris_desktop_on_this_pc(self):
        from tests.web_client import TestClient

        key = app_devices.register("Pixel")
        app_devices.update(app_devices.devices()[0]["id"], grants=["assistant"])
        phone = TestClient(self.server.build_app(), base_url="https://iris-pc.example.ts.net")
        reply = phone.post("/api/v1/approve/voice?id=abc123", content=PCM, headers={"X-Jarvis-Device": key})
        self.assertIn(reply.status_code, (401, 403))
        self.assertFalse(self.pending["event"].is_set())


if __name__ == "__main__":
    unittest.main()
