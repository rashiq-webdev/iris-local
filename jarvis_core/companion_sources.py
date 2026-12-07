"""Where Jarvis's existing events become Companion events (docs/companion/EVENT_SYSTEM.md, "Sources").

Each function here is called from ONE place that already knows the thing happened (Claude Code watcher, task engine,
reminder history, audit log, model jobs, file transfers, ...). They only translate: no polling loop of their own, no
AI model, nothing from an event is ever executed. Every function is safe to call while the companion is off (it
returns at once and records nothing) and never raises into its caller.
"""
import functools
import threading
import time

from . import companion_events as events
from .branding import ASSISTANT_NAME

_lock = threading.Lock()
_codex = {}          # codex session -> last state (to see needs-you / finished transitions)
_approvals = {}      # approval id -> True while it is listed as waiting
_link = {}           # device id -> last known online state
_health = {}         # health key -> True while its alert is active (so recovery is reported once)
_next = {"link": 0.0, "health": 0.0}
LINK_EVERY, HEALTH_EVERY = 30.0, 180.0
STATUS_WINDOW = 6 * 3600   # a status that moves on (running -> done) stays one row for this long


def _safe(function):
    @functools.wraps(function)
    def guarded(*args, **kwargs):
        try:
            return function(*args, **kwargs)
        except Exception:  # noqa: BLE001 - reporting must never break what is reported
            return None

    return guarded


# ----------------------------------------------------------------------------------- coding agents

@_safe
def claude_transition(kind, session, project):
    """jarvis_push.Watcher.check: Claude Code needs you / finished. One row per session (needs-you becomes finished)."""
    events.publish(kind, project=project or "Claude Code", dedupe_key=f"claude:{session}", window=STATUS_WINDOW)


@_safe
def codex_rows(rows):
    """voice_call_server.codex_loop: Codex sessions (the same rows the dashboard shows)."""
    if not events.enabled():
        return
    for row in rows or []:
        session, now = str(row.get("session") or row.get("project") or ""), row.get("state")
        before = _codex.get(session)
        if before is not None:
            project = row.get("project") or "Codex"
            if now == "needs_you" and before != "needs_you":
                events.publish("codex_needs_you", project=project, dedupe_key=f"codex:{session}", window=STATUS_WINDOW)
            elif now in ("idle", "quiet") and before in ("working", "needs_you"):
                events.publish("codex_finished", project=project, dedupe_key=f"codex:{session}", window=STATUS_WINDOW)
        _codex[session] = now
    for gone in set(_codex) - {str(r.get("session") or r.get("project") or "") for r in rows or []}:
        _codex.pop(gone, None)


@_safe
def agent_approvals(items):
    """voice_call_server.codex_loop: Claude Code / Codex prompts waiting for an answer (claude_approvals()). Only who
    asks, what kind of prompt and the project name: never the command, file, plan or question."""
    if not events.enabled():
        return
    items = items() if callable(items) else items  # a callable is only evaluated while the companion is on
    waiting = set()
    for item in items or []:
        ident = str(item.get("id") or "")[:60]
        if not ident:
            continue
        waiting.add(ident)
        if ident not in _approvals:
            what = {"question": "question", "plan": "plan"}.get(item.get("kind"), "permission")
            events.publish("agent_approval", agent=item.get("agent") or "An agent", what=what,
                           project=item.get("project") or "a project", dedupe_key=f"approval:{ident}", window=3600)
        _approvals[ident] = True
    for ident in [i for i in _approvals if i not in waiting]:
        _approvals.pop(ident, None)
        events.publish("approval_resolved", dedupe_key=f"approval:{ident}", window=3600)


@_safe
def jarvis_approval(request_id, waiting):
    """voice_call_server.phone_confirm: Jarvis itself asks for an OK (the question text stays on the PC and phone UI)."""
    key = f"jarvis-approval:{str(request_id)[:40]}"
    events.publish("jarvis_approval" if waiting else "approval_resolved", dedupe_key=key, window=3600)


@_safe
def long_task_done():
    """voice_call_server.answer path: a long request finished (no request text, no reply text)."""
    events.publish("task_finished", dedupe_key=f"chat-task:{time.time_ns()}")


# ----------------------------------------------------------------------------------- task engine

