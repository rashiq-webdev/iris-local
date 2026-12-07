"""Approval replay (companion abuse case S09 and TEST_PLAN T13): an approval id answers once, never after it expired or
was answered, never as a different question, and only for a caller allowed to answer."""
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from jarvis_core import app_devices, state, storage, tasks
from tests.test_core import IsolatedState

LOCAL = ("127.0.0.1", 50123)


class TaskApprovals(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name)
        for patch in (mock.patch.object(state, "ROOT", root), mock.patch.object(state, "SETTINGS", root / "s.json"),
                      mock.patch.object(state, "AUDIT", root / "audit.jsonl")):
            patch.start()
            self.addCleanup(patch.stop)
        storage._ready.clear()
        self.engine = tasks.Engine(poll=0.02)
        self.addCleanup(self._stop_engine)

    def _stop_engine(self):
        # A step still waiting for an answer keeps polling the database; if it outlives the test it opens connections in
        # whatever folder the next test points the state at, and that folder can then not be deleted (WinError 32).
        for task in tasks.listing(limit=200):
            if task["state"] not in tasks.FINAL:
                self.engine.cancel(task["id"])
        self.engine._pool.shutdown(wait=True, cancel_futures=True)

    def ask(self, timeout=5):
        asked = threading.Event()
        self.engine.listeners.append(lambda task_id, kind, data: kind == "approval_asked" and asked.set())
        self.engine.handle("careful", lambda ctx: ctx.approve("Delete 3 old log files?", timeout=timeout))
        task_id = self.engine.submit("careful")
        self.engine.run_due()
        self.assertTrue(asked.wait(5))
        return task_id, tasks.get(task_id)["approval"]["id"]

    def finish(self, task_id):
        for _ in range(100):
            if tasks.get(task_id)["state"] in tasks.FINAL:
                return
            time.sleep(0.05)

    def test_the_first_answer_stands_and_a_second_one_is_refused(self):
        with mock.patch.object(self.engine, "poll", 0.5):  # the waiting step has not noticed the first answer yet
            task_id, approval = self.ask()
            self.assertTrue(self.engine.answer(task_id, approval, False))
            self.assertFalse(self.engine.answer(task_id, approval, True), "a later Allow must not overwrite the Deny")
        self.finish(task_id)
        self.assertIs(tasks.get(task_id)["result"], False)

    def test_an_answer_after_the_step_moved_on_is_refused(self):
        task_id, approval = self.ask()
        self.assertTrue(self.engine.answer(task_id, approval, True))
        self.finish(task_id)
        self.assertFalse(self.engine.answer(task_id, approval, False))
        self.assertIs(tasks.get(task_id)["result"], True)

    def test_an_expired_question_cannot_be_answered_and_means_no(self):
        task_id, approval = self.ask(timeout=0.2)
        self.finish(task_id)
        self.assertIs(tasks.get(task_id)["result"], False)
        self.assertFalse(self.engine.answer(task_id, approval, True))

    def test_an_id_from_another_task_does_not_answer(self):
        task_id, approval = self.ask()
        other, other_approval = self.ask()
        self.assertFalse(self.engine.answer(other, approval, True))
        self.assertFalse(self.engine.answer(task_id, other_approval, True))
        self.assertTrue(self.engine.answer(task_id, approval, False))
        self.assertTrue(self.engine.answer(other, other_approval, False))


