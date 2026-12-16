"""Per-request action timeline (Freefall parity rows 27/28): when each stage of a request happened, locally only.

One JSON line per finished request in <data root>/timeline.jsonl. It holds ONLY: a random request id, the channel, the
outcome, and for each stage its name, start offset and duration in milliseconds (time.monotonic, so clock changes never
distort it), plus tool names, the risk tier and ok/failed. It never holds typed text, replies, screen contents, tool
arguments or error messages, so there is nothing secret to redact: unknown fields are dropped by an allow-list and
every value is length-capped. Size and age limits keep the file small (MAX_BYTES, MAX_AGE_DAYS).

On by default because it is a few hundred bytes per request of durations; IRIS_TIMELINE=0 turns it off. Every public
function swallows its own errors: the timeline must never change or delay a request.
"""
import json
import os
import re
import threading
import time
import uuid
from datetime import datetime, timezone

from .data_root import data_root

MAX_BYTES = 512_000
MAX_AGE_DAYS = 14
MAX_EVENTS = 64
STAGES = ("received", "routing", "model", "tool_dispatch", "tool_run", "answer")
OUTCOMES = ("ok", "error", "stopped", "routed")
RISKS = ("read", "routine", "consequential", "sensitive", "destructive", "unknown")
_NAME = re.compile(r"[A-Za-z0-9_.\-]{1,64}")
_lock = threading.Lock()
_active = {}  # id(CancelToken) -> Timeline


def enabled():
    return os.environ.get("IRIS_TIMELINE", "1") != "0"


def path():
    return data_root() / "timeline.jsonl"


def _name(value):
    value = str(value)
    return value if _NAME.fullmatch(value) else "invalid"


class Timeline:
    def __init__(self, channel):
        self.id = uuid.uuid4().hex[:12]
        self.channel = _name(channel)
        self.t0 = time.monotonic()
        self.wall = datetime.now(timezone.utc).isoformat(timespec="seconds")
        self.events = []
        self.outcome = "ok"
        self._open = {}

    def _off(self):
        return round((time.monotonic() - self.t0) * 1000, 1)

    def mark(self, stage, **fields):
        """An instant (duration 0) or, via begin_stage/end_stage, a span."""
        self._add(stage, self._off(), 0.0, fields)

    def begin_stage(self, stage):
        self._open[stage] = time.monotonic()

    def end_stage(self, stage, **fields):
        started = self._open.pop(stage, None)
        if started is not None:
            self._add(stage, round((started - self.t0) * 1000, 1), round((time.monotonic() - started) * 1000, 1),
                      fields)

    def _add(self, stage, start, duration, fields):
        if len(self.events) >= MAX_EVENTS or stage not in STAGES:
            return
        event = {"stage": stage, "at_ms": start, "ms": duration}
        tool = fields.get("tool")
        if tool is not None:
            event["tool"] = _name(tool)
        risk = fields.get("risk")
        if risk is not None:
            event["risk"] = risk if risk in RISKS else "unknown"
        if "ok" in fields:
            event["ok"] = bool(fields["ok"])
        self.events.append(event)

    def record(self):
        return {"id": self.id, "time": self.wall, "channel": self.channel, "outcome": self.outcome,
                "total_ms": self._off(), "events": self.events}


def start(channel, token=None):
    try:
        if not enabled():
            return None
        line = Timeline(channel)
        line.mark("received")
        if token is not None:
            _active[id(token)] = line
        return line
    except Exception:  # noqa: BLE001 - never affect a request
        return None


def current(token=None):
    """The running request's timeline (found through its cancel token), or None."""
    try:
        if token is None:
            from . import state

            token = state.current_request()
        return _active.get(id(token)) if token is not None else None
    except Exception:  # noqa: BLE001
        return None


def mark(stage, token=None, **fields):
    try:
        line = current(token)
        if line is not None:
            line.mark(stage, **fields)
    except Exception:  # noqa: BLE001
        pass


def begin_stage(stage, token=None):
    try:
        line = current(token)
        if line is not None:
            line.begin_stage(stage)
    except Exception:  # noqa: BLE001
        pass


def end_stage(stage, token=None, **fields):
    try:
        line = current(token)
        if line is not None:
            line.end_stage(stage, **fields)
    except Exception:  # noqa: BLE001
        pass


def finish(line, token=None, outcome="ok"):
    """Write the request's line. Safe to call with None."""
    try:
        if token is not None:
            _active.pop(id(token), None)
        if line is None:
            return
        line.mark("answer")
        line.outcome = outcome if outcome in OUTCOMES else "error"
        _append(line.record())
    except Exception:  # noqa: BLE001
        pass


def _append(record):
    target = path()
    text = json.dumps(record, ensure_ascii=True, separators=(",", ":")) + "\n"
    with _lock:
        target.parent.mkdir(parents=True, exist_ok=True)
        if target.exists() and target.stat().st_size + len(text) > MAX_BYTES:
            _trim(target)
        with target.open("a", encoding="utf-8") as stream:
            stream.write(text)


def _trim(target):
    """Drop entries older than MAX_AGE_DAYS, then the oldest half if the file is still too big."""
    cutoff = time.time() - MAX_AGE_DAYS * 86400
    kept = []
    for raw in target.read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            when = datetime.fromisoformat(json.loads(raw)["time"]).timestamp()
        except (ValueError, KeyError, TypeError):
            continue  # unreadable line: drop it
        if when >= cutoff:
            kept.append(raw)
    while kept and sum(len(item) + 1 for item in kept) > MAX_BYTES // 2:
        kept = kept[len(kept) // 4 + 1:]
    target.write_text("".join(item + "\n" for item in kept), encoding="utf-8")


def load(which="latest"):
    """One stored record by id (prefix ok) or 'latest'; None if absent."""
    target = path()
    if not target.exists():
        return None
    found = None
    for raw in target.read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            record = json.loads(raw)
        except ValueError:
            continue
        if which == "latest" or str(record.get("id", "")).startswith(which):
            found = record
    return found


def table(record):
    """The request as a plain-text table."""
    lines = [f"request {record['id']}  {record['time']}  channel={record['channel']}  outcome={record['outcome']}  "
             f"total={record['total_ms']} ms",
             f"{'stage':<14}{'at (ms)':>10}{'took (ms)':>11}  detail"]
    for event in record["events"]:
        detail = " ".join(f"{key}={event[key]}" for key in ("tool", "risk", "ok") if key in event)
        lines.append(f"{event['stage']:<14}{event['at_ms']:>10}{event['ms']:>11}  {detail}")
    return "\n".join(lines)


def replay_main(which="latest"):
    record = load(which)
    if record is None:
        print("No timeline recorded" + ("" if which == "latest" else f" for {which}") + ".")
        return 1
    print(table(record))
    return 0


if __name__ == "__main__":
    import sys

    raise SystemExit(replay_main(sys.argv[1] if len(sys.argv) > 1 else "latest"))