@_safe
def task_event(task_id, kind):
    """jarvis_core.tasks.Engine._notify: a task asks for approval, finishes or fails. One row per task."""
    if kind not in ("approval_asked", "done", "failed", "cancelled") or not events.enabled():
        return
    if kind == "cancelled":  # a cancelled task's open approval is no longer waiting (update only, never new)
        events.publish("approval_resolved", dedupe_key=f"task:{task_id}", window=STATUS_WINDOW * 4)
        return
    from . import tasks

    task = tasks.get(task_id) or {}
    label = "A " + str(task.get("kind") or "background").replace("_", " ") + " task"
    key = f"task:{task_id}"
    name = {"approval_asked": "task_approval", "done": "task_done", "failed": "task_failed"}[kind]
    events.publish(name, label=label, dedupe_key=key, window=STATUS_WINDOW * 4)


# ----------------------------------------------------------------------------------- reminders and alerts

@_safe
def history_entry(source, message, entry_id):
    """jarvis_push.Watcher._history: a new row of the reminders/alerts history (reminder fired, watch alert, Claude
    status). Reminder text is the user's own: private."""
    text = str(message or "")
    if text.startswith("#") and ": " in text[:12]:
        text = text.split(": ", 1)[1]
    if source == "reminder":
        events.publish("reminder", text=text, dedupe_key=f"history:{entry_id}")
    elif source == "claude":
        events.publish("claude_status", text=text, dedupe_key=f"history:{entry_id}")
    elif source == "watch":
        lowered = text.lower()
        extra = {}
        if lowered.startswith("battery"):
            extra = dict(category="pc_health", actions=[("open", "PC status", "pc_status")])
        elif lowered.startswith("only") and "free" in lowered:
            extra = dict(category="pc_health", actions=[("open", "PC status", "pc_status")])
        events.publish("watch_alert", text=text, dedupe_key=f"history:{entry_id}", **extra)


# ----------------------------------------------------------------------------------- PC health and link

def _overview():
    from . import tools_system

    return tools_system.overview()


@_safe
def pc_health(info=None):
    """Battery, storage and GPU temperature from the existing system overview (tools_system.overview)."""
    info = info if info is not None else _overview()
    if not isinstance(info, dict):
        return
    battery = info.get("battery")
    if isinstance(battery, dict) and isinstance(battery.get("percent"), (int, float)):
        percent, charging = int(battery["percent"]), bool(battery.get("charging"))
        _threshold("pc:battery", low=percent <= 20 and not charging, ok=charging or percent >= 30,
                   low_kind="pc_battery_low", ok_kind="pc_battery_ok", percent=percent)
    for disk in info.get("disks") or []:
        if not isinstance(disk, dict) or not isinstance(disk.get("free_gib"), (int, float)):
            continue
        drive, free = str(disk.get("drive", "?"))[:8], disk["free_gib"]
        used = disk.get("used_percent") or 0
        _threshold(f"pc:disk:{drive}", low=free < 10 or used >= 97, ok=free >= 15 and used <= 94,
                   low_kind="pc_storage_low", ok_kind="pc_storage_ok", drive=drive, free=free)
    temps = []
    for gpu in info.get("gpu") if isinstance(info.get("gpu"), list) else []:
        try:
            temps.append(float(gpu.get("temperature_c")))
        except (TypeError, ValueError, AttributeError):
            pass
    if temps:
        hottest = int(max(temps))
        _threshold("pc:gpu_temp", low=hottest >= 85, ok=hottest <= 75, low_kind="pc_temp_high",
                   ok_kind="pc_temp_ok", temp=hottest)


def _threshold(key, *, low, ok, low_kind, ok_kind, **fields):
    """One alert per crossing: low raises it, ok clears it once (the same row is updated in place)."""
    with _lock:
        active = _health.get(key, False)
        if low and not active:
            _health[key] = True
            send = low_kind
        elif ok and active:
            _health[key] = False
            send = ok_kind
        else:
            return
    events.publish(send, dedupe_key=key, window=24 * 3600, **fields)


