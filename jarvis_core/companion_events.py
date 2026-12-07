"""The Jarvis Companion's PC-side event store (docs/companion/EVENT_SYSTEM.md).

The optional floating assistant on the phone asks this PC "what happened since cursor N?". Existing parts of Jarvis
(Claude Code watcher, tasks, reminders, system stats, pairing, audit, ...) hand one small `publish(kind, ...)` call to
this module at the place the thing already happens; nothing here polls, nothing here calls an AI model, and nothing
here ever executes anything an event says.

Rules this module keeps for every event, whoever published it:
  * OFF by default (`companion_enabled` setting): while off, publish() records nothing and the routes answer
    {"enabled": false, "events": []}.
  * Deterministic templates (TEMPLATES) turn a kind plus a few short fields into the title and body. `SUMMARIZER`
    is a seam for a future local summary; it is None and nothing sets it.
  * Titles <= 80 and bodies <= 240 characters, one line, control and bidi characters removed, secret formats
    scrubbed. An event whose text came from the user (a reminder) is `private`: its body is stored as the generic
    public text unless the owner turned on `companion_private_bodies`.
  * `actions[].target` is only a feature id from TARGETS. Priority 3 (urgent) is only for approvals and security.
  * The store is one bounded JSON file in the data folder, written atomically, guarded by one lock.
"""
import hashlib
import json
import re
import threading
import time
import uuid
from datetime import datetime, timezone

from . import state
from .branding import ASSISTANT_NAME

VERSION = 1
CATEGORIES = ("dev", "approval", "task", "reminder", "pc_health", "pc_link", "model", "transfer", "pairing",
              "security", "briefing", "custom")
URGENT_CATEGORIES = ("approval", "security")
TARGETS = ("approvals", "claude_code", "codex", "pc_status", "tasks", "reminders", "models", "files", "devices",
           "security", "briefing", "chat", "settings")
MAX_EVENTS = 500
MAX_TITLE, MAX_BODY, MAX_LABEL, MAX_ACTIONS = 80, 240, 24, 3
MAX_RETENTION = 14 * 24 * 3600      # nothing is kept longer, whatever its expiry
DEDUPE_WINDOW = 300                 # seconds in which the same dedupe_key is one row
RATE_WINDOW, RATE_MAX = 60, 12      # new rows per category per window; the rest fold into one summary row
GROUP_WINDOW, GROUP_MAX = 120, 3    # new rows per group per window; the rest fold into one summary row
MAX_SNOOZE = 7 * 24 * 3600
MAX_IDS = 100
PAGE_DEFAULT, PAGE_MAX = 50, 100
DEFAULT_EXPIRY = {0: 3 * 3600, 1: 12 * 3600, 2: 48 * 3600, 3: 24 * 3600}

SUMMARIZER = None  # seam: callable(kind, fields) -> (title, body) or None. Unused; events never reach an AI model.

