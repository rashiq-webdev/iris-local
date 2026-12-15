"""Backup, restore, update and rollback (Jarvis 2.0 milestone 8.6).

    iris-settings backup [--with-recordings]      # a zip of your Jarvis data in ...\\OpenJarvisLocal\\backups
    iris-settings restore <zip>                   # asks first; your current data is backed up before anything changes
    iris-settings update                          # shows what's new, asks, backs up, updates, checks, rolls back on failure
    iris-settings rollback                        # back to the version before the last update (code and data)

What a backup holds: settings, the conversation/task database, preferences, reminders, notes and document index,
saved prompts, the voiceprint, the personal wake-word model, paired devices, phone push keys, installed skills and
approved MCP servers. Optionally the wake-word recordings (your voice). It never holds API keys (they stay in Windows
Credential Manager), login sessions, models, the Python environment, the browser profile or logs.

A backup contains personal data and the phone push key: keep it somewhere private. Restoring only writes the files
listed above, checks every file against the backup's manifest, and refuses anything else in the zip.
"""
from contextlib import closing
from datetime import datetime
import hashlib
import io
import json
import os
from pathlib import Path, PurePosixPath
import shutil
import sqlite3
import subprocess
import sys
import zipfile

from . import state
from .branding import ASSISTANT_NAME

FORMAT = 1
DATABASES = ("jarvis.sqlite3", "preferences.sqlite3", "reminders.sqlite3", "memory.sqlite3")
FILES = ("settings.json", "prompts.json", "voiceprint.json", "wake-personal.json", "app-devices.json",
         "push-subscriptions.json", "push-vapid.pem")
FOLDERS = ("skills", "mcp")  # wakeword/ holds downloadable models; the personal one is wake-personal.json
RECORDINGS = ("wake-training",)
SKIP_IN_FOLDERS = ("work",)  # mcp/work: servers' scratch folders
CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
PROJECT = Path(__file__).resolve().parents[1]


def backups_folder():
    return state.ROOT / "backups"


def _sha(data):
    return hashlib.sha256(data).hexdigest()


def _sqlite_bytes(path):
    """A consistent copy of a live database (SQLite's backup API), as bytes."""
    temp = path.with_name(path.name + ".backup-tmp")
    temp.unlink(missing_ok=True)
    try:
        with closing(sqlite3.connect(path, timeout=10)) as source, closing(sqlite3.connect(temp)) as target:
            source.backup(target)
        return temp.read_bytes()
    finally:
        temp.unlink(missing_ok=True)


def _members(with_recordings):
    """(name in the zip, path on disk, kind) for everything a backup holds."""
    root = state.ROOT
    out = [(name, root / name, "sqlite") for name in DATABASES if (root / name).is_file()]
    out += [(name, root / name, "file") for name in FILES if (root / name).is_file()]
    for folder in FOLDERS + (RECORDINGS if with_recordings else ()):
        base = root / folder
        if not base.is_dir():
            continue
        for path in sorted(base.rglob("*")):
            relative = path.relative_to(root)
            if path.is_file() and not path.is_symlink() and relative.parts[1:2] != SKIP_IN_FOLDERS[:1] \
                    and not path.name.endswith((".backup-tmp", "-journal", "-wal", "-shm")):
                out.append((relative.as_posix(), path, "file"))
    return out


def backup(target=None, with_recordings=False, label="manual"):
    """Write a backup zip and return its path."""
    folder = backups_folder()
    folder.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(state.IST).strftime("%Y%m%d-%H%M%S")
    target = Path(target) if target else folder / f"jarvis-backup-{stamp}-{label}.zip"
    manifest = {"format": FORMAT, "created": datetime.now(state.IST).isoformat(timespec="seconds"), "label": label,
                "jarvis": _code_version(), "files": {}}
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as bundle:
        for name, path, kind in _members(with_recordings):
            try:
                data = _sqlite_bytes(path) if kind == "sqlite" else path.read_bytes()
            except (OSError, sqlite3.Error):
                continue
            bundle.writestr("data/" + name, data)
            manifest["files"][name] = {"sha256": _sha(data), "bytes": len(data)}
        bundle.writestr("manifest.json", json.dumps(manifest, indent=2))
        bundle.writestr("README.txt", f"{ASSISTANT_NAME} backup. Contains personal data and the phone push key; keep it private. "
                                      "Restore with: iris-settings restore <this file>. API keys are not included "
                                      "(they stay in Windows Credential Manager).\n")
    temp = target.with_suffix(".partial")
    temp.write_bytes(buffer.getvalue())
    os.replace(temp, target)
    state.audit("maintenance", "backup", {"file": target.name, "files": len(manifest["files"])})
    if label.startswith("before-"):
        prune()
    return target


