"""Jarvis Companion personal memory: a short list of STRUCTURED facts the user chose to keep, per owner.

Each entry is {id, kind, key, value, source, updated}: `kind` from a closed set, `key` a short slug, `value` short text, `source` either
"user_setting" (typed in a settings screen) or "user_confirmed" (a suggestion the user explicitly accepted). Nothing is learned from
other apps, the screen, the clipboard, notifications or chat history, and attributes about a person's health, religion, politics,
sexuality, finances and the like are refused outright, in the key or the value. At most MAX_ENTRIES entries of MAX_VALUE characters.
Every write is audited by kind only (no key, no value). Same owners, same isolation and same off-by-default switch as
companion_prefs.
"""
import json
import re
import secrets
from datetime import datetime

from . import companion_prefs as prefs
from . import state
from .branding import ASSISTANT_NAME

MAX_ENTRIES = 100
MAX_VALUE = 200
KINDS = ("preference", "project", "routine", "style")
SOURCES = ("user_setting", "user_confirmed")
KEY = re.compile(r"^[a-z0-9][a-z0-9_.-]{0,39}$")
ID = re.compile(r"^[0-9a-f]{12}$")

# Words that mark sensitive personal attributes (or secrets). A match in the key or the value refuses the entry: Jarvis does not
# keep, infer or use these. A word list can never be complete; it is a backstop for an input path that is already limited to
# what the user typed, not the only protection.
SENSITIVE = re.compile(
    r"\b(health|medical|medicine|medication|diagnos\w*|disease|illness|depress\w*|anxiety|therapy|therapist|pregnan\w*|disabilit\w*|"
    r"relig\w*|church|mosque|temple|god|prayer|faith|atheis\w*|"
    r"politic\w*|vote|voting|party|election|"
    r"sexual\w*|gay|lesbian|bisexual|transgender|lgbt\w*|"
    r"salary|income|debt|loan|bank|credit|account number|iban|mortgage|tax|net worth|"
    r"password|passcode|pin|otp|secret|token|api[ _-]?key|ssn|aadhaar|aadhar|passport|"
    r"ethnic\w*|race|caste|immigration|criminal|arrest\w*|union)\b", re.I)
_CODE_LIKE = re.compile(r"(\d[ -]?){12,}|gh[pousr]_\w{20,}|sk-[A-Za-z0-9_-]{16,}")


class Refused(ValueError):
    pass


def _entries(document):
    return [item for item in document["memory"] if isinstance(item, dict)]


def _view(item):
    return {key: item.get(key, "") for key in ("id", "kind", "key", "value", "source", "updated")}


def check_entry(kind, key, value, source):
    """The cleaned (kind, key, value, source), or Refused with the reason."""
    if kind not in KINDS:
        raise Refused("kind must be one of: " + ", ".join(KINDS) + ".")
    if source not in SOURCES:
        raise Refused("source must be one of: " + ", ".join(SOURCES) + ".")
    if not isinstance(key, str) or not KEY.match(key):
        raise Refused("key must be a short lowercase name (letters, digits, . _ -).")
    if not isinstance(value, str):
        raise Refused("value must be text.")
    value = " ".join(re.sub(r"[\x00-\x1f\x7f​-‏‪-‮⁦-⁩]", " ", value).split())
    if not value or len(value) > MAX_VALUE:
        raise Refused(f"value must be 1 to {MAX_VALUE} characters.")
    if SENSITIVE.search(key.replace("_", " ").replace("-", " ").replace(".", " ")) or SENSITIVE.search(value) or _CODE_LIKE.search(value):
        raise Refused(f"{ASSISTANT_NAME} doesn't keep sensitive personal details (health, beliefs, politics, finances, identity, "
                      "secrets). Nothing was saved.")
    return kind, key, value, source


def listing(owner):
    return [_view(item) for item in _entries(prefs.load(owner))]