# kind -> category, priority, title/body templates (filled from short, cleaned fields), expiry, actions, group.
# Approval details (the command, the file, the plan, the question) are never part of a template.
TEMPLATES = {
    "claude_needs_you": dict(category="dev", priority=2, title="Claude Code needs you",
                             body="{project} is waiting for your answer.", expires_s=2 * 3600,
                             actions=[("open", "Open", "claude_code")], group="claude"),
    "claude_finished": dict(category="dev", priority=1, title="Claude Code finished",
                            body="{project} is done.", expires_s=12 * 3600,
                            actions=[("open", "Open", "claude_code")], group="claude"),
    "codex_needs_you": dict(category="dev", priority=2, title="Codex needs you",
                            body="{project} is waiting for you.", expires_s=2 * 3600,
                            actions=[("open", "Open", "codex")], group="codex"),
    "codex_finished": dict(category="dev", priority=1, title="Codex finished",
                           body="{project} is done.", expires_s=12 * 3600,
                           actions=[("open", "Open", "codex")], group="codex"),
    "agent_approval": dict(category="approval", priority=3, title="Approval needed",
                           body="{agent} is asking for your {what} in {project}.", expires_s=15 * 60,
                           actions=[("review", "Review", "approvals")], group="approvals"),
    "approval_resolved": dict(category="approval", priority=0, title="Approval handled",
                              body="That request is no longer waiting.", expires_s=10 * 60, actions=[],
                              group="approvals", resolved=True),
    "jarvis_approval": dict(category="approval", priority=3, title=f"{ASSISTANT_NAME} needs your OK",
                            body=f"Open {ASSISTANT_NAME} to approve or deny.", expires_s=5 * 60,
                            actions=[("review", "Review", "approvals")], group="approvals"),
    "task_approval": dict(category="approval", priority=3, title="A task needs your OK",
                          body="A background task is waiting for you.", expires_s=15 * 60,
                          actions=[("review", "Review", "approvals")], group="approvals"),
    "task_done": dict(category="task", priority=0, title="Task done", body="{label} finished.",
                      expires_s=6 * 3600, actions=[("open", "Open", "tasks")], group="tasks"),
    "task_failed": dict(category="task", priority=2, title="A task failed", body="{label} did not finish.",
                        expires_s=24 * 3600, actions=[("open", "Open", "tasks")], group="tasks"),
    "task_finished": dict(category="task", priority=1, title=f"{ASSISTANT_NAME} finished your task",
                          body="A long request is done.", expires_s=12 * 3600,
                          actions=[("open", "Open", "chat")], group="tasks"),
    "reminder": dict(category="reminder", priority=2, title="Reminder", body="{text}",
                     public_body="A reminder is due.", expires_s=24 * 3600,
                     actions=[("open", "Open", "reminders")], group="reminders", private=True),
    "watch_alert": dict(category="task", priority=1, title=f"{ASSISTANT_NAME} alert", body="{text}", expires_s=24 * 3600,
                        actions=[("open", "Open", "pc_status")], group="alerts"),
    "claude_status": dict(category="dev", priority=1, title="Claude status changed", body="{text}",
                          expires_s=12 * 3600, actions=[], group="claude-status"),
    "pc_battery_low": dict(category="pc_health", priority=2, title="PC battery low",
                           body="{percent}% left and not charging.", expires_s=12 * 3600,
                           actions=[("open", "PC status", "pc_status")], group="pc"),
    "pc_battery_ok": dict(category="pc_health", priority=0, title="PC battery OK",
                          body="{percent}% and OK now.", expires_s=3 * 3600, actions=[], group="pc"),
    "pc_storage_low": dict(category="pc_health", priority=2, title="PC storage low",
                           body="{drive} has {free} GiB free.", expires_s=48 * 3600,
                           actions=[("open", "PC status", "pc_status")], group="pc"),
    "pc_storage_ok": dict(category="pc_health", priority=0, title="PC storage OK",
                          body="{drive} has {free} GiB free again.", expires_s=3 * 3600, actions=[], group="pc"),
    "pc_temp_high": dict(category="pc_health", priority=2, title="PC GPU running hot",
                         body="The GPU is at {temp} C.", expires_s=12 * 3600,
                         actions=[("open", "PC status", "pc_status")], group="pc"),
    "pc_temp_ok": dict(category="pc_health", priority=0, title="PC GPU cooled down",
                       body="The GPU is at {temp} C.", expires_s=3 * 3600, actions=[], group="pc"),
    "link_up": dict(category="pc_link", priority=0, title="{name} connected", body="Linked to this PC.",
                    expires_s=3 * 3600, actions=[("open", "Devices", "devices")], group="link"),
    "link_down": dict(category="pc_link", priority=1, title="{name} disconnected", body="The link to this PC dropped.",
                      expires_s=12 * 3600, actions=[("open", "Devices", "devices")], group="link"),
    "link_problem": dict(category="pc_link", priority=1, title="PC link problem", body="{text}",
                         expires_s=12 * 3600, actions=[("open", "Devices", "devices")], group="link"),
    "model_download_done": dict(category="model", priority=1, title="Model downloaded", body="{model} is ready.",
                                expires_s=24 * 3600, actions=[("open", "Models", "models")], group="models"),
    "model_download_failed": dict(category="model", priority=2, title="Model download failed",
                                  body="{model} did not finish downloading.", expires_s=24 * 3600,
                                  actions=[("open", "Models", "models")], group="models"),
    "model_bench_done": dict(category="model", priority=1, title="Model benchmark done",
                             body="{model} finished its benchmark.", expires_s=24 * 3600,
                             actions=[("open", "Models", "models")], group="models"),
    "model_bench_failed": dict(category="model", priority=1, title="Model benchmark failed",
                               body="{model} could not be benchmarked.", expires_s=24 * 3600,
                               actions=[("open", "Models", "models")], group="models"),
    "transfer_done": dict(category="transfer", priority=1, title="File transfer finished", body="{what} ({size}).",
                          expires_s=12 * 3600, actions=[("open", "Files", "files")], group="transfer"),
    "transfer_failed": dict(category="transfer", priority=1, title="File transfer failed", body="{what} did not arrive.",
                            expires_s=12 * 3600, actions=[("open", "Files", "files")], group="transfer"),
    "pairing_offer": dict(category="pairing", priority=2, title="A device wants to be trusted",
                          body="{name} offered its key. Accept or decline it at the PC.", expires_s=24 * 3600,
                          actions=[("open", "Devices", "devices")], group="pairing"),
    "pairing_done": dict(category="pairing", priority=2, title="New device paired", body="{type} added to this PC.",
                         expires_s=48 * 3600, actions=[("open", "Devices", "devices")], group="pairing"),
    "security_login_denied": dict(category="security", priority=3, title="Sign-in refused",
                                  body="A sign-in attempt was refused.", expires_s=24 * 3600,
                                  actions=[("open", "Security", "security")], group="security"),
    "security_pairing_failed": dict(category="security", priority=2, title="Pairing attempt failed",
                                    body="A wrong pairing code was refused.", expires_s=24 * 3600,
                                    actions=[("open", "Security", "security")], group="security"),
    "security_device_revoked": dict(category="security", priority=2, title="Device removed",
                                    body="A paired device was removed.", expires_s=48 * 3600,
                                    actions=[("open", "Devices", "devices")], group="security"),
    "security_refused": dict(category="security", priority=1, title="Action refused",
                             body=f"{ASSISTANT_NAME} refused an action that was not allowed.", expires_s=24 * 3600,
                             actions=[("open", "Security", "security")], group="security"),
    "briefing": dict(category="briefing", priority=1, title="{title}", body="{text}", expires_s=24 * 3600,
                     actions=[("open", "Open", "briefing")], group="briefing"),
    "custom": dict(category="custom", priority=1, title="{title}", body="{text}", expires_s=24 * 3600,
                   actions=[], group=""),
}

