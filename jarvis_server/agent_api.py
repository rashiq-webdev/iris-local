"""The AI workspace routes (Intelligence 2.0, M7): /api/v1/agent/.

    GET  /api/v1/agent/status                       {enabled, wired}: the only route (with /enabled) that works when the flag is off
    POST /api/v1/agent/enabled {"on": bool}         the "agent_loop" setting (Settings > General); turning it on needs this PC
    GET  /api/v1/agent/tasks                        agent tasks with plan summary and status (?state=a,b &q=text &limit= &offset=)
    GET  /api/v1/agent/history                      finished agent tasks, same filters plus ?since= ?until= (epoch seconds)
    GET  /api/v1/agent/tasks/{task_id}              plan, per-step status, budget, recent events, final report, artifacts
    GET  /api/v1/agent/tasks/{task_id}/events       ?after=<cursor>: events after a cursor (poll; the answer carries the next cursor)
    POST /api/v1/agent/tasks/{task_id}/pause|resume|stop|retry
    POST /api/v1/agent/tasks/{task_id}/answer       {"approval_id", "allow"}: answer the question the task is waiting on
    GET  /api/v1/agent/brain                        the brain profiles (names, purpose, model, valid) and the active one
    POST /api/v1/agent/brain {"profile"}            choose the active profile (an existing one only; nothing else changes)

Everything except status/enabled answers "Autonomous mode is off. Turn it on in Settings." while the "agent_loop" flag is off
(GET: 200 with {"enabled": false, ...} so the app can show it; POST: 409). Only agent_loop tasks are visible here; any other
task is a 404. Views are whitelists (jarvis_core/agent/view.py): no payload, no tool observations, no model reasoning.
Each POST asks the permission broker (jarvis_core/permissions.py) first, then checks the flag, then looks the task up.
"""
import json
import time

import anyio
from starlette.responses import JSONResponse
from starlette.routing import Route

import voice_call_server as srv
from jarvis_core import state
from jarvis_core.agent import loop, view, wiring
from jarvis_server import web

OFF = "Autonomous mode is off. Turn it on in Settings."
A = "assistant"
MAX_LIST = 100
RETRY_DELAY = 3600.0   # a retry is queued far in the future while it is being seeded, then released in one write


def _enabled():
    return state.load_settings().get("agent_loop") is True


def _wired(engine):
    return loop.KIND in engine.handlers


def _off_get():
    return JSONResponse({"enabled": False, "message": OFF})


def _off_post():
    return JSONResponse({"enabled": False, "error": OFF}, status_code=409)


def _error(message, status=400):
    return JSONResponse({"error": message}, status_code=status)


def _int(value, default, low, high):
    try:
        number = int(value)
    except (TypeError, ValueError):
        return default
    return max(low, min(high, number))


def _agent_task(task_id):
    from jarvis_core import tasks

    task = tasks.get(task_id)
    return task if task and task.get("kind") == loop.KIND else None


# ---------------------------------------------------------------- reads

async def status(request):
    if not web.authorized(request):
        return web.denied()
    engine = srv.task_engine()
    return JSONResponse({"enabled": _enabled(), "wired": _wired(engine),
                         "message": "" if _enabled() else OFF})


def _query(states, q, since, until, limit, offset, finished_only):
    """Agent tasks, newest first. Read-only; the kind and the states are fixed or validated, text is a bound parameter."""
    from contextlib import closing

    from jarvis_core import storage, tasks

    where, args = ["kind = ?"], [loop.KIND]
    wanted = [s for s in states if s in tasks.STATES]
    if finished_only:
        wanted = [s for s in wanted if s in tasks.FINAL] or list(tasks.FINAL)
    if wanted:
        where.append(f"state IN ({', '.join('?' * len(wanted))})")
        args += wanted
    if q:
        escaped = q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        where.append("title LIKE ? ESCAPE '\\'")
        args.append(f"%{escaped}%")
    if since is not None:
        where.append("updated >= ?")
        args.append(since)
    if until is not None:
        where.append("updated <= ?")
        args.append(until)
    sql = f"SELECT id FROM tasks WHERE {' AND '.join(where)} ORDER BY updated DESC LIMIT ? OFFSET ?"
    with closing(storage.connect()) as connection:
        ids = [row["id"] for row in connection.execute(sql, args + [limit, offset])]
    return [view.summary(task) for task in (tasks.get(i) for i in ids) if task]


