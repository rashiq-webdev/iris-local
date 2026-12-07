"""Server-side first-run setup state (P3a): which setup steps are done, the setup level and what the user wants help with.

Kept in its own file, `onboarding.json`, in the state folder (the path is resolved at call time, like every other state
file), so a reinstall, a changed WebView profile or a second window never shows setup again to someone who finished it.

Rules this module keeps:
- Versioned: `version` is 1. A file written by a NEWER version is read as it is and never rewritten (no downgrade).
- Idempotent: a change that leaves the state as it is writes nothing and makes no backup.
- Backup before every real change: the previous file is copied to `onboarding.json.bak` first. A file that cannot be
  read falls back to that backup, and to a fresh state when there is none.
- `level` (easy / standard / advanced) is how much detail setup shows. It is NOT the permission mode (safe /
  assistant / advanced in settings) and changing it never changes a permission.
- A person who is evidently not new (see `_evidence`) is created as already finished, once, when the file is first
  made. `import_legacy` does the same for the old WebView flags (docs/branding/MIGRATION_GUIDE.md, step M1), once.
Standard library only.
"""
import json
import shutil
from datetime import datetime, timezone

from . import state

VERSION = 1
NAME = "onboarding.json"
# The persisted step ids, in order. Never rename one: they are stored.
STEPS = ("welcome", "intent", "check", "model", "prepare", "voice", "phone", "privacy", "chat", "ready")
STEP_STATES = ("pending", "done", "skipped")
LEVELS = ("easy", "standard", "advanced")
DEFAULT_LEVEL = "standard"
INTENTS = ("chat", "pc", "voice", "phone", "code")


class OnboardingError(ValueError):
    """A request that names something this module does not know (the route answers 400)."""


def path():
    return state.ROOT / NAME


def backup_path():
    return state.ROOT / (NAME + ".bak")


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _fresh():
    return {"version": VERSION, "level": DEFAULT_LEVEL, "intents": [], "steps": {step: "pending" for step in STEPS},
            "completed": False, "completed_at": None, "welcome": False, "model_step": False, "live_step": False,
            "legacy_imported": False, "source": "new", "revision": 0, "updated": None}


def _clean(data):
    """A state of the current shape from whatever was read: unknown keys are kept, wrong or missing values are replaced
    (a hand-edited or older file never crashes setup)."""
    if not isinstance(data, dict):
        raise ValueError("not an object")
    out = {**_fresh(), **data}
    steps = data.get("steps") if isinstance(data.get("steps"), dict) else {}
    out["steps"] = {step: steps.get(step) if steps.get(step) in STEP_STATES else "pending" for step in STEPS}
    out["level"] = out["level"] if out["level"] in LEVELS else DEFAULT_LEVEL
    raw = out["intents"] if isinstance(out["intents"], list) else []
    out["intents"] = [item for item in INTENTS if item in raw]
    for key in ("completed", "welcome", "model_step", "live_step", "legacy_imported"):
        out[key] = out[key] is True
    out["revision"] = out["revision"] if isinstance(out["revision"], int) and out["revision"] >= 0 else 0
    return out


