"""Wrong call PINs: counted for each caller and kept on disk, with longer and longer waits.

One caller is one Tailscale login ("login:<name>"), a forwarded request with no login (a tagged device, "no-login"), or
this PC ("local"), so nobody else on the tailnet can lock the owner out. Every try is counted before the PIN is compared,
so tries made at the same moment cannot slip past the limit; the right PIN clears the caller's count.

A program on this PC can write any login header (it reaches 127.0.0.1 without Tailscale Serve), so only MAX_CALLERS logins
get their own count; after that new names share one.

A damaged file never means "no failures": other devices then wait until the owner resets it at the PC, while this PC goes
on working. Iris Desktop signs in with its own local token and is never counted here.
"""
import json
import math
import threading
import time

from . import state

LOCKS = ((5, 300), (10, 1800), (15, None))  # wrong tries in a row -> seconds to wait; None: until the owner resets it
QUIET = 7 * 86400                           # a caller that made no wrong try for this long starts from zero
MAX_CALLERS = 50
LOCAL, NO_LOGIN, OTHERS = "local", "no-login", "others"


def now():
    return time.time()


def caller_key(login, local):
    if local:
        return LOCAL
    login = " ".join(str(login).split()).casefold()[:200]
    return f"login:{login}" if login else NO_LOGIN


class LoginGuard:
    def __init__(self, path=None):
        self._path, self._data, self._stamp, self._lock = path, None, None, threading.Lock()

    @property
    def path(self):
        """Looked up on every use, so it always follows the data folder in use (state.ROOT)."""
        return self._path or state.ROOT / "login-failures.json"

    # ---- the file
    def _file_stamp(self):
        try:
            found = self.path.stat()
            return str(self.path), found.st_mtime_ns, found.st_size
        except FileNotFoundError:
            return (str(self.path),)

    @staticmethod
    def _valid(data):
        def number(value):
            return isinstance(value, (int, float)) and math.isfinite(value)

        return (isinstance(data, dict) and isinstance(data.get("callers"), dict) and all(
            isinstance(row, dict) and isinstance(row.get("wrong"), int) and row["wrong"] >= 0 and number(row.get("last"))
            and (row.get("until") is None or number(row["until"])) for row in data["callers"].values()))

    def _load(self):
        """The counts. Read again when the file changed, so a reset from the command line reaches a running server."""
        try:
            stamp = self._file_stamp()
            if self._data is not None and stamp == self._stamp:
                return self._data
            data = {"callers": {}} if len(stamp) == 1 else json.loads(self.path.read_text(encoding="utf-8"))
            if not self._valid(data):
                raise ValueError("not a list of counts")
        except ValueError:  # includes bad JSON and bad UTF-8
            data = {"callers": {}, "damaged": True}
            state.audit("voice_call", "login_locked", {"reason": "the file of wrong PIN tries is damaged; other devices "
                                                       "cannot sign in with the PIN until it is reset on this PC"})
        except OSError:  # unreadable just now (being replaced, or no access): what we know, else no remote sign-in
            return self._data if self._data is not None else {"callers": {}, "damaged": True}
        self._data, self._stamp = data, stamp
        return data

    def _save(self, data):
        self._data = data
        try:
            state.atomic_write(self.path, json.dumps(data))
        except OSError:
            pass  # still counted for this run
        try:
            self._stamp = self._file_stamp()
        except OSError:
            pass

    # ---- the decisions
    @staticmethod
    def _locked(row, moment):
        """Whether this caller must wait. A clock set back never makes the wait longer than the longest one."""
        if row["wrong"] >= LOCKS[-1][0]:
            return True
        until = row.get("until")
        if until is None:
            return False
        if until - moment > LOCKS[-2][1]:
            row["until"] = until = moment + LOCKS[-2][1]
        return moment < until

    def attempt(self, key):
        """(True, None) and one more try counted, or (False, seconds to wait, None = until reset on the PC)."""
        with self._lock:
            moment, data = now(), self._load()
            if data.get("damaged") and key != LOCAL:
                return False, None
            callers = {name: row for name, row in data["callers"].items()
                       if row["wrong"] >= LOCKS[-1][0] or moment - row["last"] < QUIET}
            if key not in callers and len(callers) >= MAX_CALLERS and key != LOCAL:
                key = OTHERS
            row = dict(callers.get(key) or {"wrong": 0, "last": moment, "until": None})
            before = row.get("until")
            if self._locked(row, moment):
                if row["until"] != before:
                    self._save({**data, "callers": {**callers, key: row}})
                return False, None if row["wrong"] >= LOCKS[-1][0] else max(1, int(row["until"] - moment))
            row.update(wrong=row["wrong"] + 1, last=moment)
            wait = dict(LOCKS).get(row["wrong"], 0)
            row["until"] = moment + wait if wait else None
            self._save({**data, "callers": {**callers, key: row}})
            return True, None

    def succeeded(self, key):
        with self._lock:
            data = self._load()
            if key in data["callers"]:
                self._save({**data, "callers": {name: row for name, row in data["callers"].items() if name != key}})

    def wait_after(self, key):
        """After a wrong PIN: the lock that try started ("" when none), for the audit and the message."""
        with self._lock:
            wrong = (self._load()["callers"].get(key) or {}).get("wrong", 0)
        return {5: "5 minutes", 10: "30 minutes", 15: "until reset on this PC"}.get(wrong, "")

    def locked(self):
        """Who has to wait now: [{"who", "until" (seconds since 1970, None = until reset)}], for the owner's screen."""
        with self._lock:
            moment, data = now(), self._load()
            rows = [{"who": key.removeprefix("login:"), "until": None if row["wrong"] >= LOCKS[-1][0] else row["until"]}
                    for key, row in data["callers"].items() if self._locked(dict(row), moment)]
            return ([{"who": "every other device", "until": None}] if data.get("damaged") else []) + rows

    def reset(self):
        with self._lock:
            self._save({"callers": {}})
        state.audit("voice_call", "login_reset", {})