def edit(owner, *, kind, key, value, source="user_setting", entry_id=None):
    """Add or change one entry: by `entry_id` (change that entry) or by (kind, key) (replace, or add). Returns the entry."""
    kind, key, value, source = check_entry(kind, key, value, source)
    if entry_id is not None and (not isinstance(entry_id, str) or not ID.match(entry_id)):
        raise Refused("That entry id isn't valid.")
    with prefs._lock:  # noqa: SLF001 - the same lock as the preferences, one document
        document = prefs.load(owner)
        items = _entries(document)
        target = None
        if entry_id:
            target = next((item for item in items if item.get("id") == entry_id), None)
            if target is None:
                raise LookupError("No such entry.")
        else:
            target = next((item for item in items if item.get("kind") == kind and item.get("key") == key), None)
        stamp = datetime.now(state.IST).isoformat(timespec="seconds")
        if target is None:
            if len(items) >= MAX_ENTRIES:
                raise Refused(f"At most {MAX_ENTRIES} things are kept. Delete one first.")
            target = {"id": secrets.token_hex(6)}
            items.append(target)
        target.update(kind=kind, key=key, value=value, source=source, updated=stamp)
        document["memory"] = items
        prefs.save(document)
    state.audit("companion_memory", "edit", {"owner": prefs.owner_kind(owner), "device": prefs.device_of(owner)[:20], "kind": kind})
    return _view(target)


def delete_one(owner, entry_id):
    if not isinstance(entry_id, str) or not ID.match(entry_id):
        raise Refused("That entry id isn't valid.")
    with prefs._lock:  # noqa: SLF001
        document = prefs.load(owner)
        items = _entries(document)
        kept = [item for item in items if item.get("id") != entry_id]
        gone = len(items) - len(kept)
        if gone:
            document["memory"] = kept
            prefs.save(document)
    state.audit("companion_memory", "delete_one", {"owner": prefs.owner_kind(owner), "device": prefs.device_of(owner)[:20], "found": bool(gone)})
    return gone


def delete_all(owner):
    """Forget every kept entry of this owner (preferences stay; delete those with companion_prefs / forget_everything)."""
    with prefs._lock:  # noqa: SLF001
        document = prefs.load(owner)
        count = len(_entries(document))
        if count:
            document["memory"] = []
            prefs.save(document)
    state.audit("companion_memory", "delete_all", {"owner": prefs.owner_kind(owner), "device": prefs.device_of(owner)[:20], "count": count})
    return count


def forget_everything(owner):
    """Remove the owner's whole document: preferences, memory, rules and their state (PC for a removed phone, or the owner)."""
    existed = prefs.delete_document(owner)
    state.audit("companion_memory", "forget_everything", {"owner": prefs.owner_kind(owner), "device": prefs.device_of(owner)[:20],
                                                          "existed": existed})
    return existed


def export(owner):
    """The memory as JSON text for the user to keep (entries only, in a versioned envelope)."""
    data = {"version": prefs.SCHEMA_VERSION, "owner": owner, "exported": datetime.now(state.IST).isoformat(timespec="seconds"),
            "memory": listing(owner)}
    state.audit("companion_memory", "export", {"owner": prefs.owner_kind(owner), "device": prefs.device_of(owner)[:20],
                                               "count": len(data["memory"])})
    return data


def import_entries(owner, data):
    """Restore entries from an export; each goes through the same checks as a typed one. Returns (added, refused)."""
    if not isinstance(data, dict) or not isinstance(data.get("memory"), list):
        raise Refused("That isn't a Companion memory export.")
    added = refused = 0
    for item in data["memory"][:MAX_ENTRIES]:
        try:
            if not isinstance(item, dict):
                raise Refused("bad entry")
            edit(owner, kind=item.get("kind"), key=item.get("key"), value=item.get("value"),
                 source=item.get("source", "user_setting"))
            added += 1
        except (Refused, LookupError):
            refused += 1
    return added, refused


def dumps(data):
    return json.dumps(data, ensure_ascii=False, indent=2)