@_safe
def link_presence(devices):
    """Paired devices going online/offline (app_devices.devices() rows)."""
    for item in devices or []:
        ident, online = item.get("id"), bool(item.get("online"))
        if not ident:
            continue
        before = _link.get(ident)
        _link[ident] = online
        if before is None or before == online:
            continue
        # The event is for every device, so it must not carry this device's name (the owner chose it, e.g. a family
        # member's phone): another paired phone would read it (phase 6 closure). The Devices screen has the names.
        events.publish("link_up" if online else "link_down", name="A device",
                       dedupe_key=f"link:{ident}", window=24 * 3600)


@_safe
def tick():
    """jarvis_push.Watcher.check (already every 2 s): at most every 30 s the link state, every 3 minutes PC health."""
    now = time.monotonic()
    if now >= _next["link"]:
        _next["link"] = now + LINK_EVERY
        if events.enabled():
            from . import app_devices

            link_presence(app_devices.devices())
    if now >= _next["health"]:
        _next["health"] = now + HEALTH_EVERY
        if events.enabled():
            pc_health()


# ----------------------------------------------------------------------------------- audit, models, files

AUDIT = {
    ("voice_call", "login_denied"): ("security_login_denied", "security:login"),
    ("api", "desktop_login_denied"): ("security_login_denied", "security:login"),
    ("connect_pairing", "failed"): ("security_pairing_failed", "security:pairing"),
    ("connect_pairing", "refused"): ("security_pairing_failed", "security:pairing"),
    ("app_device", "revoked"): ("security_device_revoked", "security:revoked"),
    ("app_device", "revoked_all"): ("security_device_revoked", "security:revoked"),
    ("direct_action", "refused"): ("security_refused", "security:refused"),
    ("session_helper", "refused"): ("security_refused", "security:refused"),
    ("local_only", "blocked"): ("security_refused", "security:refused"),
    ("connect_pairing", "paired"): ("pairing_done", None),
    ("connect_device", "key_offered"): ("pairing_offer", None),
    ("connect_vpn", "failed"): ("link_problem", "link:vpn"),
    ("connect_vpn", "not_running"): ("link_problem", "link:vpn"),
    ("connect_lan", "failed"): ("link_problem", "link:lan"),
}


@_safe
def on_audit(kind, outcome, details):
    """jarvis_core.state.audit: the security-relevant audit entries. Only the (kind, outcome) pair and a few
    harmless fields are used: never the audit details themselves."""
    rule = AUDIT.get((kind, outcome))
    if rule is None:
        return
    details = details if isinstance(details, dict) else {}
    name, key = rule
    if (kind, outcome) == ("direct_action", "refused"):  # a paused / safe-mode refusal is not a security event
        why = str(details.get("why", ""))
        if "isn't allowed" not in why and "only be changed on the PC" not in why:
            return
    fields, extra = {}, {}
    if name == "link_problem":
        fields["text"] = f"The remote link failed or stopped. Check {ASSISTANT_NAME} Desktop > My devices."
    elif name == "pairing_done":
        fields["type"] = str(details.get("type") or "A device").capitalize()
        extra["dedupe_key"] = f"pairing:{str(details.get('id', ''))[:30]}"
    elif name == "pairing_offer":
        fields["name"] = "A device"
        extra["dedupe_key"] = f"pairing-offer:{str(details.get('id', ''))[:30]}"
    events.publish(name, **fields, **({"dedupe_key": key, "window": 600} if key else extra))


@_safe
def model_event(what, model, outcome):
    """model_downloads._finish and model_manager._benchmark: a download or benchmark ended."""
    if outcome not in ("done", "failed"):
        return
    kind = {"download": "model_download_", "bench": "model_bench_"}[what] + outcome
    events.publish(kind, model=model, dedupe_key=f"model:{what}:{str(model)[:60]}", window=600)


@_safe
def transfer(kind, size, device, outcome):
    """connect_files.record: a file transfer ended. Only the device that did it is told; never the file name."""
    if outcome not in ("done", "checksum mismatch"):
        return
    mb = (size or 0) / (1024 * 1024)
    amount = f"{mb:.1f} MB" if mb >= 0.1 else f"{(size or 0) / 1024:.0f} KB"
    what = "A file you sent" if kind == "upload" else "A file you asked for"
    events.publish("transfer_done" if outcome == "done" else "transfer_failed", what=what, size=amount,
                   device=str(device or ""), dedupe_key=f"transfer:{time.time_ns()}")