class LiveApprovals(IsolatedState):
    def setUp(self):
        super().setUp()
        import jarvis_push
        import voice_call_server as server
        from starlette.testclient import TestClient

        self.server = server
        token_file = self.root / "local-hud-token"
        token_file.write_text("t0ken", encoding="utf-8")
        for patch in (mock.patch.object(app_devices, "FILE", self.root / "app-devices.json"),
                      mock.patch.object(server, "_sessions", server._SessionStore(self.root / "web-sessions.json")),
                      mock.patch.object(server, "pc_locked", return_value=False),
                      mock.patch.object(server, "LOCAL_TOKEN", token_file),
                      mock.patch.object(jarvis_push, "send", lambda *a, **k: False)):
            patch.start()
            self.addCleanup(patch.stop)
        self.desk = TestClient(server.build_app(), client=LOCAL)
        session = self.desk.post("/api/v1/session", json={"token": "t0ken"}).json()["session"]
        self.auth = {"Authorization": f"Bearer {session}"}
        self.addCleanup(server.LIVE.__setitem__, "pending", None)

    def start(self, summary="Overwrite x", seconds=5):
        result = {}

        def run():
            with mock.patch.object(self.server, "APPROVAL_SECONDS", seconds):
                result["answer"] = self.server.phone_confirm(summary)

        thread = threading.Thread(target=run)
        thread.start()
        for _ in range(200):
            if self.server.LIVE["pending"]:
                break
            time.sleep(0.01)
        self.assertIsNotNone(self.server.LIVE["pending"])
        return thread, result, self.server.LIVE["pending"]["id"]

    def answer(self, approval, allow, headers=None):
        return self.desk.post("/api/v1/approve", json={"id": approval, "allow": allow}, headers=headers or self.auth)

    def test_an_approval_answers_once_the_second_attempt_is_409_and_cannot_flip_it(self):
        thread, result, approval = self.start()
        self.assertEqual(self.answer(approval, True).status_code, 200)
        thread.join(5)
        self.assertIs(result["answer"], True)
        self.assertEqual(self.answer(approval, False).status_code, 409)
        self.assertEqual(self.answer(approval, True).status_code, 409)

    def test_an_expired_approval_cannot_be_answered_and_means_no(self):
        thread, result, approval = self.start(seconds=0.3)
        thread.join(5)
        self.assertIs(result["answer"], False)
        self.assertIsNone(self.server.LIVE["pending"])
        self.assertEqual(self.answer(approval, True).status_code, 409)

    def test_an_old_id_never_answers_a_later_approval(self):
        thread, result, first = self.start()
        self.answer(first, False)
        thread.join(5)
        thread, result, second = self.start("Delete y")
        self.assertNotEqual(first, second)
        self.assertEqual(self.answer(first, True).status_code, 409)
        self.assertFalse(self.server.LIVE["pending"]["event"].is_set())
        self.assertEqual(self.answer(second, False).status_code, 200)
        thread.join(5)
        self.assertIs(result["answer"], False)

    def test_a_paired_device_without_the_assistant_grant_cannot_answer(self):
        from starlette.testclient import TestClient

        key = app_devices.register("Pixel")
        device = app_devices.devices()[0]["id"]
        app_devices.update(device, grants=["files.read"])  # paired, but not for the assistant
        thread, result, approval = self.start()
        phone = TestClient(self.server.build_app(), client=("203.0.113.9", 50123))
        refused = self.answer_as(phone, approval, key)
        self.assertIn(refused.status_code, (401, 403))
        self.assertFalse(self.server.LIVE["pending"]["event"].is_set())
        self.answer(approval, False)
        thread.join(5)

    def answer_as(self, client, approval, key):
        return client.post("/api/v1/approve", json={"id": approval, "allow": True}, headers={"X-Jarvis-Device": key})

    def test_an_unpaired_key_and_an_anonymous_caller_cannot_answer(self):
        from starlette.testclient import TestClient

        thread, result, approval = self.start()
        phone = TestClient(self.server.build_app(), client=("203.0.113.9", 50123))
        self.assertIn(self.answer_as(phone, approval, "nope" * 8).status_code, (401, 403))
        self.assertEqual(phone.post("/api/v1/approve", json={"id": approval, "allow": True}).status_code, 401)
        self.assertFalse(self.server.LIVE["pending"]["event"].is_set())
        self.answer(approval, False)
        thread.join(5)


if __name__ == "__main__":
    unittest.main()
