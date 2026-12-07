"""Versioned, idempotent data migrations with a backup before the first change (IRIS program P2b, docs M0..M2).

Why this exists: the rebrand changes the default of a few stored settings (the Companion's `assistant_name` was
"Jarvis"), and later steps (onboarding flags, wake phrases) need the same safety net. The rules, in order of importance:

1. Nothing here deletes data. A migration only adds or rewrites a value; restore only writes files the backup lists.
2. Before the first pending migration changes anything, the files it may touch (and a snapshot of the settings it may
   change) are copied to `<data folder>\\migration-backups\\<time>-<ids>\\` with a manifest of SHA-256 hashes. A crash,
   or a failed migration, leaves a `pending` record naming that backup, and the next run REUSES it, so the "before" copy
   is never replaced by a half-migrated state.
3. A migration is a pair of functions, `apply` and `verify`. `apply` must be safe to run twice (check, then write).
   It is recorded as applied, by its stable id, only after `verify` passes. A failure is recorded and stops the run; the
   server keeps starting with the old data (fail safe), and the next start tries again.
4. Applied migrations are remembered by id, not by position, so another branch can add its own migration without
   renumbering. `schema_version` in the schema file is just the count of applied ones, for people and for the CLI.
5. Rolling back (`iris-settings migrate restore <backup>`) puts the backed-up values back, remembers that those
   migrations were rolled back, and HOLDS them: they are not applied again until `migrate release <id>` says so.

State lives in `<data folder>\\migrations\\schema.json`. Nothing runs at import. With nothing pending, a run reads the
schema file and returns: no backup is made and nothing is written.
"""
from dataclasses import dataclass, field
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import threading
import time
from typing import Callable

from . import state
from .branding import ASSISTANT_NAME, LEGACY_NAME

FORMAT = 1
LOCK_STALE_SECONDS = 600
_lock = threading.RLock()


# ------------------------------------------------------------------------------------------------ locations

def schema_path():
    return state.ROOT / "migrations" / "schema.json"


def backups_folder():
    return state.ROOT / "migration-backups"


def _now():
    return datetime.now(state.IST).isoformat(timespec="seconds")


def _sha(data):
    return hashlib.sha256(data).hexdigest()


# ------------------------------------------------------------------------------------------------ registry

@dataclass(frozen=True)
class Migration:
    id: str                                   # stable, never reused, e.g. "2026-12-companion-assistant-name"
    description: str
    apply: Callable[[], None]                 # idempotent
    verify: Callable[[], bool]                # True when the postcondition holds
    files: Callable[[], list] = field(default=lambda: [])          # absolute paths it may rewrite (copied to the backup)
    settings_keys: tuple = ()                 # server settings it may change (snapshotted in the backup)


def _companion_documents():
    folder = state.ROOT / "companion" / "personal"
    return sorted(folder.glob("*.json")) if folder.is_dir() else []


def _read_json(path):
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _migrate_assistant_name():
    """Companion documents whose assistant_name is still the old default move to the current name, with a marker.

    Reads the raw JSON (never companion_prefs.load(), which answers a default document for an unreadable one, and saving
    that would wipe the real file); an unreadable or unexpected document is skipped untouched. A name other than the
    old default is the user's own choice and is left alone. The marker lives in `state` because that is the part of
    the document companion_prefs.load() keeps when it rewrites the file."""
    for path in _companion_documents():
        data = _read_json(path)
        if data is None or not isinstance(data.get("prefs"), dict):
            continue
        marker = (data.get("state") or {}).get("brand") if isinstance(data.get("state"), dict) else None
        if isinstance(marker, dict) and marker.get("assistant_name"):
            continue  # already migrated, or the user chose a name since: never touched again
        if data["prefs"].get("assistant_name") != LEGACY_NAME:
            continue
        data["prefs"]["assistant_name"] = ASSISTANT_NAME
        document_state = data["state"] if isinstance(data.get("state"), dict) else {}
        document_state["brand"] = {"assistant_name": "migrated", "previous": LEGACY_NAME, "at": _now()}
        data["state"] = document_state
        state.atomic_write(path, json.dumps(data, ensure_ascii=False))


def _verify_assistant_name():
    for path in _companion_documents():
        data = _read_json(path)
        if data is None or not isinstance(data.get("prefs"), dict):
            continue
        marker = (data.get("state") or {}).get("brand") if isinstance(data.get("state"), dict) else None
        has_marker = isinstance(marker, dict) and bool(marker.get("assistant_name"))
        if data["prefs"].get("assistant_name") == LEGACY_NAME and not has_marker:
            return False  # an old default is still there with no marker: not done
    return True


MIGRATIONS = [
    Migration("2026-12-companion-assistant-name",
              f"Companion assistant_name: the old default '{LEGACY_NAME}' becomes '{ASSISTANT_NAME}' unless the user chose it",
              _migrate_assistant_name, _verify_assistant_name, _companion_documents),
]


# ------------------------------------------------------------------------------------------------ schema file

def _empty_schema():
    return {"format": FORMAT, "schema_version": 0, "applied": [], "held": [], "rolled_back": [], "pending": None,
            "last_error": None}