def _read(file):
    data = json.loads(file.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or not isinstance(data.get("version"), int):
        raise ValueError("not an onboarding file")
    return data


def _evidence():
    """Reasons to think this is not a new user. Only signals that the installer, a bare server start or a sign-in never
    produce: a conversation, a paired device, a model other than the default chosen on purpose. Never raises."""
    found = []
    try:
        from . import storage
        if storage.path().exists() and storage.turns(1):
            found.append("conversation")
    except Exception:
        pass
    try:
        from . import app_devices
        if app_devices._load():
            found.append("paired device")
    except Exception:
        pass
    try:
        from . import model_choice
        settings = state.load_settings()
        chosen = settings.get(model_choice.SETTING)
        community = settings.get(model_choice.COMMUNITY_SETTING)
        if (isinstance(chosen, str) and chosen and chosen != model_choice.DEFAULT) or (isinstance(community, str) and community.strip()):
            found.append("chosen model")
    except Exception:
        pass
    return found


def _mark_existing(value, reasons):
    value["completed"] = True
    value["completed_at"] = _now()
    value["model_step"] = value["live_step"] = value["welcome"] = True
    value["steps"] = {step: "skipped" for step in STEPS}
    value["source"] = "existing: " + ", ".join(reasons)


def _write(value, previous_exists):
    """Backup first, then write atomically."""
    if previous_exists:
        try:
            shutil.copy2(path(), backup_path())
        except OSError:
            pass  # a backup that cannot be made must not block the user's own choice
    state.atomic_write(path(), json.dumps(value, indent=1))


def _load():
    """(state, newer, recovered, exists): `newer` = written by a later version (read-only for us), `recovered` = the main
    file was unreadable and the backup (or a fresh state) is used."""
    file = path()
    if file.exists():
        try:
            data = _read(file)
            return _clean(data), data["version"] > VERSION, False, True
        except (OSError, ValueError):
            pass
        try:
            data = _read(backup_path())
            return _clean(data), data["version"] > VERSION, True, True
        except (OSError, ValueError):
            return _fresh(), False, True, True
    return None, False, False, False


def _view(value, newer=False, recovered=False):
    pending = next((step for step in STEPS if value["steps"][step] == "pending"), None)
    return {**value, "step_order": list(STEPS), "levels": list(LEVELS), "intent_options": list(INTENTS),
            "resume_at": None if value["completed"] else pending, "needs_setup": not value["completed"],
            "read_only": newer, "recovered": recovered}


def status():
    """The current state; created (once, with the evidence rule) when there is no file yet."""
    value, newer, recovered, exists = _load()
    if value is None:
        value = _fresh()
        reasons = _evidence()
        if reasons:
            _mark_existing(value, reasons)
            value["revision"] = 1
            value["updated"] = _now()
        _write(value, False)
    return _view(value, newer, recovered)


def _apply(value, op):
    kind = op.get("op")
    if kind == "step":
        step, new = op.get("id"), op.get("state")
        if step not in STEPS:
            raise OnboardingError(f"Unknown setup step: {str(step)[:40]}")
        if new not in STEP_STATES:
            raise OnboardingError("A step is pending, done or skipped.")
        value["steps"][step] = new
        if new != "pending":
            if step == "welcome":
                value["welcome"] = True
            if step == "model":
                value["model_step"] = True
            if step == "voice":
                value["live_step"] = True
    elif kind == "level":
        if op.get("level") not in LEVELS:
            raise OnboardingError("The setup level is easy, standard or advanced.")
        value["level"] = op["level"]
    elif kind == "intents":
        raw = op.get("intents")
        if not isinstance(raw, list) or any(item not in INTENTS for item in raw):
            raise OnboardingError("Unknown choice in what you want help with.")
        value["intents"] = [item for item in INTENTS if item in raw]
    elif kind == "complete":
        if not value["completed"]:
            value["completed"] = True
            value["completed_at"] = _now()
    elif kind == "restart":
        # "Resume setup" / "Run setup again": steps back to pending. Nothing the user chose or installed is touched, and the
        # old first-run flags stay true (a value already true is never set back).
        value["steps"] = {step: "pending" for step in STEPS}
        value["completed"] = False
        value["completed_at"] = None
    elif kind == "import_legacy":
        # The two old WebView flags, once. They say the person already went through the old first run.
        if not value["legacy_imported"]:
            value["legacy_imported"] = True
            if op.get("model_step") is True or op.get("live_step") is True:
                value["model_step"] = value["model_step"] or op.get("model_step") is True
                value["live_step"] = value["live_step"] or op.get("live_step") is True
                if op.get("model_step") is True and not value["completed"]:
                    reasons = ["finished the earlier first run"]
                    _mark_existing(value, reasons)
    else:
        raise OnboardingError("Unknown setup change.")


def update(op):
    """Apply one change and return the new view. Repeating the same change changes and writes nothing. A state written by a
    newer version is returned untouched."""
    if not isinstance(op, dict):
        raise OnboardingError("Send the change as an object.")
    status()  # creates the file first, with the evidence rule
    value, newer, recovered, exists = _load()
    if newer:
        return _view(value, True, recovered)
    before = json.dumps(value, sort_keys=True)
    _apply(value, op)
    if json.dumps(value, sort_keys=True) == before and not recovered:
        return _view(value)
    value["revision"] += 1
    value["updated"] = _now()
    value["version"] = VERSION
    _write(value, exists and not recovered)
    state.audit("onboarding", "changed", {"op": str(op.get("op"))[:20], "revision": value["revision"]})
    return _view(value)