def _epoch(value):
    try:
        return float(value) if value not in (None, "") else None
    except ValueError:
        return None


async def _list(request, finished_only):
    if not web.authorized(request):
        return web.denied()
    if not _enabled():
        return _off_get()
    params = request.query_params
    states = [s for s in (params.get("state") or "").split(",") if s]
    rows = await anyio.to_thread.run_sync(lambda: _query(
        states, (params.get("q") or "").strip()[:100], _epoch(params.get("since")), _epoch(params.get("until")),
        _int(params.get("limit"), 50, 1, MAX_LIST), _int(params.get("offset"), 0, 0, 100000), finished_only))
    return JSONResponse({"enabled": True, "tasks": rows})


async def tasks_list(request):
    return await _list(request, False)


async def history(request):
    return await _list(request, True)


async def task_detail(request):
    if not web.authorized(request):
        return web.denied()
    if not _enabled():
        return _off_get()
    from jarvis_core import tasks

    task_id = request.path_params["task_id"]

    def read():
        task = _agent_task(task_id)
        return (task, tasks.events(task_id)[-100:]) if task else (None, [])

    task, events = await anyio.to_thread.run_sync(read)
    if not task:
        return _error("No such task.", 404)
    return JSONResponse({"enabled": True, "task": view.detail(task, events, _wired(srv.task_engine()))})


async def task_events(request):
    if not web.authorized(request):
        return web.denied()
    if not _enabled():
        return _off_get()
    from jarvis_core import tasks

    task_id = request.path_params["task_id"]
    after = _int(request.query_params.get("after"), 0, 0, 2 ** 53)

    def read():
        task = _agent_task(task_id)
        return (task, tasks.events(task_id, after)[:200]) if task else (None, [])

    task, events = await anyio.to_thread.run_sync(read)
    if not task:
        return _error("No such task.", 404)
    return JSONResponse({"enabled": True, "events": view.events_view(events),
                         "cursor": events[-1]["id"] if events else after,   # the last raw id, so filtered events never repeat
                         "state": task["state"], "status": view.display_status(task)})


# ---------------------------------------------------------------- controls

async def _guarded(request, action, work):
    """authorize -> flag -> task -> work(task_id, task, body). The order matters: the broker never learns less than before."""
    if not web.authorized(request):
        return web.denied()
    refused = await web.check(request, action)
    if refused:
        return refused
    if not _enabled():
        return _off_post()
    task_id = request.path_params["task_id"]
    task = await anyio.to_thread.run_sync(lambda: _agent_task(task_id))
    if not task:
        return _error("No such task.", 404)
    body = {}
    if request.method == "POST" and request.headers.get("content-length", "0") not in ("", "0"):
        body = await web.json_body(request)
    return await anyio.to_thread.run_sync(lambda: work(task, body, web.caller(request).channel))


def _audit(what, task, extra=None):
    state.audit("api", "agent_" + what, {"task": task["id"][:12], **(extra or {})})


def _pause(task, body, channel):
    done = loop.pause(task["id"])
    _audit("pause", task, {"done": bool(done)})
    if not done:
        return _error("That task already finished.", 409)
    return JSONResponse({"ok": True, "paused": True})


def _release(engine, task_id):
    """After a resume or a retry: run it now instead of at the next poll."""
    from jarvis_core import tasks

    def go(connection):
        connection.execute("UPDATE tasks SET next_run = ? WHERE id = ? AND state = 'queued' AND next_run > ?",
                           (time.time(), task_id, time.time()))

    tasks._write(go)
    engine.run_due()


def _resume(task, body, channel):
    engine = srv.task_engine()
    if not (task.get("payload") or {}).get("paused"):
        return _error("That task is not paused.", 409)
    done = loop.unpause(task["id"])
    _audit("resume", task, {"done": bool(done)})
    if not done:
        return _error("That task already finished.", 409)
    if _wired(engine):
        _release(engine, task["id"])
    return JSONResponse({"ok": True, "paused": False, "wired": _wired(engine)})


def _stop(task, body, channel):
    stopped = srv.task_engine().cancel(task["id"])
    _audit("stop", task, {"stopped": bool(stopped)})
    if not stopped:
        return _error("That task already finished.", 409)
    return JSONResponse({"ok": True})


