"""Confirmation pill: a non-modal countdown the overlay can show instead of a modal box (docs/product/ACT_MODES.md).

Event model only. A pill has a one-line summary, a countdown in seconds and two buttons: Cancel (stop the action) and
Now (do it without waiting). The desktop overlay reads the pending pills from a signed-in, this-PC-only route and posts
the owner's tap back to another one (jarvis_server/guide.py). Nothing here asks anyone by itself and nothing is wired into
the Broker's confirmer: the existing modal confirmation (broker.dialog_confirm) is untouched and stays the default.

Outcomes are distinct and final: "now" (owner tapped Now), "cancelled" (owner tapped Cancel) and "expired" (the
countdown ran out; the caller decides what that means: a pill that proceeds on expiry is the caller's choice, and
the summary must say so). A pill is resolved once; later taps are refused. Memory only, bounded, never persisted.
"""
import threading
import time
import uuid

from . import state
from .guide import GuideError, clean_label  # noqa: F401 - GuideError is the refusal type for a bad pill

MAX_SUMMARY = 160
MIN_SECONDS, MAX_SECONDS, DEFAULT_SECONDS = 1.0, 30.0, 5.0
MAX_PILLS = 20
OUTCOMES = ("pending", "now", "cancelled", "expired")
TAPS = ("now", "cancel")


def _summary(text):
    if not isinstance(text, str) or not text.strip():
        raise GuideError("a pill needs a summary")
    clean = " ".join("".join(ch if ord(ch) >= 32 and ch not in "\u202a\u202b\u202c\u202d\u202e\u2066\u2067\u2068\u2069"
                             else " " for ch in text).split())
    return clean[:MAX_SUMMARY]


class PillStore:
    def __init__(self):
        self._lock = threading.Lock()
        self._cond = threading.Condition(self._lock)
        self._pills = {}
        self._seq = 0

    def create(self, summary, seconds=DEFAULT_SECONDS, now=None):
        if isinstance(seconds, bool) or not isinstance(seconds, (int, float)) or not MIN_SECONDS <= seconds <= MAX_SECONDS:
            raise GuideError(f"seconds must be between {MIN_SECONDS:g} and {MAX_SECONDS:g}")
        now = time.time() if now is None else now
        text = _summary(summary)
        with self._lock:
            self._seq += 1
            pill = {"id": uuid.uuid4().hex[:16], "seq": self._seq, "summary": text, "seconds": float(seconds),
                    "at": now, "outcome": "pending"}
            self._pills[pill["id"]] = pill
            for old in sorted(self._pills.values(), key=lambda row: row["seq"])[:-MAX_PILLS]:
                del self._pills[old["id"]]
            return dict(pill)

    def _expire(self, now):
        for pill in self._pills.values():
            if pill["outcome"] == "pending" and pill["at"] + pill["seconds"] <= now:
                pill["outcome"] = "expired"
                self._seq += 1
                pill["seq"] = self._seq

    def feed(self, since=0, now=None):
        """Pills changed after `since` (new, or resolved), with seconds left for the pending ones."""
        now = time.time() if now is None else now
        with self._lock:
            self._expire(now)
            rows = [dict(p, left=max(0.0, round(p["at"] + p["seconds"] - now, 2)) if p["outcome"] == "pending" else 0.0)
                    for p in self._pills.values() if p["seq"] > since]
            return {"cursor": self._seq, "now": now, "pills": sorted(rows, key=lambda row: row["seq"])}

    def tap(self, pill_id, tap, now=None):
        """The owner's tap: "now" or "cancel". Returns the pill; GuideError for an unknown, unknown-tap or finished pill."""
        if tap not in TAPS:
            raise GuideError("result must be one of " + ", ".join(TAPS))
        now = time.time() if now is None else now
        with self._cond:
            pill = self._pills.get(pill_id) if isinstance(pill_id, str) else None
            if pill is None:
                raise GuideError("that confirmation is gone")
            self._expire(now)
            if pill["outcome"] != "pending":
                raise GuideError(f"that confirmation already ended ({pill['outcome']})")
            pill["outcome"] = "now" if tap == "now" else "cancelled"
            self._seq += 1
            pill["seq"] = self._seq
            self._cond.notify_all()
            state.audit("confirm_pill", pill["outcome"], {"id": pill["id"]})
            return dict(pill)

    def wait(self, pill_id, timeout=None, now=time.time):
        """Block until the pill is resolved or its countdown ends; returns the outcome. For the caller that created it."""
        with self._cond:
            pill = self._pills.get(pill_id)
            if pill is None:
                return "expired"
            end = pill["at"] + pill["seconds"]
            limit = None if timeout is None else now() + timeout
            while pill["outcome"] == "pending":
                self._expire(now())
                if pill["outcome"] != "pending":
                    break
                left = end - now()
                if limit is not None:
                    left = min(left, limit - now())
                if left <= 0:
                    break
                self._cond.wait(min(left, 0.25))
            return pill["outcome"]

    def reset(self):
        with self._lock:
            self._pills.clear()
            self._seq += 1


STORE = PillStore()
