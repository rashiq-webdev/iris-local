"""Poll public Claude status using one Windows user process."""
import argparse
import json
import logging
from logging.handlers import RotatingFileHandler
import msvcrt
import os
from pathlib import Path
import sqlite3
import sys
import time
import winsound

from check_claude import check
sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from notify import toast
from jarvis_core.branding import ASSISTANT_NAME
from reminders import deliver, evaluate_watches, record

from jarvis_core.data_root import data_root

ROOT = data_root()
LOG = logging.getLogger("claude-monitor")


def changes(previous, current):
    alerts = []
    if previous.get("overall") != current["overall"] and (previous or current["indicator"] != "none"):
        alerts.append(f"Overall: {current['overall']}")
    for name, status in current["services"].items():
        old = previous.get("services", {}).get(name)
        if status != "Unknown" and status != old and (old or status != "Operational"):
            alerts.append(f"{name}: {status}")
    old_incidents = {item["id"]: item for item in previous.get("incidents", []) if item["id"]}
    new_incidents = {item["id"]: item for item in current["incidents"] if item["id"]}
    for key, item in new_incidents.items():
        old = old_incidents.get(key, {})  # a reworded update of the same incident is not news
        if any(old.get(field) != item.get(field) for field in ("name", "status", "impact")):
            alerts.append(f"{item['name']}: {item['status']} ({item['impact']})")
    for key in sorted(old_incidents.keys() - new_incidents.keys()):
        alerts.append(f"{old_incidents[key]['name']}: no longer listed as active")
    return alerts


def poll():
    result = check()
    if not result["ok"]:
        LOG.warning("Status endpoint unavailable: %s", result["error"])
        return False
    state = ROOT / "claude-status.json"
    try:
        previous = json.loads(state.read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        previous = {}
    alerts = changes(previous, result)
    staged = state.with_suffix(".tmp")
    staged.write_text(json.dumps(result), encoding="utf-8")
    staged.replace(state)
    if alerts:
        for alert in alerts:
            LOG.warning("%s", alert)
        if previous:
            toast("Claude status changed", "; ".join(alerts)[:300])
            record(ROOT, "claude", "; ".join(alerts)[:300])
    return True


def notify_reminder(entry_id, message):
    LOG.warning("Reminder %s is due.", entry_id)
    toast(f"{ASSISTANT_NAME} reminder", message)
    record(ROOT, "reminder", f"#{entry_id}: {message}")


def notify_watch(watch_id, message):
    LOG.warning("Watch %s fired: %s", watch_id, message)
    toast(f"{ASSISTANT_NAME} alert", message)
    record(ROOT, "watch", f"#{watch_id}: {message}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--once", action="store_true")
    args = parser.parse_args()
    ROOT.mkdir(exist_ok=True)
    with (ROOT / "claude-monitor.lock").open("a+b") as lock:
        try:
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            return 2
        handler = RotatingFileHandler(ROOT / "claude-monitor.log", maxBytes=64_000, backupCount=2, encoding="utf-8")
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
        LOG.addHandler(handler)
        failures = 0
        next_status_check = 0.0
        next_watch_check = 0.0
        while True:
            if (ROOT / "paused").exists():
                if args.once:
                    return 2
            else:
                if time.monotonic() >= next_status_check:
                    done = poll()
                    if args.once:
                        return 0 if done else 1
                    failures = 0 if done else min(failures + 1, 4)
                    next_status_check = time.monotonic() + 300 * 2 ** failures
                try:
                    deliver(ROOT, notify_reminder)
                except (OSError, sqlite3.Error):
                    LOG.exception("Reminder delivery failed")
                if time.monotonic() >= next_watch_check:
                    next_watch_check = time.monotonic() + 60
                    try:
                        evaluate_watches(ROOT, notify_watch)
                    except (OSError, sqlite3.Error, ValueError):
                        LOG.exception("Watch evaluation failed")
            time.sleep(5)


if __name__ == "__main__":
    raise SystemExit(main())
