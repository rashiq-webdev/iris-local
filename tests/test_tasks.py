"""The task engine (Jarvis 2.0 Phase 4: jarvis_core/tasks.py). Each test uses a fresh database in a temp folder."""
from pathlib import Path
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT))

from jarvis_core import state, storage, tasks  # noqa: E402


class EngineTests(unittest.TestCase):
    def setUp(self):
        # Engine.shutdown does not wait for its worker threads, so on Windows one may still hold the sqlite file when
        # this folder is removed: a leftover temp file is fine, a failed test is not.
        self.temp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name)
        for patch in (mock.patch.object(state, "ROOT", root), mock.patch.object(state, "SETTINGS", root / "s.json"),
                      mock.patch.object(state, "AUDIT", root / "audit.jsonl")):
            patch.start()
            self.addCleanup(patch.stop)
        storage._ready.clear()
        self.engine = tasks.Engine(poll=0.02)
        self.addCleanup(self.engine.shutdown)

    def kinds(self, task_id):
        return [event["kind"] for event in tasks.events(task_id)]

    def test_a_task_runs_once_and_records_its_result(self):
        self.engine.handle("add", lambda ctx: ctx.payload["a"] + ctx.payload["b"])
        task_id = self.engine.submit("add", {"a": 2, "b": 3}, title="adding")
        self.assertEqual(tasks.get(task_id)["state"], "queued")
        self.assertEqual(self.engine.run_due(wait=True), 1)
        task = tasks.get(task_id)
        self.assertEqual((task["state"], task["result"], task["attempts"]), ("done", 5, 1))
        self.assertEqual(self.kinds(task_id), ["queued", "started", "done"])
        self.assertEqual(self.engine.run_due(wait=True), 0)  # never runs again
        self.assertEqual(storage.schema_version(), len(storage.MIGRATIONS))

    def test_the_same_idempotency_key_never_makes_a_second_task(self):
        first = self.engine.submit("x", idempotency_key="retry:session-1:err-7")
        self.assertEqual(self.engine.submit("x", idempotency_key="retry:session-1:err-7"), first)
        self.assertNotEqual(self.engine.submit("x", idempotency_key="retry:session-1:err-8"), first)

    def test_failures_retry_with_growing_backoff_then_give_up(self):
        calls = []

        def flaky(ctx):
            calls.append(ctx.attempt)
            raise tasks.RetryLater("server error mid-response")

        self.engine.handle("flaky", flaky)
        task_id = self.engine.submit("flaky", max_attempts=3, backoff=10)
        self.engine.run_due(wait=True)
        task = tasks.get(task_id)
        self.assertEqual((task["state"], task["attempts"]), ("queued", 1))
        self.assertAlmostEqual(task["next_run"] - time.time(), 10, delta=2)   # 10 s, then 20 s
        self.assertEqual(self.engine.run_due(wait=True), 0)                     # not due yet
        with mock.patch.object(tasks, "_now", lambda: time.time() + 11):
            self.engine.run_due(wait=True)
        self.assertAlmostEqual(tasks.get(task_id)["next_run"] - (time.time() + 11), 20, delta=2)
        with mock.patch.object(tasks, "_now", lambda: time.time() + 40):
            self.engine.run_due(wait=True)
        task = tasks.get(task_id)
        self.assertEqual((task["state"], task["attempts"]), ("failed", 3))
        self.assertIn("server error", task["error"])
        self.assertEqual(calls, [1, 2, 3])

    def test_defer_waits_without_using_an_attempt(self):
        runs = []

        def busy_then_ok(ctx):
            runs.append(1)
            if len(runs) < 3:
                raise tasks.Defer(30, "the tab is busy")
            return "done"

        self.engine.handle("busy", busy_then_ok)
        task_id = self.engine.submit("busy", max_attempts=1)
        for offset in (0, 31, 62):
            with mock.patch.object(tasks, "_now", lambda: time.time() + offset):
                self.engine.run_due(wait=True)
        task = tasks.get(task_id)
        self.assertEqual((task["state"], task["result"], task["attempts"]), ("done", "done", 1))

    def test_task_failed_gives_up_at_once(self):
        def hopeless(ctx):
            raise tasks.TaskFailed("billing error: retrying can't fix it")

        self.engine.handle("hopeless", hopeless)
        task_id = self.engine.submit("hopeless", max_attempts=5)
        self.engine.run_due(wait=True)
        self.assertEqual((tasks.get(task_id)["state"], tasks.get(task_id)["attempts"]), ("failed", 1))

    def test_a_task_past_its_time_limit_is_stopped_and_its_command_killed(self):
        from jarvis_core import tools_terminal

        def slow(ctx):
            status, _, _, _ = tools_terminal.run_stoppable(
                [sys.executable, "-c", "import time; time.sleep(30)"], self.temp.name, 60)
            ctx.check()
            return status

        self.engine.handle("slow", slow)
        task_id = self.engine.submit("slow", timeout=1.5)
        started = time.monotonic()
        self.engine.run_due(wait=True)
        task = tasks.get(task_id)
        self.assertLess(time.monotonic() - started, 10)
        self.assertEqual(task["state"], "failed")
        self.assertIn("longer than", task["error"])

    def test_cancel_stops_a_queued_or_running_task(self):
        queued = self.engine.submit("never")
        self.assertTrue(self.engine.cancel(queued))
        self.assertEqual(tasks.get(queued)["state"], "cancelled")
        self.assertFalse(self.engine.cancel(queued))  # already final

        started = threading.Event()

        def long_one(ctx):
            started.set()
            for _ in range(200):
                ctx.check()
                time.sleep(0.02)
            return "finished anyway"

        self.engine.handle("long", long_one)
        task_id = self.engine.submit("long")
        self.engine.run_due()
        started.wait(5)
        self.engine.cancel(task_id)
        for _ in range(100):
            if tasks.get(task_id)["state"] in tasks.FINAL:
                break
            time.sleep(0.05)
        self.assertEqual(tasks.get(task_id)["state"], "cancelled")

    def test_after_a_crash_finished_steps_are_not_redone_and_unrepeatable_ones_fail(self):
        drafted, sent = [], []
        power = {"cut": True}

        def job(ctx):
            ctx.step("draft", lambda: drafted.append("drafted") or "text v1")
            if power["cut"]:
                raise SystemExit("power cut")  # not an Exception: like the process dying, nothing is recorded
            ctx.step("send", lambda: sent.append("sent") or "ok", repeatable=False)
            ctx.save(done=True)
            return "all done"

        self.engine.handle("job", job)
        task_id = self.engine.submit("job")
        with self.assertRaises(SystemExit):
            self.engine._run(self.engine._claim())
        self.assertEqual(tasks.get(task_id)["state"], "running")  # the dead process left it running
        # A new Jarvis starts after the lease ran out: the task is queued again and carries on.
        tasks._write(lambda c: c.execute("UPDATE tasks SET lease_until = ? WHERE id = ?", (time.time() - 1, task_id)))
        self.assertEqual(self.engine.recover(), 1)
        self.assertEqual(tasks.get(task_id)["state"], "queued")
        power["cut"] = False
        self.engine.run_due(wait=True)
        task = tasks.get(task_id)
        self.assertEqual((task["state"], task["result"], task["attempts"]), ("done", "all done", 2))
        self.assertEqual(drafted, ["drafted"])  # the finished step was not done a second time
        self.assertEqual(sent, ["sent"])
        self.assertEqual(task["checkpoint"], {"done": True})

        # A crash in the middle of "send" (it may or may not have gone out): never send twice, fail instead.
        sent.clear()
        other = self.engine.submit("job")
        tasks._write(lambda c: c.execute(
            "INSERT INTO task_steps (task_id, name, state, repeatable, started) VALUES (?, 'send', 'running', 0, ?)",
            (other, time.time())))
        tasks._write(lambda c: c.execute("UPDATE tasks SET state='running', lease_until=? WHERE id=?",
                                         (time.time() - 1, other)))
        self.engine.recover()
        task = tasks.get(other)
        self.assertEqual(task["state"], "failed")
        self.assertIn("can't safely be repeated", task["error"])
        self.assertEqual(sent, [])

    def test_a_step_waits_for_the_users_answer(self):
        answers = []
        asked = threading.Event()
        self.engine.listeners.append(lambda task_id, kind, data: kind == "approval_asked" and asked.set())

        def careful(ctx):
            answers.append(ctx.approve("Delete 3 old log files?", timeout=5))
            return answers[-1]

        self.engine.handle("careful", careful)
        for allow in (True, False):
            task_id = self.engine.submit("careful")
            asked.clear()
            self.engine.run_due()
            asked.wait(5)
            task = tasks.get(task_id)
            self.assertEqual(task["state"], "waiting_approval")
            self.assertFalse(self.engine.answer(task_id, "not-this-question", True))
            self.assertTrue(self.engine.answer(task_id, task["approval"]["id"], allow))
            for _ in range(100):
                if tasks.get(task_id)["state"] in tasks.FINAL:
                    break
                time.sleep(0.05)
            self.assertEqual(tasks.get(task_id)["result"], allow)
        self.assertEqual(answers, [True, False])
        # No answer in time = no.
        task_id = self.engine.submit("careful")
        with mock.patch.object(tasks, "APPROVAL_SECONDS", 0.2):
            self.engine.handle("careful", lambda ctx: ctx.approve("x", timeout=0.2))
            self.engine.run_due(wait=True)
        self.assertIs(tasks.get(task_id)["result"], False)

    def test_claude_retry_runs_as_tasks_with_the_same_rules(self):
        # v2 4.5: the API-error auto-retry, ported onto the engine; plan() and the screen checks are unchanged.
        import json

        from jarvis_core import claude_retry

        folder = Path(self.temp.name) / "claude-retry"
        folder.mkdir()
        typed = []
        outcome = {"next": None}

        def fake_type(record):
            if outcome["next"]:
                raise outcome["next"]
            typed.append(record["session"])

        patches = [mock.patch.object(claude_retry, "FOLDER", folder),
                   mock.patch.object(claude_retry, "_type_retry", side_effect=fake_type)]
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)
        self.engine.handle(claude_retry.KIND, claude_retry.run_task)

        def error(session, failed_at, kind="server_error"):
            (folder / f"{session}.json").write_text(json.dumps(
                {"session": session, "failed_at": failed_at, "error": kind,
                 "message": "API Error: Server error mid-response."}), encoding="utf-8")

        def run(offset=0):
            with mock.patch.object(claude_retry.time, "time", lambda: time.time_ns() / 1e9 + offset), \
                    mock.patch.object(tasks, "_now", lambda: time.time_ns() / 1e9 + offset):
                claude_retry.sync(self.engine)
                self.engine.run_due(wait=True)

        now = time.time()
        error("s1", now)
        run()                                    # not due yet (15 s after the error): deferred, no attempt used
        [task] = tasks.listing()
        self.assertEqual((task["state"], task["attempts"]), ("queued", 0))
        claude_retry.sync(self.engine)
        self.assertEqual(len(tasks.listing()), 1)  # the same error never gets a second task
        outcome["next"] = claude_retry.NotYet("someone is typing there")
        run(16)                                  # due, but the tab is busy: look again, still no attempt used
        self.assertEqual(tasks.get(task["id"])["attempts"], 0)
        outcome["next"] = None
        run(30)
        self.assertEqual((tasks.get(task["id"])["state"], tasks.get(task["id"])["result"]), ("done", "retried"))
        self.assertEqual(typed, ["s1"])
        run(40)
        self.assertEqual(typed, ["s1"])          # never typed twice for one error

        # The session carried on by itself: nothing typed, the record goes.
        error("s2", now)
        outcome["next"] = claude_retry.MovedOn("the user wrote after the error")
        run(20)
        self.assertFalse((folder / "s2.json").exists())
        outcome["next"] = None

        # The loop guard counts across errors: 3 retries that each failed again within 2 minutes -> a 4th error of
        # the same session is not retried.
        for minute in (1, 2, 3):
            error("s1", now + minute * 60)
            run(minute * 60 + 20)
        self.assertEqual(typed, ["s1", "s1", "s1"])
        error("s1", now + 240)
        run(260)
        self.assertEqual(typed, ["s1", "s1", "s1"])
        self.assertFalse((folder / "s1.json").exists())

        # Typing failed (the tab vanished): a counted attempt, tried again after the backoff.
        error("s3", now)
        outcome["next"] = RuntimeError("the Claude app isn't open")
        run(20)
        task = next(t for t in tasks.listing() if t["payload"]["session"] == "s3")
        self.assertEqual((task["state"], task["attempts"]), ("queued", 1))
        outcome["next"] = None
        run(20 + claude_retry.RETRY_DELAY + 1)
        self.assertEqual(tasks.get(task["id"])["state"], "done")
        # An error older than GIVE_UP_AFTER (its task gave up, or the PC was off) is forgotten, not retried.
        error("s4", now - claude_retry.GIVE_UP_AFTER - 10)
        run()
        self.assertFalse((folder / "s4.json").exists())
        self.assertFalse(any(t["payload"]["session"] == "s4" for t in tasks.listing()))

    def test_another_engine_does_not_take_a_running_task(self):
        gate = threading.Event()
        self.engine.handle("held", lambda ctx: gate.wait(5) and "ok")
        task_id = self.engine.submit("held")
        self.engine.run_due()
        other = tasks.Engine(poll=0.02)
        self.addCleanup(other.shutdown)
        other.handle("held", lambda ctx: "stolen")
        self.assertEqual(other.run_due(wait=True), 0)
        self.assertEqual(other.recover(), 0)  # its lease is fresh: not stale
        gate.set()
        for _ in range(100):
            if tasks.get(task_id)["state"] == "done":
                break
            time.sleep(0.05)
        self.assertEqual(tasks.get(task_id)["result"], "ok")


if __name__ == "__main__":
    unittest.main()
