"""Short-term conversation memory shared by the phone, the PC HUD, voice and the terminal.

Each exchange stores what the user asked, a short reply, which tools ran (and how they ended) and which brain
answered, so follow-ups like "try again" or "continue" know what already happened. Entries expire after 30
minutes of inactivity. Only exchanges the cloud brain handled itself are ever given to the cloud as context.
"""
from datetime import datetime
import json
import threading

from . import state

PATH = state.ROOT / "conversation.json"
KEEP = 12
CONTEXT_TURNS = 4
LOCAL_TURNS, LOCAL_CHARS = 10, 4000   # the PC's own model gets more: with 4, a price said five messages ago was gone
IDLE_SECONDS = 1800
_lock = threading.Lock()


def _load():
    from . import storage  # SQLite since v2 3.2 (conversation.json is imported once, then left alone)

    return storage.turns(KEEP)


def recent():
    items = _load()
    if not items:
        return []
    try:
        last = datetime.fromisoformat(items[-1]["time"])
        if (datetime.now(state.IST) - last).total_seconds() > IDLE_SECONDS:
            return []  # the conversation went quiet; start fresh
    except (KeyError, ValueError):
        return []
    return items


def summarize_tools(trace):
    parts = []
    for item in trace[:10]:
        outcome = "ok" if item["success"] else "failed: " + str(item.get("content", ""))[:90].replace("\n", " ")
        parts.append(f"{item['name']} {outcome}")
    return "; ".join(parts)


def add(user, reply, trace, brain, channel, unfinished=False, groups=()):
    entry = {"time": datetime.now(state.IST).isoformat(timespec="seconds"), "user": user[:500],
             "reply": reply[:500], "tools": summarize_tools(trace), "brain": brain, "channel": channel,
             "unfinished": bool(unfinished), "groups": list(groups)}
    from . import storage

    if not recent():  # the last conversation went quiet: start fresh, as before
        storage.add_turn(entry, keep=1)
    else:
        storage.add_turn(entry, keep=KEEP)


def forget(user_text):
    """Remove exchanges with exactly this request (test runs clean up after themselves)."""
    from . import storage

    storage.delete_turns(user_text)


def _fitting(items):
    """The newest exchanges that fit in LOCAL_CHARS, never fewer than CONTEXT_TURNS."""
    size, keep = 0, 0
    for item in reversed(items):
        size += len(item["user"]) + len(item["reply"][:300]) + len(item.get("tools") or "")
        if keep >= CONTEXT_TURNS and size > LOCAL_CHARS:
            break
        keep += 1
    return items[-keep:] if keep else []


def context(cloud=False, since=None):
    """The recent conversation as text. cloud=True: only exchanges the cloud brain handled. since (ISO time): only
    exchanges from then on (the user's consent to send everything, v2 2.11)."""
    items = [item for item in recent() if (not cloud or item.get("brain") == "cloud")
             and (not since or str(item.get("time", "")) > since)]
    items = items[-CONTEXT_TURNS:] if cloud or since else _fitting(items[-LOCAL_TURNS:])
    if not items:
        return ""
    lines = ["Conversation so far (most recent last):"]
    for item in items:
        lines.append(f"- User: {item['user']}")
        if item.get("tools"):
            lines.append(f"  Tools you used: {item['tools']}")
        lines.append(f"  You replied: {item['reply'][:300]}" + (" [UNFINISHED: ran out of steps]"
                                                                 if item.get("unfinished") else ""))
    lines.append("Now the user says:")
    return "\n".join(lines)


def clear():
    with _lock:
        PATH.unlink(missing_ok=True)
