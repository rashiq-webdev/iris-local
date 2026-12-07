"""Jarvis Companion personalization: structured preferences, kept per owner on this PC (docs/companion/PERSONALIZATION.md).

One small JSON document per owner in `<data folder>\\companion\\personal\\<hash of the owner>.json`:
{version, owner, prefs, memory, rules, state}. The owner key is the one chat history uses (chat_sessions.owner_of): "pc" for this PC
(Jarvis Desktop and the HUD at the PC) or "phone:<device id>" for one paired phone. A phone reads and edits only its own document;
this PC can see and manage every one (and delete the document of a phone that was removed).

Everything here is OFF until the owner turns the Companion on (setting `companion_enabled`, default false): while it is off nothing
is read for a phone, nothing is stored and nothing is generated. Preferences are choices the user made in a settings screen; nothing
is inferred from what the user does. Every field is validated against a closed set or a bound; unknown fields are ignored (and
reported), never stored.
"""
import hashlib
import json
import re
import threading

from . import state
from .branding import ASSISTANT_NAME

SCHEMA_VERSION = 1
PC = "pc"
MAX_DOC_BYTES = 200_000
_lock = threading.RLock()

DEVICE_ID = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
_CONTROL = re.compile(r"[\x00-\x1f\x7f​-‏‪-‮⁦-⁩]")

LANGUAGES = ("en", "ta")
PERSONALITIES = ("concise", "friendly", "formal", "playful")
FREQUENCIES = ("instant", "hourly", "digest", "important_only")
PRIORITIES = ("high", "normal", "low")
# What may arrive on the phone as a companion update. "briefing" is the scheduled briefing itself.
UPDATE_CATEGORIES = ("development", "tasks", "reminders", "pc_health", "downloads", "approvals", "notifications",
                     "briefing", "monitoring")
# What Jarvis may read to build a briefing or evaluate a rule for this owner. The phone user grants these; the PC cannot.
SOURCES = ("tasks", "reminders", "development", "claude_codex", "pc", "approvals", "downloads", "notifications")
SECTIONS = ("tasks", "reminders", "development", "claude_codex", "pc", "approvals", "downloads", "notifications")
MAX_PROJECTS = 10
MAX_PRIORITIES = 10
MAX_CUSTOM_BRIEFINGS = 3

# Fields a PC may change in a PHONE's document (the phone's overlay, microphone and notification switches are the phone's own and
# are not preferences at all). Everything else changes only from that phone itself.
PC_MAY_SET = frozenset({"update_categories", "notification_frequency", "briefings"})
# Inside "briefings" the PC may not turn on spoken delivery or the local-model polish: those are the phone user's choices.
PC_MAY_NOT_SET_IN_BRIEFINGS = frozenset({"speak", "polish"})

DEFAULT_BRIEFING = {"enabled": False, "time": "08:00", "sections": ["tasks", "reminders", "approvals"]}


def defaults():
    return {
        "preferred_name": "",
        "language": "en",
        "assistant_name": ASSISTANT_NAME,
        "personality": "concise",
        "working_hours": {"enabled": False, "days": [0, 1, 2, 3, 4], "start": "09:00", "end": "18:00"},
        "quiet_hours": {"enabled": False, "start": "22:00", "end": "07:00"},
        "important_projects": [],
        "update_categories": [],
        "notification_frequency": "important_only",
        "briefings": {
            "morning": {**DEFAULT_BRIEFING, "time": "08:00"},
            "evening": {**DEFAULT_BRIEFING, "time": "19:00", "sections": ["tasks", "development", "downloads"]},
            "custom": [],
            "speak": False,   # spoken delivery: only when the phone user turns it on; private sections are never spoken
            "polish": False,  # optional rewording by the LOCAL model, never a cloud one
        },
        "task_priorities": [],
        "authorized_sources": [],
    }


