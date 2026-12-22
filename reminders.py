"""Store and dispatch local reminders and threshold watches (standard library only).

The background monitor imports this module with the system Python, so it must
not depend on third-party packages.
"""
from jarvis_core.data_root import data_root
import argparse
import calendar
from contextlib import closing
import re
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import shutil
import sqlite3
import time
from jarvis_core.branding import ASSISTANT_NAME

ROOT = data_root()
IST = timezone(timedelta(hours=5, minutes=30), "IST")
REPEATS = ("none", "daily", "weekdays", "weekly", "monthly")
WATCH_KINDS = ("battery_below", "disk_below", "url_down", "process_exit", "claude_recovers")


def connect(root):
    root.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(root / "reminders.sqlite3", timeout=5)
    conn.row_factory = sqlite3.Row
    with conn:
        conn.execute(
            "CREATE TABLE IF NOT EXISTS reminders "
            "(id INTEGER PRIMARY KEY AUTOINCREMENT, due INTEGER NOT NULL, "
            "message TEXT NOT NULL, delivered INTEGER)"
        )
        columns = {row["name"] for row in conn.execute("PRAGMA table_info(reminders)")}
        if "repeat" not in columns:
            conn.execute("ALTER TABLE reminders ADD COLUMN repeat TEXT NOT NULL DEFAULT 'none'")
        if "paused" not in columns:
            conn.execute("ALTER TABLE reminders ADD COLUMN paused INTEGER NOT NULL DEFAULT 0")
        conn.execute(
            "CREATE TABLE IF NOT EXISTS watches (id INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT NOT NULL, "
            "threshold INTEGER NOT NULL DEFAULT 0, target TEXT NOT NULL DEFAULT '', "
            "triggered INTEGER NOT NULL DEFAULT 0, last_alert INTEGER, enabled INTEGER NOT NULL DEFAULT 1)"
        )
        conn.execute(
            "CREATE TABLE IF NOT EXISTS history (id INTEGER PRIMARY KEY AUTOINCREMENT, at INTEGER NOT NULL, "
            "source TEXT NOT NULL, message TEXT NOT NULL)"
        )
    return conn


RELATIVE = re.compile(r"^(?:in|after)\s+(?:(an?|\d+(?:\.\d+)?)\s*(hours?|hrs?|h))?\s*(?:and\s+)?"
                      r"(?:(an?|\d+)\s*(minutes?|mins?|m))?$", re.I)


def _amount(text):
    return 1.0 if text and text.lower() in ("a", "an") else float(text or 0)


def due_at(value, now=None):
    """When a reminder is due. Accepts "in 45 minutes", "in 2 hours", "in 1 hour 30 minutes", "tomorrow 9:00",
    "tomorrow at 6 PM", "18:00", "6 PM" or an ISO time (India time). The model passes the user's words and this
    does the arithmetic: a local model once turned "in 45 minutes" at 16:17 into "16:02" (tomorrow)."""
    now = now or datetime.now(IST)
    text = " ".join(str(value).strip().split())
    relative = RELATIVE.match(text)
    if relative and (relative.group(1) or relative.group(3)):
        due = now + timedelta(hours=_amount(relative.group(1)), minutes=_amount(relative.group(3)))
        return due.replace(second=0, microsecond=0) + timedelta(minutes=1 if due.second >= 30 else 0)
    tomorrow = re.match(r"^tomorrow(?:\s+at)?\s+(.+)$", text, re.I)
    if tomorrow:
        clock = due_at(tomorrow.group(1), now)  # the time of day the user said
        day = (now + timedelta(days=1)).date()
        return clock.replace(year=day.year, month=day.month, day=day.day)
    value = re.sub(r"^(?:today\s+)?at\s+", "", text, flags=re.I)
    try:
        due = datetime.fromisoformat(value)
    except ValueError:
        for pattern in ("%H:%M", "%I:%M %p", "%I %p", "%I:%M%p", "%I%p"):
            try:
                parsed = datetime.strptime(value.strip().upper(), pattern)
                break
            except ValueError:
                continue
        else:
            raise ValueError("Use an ISO date and time, 18:00 or 6 PM") from None
        due = now.replace(hour=parsed.hour, minute=parsed.minute, second=0, microsecond=0)
        if due <= now:
            due += timedelta(days=1)
    if due.tzinfo is None:
        due = due.replace(tzinfo=IST)
    if due <= now:
        raise ValueError("Reminder time has already passed")
    return due


def next_occurrence(due, repeat):
    if repeat == "daily":
        return due + timedelta(days=1)
    if repeat == "weekdays":
        step = due + timedelta(days=1)
        while step.weekday() >= 5:
            step += timedelta(days=1)
        return step
    if repeat == "weekly":
        return due + timedelta(days=7)
    if repeat == "monthly":
        month = due.month % 12 + 1
        year = due.year + (due.month == 12)
        return due.replace(year=year, month=month, day=min(due.day, calendar.monthrange(year, month)[1]))
    return None