_RESERVED = {"title", "body", "category", "priority", "device", "expires_s", "actions", "dedupe_key", "group",
             "private", "public_body", "window"}
_CONTROL = re.compile("[\x00-\x1f\x7f-\x9f​-‏ -‮⁦-⁩﻿]")
_KEYVAL = re.compile(r"(?i)\b(api[_ -]?key|token|secret|password|passwd|pin|authorization|cookie)\b\s*[:=]\s*\S+")
_OPAQUE = re.compile(r"[A-Za-z0-9+/_-]{32,}={0,2}")  # long runs; only those mixing letters and digits are removed


def _opaque(match):
    run = match.group()
    return "[removed]" if any(c.isdigit() for c in run) and any(c.isalpha() for c in run) else run
_ID_SAFE = re.compile(r"[^A-Za-z0-9_.:-]")
_lock = threading.RLock()
_cache = {"path": None, "data": None}
_rates = {}    # category -> [times of new rows]
_groups = {}   # group -> [times of new rows]


# --------------------------------------------------------------------------- text

def clean(value, limit):
    """One line of at most `limit` characters: control/bidi characters removed, secret formats scrubbed. Whatever the
    text says stays text."""
    text = "" if value is None else str(value)[:limit * 4 + 400]  # bounded before any scanning
    text = _CONTROL.sub(" ", text)
    text = state.SECRET_VALUE.sub("[secret removed]", text)
    text = _KEYVAL.sub(lambda match: f"{match.group(1)}: [removed]", text)
    text = _OPAQUE.sub(_opaque, text)
    text = " ".join(text.split())
    return text if len(text) <= limit else text[:max(0, limit - 1)].rstrip() + "…"


