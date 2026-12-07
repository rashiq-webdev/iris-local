"""The task engine: persistent, resumable work (Jarvis 2.0 Phase 4, milestones 4.1-4.3).

A task is a piece of work Jarvis does over time (a retry after an API error, a reminder, a multi-step job). It lives in
the SQLite database (jarvis_core/storage.py), so it survives a restart, a crash or a reboot.

    engine = tasks.Engine()
    engine.handle("claude_retry", run_retry)                      # kind -> handler(ctx)
    task_id = engine.submit("claude_retry", {"session": ...}, idempotency_key="retry:abc", timeout=120,
                            max_attempts=3, backoff=15)
    engine.run_due()                                               # called by a loop: runs what is due

States: queued -> running -> done | failed | cancelled, plus waiting_approval (a step asked the user) and back to
queued for a retry. Inside a handler, `ctx`:
    ctx.payload / ctx.checkpoint / ctx.save(**values)   # data, and progress kept across restarts
    ctx.step(name, fn, repeatable=True)                 # a step runs once; after a crash a finished step isn't redone,
                                                        # and an unfinished one that can't be repeated fails the task
                                                        # instead of running it twice (sending a message twice)
    ctx.approve(summary) -> True/False                  # waits for the user (state waiting_approval)
    ctx.cancelled / ctx.emit(kind, **data)
Raise tasks.RetryLater (or any exception) to retry after the backoff (doubled each attempt) until max_attempts.
A task runs with its own state.CancelToken bound to the thread, so Stop/cancel also kills its commands
(tools_terminal.run_stoppable) and declines its approvals. Leases (lease_until) let a restarted Jarvis recover tasks
a crashed one was running.
"""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import json
import os
import threading
import time
import uuid

from . import state, storage

STATES = ("queued", "running", "waiting_approval", "done", "failed", "cancelled")
FINAL = ("done", "failed", "cancelled")
LEASE_SECONDS = 60          # a running task's owner renews this; expired = the owner died
APPROVAL_SECONDS = 600      # a question to the user expires (= no)


class RetryLater(Exception):
    """Try again after the backoff (counts as an attempt)."""


class Defer(Exception):
    """Not yet (the screen is busy, a rate limit hasn't reset): run again after `seconds`, without using an attempt."""

    def __init__(self, seconds, why=""):
        super().__init__(why or f"later ({seconds:.0f} s)")
        self.seconds = max(1.0, float(seconds))


class Cancelled(Exception):
    """The task was cancelled while running."""


class TaskFailed(Exception):
    """Give up now: no more attempts."""


def _now():
    return time.time()


def _row(connection, task_id):
    return connection.execute("SELECT * FROM tasks WHERE id = ?", (task_id,)).fetchone()


def _event(connection, task_id, kind, data=None):
    connection.execute("INSERT INTO task_events (task_id, time, kind, data) VALUES (?, ?, ?, ?)",
                       (task_id, _now(), kind, json.dumps(data or {}, default=str)))


def _write(fn):
    """Run fn(connection) in one write transaction (serialised across processes by SQLite)."""
    with closing(storage.connect()) as connection:
        connection.execute("BEGIN IMMEDIATE")
        try:
            result = fn(connection)
            connection.execute("COMMIT")
            return result
        except BaseException:
            connection.execute("ROLLBACK")
            raise


def get(task_id):
    with closing(storage.connect()) as connection:
        row = _row(connection, task_id)
    if row is None:
        return None
    task = dict(row)
    for key in ("payload", "checkpoint", "result", "approval"):
        task[key] = json.loads(task[key]) if task[key] else ({} if key in ("payload", "checkpoint") else None)
    return task


def events(task_id, after=0):
    with closing(storage.connect()) as connection:
        rows = connection.execute("SELECT * FROM task_events WHERE task_id = ? AND id > ? ORDER BY id",
                                  (task_id, after)).fetchall()
    return [{"id": row["id"], "time": row["time"], "kind": row["kind"], "data": json.loads(row["data"])} for row in rows]


def listing(states=None, limit=50):
    query, args = "SELECT id FROM tasks", []
    if states:
        query += f" WHERE state IN ({', '.join('?' * len(states))})"
        args = list(states)
    with closing(storage.connect()) as connection:
        ids = [row["id"] for row in connection.execute(query + " ORDER BY updated DESC LIMIT ?", args + [limit])]
    return [get(task_id) for task_id in ids]