# ---------------------------------------------------------------- owners and storage
def folder():
    """Looked up on every call, never fixed at import: a test (or anything that moves state.ROOT) cannot reach the real folder."""
    return state.ROOT / "companion" / "personal"


def enabled():
    try:
        return state.load_settings().get("companion_enabled") is True
    except Exception:  # noqa: BLE001 - unreadable settings: off
        return False


def phone_owner(device_id):
    return "phone:" + device_id


def valid_owner(owner):
    return owner == PC or (isinstance(owner, str) and owner.startswith("phone:") and bool(DEVICE_ID.match(owner[6:])))


def device_of(owner):
    return owner[6:] if isinstance(owner, str) and owner.startswith("phone:") else ""


def _path(owner):
    """The file of an owner: named by a hash, so no request-supplied text ever becomes part of a path."""
    return folder() / (hashlib.sha256(owner.encode("utf-8")).hexdigest()[:32] + ".json")


def _empty(owner):
    return {"version": SCHEMA_VERSION, "owner": owner, "prefs": defaults(), "memory": [], "rules": [], "state": {}}


def load(owner):
    """The owner's document (a fresh default one when there is none or it is unreadable). Never raises."""
    try:
        data = json.loads(_path(owner).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return _empty(owner)
    if not isinstance(data, dict) or data.get("owner") != owner:
        return _empty(owner)
    base = _empty(owner)
    merged_prefs = {**base["prefs"], **(data.get("prefs") if isinstance(data.get("prefs"), dict) else {})}
    memory = data.get("memory") if isinstance(data.get("memory"), list) else []
    rules = data.get("rules") if isinstance(data.get("rules"), list) else []
    saved_state = data.get("state") if isinstance(data.get("state"), dict) else {}
    return {"version": SCHEMA_VERSION, "owner": owner, "prefs": merged_prefs, "memory": memory, "rules": rules,
            "state": saved_state}


def save(document):
    owner = document["owner"]
    text = json.dumps(document, ensure_ascii=False)
    if len(text.encode("utf-8")) > MAX_DOC_BYTES:
        raise ValueError("Too much personal data stored for this device.")
    state.atomic_write(_path(owner), text)


def owners():
    """Every owner that has a stored document (this PC's view of all phones)."""
    found = []
    if folder().is_dir():
        for path in folder().glob("*.json"):
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if isinstance(data, dict) and valid_owner(data.get("owner")) and _path(data["owner"]) == path:
                found.append(data["owner"])
    return sorted(found)


def delete_document(owner):
    with _lock:
        existed = _path(owner).exists()
        _path(owner).unlink(missing_ok=True)
    return existed


# ---------------------------------------------------------------- validation
class Invalid(ValueError):
    """A value that is not allowed; the message says which field."""


def _text(value, field, limit, *, allow_empty=True):
    if not isinstance(value, str):
        raise Invalid(f"{field} must be text.")
    clean = " ".join(_CONTROL.sub(" ", value).split())
    if len(clean) > limit:
        raise Invalid(f"{field} can be at most {limit} characters.")
    if not clean and not allow_empty:
        raise Invalid(f"{field} can't be empty.")
    return clean


def _choice(value, field, allowed):
    if not isinstance(value, str) or value not in allowed:
        raise Invalid(f"{field} must be one of: {', '.join(allowed)}.")
    return value


def _bool(value, field):
    if not isinstance(value, bool):
        raise Invalid(f"{field} must be true or false.")
    return value


def _clock(value, field):
    if not isinstance(value, str) or not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", value):
        raise Invalid(f"{field} must be a time like 08:30.")
    return value


def _set(value, field, allowed, limit=None):
    if not isinstance(value, list):
        raise Invalid(f"{field} must be a list.")
    out = []
    for item in value:
        if not isinstance(item, str) or item not in allowed:
            raise Invalid(f"{field} may only contain: {', '.join(allowed)}.")
        if item not in out:
            out.append(item)
    if limit and len(out) > limit:
        raise Invalid(f"{field} can have at most {limit} entries.")
    return [item for item in allowed if item in out]  # canonical order


def _hours(value, field, with_days):
    if not isinstance(value, dict):
        raise Invalid(f"{field} must be an object.")
    out = {"enabled": _bool(value.get("enabled", False), f"{field}.enabled"),
           "start": _clock(value.get("start", "09:00"), f"{field}.start"),
           "end": _clock(value.get("end", "18:00"), f"{field}.end")}
    if with_days:
        days = value.get("days", [0, 1, 2, 3, 4])
        if (not isinstance(days, list) or len(days) > 7
                or any(isinstance(day, bool) or not isinstance(day, int) or not 0 <= day <= 6 for day in days)):
            raise Invalid(f"{field}.days must be day numbers 0 (Monday) to 6 (Sunday).")
        out["days"] = sorted(set(days))
    return out


def _briefing(value, field, *, custom=False):
    if not isinstance(value, dict):
        raise Invalid(f"{field} must be an object.")
    out = {"enabled": _bool(value.get("enabled", False), f"{field}.enabled"),
           "time": _clock(value.get("time", "08:00"), f"{field}.time"),
           "sections": _set(value.get("sections", DEFAULT_BRIEFING["sections"]), f"{field}.sections", SECTIONS)}
    if custom:
        out["name"] = _text(value.get("name", ""), f"{field}.name", 40, allow_empty=False)
    return out


def _briefings(value, field):
    if not isinstance(value, dict):
        raise Invalid(f"{field} must be an object.")
    base = defaults()["briefings"]
    out = {"morning": _briefing({**base["morning"], **(value.get("morning") or {})}, f"{field}.morning"),
           "evening": _briefing({**base["evening"], **(value.get("evening") or {})}, f"{field}.evening"),
           "speak": _bool(value.get("speak", False), f"{field}.speak"),
           "polish": _bool(value.get("polish", False), f"{field}.polish")}
    custom = value.get("custom", [])
    if not isinstance(custom, list) or len(custom) > MAX_CUSTOM_BRIEFINGS:
        raise Invalid(f"{field}.custom can have at most {MAX_CUSTOM_BRIEFINGS} briefings.")
    out["custom"] = [_briefing(item, f"{field}.custom[{index}]", custom=True) for index, item in enumerate(custom)]
    return out


def _projects(value, field):
    if not isinstance(value, list) or len(value) > MAX_PROJECTS:
        raise Invalid(f"{field} can have at most {MAX_PROJECTS} entries.")
    out = []
    for item in value:
        name = _text(item, field, 60, allow_empty=False)
        if name not in out:
            out.append(name)
    return out


def _priorities(value, field):
    if not isinstance(value, list) or len(value) > MAX_PRIORITIES:
        raise Invalid(f"{field} can have at most {MAX_PRIORITIES} entries.")
    out, seen = [], set()
    for item in value:
        if not isinstance(item, dict):
            raise Invalid(f"{field} entries must be objects.")
        name = _text(item.get("name", ""), f"{field}.name", 60, allow_empty=False)
        if name.casefold() in seen:
            continue
        seen.add(name.casefold())
        out.append({"name": name, "priority": _choice(item.get("priority", "normal"), f"{field}.priority", PRIORITIES)})
    return out


VALIDATORS = {
    "preferred_name": lambda v: _text(v, "preferred_name", 40),
    "language": lambda v: _choice(v, "language", LANGUAGES),
    "assistant_name": lambda v: _text(v, "assistant_name", 30, allow_empty=False),
    "personality": lambda v: _choice(v, "personality", PERSONALITIES),
    "working_hours": lambda v: _hours(v, "working_hours", True),
    "quiet_hours": lambda v: _hours(v, "quiet_hours", False),
    "important_projects": lambda v: _projects(v, "important_projects"),
    "update_categories": lambda v: _set(v, "update_categories", UPDATE_CATEGORIES),
    "notification_frequency": lambda v: _choice(v, "notification_frequency", FREQUENCIES),
    "briefings": lambda v: _briefings(v, "briefings"),
    "task_priorities": lambda v: _priorities(v, "task_priorities"),
    "authorized_sources": lambda v: _set(v, "authorized_sources", SOURCES),
}


def validate_patch(patch, *, current=None):
    """(clean, ignored): the validated fields of a partial update (raises Invalid on a bad value) and the unknown names."""
    if not isinstance(patch, dict):
        raise Invalid("Preferences must be an object.")
    clean, ignored = {}, []
    for key, value in patch.items():
        if key == "version":
            continue
        if key not in VALIDATORS:
            ignored.append(str(key)[:40])
            continue
        if key == "briefings" and isinstance(value, dict) and current is not None:
            merged = dict(current["briefings"])  # a partial change keeps the rest
            for name, part in value.items():
                merged[name] = {**merged.get(name, {}), **part} if name in ("morning", "evening") and isinstance(part, dict) else part
            value = merged
        clean[key] = VALIDATORS[key](value)
    return clean, ignored


def _pc_view_of_briefings(new, old):
    """What a PC may do to a phone's briefings: not the spoken or polish flags."""
    return {**new, **{key: old.get(key, False) for key in PC_MAY_NOT_SET_IN_BRIEFINGS}}


# ---------------------------------------------------------------- read and write
def get(owner):
    return load(owner)["prefs"]


def update(owner, patch, *, by_pc_for_phone=False):
    """Validated partial update. `by_pc_for_phone`: this PC changes a phone's document, so only PC_MAY_SET fields are accepted
    (others raise Invalid) and spoken delivery / polish are left as the phone has them. Returns (prefs, ignored)."""
    with _lock:
        document = load(owner)
        clean, ignored = validate_patch(patch, current=document["prefs"])
        if by_pc_for_phone:
            blocked = sorted(set(clean) - PC_MAY_SET)
            if blocked:
                raise Invalid("Only the phone can change: " + ", ".join(blocked) + ".")
            if "briefings" in clean:
                clean["briefings"] = _pc_view_of_briefings(clean["briefings"], document["prefs"]["briefings"])
        document["prefs"] = {**document["prefs"], **clean}
        if "assistant_name" in clean:  # an explicit choice (even "Jarvis"): the rebrand migration never rewrites it
            document["state"] = {**document["state"], "brand": {"assistant_name": "user"}}
        save(document)
    state.audit("companion_prefs", "set", {"owner": owner_kind(owner), "fields": sorted(clean), "device": device_of(owner)[:20]})
    return document["prefs"], ignored


def owner_kind(owner):
    return "phone" if owner.startswith("phone:") else "pc"


def export(owner):
    document = load(owner)
    return {"version": SCHEMA_VERSION, "owner": owner, "prefs": document["prefs"], "memory": document["memory"],
            "rules": document["rules"]}


def import_prefs(owner, data, *, by_pc_for_phone=False):
    """Restore preferences from an export. The same validation as a normal edit; only the `prefs` part is read here (memory
    and rules have their own import in their modules)."""
    if not isinstance(data, dict) or not isinstance(data.get("prefs"), dict):
        raise Invalid("That isn't a Companion export.")
    if isinstance(data.get("version"), int) and data["version"] > SCHEMA_VERSION:
        raise Invalid(f"That export is from a newer {ASSISTANT_NAME}.")
    return update(owner, data["prefs"], by_pc_for_phone=by_pc_for_phone)


def in_quiet_hours(prefs, now):
    """Whether `now` (a datetime) is inside the owner's quiet hours."""
    quiet = prefs.get("quiet_hours") or {}
    if not quiet.get("enabled"):
        return False
    current = now.strftime("%H:%M")
    start, end = quiet.get("start", "22:00"), quiet.get("end", "07:00")
    return (start <= current < end) if start <= end else (current >= start or current < end)