def add(root, when, message, repeat="none"):
    if (root / "paused").exists():
        raise ValueError(f"{ASSISTANT_NAME} is paused")
    if not message.strip() or len(message) > 300:
        raise ValueError("Use a reminder message between 1 and 300 characters")
    if repeat not in REPEATS:
        raise ValueError(f"Repeat must be one of {', '.join(REPEATS)}")
    due = due_at(when)
    with closing(connect(root)) as conn, conn:
        entry = conn.execute("INSERT INTO reminders(due, message, repeat) VALUES (?, ?, ?)",
                             (int(due.timestamp()), message, repeat))
        return {"id": entry.lastrowid, "due": due.astimezone(IST).isoformat(), "repeat": repeat}


def list_reminders(root):
    with closing(connect(root)) as conn:
        return [
            {"id": row["id"], "due": datetime.fromtimestamp(row["due"], IST).isoformat(),
             "message": row["message"], "delivered": row["delivered"] is not None,
             "repeat": row["repeat"], "paused": bool(row["paused"])}
            for row in conn.execute("SELECT * FROM reminders ORDER BY due, id")
        ]


def remove(root, entry_id):
    with closing(connect(root)) as conn, conn:
        return {"removed": conn.execute("DELETE FROM reminders WHERE id = ?", (entry_id,)).rowcount == 1}


def set_paused(root, entry_id, paused):
    with closing(connect(root)) as conn, conn:
        changed = conn.execute("UPDATE reminders SET paused = ? WHERE id = ?", (int(paused), entry_id)).rowcount
        return {"id": entry_id, "paused": paused, "found": changed == 1}


def record(root, source, message):
    with closing(connect(root)) as conn, conn:
        conn.execute("INSERT INTO history(at, source, message) VALUES (?, ?, ?)", (int(time.time()), source, message))
        conn.execute("DELETE FROM history WHERE id NOT IN (SELECT id FROM history ORDER BY id DESC LIMIT 500)")


def history(root, limit=50):
    with closing(connect(root)) as conn:
        return [{"at": datetime.fromtimestamp(row["at"], IST).isoformat(timespec="seconds"),
                 "source": row["source"], "message": row["message"]}
                for row in conn.execute("SELECT * FROM history ORDER BY id DESC LIMIT ?", (limit,))]


def deliver(root, notify, timestamp=None):
    if (root / "paused").exists() or not (root / "reminders.sqlite3").exists():
        return 0
    now = int(time.time()) if timestamp is None else timestamp
    with closing(connect(root)) as conn, conn:
        due = conn.execute(
            "SELECT id, message, due, repeat FROM reminders WHERE delivered IS NULL AND paused = 0 AND due <= ?",
            (now,),
        ).fetchall()
        delivered = []
        for item in due:
            following = next_occurrence(datetime.fromtimestamp(item["due"], IST), item["repeat"])
            if following is not None:
                while int(following.timestamp()) <= now:
                    following = next_occurrence(following, item["repeat"])
                claimed = conn.execute("UPDATE reminders SET due = ? WHERE id = ? AND due = ?",
                                       (int(following.timestamp()), item["id"], item["due"])).rowcount
            else:
                claimed = conn.execute("UPDATE reminders SET delivered = ? WHERE id = ? AND delivered IS NULL",
                                       (now, item["id"])).rowcount
            if claimed:
                delivered.append(item)
    for item in delivered:
        notify(item["id"], item["message"])
    return len(delivered)


def add_watch(root, kind, threshold=0, target=""):
    if kind not in WATCH_KINDS:
        raise ValueError(f"Watch kind must be one of {', '.join(WATCH_KINDS)}")
    if kind == "url_down" and not target.startswith(("http://127.0.0.1", "http://localhost", "https://localhost")):
        raise ValueError("url_down watches localhost URLs only")
    if kind == "process_exit" and not target:
        raise ValueError("process_exit needs the managed process name")
    if kind in {"battery_below", "disk_below"} and threshold <= 0:
        raise ValueError("Set a positive threshold")
    with closing(connect(root)) as conn, conn:
        entry = conn.execute("INSERT INTO watches(kind, threshold, target) VALUES (?, ?, ?)", (kind, threshold, target))
        return {"id": entry.lastrowid, "kind": kind, "threshold": threshold, "target": target}


def list_watches(root):
    with closing(connect(root)) as conn:
        return [dict(row) for row in conn.execute("SELECT * FROM watches ORDER BY id")]


def remove_watch(root, watch_id):
    with closing(connect(root)) as conn, conn:
        return {"removed": conn.execute("DELETE FROM watches WHERE id = ?", (watch_id,)).rowcount == 1}


def _battery_percent():
    import ctypes

    class Status(ctypes.Structure):
        _fields_ = [("ACLineStatus", ctypes.c_byte), ("BatteryFlag", ctypes.c_byte), ("BatteryLifePercent", ctypes.c_byte),
                    ("SystemStatusFlag", ctypes.c_byte), ("BatteryLifeTime", ctypes.c_ulong),
                    ("BatteryFullLifeTime", ctypes.c_ulong)]

    status = Status()
    if not ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(status)):
        return None, None
    percent = status.BatteryLifePercent & 0xFF
    return (None if percent == 255 else percent), status.ACLineStatus == 1