def _token(value, limit=64):
    return _ID_SAFE.sub("", str(value or ""))[:limit]


def _fields(raw):
    return {str(key)[:30]: clean(value, MAX_BODY if key == "text" else 60)
            for key, value in raw.items() if key not in _RESERVED}


class _Fill(dict):
    def __missing__(self, key):
        return ""


# --------------------------------------------------------------------------- settings and file

def enabled():
    try:
        return state.load_settings().get("companion_enabled") is True
    except Exception:  # noqa: BLE001 - an unreadable setting means off
        return False


def _private_allowed():
    try:
        return state.load_settings().get("companion_private_bodies") is True
    except Exception:  # noqa: BLE001
        return False


def path():
    return state.ROOT / "companion_events.json"


def _now():
    return time.time()


def _iso(epoch):
    return datetime.fromtimestamp(epoch, state.IST).isoformat(timespec="seconds")


def _blank():
    # A fresh store starts its cursor at the clock so a wiped file can never hand out a number a phone already saw.
    return {"version": VERSION, "seq": int(_now()), "events": [], "views": {}}


def _sig(target):
    try:
        info = target.stat()
        return (info.st_mtime_ns, info.st_size)
    except OSError:
        return None


def _load():
    target = path()
    if _cache["path"] == str(target) and _cache["data"] is not None and _cache.get("sig") == _sig(target):
        return _cache["data"]  # unchanged on disk; another process (the audit hook runs everywhere) changed it otherwise
    data = None
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
        if not isinstance(data, dict) or not isinstance(data.get("events"), list) or not isinstance(data.get("seq"), int):
            raise ValueError("bad shape")
        if not isinstance(data.get("views"), dict):
            data["views"] = {}
    except FileNotFoundError:
        data = _blank()
    except (OSError, ValueError):
        try:  # a damaged file is kept aside, never trusted and never silently re-read
            target.replace(target.with_suffix(".bad"))
        except OSError:
            pass
        data = _blank()
    data["events"] = [item for item in data["events"] if isinstance(item, dict) and isinstance(item.get("seq"), int)
                      and isinstance(item.get("id"), str)]
    _cache.update(path=str(target), data=data, sig=_sig(target))
    return data


def _save(data):
    state.atomic_write(path(), json.dumps(data, separators=(",", ":")))
    _cache["sig"] = _sig(path())


def reset_cache():
    """For tests and a changed data folder: forget the in-memory copy (the file stays)."""
    with _lock:
        _cache.update(path=None, data=None)
        _rates.clear()
        _groups.clear()


def _purge(data, now):
    keep = []
    for item in data["events"]:
        exp = item.get("_exp")
        if (exp is not None and exp <= now) or now - item.get("_t", now) > MAX_RETENTION:
            continue
        keep.append(item)
    if len(keep) > MAX_EVENTS:  # over the cap: the oldest of the least important go first
        keep.sort(key=lambda item: item["seq"])
        for item in list(keep):
            if len(keep) <= MAX_EVENTS:
                break
            if item.get("priority", 1) < 3:
                keep.remove(item)
        keep = keep[-MAX_EVENTS:]
    changed = len(keep) != len(data["events"])
    data["events"] = keep
    live = {item["id"] for item in keep}
    for view in data["views"].values():
        for name in ("read", "dismissed"):
            before = view.get(name, [])
            view[name] = [i for i in before if i in live]
        view["snooze"] = {i: u for i, u in (view.get("snooze") or {}).items() if i in live}
        view["wake"] = {i: s for i, s in (view.get("wake") or {}).items() if i in live}
    return changed


def _view(data, viewer):
    view = data["views"].setdefault(viewer or "pc", {})
    view.setdefault("read", [])
    view.setdefault("dismissed", [])
    view.setdefault("snooze", {})
    view.setdefault("wake", {})
    return view


# --------------------------------------------------------------------------- publishing