def read_schema():
    data = _read_json(schema_path())
    if data is None:
        return _empty_schema()
    return {**_empty_schema(), **data}


def _write_schema(schema):
    schema["schema_version"] = len(schema["applied"])
    state.atomic_write(schema_path(), json.dumps(schema, indent=2))


def status():
    schema = read_schema()
    applied = {entry["id"] for entry in schema["applied"]}
    pending = [m.id for m in MIGRATIONS if m.id not in applied and m.id not in schema["held"]]
    return {"schema_version": schema["schema_version"], "applied": sorted(applied), "pending": pending,
            "held": list(schema["held"]), "last_error": schema["last_error"], "backups": backups()}


# ------------------------------------------------------------------------------------------------ backup (M0)

def _relative(path):
    return Path(path).resolve().relative_to(state.ROOT.resolve()).as_posix()


def _snapshot_settings(keys):
    from . import storage

    stored = storage.read_settings()
    return {key: stored[key] for key in keys if key in stored}


def backup(migrations, label="before"):
    """Copy what `migrations` may change into a timestamped folder and return it. Plain files only (a live SQLite
    database is never file-copied); settings are snapshotted through the settings API."""
    stamp = datetime.now(state.IST).strftime("%Y%m%d-%H%M%S")
    folder = backups_folder() / f"{stamp}-{label}"
    suffix = 1
    while folder.exists():
        suffix += 1
        folder = backups_folder() / f"{stamp}-{label}-{suffix}"
    (folder / "data").mkdir(parents=True)
    manifest = {"format": FORMAT, "created": _now(), "label": label, "migrations": [m.id for m in migrations],
                "files": {}, "settings": {}}
    keys = sorted({key for m in migrations for key in m.settings_keys})
    for path in sorted({Path(p) for m in migrations for p in m.files()}):
        if not path.is_file():
            continue
        data = path.read_bytes()
        name = _relative(path)
        target = folder / "data" / Path(*PurePosixPath(name).parts)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        manifest["files"][name] = {"sha256": _sha(data), "bytes": len(data)}
    manifest["settings"] = _snapshot_settings(keys)
    manifest["settings_keys"] = keys
    (folder / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    state.audit("migrations", "backup", {"folder": folder.name, "files": len(manifest["files"])})
    return folder


def backups():
    root = backups_folder()
    return sorted((p.name for p in root.iterdir() if (p / "manifest.json").is_file()), reverse=True) if root.is_dir() else []


def inspect(folder):
    """The manifest of a backup after checking it: every listed file present and matching its hash, names safe."""
    folder = Path(folder)
    manifest = _read_json(folder / "manifest.json")
    if manifest is None or manifest.get("format") != FORMAT:
        raise ValueError("This is not a migration backup this version understands")
    for name, meta in manifest.get("files", {}).items():
        path = PurePosixPath(name)
        if path.is_absolute() or ".." in path.parts or not path.parts or ":" in name or "\\" in name:
            raise ValueError(f"The backup lists an unsafe path: {name}")
        stored = folder / "data" / Path(*path.parts)
        if not stored.is_file() or _sha(stored.read_bytes()) != meta.get("sha256"):
            raise ValueError(f"{name} in the backup is missing or damaged")
    return manifest


# ------------------------------------------------------------------------------------------------ run

def _pid_alive(pid):
    try:
        import psutil

        return psutil.pid_exists(pid)
    except Exception:  # psutil missing: fall back to the age rule alone
        return True


class _RunLock:
    """One run at a time across processes (the server at start and the CLI): a lock file holding the owner's PID. A
    lock left by a killed process (its PID is gone) or older than 10 minutes is stale and is taken over, so the next
    start after a kill finishes the migration instead of waiting."""

    def __init__(self):
        self.path = state.ROOT / "migrations" / "run.lock"
        self.held = False

    def __enter__(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        for _ in range(2):
            try:
                handle = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                os.write(handle, str(os.getpid()).encode())
                os.close(handle)
                self.held = True
                return self
            except FileExistsError:
                try:
                    try:
                        owner = int(self.path.read_text(encoding="utf-8").strip() or 0)
                    except (OSError, ValueError):
                        owner = 0
                    dead = owner > 0 and owner != os.getpid() and not _pid_alive(owner)
                    if dead or time.time() - self.path.stat().st_mtime > LOCK_STALE_SECONDS:
                        self.path.unlink(missing_ok=True)
                        continue
                except OSError:
                    pass
                return self
        return self

    def __exit__(self, *exc):
        if self.held:
            self.path.unlink(missing_ok=True)
        return False


def run():
    """Apply every pending migration, in registry order. Never raises: returns {"status", "applied", "failed", ...}.
    status is "nothing-to-do", "applied", "failed", "busy" or "error"."""
    with _lock:
        try:
            schema = read_schema()
            done = {entry["id"] for entry in schema["applied"]}
            todo = [m for m in MIGRATIONS if m.id not in done and m.id not in schema["held"]]
            if not todo:
                return {"status": "nothing-to-do", "applied": [], "failed": None}
            with _RunLock() as guard:
                if not guard.held:
                    return {"status": "busy", "applied": [], "failed": None}
                return _run_locked(todo)
        except Exception as error:  # the server must start whatever happens here
            try:
                state.audit("migrations", "error", {"error": str(error)[:200]})
            except Exception:
                pass
            return {"status": "error", "applied": [], "failed": None, "error": str(error)[:200]}


def _run_locked(todo):
    schema = read_schema()                      # re-read inside the lock: another process may have just finished
    done = {entry["id"] for entry in schema["applied"]}
    todo = [m for m in todo if m.id not in done]
    if not todo:
        return {"status": "nothing-to-do", "applied": [], "failed": None}
    pending = schema.get("pending")
    # A pending record means an earlier run stopped half way: its backup is the real "before" copy, so reuse it (only when
    # it was made for at least the migrations still to do; a newly registered one needs a fresh backup).
    reuse = (isinstance(pending, dict) and {m.id for m in todo} <= set(pending.get("ids", []))
             and (backups_folder() / str(pending.get("backup", "-"))).is_dir())
    if reuse:
        folder = backups_folder() / pending["backup"]
    elif any(Path(p).is_file() for m in todo for p in m.files()) or any(m.settings_keys for m in todo):
        folder = backup(todo, label="before-migration")
    else:
        folder = None                           # nothing exists that a migration could change: nothing to copy
    schema["pending"] = {"backup": folder.name if folder else None, "ids": [m.id for m in todo], "started": _now()}
    _write_schema(schema)                       # the backup is on record before anything changes
    applied = []
    for migration in todo:
        try:
            migration.apply()
            if migration.verify() is not True:
                raise RuntimeError("the result did not pass its check")
        except Exception as error:
            schema = read_schema()
            schema["last_error"] = {"id": migration.id, "error": str(error)[:200], "at": _now(), "backup": folder.name if folder else None}
            _write_schema(schema)
            state.audit("migrations", "failed", {"id": migration.id, "error": str(error)[:200], "backup": folder.name if folder else None})
            return {"status": "failed", "applied": applied, "failed": migration.id, "backup": folder.name if folder else None}
        schema = read_schema()
        schema["applied"].append({"id": migration.id, "at": _now(), "backup": folder.name if folder else None})
        schema["last_error"] = None
        _write_schema(schema)
        applied.append(migration.id)
        state.audit("migrations", "applied", {"id": migration.id, "backup": folder.name if folder else None})
    schema = read_schema()
    schema["pending"] = None
    _write_schema(schema)
    return {"status": "applied", "applied": applied, "failed": None, "backup": folder.name if folder else None}


# ------------------------------------------------------------------------------------------------ restore / rollback

def restore(folder, consent):
    """Put a migration backup back. `consent` must be True. The current state of the same files is backed up first
    (a new folder, returned as `safety`). Only files the manifest lists are written, nothing is deleted, and the
    migrations the backup was made for are held (rolled back) until `release`."""
    if consent is not True:
        raise PermissionError("Not restored: the user didn't approve it")
    with _lock:
        folder = Path(folder)
        if not folder.is_absolute() and not folder.exists():
            folder = backups_folder() / folder
        manifest = inspect(folder)
        ids = list(manifest.get("migrations", []))
        involved = [m for m in MIGRATIONS if m.id in ids]

        def current_files():
            names = {Path(p) for m in involved for p in m.files()} | {state.ROOT / Path(*PurePosixPath(n).parts)
                                                                      for n in manifest["files"]}
            return sorted(p for p in names if p.is_file())

        safety = backup([Migration("restore", "state before a restore", lambda: None, lambda: True, current_files,
                                   tuple(manifest.get("settings_keys", [])))], label="before-restore")
        for name in manifest["files"]:
            destination = state.ROOT / Path(*PurePosixPath(name).parts)
            _write_bytes(destination, folder / "data" / Path(*PurePosixPath(name).parts))
        if manifest.get("settings"):
            from . import storage

            storage.write_settings(manifest["settings"])
        schema = read_schema()
        kept, rolled = [], list(schema["rolled_back"])
        for entry in schema["applied"]:
            if entry["id"] in ids:
                rolled.append({**entry, "rolled_back_at": _now()})
            else:
                kept.append(entry)
        schema["applied"], schema["rolled_back"] = kept, rolled
        schema["held"] = sorted(set(schema["held"]) | set(ids))
        schema["pending"] = None
        _write_schema(schema)
        state.audit("migrations", "restore", {"from": folder.name, "safety": safety.name, "held": ids})
        return safety


def _write_bytes(destination, source):
    destination.parent.mkdir(parents=True, exist_ok=True)
    temp = destination.with_name(destination.name + ".restoring")
    temp.write_bytes(source.read_bytes())
    os.replace(temp, destination)


def release(migration_id):
    """Let a held (rolled back) migration run again at the next start. Returns whether it was held."""
    with _lock:
        schema = read_schema()
        if migration_id not in schema["held"]:
            return False
        schema["held"] = [item for item in schema["held"] if item != migration_id]
        _write_schema(schema)
        state.audit("migrations", "released", {"id": migration_id})
        return True
