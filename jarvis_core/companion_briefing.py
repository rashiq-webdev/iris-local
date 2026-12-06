"""Jarvis Companion briefings: a short morning / evening / custom summary built from what Jarvis really knows right now.

Deterministic: every line comes from a value read from real state (tasks, reminders, approvals, Claude/Codex sessions, downloads, the
PC's battery and disk, the phone's own notifications). Nothing is estimated or invented: a source that cannot be read leaves its section
out, a source that was read and is empty says "Nothing new." An optional local-model rewording is off by default, runs only on the
local model already chosen, never on a cloud one, and is thrown away when it adds a number the facts did not have, or is empty or
much longer (the plain text is used instead).

The data comes through a `Sources` object of small callables, so the real ones (jarvis_server/companion_personal.py) and a test double
are interchangeable. Each returns a list/dict, or None when it could not be read.
"""
import re
from dataclasses import dataclass
from datetime import timedelta
from typing import Callable, Optional

from . import companion_prefs as prefs
from . import state

TITLES = {
    "tasks": "Pending tasks", "reminders": "Upcoming reminders", "development": "Development", "claude_codex": "Claude and Codex",
    "pc": "This PC", "approvals": "Waiting for your approval", "downloads": "Finished downloads",
    "notifications": "Notifications you allowed",
}
# Sections whose detail names things the user did (reminder texts, projects, apps): never spoken, and the event is marked private.
PRIVATE = frozenset({"tasks", "reminders", "development", "claude_codex", "approvals", "notifications"})
# The device permission each section needs on top of the "assistant" grant every other read uses.
CAPABILITY = {"notifications": "notifications"}
REMINDER_WINDOW_HOURS = 24
DOWNLOAD_WINDOW_HOURS = 24
MAX_LINES = 5
SLOT_WINDOW_HOURS = 3  # a scheduled briefing still goes out up to this long after its time (the PC was asleep), not later


@dataclass
class Sources:
    """Real state, as small callables. None (the default) = this source cannot be read here: its section is left out."""
    tasks: Optional[Callable[[], Optional[list]]] = None                    # [{"kind", "state"}]
    reminders: Optional[Callable[[object], Optional[list]]] = None          # (now) -> [{"message", "due"}] still to come
    development: Optional[Callable[[], Optional[list]]] = None              # [{"name", "state"}] managed dev processes
    claude_codex: Optional[Callable[[], Optional[dict]]] = None             # {"claude": [{"project","state"}], "codex": [...]}
    pc: Optional[Callable[[], Optional[dict]]] = None                       # {"battery_percent","charging","disk_free_gb"}
    approvals: Optional[Callable[[], Optional[list]]] = None                # [{"agent", "project"}]
    downloads: Optional[Callable[[object], Optional[list]]] = None          # (since datetime) -> [{"name", "outcome"}]
    notifications: Optional[Callable[[str], Optional[list]]] = None         # (device id) -> [{"app"}] of that device only
    allowed: Optional[Callable[[str, str], bool]] = None                    # (device id, capability) -> granted?


def _plural(count, one, many=None):
    return f"{count} {one if count == 1 else (many or one + 's')}"


def _names(items, limit=3):
    shown = [item for item in items if item][:limit]
    more = len(items) - len(shown)
    return ", ".join(shown) + (f" and {more} more" if more > 0 else "")


def _section_tasks(rows, **_):
    pending = [row for row in rows if row.get("state") in ("queued", "running", "waiting_approval")]
    waiting = [row for row in pending if row.get("state") == "waiting_approval"]
    if not pending:
        return "No pending tasks.", ["Nothing new."]
    lines = [f"{_plural(len(pending), 'task')} pending" + (f", {len(waiting)} waiting for you." if waiting else ".")]
    return lines[0], lines


def _section_reminders(rows, **_):
    if not rows:
        return "No upcoming reminders.", ["Nothing new."]
    lines = [f"{row['due'][11:16] if len(row.get('due', '')) >= 16 else ''} {row.get('message', '')}".strip()
             for row in rows[:MAX_LINES]]
    if len(rows) > MAX_LINES:
        lines.append(f"and {len(rows) - MAX_LINES} more.")
    return f"{_plural(len(rows), 'reminder')} coming up.", lines