def _actions(raw):
    found = []
    for item in (raw or [])[:MAX_ACTIONS]:
        if isinstance(item, dict):
            ident, label, target = item.get("id"), item.get("label"), item.get("target")
        else:
            try:
                ident, label, target = item
            except (TypeError, ValueError):
                continue
        if target not in TARGETS:  # only a feature id: never a command, a URL or a path
            continue
        found.append({"id": _token(ident, 24) or "open", "label": clean(label, MAX_LABEL) or "Open", "target": target})
    return found


def _view_event(item):
    return {key: value for key, value in item.items() if not key.startswith("_")}


def _fold(data, category, group, priority, now, device=""):
    """None to let a new row in, or the summary row that takes this one's place when `category` or `group` is busy."""
    stamps = _rates.setdefault(category, [])
    stamps[:] = [t for t in stamps if now - t < RATE_WINDOW]
    busy_group = None
    if group and priority < 3:  # urgent events are never folded away
        times = _groups.setdefault(group, [])
        times[:] = [t for t in times if now - t < GROUP_WINDOW]
        if len(times) >= GROUP_MAX:
            busy_group = group
    busy_category = len(stamps) >= RATE_MAX and priority < 3
    if not (busy_group or busy_category):
        stamps.append(now)
        if group:
            _groups.setdefault(group, []).append(now)
        return None
    key = (f"fold:group:{group}" if busy_group else f"fold:category:{category}") + f":{device}"
    label = group if busy_group else category.replace("_", " ")
    row = next((i for i in data["events"] if i["dedupe_key"] == key and i["device"] == device), None)
    count = (row.get("_hits", 0) if row else 0) + 1
    worst = max(priority, row["priority"] if row else 0)
    values = dict(category=category, priority=min(worst, 2) if category not in URGENT_CATEGORIES else worst,
                  title=clean(f"{count} more {label} updates", MAX_TITLE),
                  body=f"Several updates arrived quickly. Open {ASSISTANT_NAME} to see them.", group=group or "",
                  actions=_actions([("open", "Open", "pc_status")]), private=False, _hits=count)
    return key, row, values


def _stamp(data, item, now):
    data["seq"] += 1
    item["seq"] = data["seq"]
    item["time"] = _iso(now)
    item["_t"] = now


def _clear_views(data, event_id):
    for view in data["views"].values():
        view["read"] = [i for i in view["read"] if i != event_id]
        view["dismissed"] = [i for i in view["dismissed"] if i != event_id]
        view["snooze"].pop(event_id, None)
        view["wake"].pop(event_id, None)


def publish(kind, title=None, body=None, **options):
    """Record one event (or update the one with this dedupe_key). Returns the event as the phone sees it, or None when
    the companion is off, the event was dropped, or anything went wrong: a source never has to guard this call.

    kind: a TEMPLATES key (unknown kinds are 'custom'). Short template values come as keyword arguments (project=,
    percent=, ...); reserved keywords: category, priority, device, expires_s, actions, dedupe_key, group, private,
    public_body, window (seconds in which the same dedupe_key is one row; default 300)."""
    try:
        if not enabled():
            return None
        return _publish(kind, title, body, options)
    except Exception:  # noqa: BLE001 - the companion must never break the thing it reports on
        return None