def _answer(task, body, channel):
    allowed = body.get("allow") is True
    taken = srv.task_engine().answer(task["id"], str(body.get("approval_id", "")), allowed)
    _audit("answer", task, {"allowed": allowed, "taken": bool(taken)})
    if not taken:
        return _error("That question is no longer waiting.", 409)
    return JSONResponse({"ok": True, "allowed": allowed})


def seed_checkpoint(old):
    """The checkpoint a retry starts from: the plan with finished steps kept and the rest set to pending, the observations
    of the kept steps, and the guard's record of completed side effects (so the loop answers a repeated one with the stored
    result instead of running it again). Budget and failure counts start fresh; a denial is not carried over, so the user
    deciding to retry means the question is asked again."""
    saved = (old.get("checkpoint") or {}).get("agent") or {}
    plan = dict(saved.get("plan") or {})
    steps, kept = [], set()
    for row in plan.get("steps", []):
        row = dict(row)
        if row.get("status") == "done" or row.get("status") == "skipped":
            kept.add(row["id"])
        else:
            row["status"], row["note"] = "pending", ""
        steps.append(row)
    plan["steps"] = steps
    guard = saved.get("guard") or {}
    return {"agent": {"plan": plan, "observations": [o for o in saved.get("observations", []) if o.get("step") in kept],
                      "meter": {"actions": 0, "tokens": 0, "retries": 0, "elapsed": 0},
                      "guard": {"done": dict(guard.get("done", {})), "failures": {}, "denied": [], "denied_tools": {},
                                "recent": []},
                      "seq": int(saved.get("seq", 0)), "replans": int(saved.get("replans", 0)), "claimed_done": False}}


def _retry(task, body, channel):
    """A new task from the old one: failed or cancelled tasks only, one retry per task (an idempotency key, so a second
    click returns the same task), seeded so completed side effects are not run again."""
    from contextlib import closing

    from jarvis_core import storage, tasks
    from jarvis_core.agent import budget as budget_mod, planner

    engine = srv.task_engine()
    if task["state"] not in ("failed", "cancelled"):
        return _error("Only a task that failed or was stopped can be retried.", 409)
    if not _wired(engine):
        return _error("Autonomous mode is on, but the agent loop is not connected in this build yet, so nothing can run.",
                      409)
    key = f"agent-retry:{task['id']}"
    with closing(storage.connect()) as connection:
        found = connection.execute("SELECT id FROM tasks WHERE idempotency_key = ?", (key,)).fetchone()
    if found:
        return JSONResponse({"ok": True, "task_id": found["id"], "existing": True})
    prompt = str((task.get("payload") or {}).get("prompt", ""))
    complexity = planner.classify(prompt)
    budget = budget_mod.for_complexity(complexity if complexity != planner.CHAT else planner.SIMPLE,
                                       state.load_settings())
    new_id = engine.submit(loop.KIND, {"prompt": prompt, "budget": vars(budget)}, title=task.get("title") or prompt[:80],
                           channel=task.get("channel") or "", idempotency_key=key,
                           timeout=float(budget.wall_seconds) + 120.0, max_attempts=2, backoff=2.0, delay=RETRY_DELAY)
    seed = seed_checkpoint(task) if ((task.get("checkpoint") or {}).get("agent") or {}).get("plan") else {}

    def release(connection):
        row = connection.execute("SELECT state, next_run FROM tasks WHERE id = ?", (new_id,)).fetchone()
        if row is None or row["state"] != "queued" or row["next_run"] < time.time() + RETRY_DELAY / 2:
            return False    # someone already released it
        connection.execute("UPDATE tasks SET checkpoint = ?, next_run = ?, updated = ? WHERE id = ?",
                           (json.dumps(seed, default=str), time.time(), time.time(), new_id))
        return True

    tasks._write(release)
    engine.run_due()
    _audit("retry", task, {"new": new_id[:12], "seeded": bool(seed)})
    return JSONResponse({"ok": True, "task_id": new_id, "existing": False, "seeded": bool(seed)})


async def task_pause(request):
    return await _guarded(request, "agent.pause", _pause)


async def task_resume(request):
    return await _guarded(request, "agent.resume", _resume)


async def task_stop(request):
    return await _guarded(request, "task.cancel", _stop)