def _section_development(rows, **_):
    running = [row for row in rows if row.get("state") == "running"]
    finished = [row for row in rows if row.get("state") != "running"]
    if not rows:
        return "No development processes.", ["Nothing new."]
    lines = []
    if running:
        lines.append("Running: " + _names([row.get("name", "") for row in running]) + ".")
    if finished:
        lines.append("Finished: " + _names([row.get("name", "") for row in finished]) + ".")
    return f"{len(running)} running, {len(finished)} finished.", lines


def _section_claude_codex(data, **_):
    lines, counts = [], []
    for label, rows in (("Claude Code", data.get("claude") or []), ("Codex", data.get("codex") or [])):
        live = [row for row in rows if row.get("state") not in ("closed", "idle", "quiet", None)]
        needs = [row for row in live if row.get("state") == "needs_you"]
        if not live:
            continue
        counts.append(f"{label}: {len(live)} active" + (f", {len(needs)} waiting for you" if needs else ""))
        lines.append(f"{label}: " + _names([f"{row.get('project') or 'a session'} ({row.get('state')})" for row in live]) + ".")
    if not lines:
        return "No active coding sessions.", ["Nothing new."]
    return "; ".join(counts) + ".", lines


def _section_pc(data, **_):
    lines = ["This PC is on and reachable."]
    percent = data.get("battery_percent")
    if isinstance(percent, (int, float)) and not isinstance(percent, bool):
        lines.append(f"Battery {int(percent)}%" + (" (charging)." if data.get("charging") else "."))
    free = data.get("disk_free_gb")
    if isinstance(free, (int, float)) and not isinstance(free, bool):
        lines.append(f"{free:.0f} GB free on the system drive.")
    return " ".join(lines), lines


def _section_approvals(rows, **_):
    if not rows:
        return "Nothing waiting for approval.", ["Nothing new."]
    lines = [f"{row.get('agent') or 'An agent'}" + (f" in {row['project']}" if row.get("project") else "") + " is waiting."
             for row in rows[:MAX_LINES]]
    return f"{_plural(len(rows), 'request')} waiting for your approval.", lines


def _section_downloads(rows, **_):
    if not rows:
        return "No downloads finished.", ["Nothing new."]
    done = [row for row in rows if row.get("outcome") in ("done", "already_installed")]
    failed = [row for row in rows if row.get("outcome") == "failed"]
    lines = []
    if done:
        lines.append("Finished: " + _names([row.get("name", "") for row in done]) + ".")
    if failed:
        lines.append("Failed: " + _names([row.get("name", "") for row in failed]) + ".")
    if not lines:
        return "No downloads finished.", ["Nothing new."]
    return f"{len(done)} finished, {len(failed)} failed.", lines


def _section_notifications(rows, **_):
    if not rows:
        return "", ["Nothing new."]
    apps = {}
    for row in rows:
        apps[row.get("app") or "An app"] = apps.get(row.get("app") or "An app", 0) + 1
    lines = [f"{app}: {_plural(count, 'notification')}" for app, count in sorted(apps.items(), key=lambda pair: -pair[1])[:MAX_LINES]]
    return "", lines  # never spoken: no summary line


BUILDERS = {"tasks": _section_tasks, "reminders": _section_reminders, "development": _section_development,
            "claude_codex": _section_claude_codex, "pc": _section_pc, "approvals": _section_approvals,
            "downloads": _section_downloads, "notifications": _section_notifications}


def _read(sources, section, device, now):
    """The raw data for a section, or None when it can't be read (a failing source is "unknown", never a guess)."""
    try:
        if section == "tasks" and sources.tasks:
            return sources.tasks()
        if section == "reminders" and sources.reminders:
            return sources.reminders(now)
        if section == "development" and sources.development:
            return sources.development()
        if section == "claude_codex" and sources.claude_codex:
            return sources.claude_codex()
        if section == "pc" and sources.pc:
            return sources.pc()
        if section == "approvals" and sources.approvals:
            return sources.approvals()
        if section == "downloads" and sources.downloads:
            return sources.downloads(now - timedelta(hours=DOWNLOAD_WINDOW_HOURS))
        if section == "notifications" and sources.notifications and device:
            return sources.notifications(device)
    except Exception as error:  # noqa: BLE001 - one broken source never stops the briefing
        state.audit("companion_briefing", "source_failed", {"section": section, "error": type(error).__name__})
    return None