def _publish(kind, title, body, options):
    spec = TEMPLATES.get(kind) or TEMPLATES["custom"]
    fields = _fields(options)
    fill = _Fill(fields)
    if title is None:
        title = spec["title"].format_map(fill)
    if body is None:
        body = spec["body"].format_map(fill)
    if callable(SUMMARIZER):  # seam only
        try:
            summary = SUMMARIZER(kind, dict(fields))
            if summary:
                title, body = summary
        except Exception:  # noqa: BLE001
            pass
    category = options.get("category") or spec["category"]
    category = category if category in CATEGORIES else "custom"
    priority = options.get("priority", spec["priority"])
    priority = priority if isinstance(priority, int) and not isinstance(priority, bool) else 1
    priority = max(0, min(3, priority))
    resolved = bool(spec.get("resolved"))  # "handled": only ever updates a request row, never urgent, never new
    if category == "approval" and not resolved:
        priority = 3
    elif priority == 3 and category not in URGENT_CATEGORIES:
        priority = 2  # urgent is for approvals and security only
    private = bool(options.get("private", spec.get("private", False)))
    if private and not _private_allowed():
        body = options.get("public_body") or spec.get("public_body") or ""
    title, body = clean(title, MAX_TITLE) or clean(kind, MAX_TITLE), clean(body, MAX_BODY)
    device = _token(options.get("device", ""))
    group = _token(options.get("group", spec.get("group", "")), 40)
    actions = _actions(options.get("actions", spec.get("actions")))
    expires_s = options.get("expires_s", spec.get("expires_s", DEFAULT_EXPIRY[priority]))
    window = options.get("window", DEDUPE_WINDOW)
    raw_key = str(options.get("dedupe_key") or "")  # hashed, never cleaned: ids are long and must stay distinct
    if raw_key:
        key = "k:" + hashlib.sha256(raw_key[:400].encode("utf-8", "replace")).hexdigest()[:24]
    else:
        key = f"{kind}:" + hashlib.sha256(f"{title}\n{body}\n{device}".encode("utf-8")).hexdigest()[:16]
    now = _now()
    with _lock:
        data = _load()
        _purge(data, now)
        exp = None if not expires_s else now + min(float(expires_s), MAX_RETENTION)
        row = next((i for i in data["events"] if i["dedupe_key"] == key and i["device"] == device
                    and now - i.get("_t", 0) < window), None)
        values = dict(category=category, priority=priority, title=title, body=body, group=group, actions=actions,
                      private=private)
        if row is None and resolved:
            return None
        if row is None:
            fold = _fold(data, category, group, priority, now, device)
            if fold is not None:
                key, row, values = fold
                exp = now + DEFAULT_EXPIRY[min(values["priority"], 3)]
        if row is not None:
            same = all(row.get(name) == value for name, value in values.items() if not name.startswith("_"))
            if same and not key.startswith("fold:"):
                return _view_event(row)  # the same event again: nothing changes, nobody is told twice
            row.update(values)
            row["_exp"] = exp
            _stamp(data, row, now)
            _clear_views(data, row["id"])
            item = row
        else:
            item = {"id": "ev" + uuid.uuid4().hex[:14], "seq": 0, "time": "", "origin": "pc", "device": device,
                    "expires": None, "dedupe_key": key, **values, "_exp": exp, "_created": now}
            _stamp(data, item, now)
            data["events"].append(item)
        item["expires"] = _iso(item["_exp"]) if item.get("_exp") else None
        _purge(data, now)
        _save(data)
        return _view_event(item)


# --------------------------------------------------------------------------- reading and per-device state

def _visible(item, viewer, view, now):
    if item["device"] not in ("", viewer):
        return False
    exp = item.get("_exp")
    if exp is not None and exp <= now:
        return False
    return item["id"] not in view["dismissed"]


def _wake_snoozed(data, view, now):
    """A snooze that has run out puts the event back in this device's feed (only) under a new cursor value."""
    woken = [i for i, until in view["snooze"].items() if until <= now]
    for event_id in woken:  # only THIS device sees it again: its own cursor value, the shared row is untouched
        view["snooze"].pop(event_id, None)
        data["seq"] += 1
        view["wake"][event_id] = data["seq"]
    return bool(woken)


def _eff(item, view):
    return max(item["seq"], view["wake"].get(item["id"], 0))