async def task_retry(request):
    return await _guarded(request, "agent.retry", _retry)


async def task_answer(request):
    return await _guarded(request, "task.answer", _answer)


# ---------------------------------------------------------------- brain

def _brain_view():
    from jarvis_core import brain_profiles

    try:
        installed = brain_profiles.installed_tags()
    except Exception:  # noqa: BLE001 - Ollama not running: the list still shows, with "unknown" availability
        installed = None
    full = brain_profiles.view(installed)
    profiles = [{"name": "auto", "purpose": "Picks the right brain for each request.", "model": full["auto"].get("model") or "",
                 "valid": True, "problem": None, "experimental": False}]
    for name, row in full["profiles"].items():
        profiles.append({"name": name, "purpose": str(row.get("purpose", ""))[:160], "model": row.get("effective_model") or "",
                         "valid": bool(row.get("valid")), "problem": row.get("problem"),
                         "experimental": bool(row.get("experimental"))})
    return {"active": full["active"], "profiles": profiles, "installed_known": installed is not None}


async def brain(request):
    if not web.authorized(request):
        return web.denied()
    if not _enabled():
        return _off_get()
    return JSONResponse({"enabled": True, **await anyio.to_thread.run_sync(_brain_view)})


async def brain_set(request):
    if not web.authorized(request):
        return web.denied()
    refused = await web.check(request, "models.brains")
    if refused:
        return refused
    if not _enabled():
        return _off_post()
    data = await web.json_body(request)
    name = data.get("profile")
    if not isinstance(name, str):
        return _error("Choose a brain profile.")

    def choose():
        from jarvis_core import brain_profiles

        if name != brain_profiles.AUTO and name not in brain_profiles.PROFILE_NAMES:
            return _error("Unknown brain profile.")
        try:
            installed = brain_profiles.installed_tags()
        except Exception:  # noqa: BLE001
            installed = None
        problem = None if name == brain_profiles.AUTO else brain_profiles.problem_for(name, installed)
        if problem:
            return _error(problem)
        try:
            brain_profiles.activate(name, installed=installed)
        except brain_profiles.BrainProfileError as error:
            return _error(str(error))
        state.audit("agent", "brain", {"profile": name})
        return JSONResponse({"ok": True, **_brain_view()})

    return await anyio.to_thread.run_sync(choose)


# ---------------------------------------------------------------- the flag

async def enabled_set(request):
    if not web.authorized(request):
        return web.denied()
    refused = await web.check(request, "settings.agent_loop")
    if refused:
        return refused
    data = await web.json_body(request)
    if not isinstance(data.get("on"), bool):
        return _error('Send {"on": true} or {"on": false}.')
    previous = _enabled()
    state.save_settings({"agent_loop": data["on"]})
    state.audit("agent_loop", "on" if data["on"] else "off", {"was": previous, "channel": web.caller(request).channel})
    engine = srv.task_engine()
    if data["on"]:
        wiring.ensure(engine)   # a flag turned on after the server started registers the loop now
    return JSONResponse({"ok": True, "enabled": data["on"], "wired": _wired(engine)})


ROUTES = [
    Route("/api/v1/agent/status", web.needs(A, status)),
    Route("/api/v1/agent/enabled", enabled_set, methods=["POST"]),
    Route("/api/v1/agent/tasks", web.needs(A, tasks_list)),
    Route("/api/v1/agent/history", web.needs(A, history)),
    Route("/api/v1/agent/tasks/{task_id}", web.needs(A, task_detail)),
    Route("/api/v1/agent/tasks/{task_id}/events", web.needs(A, task_events)),
    Route("/api/v1/agent/tasks/{task_id}/pause", task_pause, methods=["POST"]),
    Route("/api/v1/agent/tasks/{task_id}/resume", task_resume, methods=["POST"]),
    Route("/api/v1/agent/tasks/{task_id}/stop", task_stop, methods=["POST"]),
    Route("/api/v1/agent/tasks/{task_id}/retry", task_retry, methods=["POST"]),
    Route("/api/v1/agent/tasks/{task_id}/answer", task_answer, methods=["POST"]),
    Route("/api/v1/agent/brain", web.needs(A, brain), methods=["GET"]),
    Route("/api/v1/agent/brain", brain_set, methods=["POST"]),
]