class Context:
    """What a handler sees of its task (see the module docstring)."""

    def __init__(self, engine, task, token):
        self.engine, self.id, self.token = engine, task["id"], token
        self.payload, self.checkpoint, self.attempt = task["payload"], dict(task["checkpoint"]), task["attempts"]

    @property
    def cancelled(self):
        return self.token.cancelled or bool((get(self.id) or {}).get("cancel_requested"))

    def check(self):
        if self.cancelled:
            raise Cancelled()

    def save(self, **values):
        self.checkpoint.update(values)
        checkpoint = json.dumps(self.checkpoint, default=str)
        _write(lambda c: c.execute("UPDATE tasks SET checkpoint = ?, updated = ? WHERE id = ?",
                                   (checkpoint, _now(), self.id)))

    def emit(self, kind, **data):
        _write(lambda c: _event(c, self.id, kind, data))
        self.engine._notify(self.id, kind, data)

    def step(self, name, fn, repeatable=True):
        """Run fn() once for this task. Its result is kept: after a restart, a finished step returns it again."""
        self.check()
        with closing(storage.connect()) as connection:
            row = connection.execute("SELECT * FROM task_steps WHERE task_id = ? AND name = ?", (self.id, name)).fetchone()
        if row is not None and row["state"] == "done":
            return json.loads(row["output"]) if row["output"] else None
        if row is not None and row["state"] == "running" and not row["repeatable"]:
            raise TaskFailed(f"step '{name}' was interrupted and can't safely be repeated")

        def begin(connection):
            connection.execute("INSERT OR REPLACE INTO task_steps (task_id, name, state, repeatable, started) "
                               "VALUES (?, ?, 'running', ?, ?)", (self.id, name, int(repeatable), _now()))
            _event(connection, self.id, "step_started", {"step": name})

        _write(begin)
        output = fn()

        def finish(connection):
            connection.execute("UPDATE task_steps SET state = 'done', output = ?, finished = ? WHERE task_id = ? AND "
                               "name = ?", (json.dumps(output, default=str), _now(), self.id, name))
            _event(connection, self.id, "step_done", {"step": name})

        _write(finish)
        return output

    def approve(self, summary, timeout=APPROVAL_SECONDS):
        """Ask the user (the task waits in state waiting_approval). True only for an explicit yes in time."""
        self.check()
        request_id = uuid.uuid4().hex
        approval = json.dumps({"id": request_id, "summary": summary, "asked": _now(), "answer": None})

        def ask(connection):
            connection.execute("UPDATE tasks SET state = 'waiting_approval', approval = ?, updated = ? WHERE id = ?",
                               (approval, _now(), self.id))
            _event(connection, self.id, "approval_asked", {"id": request_id, "summary": summary})

        _write(ask)
        self.engine._notify(self.id, "approval_asked", {"id": request_id, "summary": summary})
        deadline = _now() + timeout
        answer = None
        while _now() < deadline and not self.cancelled:
            current = (get(self.id) or {}).get("approval") or {}
            if current.get("id") == request_id and current.get("answer") is not None:
                answer = current["answer"]
                break
            self.engine._renew(self.id)
            time.sleep(self.engine.poll)
        allowed = answer is True and not self.cancelled

        def resume(connection):
            connection.execute("UPDATE tasks SET state = 'running', updated = ? WHERE id = ?", (_now(), self.id))
            _event(connection, self.id, "approval_answered", {"id": request_id, "allowed": allowed})

        _write(resume)
        return allowed