def greeting(prefs_data, slot, now):
    name = prefs_data.get("preferred_name", "")
    part = "Good morning" if slot == "morning" else "Good evening" if slot == "evening" else "Hello"
    return f"{part}, {name}." if name else f"{part}."


def build(owner, prefs_data, sections, sources, now, *, slot="custom"):
    """The briefing for one owner: {text, spoken, sections: [{id, title, summary, lines, private}], skipped, private, empty}.
    Only sections the owner authorized as sources, that the device may use and that could be read are included."""
    device = prefs.device_of(owner)
    authorized = set(prefs_data.get("authorized_sources", []))
    out, skipped = [], []
    for section in sections:
        if section not in BUILDERS:
            continue
        if section not in authorized:
            skipped.append({"id": section, "why": "not authorized"})
            continue
        capability = CAPABILITY.get(section, "assistant")
        if device and sources.allowed is not None and not sources.allowed(device, capability):
            skipped.append({"id": section, "why": "this device isn't allowed"})
            continue
        data = _read(sources, section, device, now)
        if data is None:
            skipped.append({"id": section, "why": "unavailable"})
            continue
        summary, lines = BUILDERS[section](data)
        out.append({"id": section, "title": TITLES[section], "summary": summary, "lines": lines, "private": section in PRIVATE})
    head = greeting(prefs_data, slot, now)
    detail = [head] + [f"{item['title']}: " + " ".join(item["lines"]) if len(item["lines"]) == 1
                       else f"{item['title']}:\n" + "\n".join("- " + line for line in item["lines"]) for item in out]
    spoken_bits = [item["summary"] for item in out if item["summary"]]
    empty = not any(item["lines"] != ["Nothing new."] for item in out)
    text = "\n".join(detail) if out else head + " Nothing to report."
    spoken = ""
    if prefs_data.get("briefings", {}).get("speak") is True and out:
        spoken = " ".join([head] + spoken_bits)  # counts only: names of projects, reminders and apps are never read aloud
    return {"text": text, "spoken": spoken, "sections": out, "skipped": skipped,
            "private": any(item["private"] and item["lines"] != ["Nothing new."] for item in out), "empty": empty}


# ---------------------------------------------------------------- optional wording by the local model
_NUMBER = re.compile(r"\d+(?:[.:]\d+)?")


def polish(text, llm):
    """The text reworded by `llm(text) -> str`, or the original text when there is no model, it fails, it is empty or too long, or
    it adds any number the facts did not contain. `llm` must be the local model: this module never builds one."""
    if llm is None:
        return text
    try:
        reworded = llm(text)
    except Exception:  # noqa: BLE001 - the plain briefing is always fine
        return text
    if not isinstance(reworded, str) or not reworded.strip() or len(reworded) > 2 * len(text) + 200:
        return text
    if set(_NUMBER.findall(reworded)) - set(_NUMBER.findall(text)):
        return text
    return reworded.strip()


# ---------------------------------------------------------------- schedule
def slots(prefs_data):
    """Every briefing the owner turned on: [(slot id, "HH:MM", sections, label)]."""
    config = prefs_data.get("briefings", {})
    found = []
    for name in ("morning", "evening"):
        item = config.get(name) or {}
        if item.get("enabled"):
            found.append((name, item["time"], item["sections"], name))
    for index, item in enumerate(config.get("custom") or []):
        if item.get("enabled"):
            found.append((f"custom{index}", item["time"], item["sections"], item.get("name", "Briefing")))
    return found


def due(prefs_data, now, fired):
    """Slots whose time has come today and not been delivered yet: `fired` is {slot id: "YYYY-MM-DD"}."""
    today = now.strftime("%Y-%m-%d")
    result = []
    for slot_id, at, sections, label in slots(prefs_data):
        hour, minute = int(at[:2]), int(at[3:])
        scheduled = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
        if fired.get(slot_id) == today:
            continue
        if scheduled <= now < scheduled + timedelta(hours=SLOT_WINDOW_HOURS):
            result.append((slot_id, sections, label))
    return result
