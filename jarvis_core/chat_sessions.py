"""Chat history kept on this PC: every typed or spoken exchange, grouped into sessions, so a conversation can be read again
and continued later.

One JSON file per session in `<data folder>\\chat_sessions\\<id>.json`: {id, title, created, updated, channel, owner, messages}. Nothing
leaves the PC and no audio is stored. Messages are the visible text only (what you said or typed, Iris's reply, the tools
it used by name). A session is the `chat_id` the app sends, or, when none is sent, the same owner's chat within the last
30 minutes. Each chat has an owner: this PC sees all of them, a paired phone (or a call page opened from another machine) only
the chats it started itself. At most 200 sessions (the oldest are deleted) and 1000 messages each. Switch it off with the setting
`chat_history` (false). Delete one session or all of them from Chat > History (Iris Desktop, this PC only).
"""
import json
import re
import secrets
import threading
from datetime import datetime

from . import state


def folder():
    """Looked up on every call, never fixed at import: a test (or anything that moves state.ROOT) cannot reach the real folder."""
    return state.ROOT / "chat_sessions"


MAX_SESSIONS = 200
MAX_MESSAGES = 1000
MAX_TEXT = 20000
IDLE_SECONDS = 1800
RESUME_EXCHANGES = 4
ID = re.compile(r"^[a-z0-9]{8,32}$")
_lock = threading.Lock()


def valid_id(value):
    return isinstance(value, str) and bool(ID.match(value))


def enabled():
    try:
        return state.load_settings().get("chat_history", True) is not False
    except Exception:  # noqa: BLE001 - unreadable settings: keep nothing
        return False


def _now():
    return datetime.now(state.IST)


def _path(session_id):
    return folder() / f"{session_id}.json"


def _read(path):
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) and valid_id(data.get("id")) and isinstance(data.get("messages"), list) else None


def _write(session):
    state.atomic_write(_path(session["id"]), json.dumps(session, ensure_ascii=False))


def _all():
    if not folder().is_dir():
        return []
    found = [_read(path) for path in folder().glob("*.json")]
    return sorted((item for item in found if item), key=lambda item: item.get("updated", ""), reverse=True)


def _trim():
    for old in _all()[MAX_SESSIONS:]:
        _path(old["id"]).unlink(missing_ok=True)


def _title(text):
    one = " ".join(str(text).split())
    return (one[:59] + "…") if len(one) > 60 else (one or "Chat")


def _message(who, text, **extra):
    item = {"from": who, "text": str(text)[:MAX_TEXT], "time": _now().isoformat(timespec="seconds")}
    item.update({key: value for key, value in extra.items() if value not in (None, "", [])})
    return item


# Who may see a chat. Every session carries an "owner": "pc" for this PC itself (Iris Desktop and the HUD on this PC),
# "phone:<device id>" for one paired phone, "web" for a call page opened from another machine. This PC sees every chat (it holds
# them all); a phone or a remote page sees only the chats it started itself. A chat from before owners existed counts as the PC's.
PC = "pc"


def owner_of(caller):
    """The owner key for a request's Caller (jarvis_core.permissions.Caller): also the viewer key for reading chats."""
    channel = getattr(caller, "channel", "")
    if getattr(caller, "this_pc", False) or channel == "desktop":
        return PC
    if channel == "phone":
        return "phone:" + (getattr(caller, "device", "") or "unknown")
    return "web"


def _owner(session):
    return session.get("owner") or PC


def _visible(session, viewer):
    return session is not None and (viewer == PC or (bool(viewer) and _owner(session) == viewer))


def _latest_for(owner):
    """The owner's most recent session that still counts as "the same chat" (no chat_id sent, 30 minutes)."""
    for item in _all():
        if _owner(item) != owner or not item.get("auto"):
            continue
        try:
            quiet = (_now() - datetime.fromisoformat(item["updated"])).total_seconds()
        except (KeyError, ValueError):
            return None
        return item if quiet <= IDLE_SECONDS else None
    return None


def record(chat_id, channel, user, reply, *, tools=(), brain="", seconds=None, spoken=False, note="", owner=PC, attached="", task=""):
    """Add one exchange. Returns the session id, or None when history is off or there was nothing to keep. A chat_id that
    names another owner's chat is not appended to: the exchange starts a new chat of this owner's own."""
    if not enabled() or not (user or reply):
        return None
    channel = str(channel or "web")[:20]
    with _lock:
        folder().mkdir(parents=True, exist_ok=True)
        session = _read(_path(chat_id)) if valid_id(chat_id) else _latest_for(owner)
        if session is not None and not _visible(session, owner):
            session, chat_id = None, None  # somebody else's chat: never append to it, never reveal that it exists
        if session is None:
            stamp = _now().isoformat(timespec="seconds")
            session = {"id": chat_id if valid_id(chat_id) else secrets.token_hex(8), "title": _title(user or reply),
                       "created": stamp, "updated": stamp, "channel": channel, "owner": owner, "auto": not valid_id(chat_id),
                       "messages": []}
        if user:
            session["messages"].append(_message("you", user, spoken=True if spoken else None, attached=str(attached)[:60]))
        if reply:
            session["messages"].append(_message("jarvis", reply, tools=list(tools)[:20], brain=str(brain)[:60], seconds=seconds,
                                                 task=str(task or "")[:64]))
        if note:
            session["messages"].append(_message("note", note))
        session["messages"] = session["messages"][-MAX_MESSAGES:]
        session["updated"] = _now().isoformat(timespec="microseconds")  # ties would make "newest" arbitrary
        _write(session)
        _trim()
        return session["id"]


def listing(viewer=PC):
    """The chats this viewer may see (viewer: owner_of(caller); the default is this PC, for code that runs on the PC itself)."""
    with _lock:
        return [{"id": item["id"], "title": item.get("title", "Chat"), "updated": item.get("updated", ""),
                 "created": item.get("created", ""), "count": len(item["messages"]), "channel": item.get("channel", "")}
                for item in _all() if _visible(item, viewer)]


def get(session_id, viewer=PC):
    """One chat, or None when it doesn't exist or isn't this viewer's (the two look the same on purpose)."""
    if not valid_id(session_id):
        return None
    with _lock:
        session = _read(_path(session_id))
        return session if _visible(session, viewer) else None


def delete(session_id):
    if not valid_id(session_id):
        return False
    with _lock:
        existed = _path(session_id).exists()
        _path(session_id).unlink(missing_ok=True)
        return existed


def delete_all():
    with _lock:
        count = 0
        if folder().is_dir():
            for path in folder().glob("*.json"):
                path.unlink(missing_ok=True)
                count += 1
        return count


def resume(session_id, viewer=PC):
    """Give the model this session's last exchanges as its short-term memory, so the next message carries on from them.
    Seeded as local exchanges, so none of it is ever sent to a cloud brain as history. Returns how many were seeded, or None."""
    session = get(session_id, viewer)
    if session is None:
        return None
    from . import conversation, storage

    pairs, pending = [], None
    for message in session["messages"]:
        if message.get("from") == "you":
            pending = message
        elif message.get("from") == "jarvis" and pending is not None:
            pairs.append((pending, message))
            pending = None
    pairs = pairs[-RESUME_EXCHANGES:]
    stamp = _now().isoformat(timespec="seconds")
    for you, jarvis in pairs:
        storage.add_turn({"time": stamp, "user": you["text"][:500], "reply": jarvis["text"][:500],
                          "tools": "; ".join(jarvis.get("tools") or [])[:300], "brain": "local",
                          "channel": session.get("channel", "web"), "unfinished": False, "groups": []}, keep=conversation.KEEP)
    return len(pairs)