class Engine:
    """Runs tasks of the kinds it has handlers for (several engines may share the database: leases decide)."""

    def __init__(self, workers=2, poll=0.25):
        self.handlers = {}
        self.owner = f"{os.getpid()}-{uuid.uuid4().hex[:6]}"
        self.poll = poll
        self.listeners = []  # callables(task_id, kind, data): events to the HUD / phone
        self._pool = ThreadPoolExecutor(max_workers=workers, thread_name_prefix="jarvis-task")
        self._tokens = {}
        self._lock = threading.Lock()

    def handle(self, kind, handler):
        self.handlers[kind] = handler

    def _notify(self, task_id, kind, data):
        from . import companion_sources

        companion_sources.task_event(task_id, kind)  # the Companion feed (no-op while it is off)
        for listener in list(self.listeners):
            try:
                listener(task_id, kind, data)
            except Exception:  # noqa: BLE001 - a listener never breaks a task
                pass

    def submit(self, kind, payload=None, *, title="", channel="", idempotency_key=None, timeout=600.0,
               max_attempts=1, backoff=5.0, delay=0.0):
        """A new queued task (its id). With an idempotency key already used, the existing task's id: never twice."""
        task_id = uuid.uuid4().hex
        now = _now()

        def insert(connection):
            if idempotency_key:
                found = connection.execute("SELECT id FROM tasks WHERE idempotency_key = ?",
                                           (idempotency_key,)).fetchone()
                if found:
                    return found["id"]
            connection.execute(
                "INSERT INTO tasks (id, kind, title, channel, state, payload, max_attempts, backoff, timeout, next_run, "
                "idempotency_key, created, updated) VALUES (?, ?, ?, ?, 'queued', ?, ?, ?, ?, ?, ?, ?, ?)",
                (task_id, kind, title[:200], channel, json.dumps(payload or {}, default=str), max(1, int(max_attempts)),
                 float(backoff), float(timeout), now + delay, idempotency_key, now, now))
            _event(connection, task_id, "queued", {"kind": kind})
            return task_id

        return _write(insert)

    def cancel(self, task_id):
        """Stop a task: a queued or waiting one ends now, a running one at its next check (its commands are killed)."""
        def mark(connection):
            row = _row(connection, task_id)
            if row is None or row["state"] in FINAL:
                return False
            if row["state"] == "queued":
                connection.execute("UPDATE tasks SET state = 'cancelled', cancel_requested = 1, updated = ? WHERE id = ?",
                                   (_now(), task_id))
                _event(connection, task_id, "cancelled", {})
            else:
                connection.execute("UPDATE tasks SET cancel_requested = 1, updated = ? WHERE id = ?", (_now(), task_id))
            return True

        done = _write(mark)
        with self._lock:
            token = self._tokens.get(task_id)
        if token:
            token.cancel()
        return done

    def answer(self, task_id, approval_id, allowed):
        """The user's answer to a task's question (only for the question it's waiting on)."""
        def record(connection):
            row = _row(connection, task_id)
            current = json.loads(row["approval"]) if row and row["approval"] else {}
            if not row or row["state"] != "waiting_approval" or current.get("id") != approval_id:
                return False
            if current.get("answer") is not None:  # the first answer stands: the waiting step may not have read it yet
                return False
            current["answer"] = allowed is True
            connection.execute("UPDATE tasks SET approval = ?, updated = ? WHERE id = ?",
                               (json.dumps(current), _now(), task_id))
            return True

        return _write(record)

    def recover(self):
        """At start: tasks whose owner died (lease expired) go back to the queue, or fail if a step that can't be
        repeated was cut off. Returns how many were recovered."""
        now = _now()

        def sweep(connection):
            stale = connection.execute(
                "SELECT id FROM tasks WHERE state IN ('running', 'waiting_approval') AND lease_until < ?",
                (now,)).fetchall()
            for row in stale:
                cut = connection.execute("SELECT name FROM task_steps WHERE task_id = ? AND state = 'running' AND "
                                         "repeatable = 0", (row["id"],)).fetchone()
                if cut:
                    connection.execute("UPDATE tasks SET state = 'failed', error = ?, updated = ? WHERE id = ?",
                                       (f"interrupted during '{cut['name']}', which can't safely be repeated", now,
                                        row["id"]))
                    _event(connection, row["id"], "failed", {"why": "interrupted", "step": cut["name"]})
                else:
                    connection.execute("UPDATE tasks SET state = 'queued', next_run = ?, lease_owner = '', "
                                       "updated = ? WHERE id = ?", (now, now, row["id"]))
                    _event(connection, row["id"], "recovered", {})
            return len(stale)

        return _write(sweep)

    def _claim(self):
        """Atomically take one due task this engine can run (or None)."""
        now = _now()
        kinds = list(self.handlers)
        if not kinds:
            return None

        def take(connection):
            row = connection.execute(
                f"SELECT * FROM tasks WHERE state = 'queued' AND next_run <= ? AND kind IN ({', '.join('?' * len(kinds))}) "
                "ORDER BY next_run LIMIT 1", [now] + kinds).fetchone()
            if row is None:
                return None
            connection.execute("UPDATE tasks SET state = 'running', attempts = attempts + 1, lease_owner = ?, "
                               "lease_until = ?, updated = ? WHERE id = ?",
                               (self.owner, now + LEASE_SECONDS, now, row["id"]))
            _event(connection, row["id"], "started", {"attempt": row["attempts"] + 1})
            return row["id"]

        return _write(take)

    def _renew(self, task_id):
        _write(lambda c: c.execute("UPDATE tasks SET lease_until = ? WHERE id = ? AND lease_owner = ?",
                                   (_now() + LEASE_SECONDS, task_id, self.owner)))

    def run_due(self, wait=False):
        """Start every due task (on the worker threads). With wait=True, block until they finish (tests, CLI)."""
        futures = []
        while True:
            task_id = self._claim()
            if task_id is None:
                break
            futures.append(self._pool.submit(self._run, task_id))
        if wait:
            for future in futures:
                future.result()
        return len(futures)

    def _finish(self, task_id, new_state, *, result=None, error=None, next_run=None):
        def close(connection):
            connection.execute("UPDATE tasks SET state = ?, result = ?, error = ?, next_run = COALESCE(?, next_run), "
                               "lease_owner = '', updated = ? WHERE id = ?",
                               (new_state, json.dumps(result, default=str) if result is not None else None,
                                (str(error) or type(error).__name__)[:500] if error else None, next_run, _now(), task_id))
            _event(connection, task_id, new_state, {"error": str(error)[:300]} if error else {})

        _write(close)
        self._notify(task_id, new_state, {})

    def _run(self, task_id):
        task = get(task_id)
        token = state.start_request(f"task:{task['kind']}")
        with self._lock:
            self._tokens[task_id] = token
        if task.get("cancel_requested"):
            token.cancel()
        previous = state.current_request()
        state.bind_request(token)
        timer = threading.Timer(task["timeout"], token.cancel)  # past its time limit: stopped like a cancel
        timer.daemon = True
        timer.start()
        alive = threading.Event()

        def keep_lease():  # renew while running, so another engine never takes over a live task
            while not alive.wait(LEASE_SECONDS / 3):
                try:
                    self._renew(task_id)
                except Exception:  # noqa: BLE001 - the next renewal tries again
                    pass

        threading.Thread(target=keep_lease, daemon=True, name="jarvis-task-lease").start()
        started = _now()
        try:
            result = self.handlers[task["kind"]](Context(self, task, token))
            if token.cancelled:
                raise Cancelled()
            self._finish(task_id, "done", result=result)
        except Cancelled:
            timed_out = _now() - started >= task["timeout"] and not (get(task_id) or {}).get("cancel_requested")
            self._finish(task_id, "failed" if timed_out else "cancelled",
                         error=f"took longer than {task['timeout']:.0f} s" if timed_out else None)
        except TaskFailed as error:
            self._finish(task_id, "failed", error=error)
        except Defer as error:
            _write(lambda c: c.execute("UPDATE tasks SET attempts = attempts - 1 WHERE id = ?", (task_id,)))
            self._finish(task_id, "queued", error=error, next_run=_now() + error.seconds)
        except Exception as error:  # noqa: BLE001 - RetryLater and anything unexpected: retry while attempts remain
            if token.cancelled:
                self._finish(task_id, "cancelled")
            elif task["attempts"] < task["max_attempts"]:  # attempts already counts this one (see _claim)
                delay = task["backoff"] * (2 ** (task["attempts"] - 1))
                self._finish(task_id, "queued", error=error, next_run=_now() + delay)
            else:
                self._finish(task_id, "failed", error=error)
        finally:
            timer.cancel()
            alive.set()
            state.bind_request(previous)
            state.finish_request(token)
            with self._lock:
                self._tokens.pop(task_id, None)

    def shutdown(self):
        self._pool.shutdown(wait=False, cancel_futures=True)
