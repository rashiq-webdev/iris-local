"""Reminder delivery and monitoring watches on Linux: what the Windows background monitor does there.

On Windows a scheduled task (skills/claude-status/scripts/monitor_claude.py) delivers due reminders and checks watches.
Linux has no such task, so reminders were saved and never fired. The Linux launcher (scripts/linux/iris_server.py) runs
this loop inside the server instead: it already holds the one-instance lock for the data folder.

Delivery is the history row (reminders.record): the phone push, the Companion and the app's list all read it. The desktop
pop-up (notify-send) is an extra on top: no tool, no desktop session or a failure loses nothing. Reminder text is the
user's own, so it never goes to the audit log or the journal, only ids do.

Nothing here imports a Linux-only module, so it is tested on any system. Evidence so far: unit tests with fakes only.
"""
import html
import shutil
import subprocess
import time

import reminders

from . import state
from .branding import ASSISTANT_NAME

POLL_SECONDS = 5          # reminders, as on Windows
WATCH_SECONDS = 60
CLAUDE_STATUS_SECONDS = 300  # the public status page is asked at most this often, and only while a watch needs it
TOAST_TIMEOUT = 5


def _report(outcome, error, **details):
    # The error's type only: its text could quote the reminder.
    state.audit_best_effort("linux_reminders", outcome, {"error": type(error).__name__, **details})


# ------------------------------------------------------------------------------------------------ desktop pop-up

def toast(title, message, which=shutil.which, run=subprocess.run):
    """Show a desktop notification with notify-send. True when it was accepted; never raises for a missing tool/session."""
    exe = which("notify-send")
    if not exe:
        return False
    # The body is markup (<b>, <a>, <img>) and notify-send also expands backslash escapes in it: show the text as typed.
    body = html.escape(str(message)[:300], quote=False).replace("\\", "\\\\")
    argv = [exe, f"--app-name={ASSISTANT_NAME}", "--", str(title)[:80], body]
    try:
        return run(argv, stdin=subprocess.DEVNULL, capture_output=True, timeout=TOAST_TIMEOUT, check=False,
                   creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).returncode == 0
    except (OSError, ValueError, subprocess.SubprocessError):
        return False


# ------------------------------------------------------------------------------------------------ probes

def battery():
    """(percent, charging), or (None, None) on a PC with no battery."""
    import psutil

    found = psutil.sensors_battery()
    return (None, None) if found is None else (round(found.percent), bool(found.power_plugged))


def process_running(root, name):
    """Is the managed process still running? A finished child nobody has collected yet (a zombie) and another program
    that got the same pid both count as finished."""
    import json

    import psutil

    try:
        entry = json.loads((root / "processes.json").read_text(encoding="utf-8"))[name]
        process = psutil.Process(entry["pid"])
        return abs(process.create_time() - entry["created"]) < 1 and process.status() != psutil.STATUS_ZOMBIE
    except psutil.AccessDenied:
        return True
    except (OSError, ValueError, KeyError, TypeError, psutil.Error):
        return False


def _claude_indicator():
    from .tools_misc import check_claude

    result = check_claude.check()
    return result["indicator"] if result.get("ok") else None


# ------------------------------------------------------------------------------------------------ the loop

class ReminderLoop:
    def __init__(self, root=None, *, toast=toast, probes=None, claude_indicator=_claude_indicator, clock=time.monotonic):
        self.root = state.ROOT if root is None else root
        self.toast = toast
        self.clock = clock
        self._claude_indicator = claude_indicator
        self._claude = (float("-inf"), None)
        self._next_watch = float("-inf")
        # A probe that fails says "unknown" (reminders.ProbeUnknown): evaluate_watches then leaves that watch as it is and goes
        # on with the others.
        given = {"battery": battery, "process": lambda name: process_running(self.root, name),
                 "disk": self._disk_free_gib, "url": reminders._url_up, "claude": self._claude_ok, **(probes or {})}
        self.probes = {name: self._guarded(name, probe) for name, probe in given.items()}

    @staticmethod
    def _guarded(name, probe):
        def ask(*args):
            try:
                return probe(*args)
            except Exception as error:  # noqa: BLE001
                _report("probe_failed", error, probe=name)
                raise reminders.ProbeUnknown(name) from error
        return ask

    def _disk_free_gib(self):
        from . import linux_system

        return linux_system.disk_space()["free_gib"]  # the home folder's disk, the same as the disk_space tool

    def _claude_ok(self):
        checked, indicator = self._claude
        if self.clock() - checked >= CLAUDE_STATUS_SECONDS:
            self._claude = (self.clock(), None)  # a failing request also waits for the next turn
            indicator = self._claude_indicator()
            self._claude = (self.clock(), indicator)
        return indicator == "none"

    def _announce(self, source, title, entry_id, message):
        """One alert. Never raises: reminders.deliver has already marked every due one as delivered, so an error on the
        first would drop the others."""
        try:
            reminders.record(self.root, source, f"#{entry_id}: {message}")
        except Exception as error:  # noqa: BLE001
            _report("record_failed", error, source=source, id=entry_id)
        try:
            self.toast(title, message)
        except Exception as error:  # noqa: BLE001
            _report("toast_failed", error, source=source, id=entry_id)

    def tick(self):
        """One round: due reminders every time, watches once a minute. Nothing while Iris is paused."""
        if (self.root / "paused").exists():
            return
        try:
            reminders.deliver(self.root, lambda entry_id, message: self._announce(
                "reminder", f"{ASSISTANT_NAME} reminder", entry_id, message))
        except Exception as error:  # noqa: BLE001 - a full disk or a locked database: try again next round
            _report("delivery_failed", error)
        if self.clock() < self._next_watch or not (self.root / "reminders.sqlite3").exists():
            return
        self._next_watch = self.clock() + WATCH_SECONDS
        try:
            reminders.evaluate_watches(self.root, lambda watch_id, message: self._announce(
                "watch", f"{ASSISTANT_NAME} alert", watch_id, message), self.probes)
        except Exception as error:  # noqa: BLE001
            _report("watches_failed", error)

    def run_forever(self):
        while True:
            try:
                self.tick()
            except Exception as error:  # noqa: BLE001 - never stop the loop
                _report("loop_error", error)
            time.sleep(POLL_SECONDS)