def _allowed(name):
    path = PurePosixPath(name)
    if path.is_absolute() or ".." in path.parts or not path.parts or ":" in name or "\\" in name:
        return False
    return (name in DATABASES or name in FILES
            or (len(path.parts) > 1 and path.parts[0] in FOLDERS + RECORDINGS))


def inspect(source):
    """The manifest of a backup after checking it: every listed file present and matching, nothing unexpected."""
    with zipfile.ZipFile(source) as bundle:
        manifest = json.loads(bundle.read("manifest.json"))
        if manifest.get("format") != FORMAT:
            raise ValueError(f"This backup was made by a different {ASSISTANT_NAME} version")
        names = {info.filename for info in bundle.infolist() if not info.is_dir()}
        extra = names - {"manifest.json", "README.txt"} - {"data/" + name for name in manifest["files"]}
        if extra:
            raise ValueError(f"The backup holds files it doesn't list: {sorted(extra)[:5]}")
        for name, meta in manifest["files"].items():
            if not _allowed(name):
                raise ValueError(f"The backup lists a file {ASSISTANT_NAME} never restores: {name}")
            if _sha(bundle.read("data/" + name)) != meta["sha256"]:
                raise ValueError(f"{name} in the backup is damaged or was changed")
    return manifest


def restore(source, consent):
    """Restore a checked backup. `consent` must be True. The current data is backed up first; returns that path."""
    if consent is not True:
        raise PermissionError("Not restored: the user didn't approve it")
    manifest = inspect(source)
    safety = backup(label="before-restore", with_recordings=True)
    root = state.ROOT
    with zipfile.ZipFile(source) as bundle:
        for name in manifest["files"]:
            destination = root / Path(*PurePosixPath(name).parts)
            destination.parent.mkdir(parents=True, exist_ok=True)
            temp = destination.with_name(destination.name + ".restoring")
            temp.write_bytes(bundle.read("data/" + name))
            for suffix in ("-journal", "-wal", "-shm"):  # an old database's side files would not match the new one
                Path(str(destination) + suffix).unlink(missing_ok=True)
            os.replace(temp, destination)
    from . import storage

    storage._ready.clear()
    state.audit("maintenance", "restore", {"from": Path(source).name, "files": len(manifest["files"]),
                                           "safety_backup": safety.name})
    return safety


# ---------- updates and rollback (the install is a git checkout of main) ----------

def _git(*args, check=True):
    result = subprocess.run(["git", *args], cwd=PROJECT, capture_output=True, text=True, timeout=120,
                            creationflags=CREATE_NO_WINDOW)
    if check and result.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)}: {result.stderr.strip()[:300]}")
    return result.stdout.strip()


def _code_version():
    try:
        return _git("rev-parse", "--short", "HEAD")
    except (OSError, RuntimeError, subprocess.SubprocessError):
        return "unknown"


def _history_path():
    return state.ROOT / "update-history.json"