def _url_up(url):
    import urllib.request

    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(url, timeout=5) as response:
            return 200 <= response.status < 400
    except OSError:
        return False


def _process_running(root, name):
    try:
        entry = json.loads((root / "processes.json").read_text(encoding="utf-8"))[name]
    except (OSError, ValueError, KeyError):
        return False
    import ctypes

    handle = ctypes.windll.kernel32.OpenProcess(0x1000, False, entry["pid"])
    if not handle:
        return False
    code = ctypes.c_ulong()
    ctypes.windll.kernel32.GetExitCodeProcess(handle, ctypes.byref(code))
    ctypes.windll.kernel32.CloseHandle(handle)
    return code.value == 259  # STILL_ACTIVE


class ProbeUnknown(Exception):
    """A probe could not tell. The watch keeps its state: "unknown" is not "cleared", or the same alert would come twice."""


def evaluate_watches(root, notify, probes=None):
    """Check each watch with deterministic probes; alert once per transition."""
    probes = probes or {}
    pending = []
    for watch in list_watches(root):
        if not watch["enabled"]:
            continue
        kind, threshold, target = watch["kind"], watch["threshold"], watch["target"]
        try:
            if kind == "battery_below":
                percent, charging = probes.get("battery", _battery_percent)()
                firing = percent is not None and percent < threshold and not charging
                message = f"Battery is at {percent}% (below {threshold}%)."
            elif kind == "disk_below":
                free = probes.get("disk", lambda: shutil.disk_usage(Path.home().anchor).free / 2**30)()
                firing = free < threshold
                message = f"Only {free:.1f} GiB free on the system drive (below {threshold} GiB)."
            elif kind == "url_down":
                firing = not probes.get("url", _url_up)(target)
                message = f"{target} is not responding."
            elif kind == "process_exit":
                firing = not probes.get("process", lambda name: _process_running(root, name))(target)
                message = f"Managed process {target} has finished."
            else:
                try:
                    if "claude" in probes:  # Linux: no monitor writes the status file
                        status = {"indicator": "none" if probes["claude"]() else "unknown"}
                    else:
                        status = json.loads((root / "claude-status.json").read_text(encoding="utf-8"))
                    firing = status.get("indicator") == "none"
                except (OSError, ValueError):
                    firing = False
                message = "Claude services report All Systems Operational again."
        except ProbeUnknown:
            continue
        with closing(connect(root)) as conn, conn:
            if firing and not watch["triggered"]:
                claimed = conn.execute("UPDATE watches SET triggered = 1, last_alert = ? WHERE id = ? AND triggered = 0",
                                       (int(time.time()), watch["id"])).rowcount
                if claimed:
                    pending.append((watch["id"], message))
                if kind in {"process_exit", "claude_recovers"}:
                    conn.execute("UPDATE watches SET enabled = 0 WHERE id = ?", (watch["id"],))
            elif not firing and watch["triggered"]:
                conn.execute("UPDATE watches SET triggered = 0 WHERE id = ?", (watch["id"],))
    # Notify only after the state change is committed, so a notifier that writes
    # history (a second connection) cannot hit "database is locked" and roll it back.
    for watch_id, message in pending:
        notify(watch_id, message)
    return len(pending)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    create = commands.add_parser("add")
    create.add_argument("when")
    create.add_argument("message")
    create.add_argument("--repeat", choices=REPEATS, default="none")
    commands.add_parser("list")
    commands.add_parser("history")
    commands.add_parser("delete").add_argument("id", type=int)
    commands.add_parser("pause").add_argument("id", type=int)
    commands.add_parser("resume").add_argument("id", type=int)
    watch = commands.add_parser("watch")
    watch.add_argument("kind", choices=WATCH_KINDS)
    watch.add_argument("--threshold", type=int, default=0)
    watch.add_argument("--target", default="")
    commands.add_parser("unwatch").add_argument("id", type=int)
    args = parser.parse_args()
    try:
        if args.action == "add":
            result = add(ROOT, args.when, args.message, args.repeat)
        elif args.action == "delete":
            result = remove(ROOT, args.id)
        elif args.action in {"pause", "resume"}:
            result = set_paused(ROOT, args.id, args.action == "pause")
        elif args.action == "watch":
            result = add_watch(ROOT, args.kind, args.threshold, args.target)
        elif args.action == "unwatch":
            result = remove_watch(ROOT, args.id)
        elif args.action == "history":
            result = history(ROOT)
        else:
            result = {"reminders": list_reminders(ROOT), "watches": list_watches(ROOT)}
        print(json.dumps(result, indent=2))
        return 0
    except (ValueError, OSError, sqlite3.Error) as error:
        parser.exit(1, f"{error}\n")


if __name__ == "__main__":
    raise SystemExit(main())