def feed(viewer, since=0, limit=PAGE_DEFAULT):
    """{"enabled", "events", "cursor", "more", "now"} for one device ("" = this PC's own pages)."""
    now = _now()
    if not enabled():
        try:
            echo = max(0, int(since))
        except (TypeError, ValueError):
            echo = 0
        return {"enabled": False, "events": [], "cursor": echo, "more": False, "now": _iso(now)}
    try:
        since = max(0, int(since))
    except (TypeError, ValueError):
        since = 0
    try:
        limit = max(1, min(PAGE_MAX, int(limit)))
    except (TypeError, ValueError):
        limit = PAGE_DEFAULT
    with _lock:
        data = _load()
        changed = _purge(data, now)
        view = _view(data, viewer)
        if _wake_snoozed(data, view, now) or changed:
            _save(data)
        if since > data["seq"]:  # the phone is ahead of this PC (the store was wiped): start it over
            since = 0
        out, cursor, more = [], since, False
        for item in sorted((i for i in data["events"] if _eff(i, view) > since), key=lambda i: _eff(i, view)):
            if len(out) >= limit:
                more = True
                break
            cursor = _eff(item, view)
            if _visible(item, viewer, view, now) and item["id"] not in view["snooze"]:
                out.append({**_view_event(item), "seq": cursor})
        if not more:
            cursor = max(cursor, data["seq"], max(view["wake"].values(), default=0))
        return {"enabled": True, "events": out, "cursor": cursor, "more": more, "now": _iso(now)}


def _ids(raw):
    return [str(i)[:40] for i in (raw if isinstance(raw, list) else [])[:MAX_IDS] if isinstance(i, str)]


def _mine(data, viewer, ids, now):
    view = _view(data, viewer)
    known = {i["id"] for i in data["events"] if _visible(i, viewer, view, now)}
    return view, [i for i in _ids(ids) if i in known]


def mark_read(viewer, ids):
    if not enabled():
        return 0
    with _lock:
        data = _load()
        view, found = _mine(data, viewer, ids, _now())
        fresh = [i for i in found if i not in view["read"]]
        view["read"].extend(fresh)
        if fresh:
            _save(data)
        return len(found)


def dismiss(viewer, ids):
    if not enabled():
        return 0
    with _lock:
        data = _load()
        view, found = _mine(data, viewer, ids, _now())
        fresh = [i for i in found if i not in view["dismissed"]]
        view["dismissed"].extend(fresh)
        if fresh:
            _save(data)
        return len(found)


def snooze(viewer, event_id, until):
    """Hide an event from this device until `until` (ISO time or epoch seconds, at most a week away)."""
    if not enabled():
        return False
    now = _now()
    try:
        if isinstance(until, (int, float)) and not isinstance(until, bool):
            moment = float(until)
        else:
            moment = datetime.fromisoformat(str(until).replace("Z", "+00:00"))
            moment = (moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)).timestamp()
    except (TypeError, ValueError, OverflowError):
        return False
    if not (now < moment <= now + MAX_SNOOZE):
        return False
    with _lock:
        data = _load()
        view, found = _mine(data, viewer, [event_id], now)
        if not found:
            return False
        view["snooze"][found[0]] = moment
        _save(data)
        return True


def unread(viewer):
    now = _now()
    with _lock:
        data = _load()
        _purge(data, now)
        view = _view(data, viewer)
        return sum(1 for i in data["events"] if _visible(i, viewer, view, now) and i["id"] not in view["read"]
                   and i["id"] not in view["snooze"])


def status(viewer):
    if not enabled():
        return {"enabled": False, "unread": 0}
    return {"enabled": True, "unread": unread(viewer)}


def history(device=""):
    """Newest first, for this PC's dashboard: the stored events (all devices, or those one phone may see). Private events
    already carry only their public text; nothing here is stored beyond what the phone is sent."""
    if not enabled():
        return []
    with _lock:
        data = _load()
        rows = [i for i in data["events"] if not device or i["device"] in ("", device)]
        return [_view_event(i) for i in sorted(rows, key=lambda i: i["seq"], reverse=True)[:200]]


def clear(device=None):
    """Remove events and the read/dismiss/snooze marks (this PC's dashboard): every device's, or just those one phone may
    see (events for all devices stay for the others). The cursor keeps counting."""
    with _lock:
        data = _load()
        if device:
            gone = {i["id"] for i in data["events"] if i["device"] == device}
            data["events"] = [i for i in data["events"] if i["id"] not in gone]
            data["views"].pop(device, None)
            count = len(gone)
        else:
            count = len(data["events"])
            data["events"], data["views"] = [], {}
        _rates.clear()
        _groups.clear()
        _save(data)
        return count