def history():
    try:
        return json.loads(_history_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []


def pending_update():
    """What an update would bring: {"current", "target", "commits": [...]}. Fetches from origin; changes nothing."""
    if _git("status", "--porcelain"):
        raise RuntimeError(f"The {ASSISTANT_NAME} folder has local changes; update would overwrite nothing, so it stops here")
    branch = _git("rev-parse", "--abbrev-ref", "HEAD")
    if branch != "main":
        raise RuntimeError(f"The live install should be on main, not {branch}")
    _git("fetch", "--quiet", "origin", "main")
    commits = _git("log", "--oneline", "HEAD..origin/main").splitlines()
    return {"current": _git("rev-parse", "HEAD"), "target": _git("rev-parse", "origin/main"), "commits": commits}


def verify_install():
    """Quick checks after an update: everything compiles, the security rules hold, the core imports."""
    python = sys.executable
    checks = [[python, "-m", "compileall", "-q", str(PROJECT)],
              [python, str(PROJECT / "scripts" / "security_check.py"), "--static"],
              [python, "-c", "import assistant, voice_call_server"]]
    for command in checks:
        result = subprocess.run(command, cwd=PROJECT, capture_output=True, text=True, timeout=600,
                                creationflags=CREATE_NO_WINDOW)
        if result.returncode != 0:
            return False, f"{Path(command[1]).name if len(command) > 1 else command[0]}: " \
                          f"{(result.stdout + result.stderr).strip()[-400:]}"
    return True, "ok"


def _record(entry):
    data = history()[-20:] + [entry]
    state.atomic_write(_history_path(), json.dumps(data, indent=2))


def update(consent):
    """Fast-forward to origin/main after a data backup; verify; on failure go straight back. `consent` must be True."""
    if consent is not True:
        raise PermissionError("Not updated: the user didn't approve it")
    plan = pending_update()
    if not plan["commits"]:
        return {"updated": False, "why": "already up to date"}
    safety = backup(label="before-update")
    _git("merge", "--ff-only", plan["target"])
    ok, detail = verify_install()
    entry = {"time": datetime.now(state.IST).isoformat(timespec="seconds"), "from": plan["current"],
             "to": plan["target"], "backup": safety.name, "verified": ok}
    if not ok:
        _git("reset", "--hard", plan["current"])  # the tree was clean before the update, so nothing else is lost
        entry["rolled_back"] = detail
    _record(entry)
    state.audit("maintenance", "update", {k: v for k, v in entry.items() if k != "rolled_back"})
    return {"updated": ok, "from": plan["current"][:9], "to": plan["target"][:9], "backup": str(safety),
            **({} if ok else {"why": f"checks failed, so {ASSISTANT_NAME} went back: " + detail})}


def rollback(consent, restore_data=True):
    """Back to the version before the last update, and (by default) the data from just before it."""
    if consent is not True:
        raise PermissionError("Not rolled back: the user didn't approve it")
    done = [entry for entry in history() if entry.get("verified") and not entry.get("undone")]
    if not done:
        raise LookupError("There's no update to roll back")
    last = done[-1]
    if _git("status", "--porcelain"):
        raise RuntimeError(f"The {ASSISTANT_NAME} folder has local changes; roll back by hand")
    if _git("rev-parse", "HEAD") != last["to"]:
        raise RuntimeError(f"{ASSISTANT_NAME} has changed since that update; roll back by hand")
    _git("reset", "--hard", last["from"])
    safety = None
    backup_file = backups_folder() / last["backup"]
    if restore_data and backup_file.is_file():
        safety = restore(backup_file, True)
    entries = history()
    for entry in entries:
        if entry == last:
            entry["undone"] = datetime.now(state.IST).isoformat(timespec="seconds")
    state.atomic_write(_history_path(), json.dumps(entries, indent=2))
    state.audit("maintenance", "rollback", {"to": last["from"][:9], "data_restored": bool(safety)})
    return {"version": last["from"][:9], "data_restored_from": last["backup"] if safety else None}


# ---------- uninstall helpers (scripts/uninstall.ps1 calls these; by default they only report) ----------

def claude_settings_path():
    return Path.home() / ".claude" / "settings.json"


def remove_claude_hooks(apply=False, path=None):
    """Jarvis's hook entries in Claude Code's settings (commands running claude_code_hook.py). Returns how many;
    with apply=True removes them, keeping every other setting and hook, after saving a copy of the file."""
    path = Path(path) if path else claude_settings_path()
    if not path.is_file():
        return 0
    settings = json.loads(path.read_text(encoding="utf-8"))
    removed = 0
    hooks = settings.get("hooks") or {}
    for event, groups in list(hooks.items()):
        kept_groups = []
        for group in groups or []:
            entries = group.get("hooks") or []
            kept = [entry for entry in entries if "claude_code_hook.py" not in str(entry.get("command", ""))]
            removed += len(entries) - len(kept)
            if kept:
                kept_groups.append({**group, "hooks": kept})
        if kept_groups:
            hooks[event] = kept_groups
        else:
            hooks.pop(event)
    if apply and removed:
        shutil.copyfile(path, path.with_name(path.name + ".before-jarvis-uninstall"))
        if hooks:
            settings["hooks"] = hooks
        else:
            settings.pop("hooks", None)
        state.atomic_write(path, json.dumps(settings, indent=2))
    return removed


def remove_credentials(apply=False):
    """Jarvis's API keys in Windows Credential Manager (names only are returned, never values)."""
    import win32cred

    from .secret_store import LEGACY_PREFIX, PREFIX

    targets = []   # the current and the pre-rename prefix, each target once
    for prefix in (PREFIX, LEGACY_PREFIX):
        try:
            found = win32cred.CredEnumerate(prefix + "*", 0) or []
        except Exception:  # noqa: BLE001 - pywintypes.error when there are none
            found = []
        targets += [credential["TargetName"] for credential in found if credential["TargetName"] not in targets]
    if apply:
        for target in targets:
            win32cred.CredDelete(target, win32cred.CRED_TYPE_GENERIC)
    names = []
    for target in targets:
        short = target[len(PREFIX):] if target.startswith(PREFIX) else target[len(LEGACY_PREFIX):]
        if short not in names:
            names.append(short)
    return names


def backups():
    folder = backups_folder()
    return sorted((p.name for p in folder.glob("jarvis-backup-*.zip")), reverse=True) if folder.is_dir() else []


def prune(keep=10):
    """Keep the newest `keep` automatic backups (manual ones are never removed)."""
    automatic = [p for p in sorted(backups_folder().glob("jarvis-backup-*-before-*.zip"))]
    for old in automatic[:-keep] if len(automatic) > keep else []:
        old.unlink(missing_ok=True)
