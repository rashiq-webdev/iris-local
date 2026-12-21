"""What the AI workspace may see of an agent_loop task (Intelligence 2.0, M7).

Every view here is a whitelist built from the stored task: the payload, the observations (they hold unmasked tool arguments)
and the guard state never leave the server, and no key that could carry model reasoning is ever passed on. Events are the
concise `agent.*` summaries documented in docs/intelligence/AGENT_EVENTS.md plus the engine's own lifecycle events.
"""
import re

from . import planner

KIND = "agent_loop"
PREFIX = "agent."

# Keys that could hold private model reasoning. A normal event never has them (AGENT_EVENTS.md); this is the second wall.
FORBIDDEN = re.compile(r"reason(ing|s)$|think|thought|chain.?of.?thought|^cot$|scratch|monologue|rationale", re.I)
# "reason" itself is a short user-facing sentence (why a step or the run stopped): it is allowed, "reasoning" is not.
ALLOWED_KEYS = {"reason"}
TEXT_LIMIT = 400

# Per event kind, the data keys a client gets. Anything else in the payload is dropped.
EVENT_FIELDS = {
    "agent.plan": ("summary", "steps", "revision"),
    "agent.resumed": ("progress",),
    "agent.step_started": ("step", "title", "attempt"),
    "agent.tool_call": ("step", "tool", "args", "n"),
    "agent.tool_result": ("step", "tool", "ok", "denied", "text", "duplicate"),
    "agent.approval_needed": ("step", "tool", "summary"),
    "agent.step_done": ("step", "title", "evidence", "status", "reason"),
    "agent.replanned": ("step", "why", "revision", "change", "new_step", "summary"),
    "agent.paused": ("progress",),
    "agent.progress": ("progress", "budget"),
    "agent.final": ("completed", "unresolved", "status", "reason"),
    "queued": (), "started": ("attempt",), "approval_asked": ("id", "summary"),
    "approval_answered": ("id", "allowed"), "done": (), "failed": ("error",), "cancelled": (), "recovered": (),
}


def clean(value, depth=0):
    """A copy of `value` without reasoning-like keys at any depth, with long text cut."""
    if depth > 6:
        return None
    if isinstance(value, dict):
        return {str(k): clean(v, depth + 1) for k, v in value.items()
                if str(k) in ALLOWED_KEYS or not FORBIDDEN.search(str(k))}
    if isinstance(value, (list, tuple)):
        return [clean(v, depth + 1) for v in list(value)[:50]]
    if isinstance(value, str):
        return value[:TEXT_LIMIT]
    return value


def event_view(event):
    """One event for the client, or None for events that are internal (the engine's per-call step bookkeeping)."""
    kind = str(event.get("kind", ""))
    fields = EVENT_FIELDS.get(kind)
    if fields is None:
        return None
    data = event.get("data") if isinstance(event.get("data"), dict) else {}
    return {"id": event["id"], "time": event["time"], "kind": kind,
            "data": clean({key: data[key] for key in fields if key in data})}


def events_view(events):
    return [view for view in (event_view(e) for e in events) if view is not None]


def _agent(task):
    saved = (task.get("checkpoint") or {}).get("agent")
    return saved if isinstance(saved, dict) else {}


def _plan(task):
    saved = _agent(task)
    try:
        return planner.Plan.from_dict(saved["plan"]) if saved.get("plan") else None
    except (KeyError, TypeError, ValueError):
        return None


def display_status(task):
    """One word for the whole task: paused, waiting_approval, queued, running, done, cancelled, or how it ended
    (blocked / stopped / incomplete / failed, from the final report)."""
    state = task.get("state")
    paused = bool((task.get("payload") or {}).get("paused"))
    if state in ("done", "cancelled"):
        return state
    if state == "failed":
        final = (task.get("checkpoint") or {}).get("final") or {}
        return final.get("status") if final.get("status") in ("blocked", "stopped", "incomplete") else "failed"
    if paused:
        return "paused"
    return state


def summary(task):
    """The list row: status, progress and the plan in one short block."""
    plan = _plan(task)
    steps = plan.steps if plan else []
    live = [s for s in steps if s.status == "running"]
    approval = task.get("approval") or {}
    return {
        "id": task["id"], "title": task.get("title") or "", "state": task.get("state"), "status": display_status(task),
        "paused": bool((task.get("payload") or {}).get("paused")), "cancel_requested": bool(task.get("cancel_requested")),
        "created": task.get("created"), "updated": task.get("updated"), "attempts": task.get("attempts"),
        "progress": plan.progress() if plan else 0.0,
        "steps_total": len([s for s in steps if s.status != "skipped"]),
        "steps_done": len([s for s in steps if s.status == "done"]),
        "current": live[0].title if live else "",
        "plan_summary": plan.summary() if plan else "",
        "error": str(task.get("error") or "")[:300],
        "approval": ({"id": approval.get("id"), "summary": str(approval.get("summary", ""))[:300]}
                     if task.get("state") == "waiting_approval" and approval.get("id") else None),
    }


PATH = re.compile(r"(?:[A-Za-z]:[\\/][^\s\"'<>|*?]+|(?<![\w/])/(?:home|Users|tmp|var|mnt)/[^\s\"'<>|*?]+)")
WRITES = re.compile(r"write|save|create|export|download|screenshot|generate|zip|compress|copy|move|rename", re.I)


def artifacts(task):
    """Files the task is known to have produced: paths in the successful results of writing-type tools. A path is only
    text; the app never opens one by itself. (The loop's report has no artifact list yet: this is derived, not exact.)"""
    found, seen = [], set()
    for obs in _agent(task).get("observations", []):
        if not isinstance(obs, dict) or not obs.get("ok") or not WRITES.search(str(obs.get("tool", ""))):
            continue
        for match in PATH.findall(str(obs.get("result", ""))):
            path = match.rstrip(".,;:)")
            if path not in seen and len(found) < 20:
                seen.add(path)
                found.append({"path": path[:300], "tool": str(obs.get("tool", ""))[:60]})
    return found


def detail(task, events, wired=True):
    """One task in full: plan and per-step status, budget used and allowed, recent events, the final report."""
    plan = _plan(task)
    agent = _agent(task)
    meter = agent.get("meter") or {}
    limits = (task.get("payload") or {}).get("budget") or {}
    final = (task.get("checkpoint") or {}).get("final")
    view = summary(task)
    view.update({
        "prompt": str((task.get("payload") or {}).get("prompt", ""))[:500],
        "plan": ({"goal": plan.goal[:300], "revision": plan.revision,
                  "steps": [{"id": s.id, "title": s.title, "status": s.status, "depends_on": list(s.depends_on),
                             "attempts": s.attempts, "note": s.note[:300]} for s in plan.steps]} if plan else None),
        "budget": {"actions": int(meter.get("actions", 0)), "tokens": int(meter.get("tokens", 0)),
                   "retries": int(meter.get("retries", 0)), "elapsed": float(meter.get("elapsed", 0)),
                   "limits": {k: limits.get(k) for k in ("actions", "wall_seconds", "tokens", "retries")}},
        "final": clean({k: final.get(k) for k in ("status", "completed", "unresolved", "reason", "contradiction")})
        if isinstance(final, dict) else None,
        # The reply the assistant composed from what the tools actually returned (wiring.after); text only.
        "answer": str((task.get("checkpoint") or {}).get("answer") or "")[:4000],
        "artifacts": artifacts(task),
        "events": events_view(events),
        "cursor": events[-1]["id"] if events else 0,
        "wired": wired,
    })
    return view
