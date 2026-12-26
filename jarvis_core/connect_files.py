"""Shared folders and transfers for Jarvis Connect (C5).

Only folders the owner shares at the PC are reachable, each read-only or writable. Every path is resolved inside its
share and checked on every access:
- no `..`, drive letters, alternate data streams or device names;
- no junctions or symbolic links anywhere on the way (OneDrive's cloud placeholders are allowed: they are files);
- nothing inside Jarvis's own program, data or PowerShell-profile folders (tools_files.protected_dirs plus
  state.ROOT);
- nothing private on the PC, on every access (_private): Windows, program folders, ProgramData, AppData, other
  Windows accounts, dot-files and dot-folders (.ssh, .codex, .claude, .env...), $-folders, page/hibernation files, and
  known key folders. So whole drives and the user folder may be shared (owner, 2026-12-02: "give access to all
  folders"); the fence travels with every path instead of being checked only when a folder is shared. It can never be
  complete: a secret saved in an ordinary folder is reachable like any other file there.
- a share can't be one of those folders or inside one.

On Linux the fence is the other way round, because no list of system folders would be complete: only folders inside the owner's
home folder can be shared (linux_system.check_linux_share_root: not the home folder itself, no links, nothing outside), and on
every access never dot-files or snap's app data, and only ordinary files and folders (a pipe or device would hang the reader).
Deleting is not available there yet.

On macOS sharing is off: the Linux rules would let ~/Library through (Keychains, browser profiles, Messages), whose name has no
dot, and the disk there does not tell "library" from "Library".

Uploads arrive in chunks (resumable by offset), are staged next to their destination (finishing is a rename on the
same drive), are checked against the declared size and SHA-256, and never create program files. Deleting moves to
the Recycle Bin, only on fixed drives. Transfers are client-driven HTTP (resumable by offset/Range), not task-engine
tasks; a history of the last transfers is kept.
"""
import ctypes
import hashlib
import json
import os
import sys
from pathlib import Path, PureWindowsPath
import re
import secrets
import shutil
import stat
import threading
import time

from . import state, tools_files
from .branding import ASSISTANT_NAME
from .winapi import system_name

SETTING = "connect_shared_folders"
UPLOADS = state.ROOT / "connect" / "uploads"
HISTORY = state.ROOT / "connect" / "transfers.json"
CHUNK_MAX = 8 * 1024 * 1024
UPLOAD_MAX = 20 * 1024 ** 3
UNFINISHED_PER_DEVICE = 3
STALE_SECONDS = 24 * 3600
LIST_LIMIT = 2000
SEARCH_LIMIT = 200
PREVIEW_TEXT = 32_000
IMAGE_TYPES = {".jpg", ".jpeg", ".png", ".gif", ".bmp", ".webp"}
RESERVED = {"con", "prn", "aux", "nul", "conin$", "conout$", "clock$", *(f"com{i}" for i in range(10)),
            *(f"lpt{i}" for i in range(10)), *(f"{kind}{digit}" for kind in ("com", "lpt") for digit in "¹²³")}


def _reserved(name):
    """A Windows device name, however it is spelled: Windows drops trailing spaces and dots and ignores the extension, so
    "NUL ", "nul.txt" and "NUL .txt" all open the NUL device (phase 6 review)."""
    return str(name).casefold().split(".")[0].rstrip(" ") in RESERVED
_lock = threading.Lock()
_hash_cache = {}

IO_REPARSE_TAG_MOUNT_POINT = 0xA0000003
IO_REPARSE_TAG_SYMLINK = 0xA000000C


def _cloud_tag(tag):
    return (tag & 0xFFFF0FFF) == 0x9000001A  # OneDrive / cloud files placeholders (IO_REPARSE_TAG_CLOUD_*)


def _refuse_on_macos():
    if sys.platform == "darwin":
        raise PermissionError("Sharing files with a phone is not available on macOS yet.")


def is_link(path):
    """A junction, symbolic link or other redirecting reparse point (cloud placeholders are not)."""
    try:
        info = os.lstat(path)
    except FileNotFoundError:
        return False
    if stat.S_ISLNK(info.st_mode):
        return True
    if getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
        return not _cloud_tag(getattr(info, "st_reparse_tag", 0))
    return False


def canon(path):
    """The real, long form of a path (8.3 short names like ALEX_~1 expanded, case as on disk), so containment
    checks can't be sidestepped by spelling the same folder differently."""
    return Path(os.path.realpath(os.path.abspath(path)))


def _guarded():
    """Folders nothing here may touch: Jarvis's program/data folders and the PowerShell profiles."""
    return [canon(p) for p in (*tools_files.protected_dirs(), state.ROOT)]


def _system():
    if sys.platform != "win32":
        return []            # everything outside the open places is refused: _linux_private
    windir = Path(os.environ.get("WINDIR", r"C:\Windows"))
    found = [windir]
    for name in ("ProgramFiles", "ProgramFiles(x86)", "ProgramData"):
        if os.environ.get(name):
            found.append(Path(os.environ[name]))
    return [canon(p) for p in found]


# Names private wherever they are (any part of the path).
PRIVATE_NAMES = {"$recycle.bin", "system volume information", "recovery", "config.msi", "pagefile.sys",
                 "hiberfil.sys", "swapfile.sys", "dumpstack.log", "dumpstack.log.tmp", "desktop.ini"}
SEARCH_SECONDS = 10


def _private_places():
    """Folders holding secrets as files on this PC: AppData (browsers, CLI tokens, Jarvis's data), the other Windows
    accounts, a "keys" folder, the Android signing key folder, and the owner's own list (setting
    connect_private_folders: kept in the local settings, so no personal folder names are in the code)."""
    home = Path(os.environ.get("USERPROFILE") or Path.home())
    places = [home / "AppData", home / "keys"]
    for extra in state.load_settings().get("connect_private_folders") or []:
        if isinstance(extra, str) and extra.strip():
            places.append(Path(os.path.expandvars(extra.strip())))
    try:
        places.append(Path(tools_files.known_folder("documents")) / "Jarvis signing")
    except (OSError, ValueError):
        pass
    try:
        places += [p for p in home.parent.iterdir() if p.name.casefold() not in (home.name.casefold(), "public")]
    except OSError:
        pass
    return [canon(p) for p in places]


def _fence():
    return [*_guarded(), *_system(), *_private_places()]


def _linux_private(path):
    """Outside the owner's home folder, or one of its places that hold secrets without a leading dot."""
    home = canon(Path.home())
    if len(home.parts) < 2 or not _inside(path, home):
        return True
    return any(_inside(path, home / name) for name in ("snap", "keys", "Trash"))    # snap: browser profiles, tokens


def _private(path, fence=None):
    """Is this path private on the PC (never reachable from a device)? `path` is spelled out (canon) first, so short
    names (USER~1, APPDAT~1), case or a trailing dot can't get round it."""
    if sys.platform == "darwin":
        return True      # nothing is reachable until this fence knows macOS (module docstring)
    path = canon(path)
    if sys.platform != "win32" and _linux_private(path):
        return True
    if any(_inside(path, place) for place in (fence if fence is not None else _fence())):
        return True
    return any(part.startswith((".", "$")) or part.casefold() in PRIVATE_NAMES
               for part in PureWindowsPath(str(path)).parts[1:])


def _inside(path, folder):
    sep = os.sep  # "\\" on Windows (unchanged); "/" on Linux, where a hard-coded "\\" never matched and failed open
    path, folder = str(path), str(folder).rstrip("\\/")
    if sys.platform == "win32":
        path, folder = path.casefold(), folder.casefold()
    return path == folder or path.startswith(folder + sep)


def check_share_root(path):
    """The absolute folder the owner wants to share, or ValueError/PermissionError with the reason."""
    _refuse_on_macos()
    raw = str(path or "").strip().strip('"')
    if raw.startswith("known:"):  # Windows' own Downloads, Pictures, Documents, Desktop (wherever OneDrive keeps them)
        name = raw[6:]
        if name not in ("downloads", "pictures", "documents", "desktop", "music", "videos"):
            raise ValueError("Unknown folder.")
        raw = str(tools_files.known_folder(name))
    if not raw or raw.startswith(("\\\\", "//")):
        raise ValueError("Choose a folder on this PC (not a network path).")
    if sys.platform != "win32":
        from . import linux_system

        folder = linux_system.check_linux_share_root(raw, canon(Path.home()), protected=[str(p) for p in _guarded()])
        if _private(folder):
            raise PermissionError("That folder is private on this PC (app data or keys), so it can't be shared.")
        return folder
    folder = Path(os.path.abspath(raw))
    if not folder.is_dir():
        raise ValueError("That folder doesn't exist.")
    if is_link(folder):
        raise PermissionError("Junctions and links can't be shared.")
    folder = canon(folder)
    for guarded in _guarded():
        if _inside(folder, guarded):
            raise PermissionError(f"That folder is inside {ASSISTANT_NAME}'s own files, so it can't be shared.")
    for system in _system():
        if _inside(folder, system):
            raise PermissionError("Windows and program folders can't be shared.")
    if _private(folder):
        raise PermissionError("That folder is private on this PC (app data, keys or system files), so it can't be shared.")
    # A drive or the user folder may be shared: what's private inside stays out of reach (_private on every access).
    return folder


def shares():
    items = state.load_settings().get(SETTING) or []
    return [s for s in items if isinstance(s, dict) and s.get("id") and s.get("path")]


def share(share_id):
    found = next((s for s in shares() if s["id"] == share_id), None)
    if found is None:
        raise LookupError("No such shared folder.")
    return found


def public_shares():
    return [{"id": s["id"], "name": s.get("name") or Path(s["path"]).name, "write": bool(s.get("write")),
             "inbox": bool(s.get("inbox")), "available": Path(s["path"]).is_dir()} for s in shares()]


def owner_shares():
    return [{**s, "available": Path(s["path"]).is_dir()} for s in shares()]


def add_share(path, name="", write=False, inbox=False):
    folder = check_share_root(path)
    with _lock:
        items = shares()
        if any(Path(s["path"]) == folder for s in items):
            raise ValueError("That folder is already shared.")
        entry = {"id": secrets.token_hex(4), "path": str(folder), "name": (str(name).strip() or folder.name)[:60],
                 "write": bool(write), "inbox": bool(inbox)}
        if entry["inbox"]:
            for item in items:
                item["inbox"] = False
        state.save_settings({SETTING: items + [entry]})
    state.audit("connect_files", "shared", {"name": entry["name"], "write": entry["write"]})
    return entry


def update_share(share_id, *, write=None, inbox=None, name=None):
    with _lock:
        items = shares()
        target = next((s for s in items if s["id"] == share_id), None)
        if target is None:
            raise LookupError("No such shared folder.")
        if write is not None:
            target["write"] = bool(write)
        if name is not None and str(name).strip():
            target["name"] = str(name).strip()[:60]
        if inbox is not None:
            for item in items:
                item["inbox"] = False
            target["inbox"] = bool(inbox)
        state.save_settings({SETTING: items})
    state.audit("connect_files", "share_changed", {"name": target["name"], "write": target["write"]})
    return target


def remove_share(share_id):
    with _lock:
        items = shares()
        kept = [s for s in items if s["id"] != share_id]
        if len(kept) == len(items):
            raise LookupError("No such shared folder.")
        state.save_settings({SETTING: kept})
    state.audit("connect_files", "unshared", {"id": share_id})


def _clean_rel(rel):
    raw = str(rel or "").replace("\\", "/")
    if raw.startswith("//"):
        raise ValueError("That path isn't allowed.")  # a network or device path, refused before anything is trimmed
    raw = raw.strip("/")
    if not raw:
        return []
    parts = raw.split("/")
    for part in parts:
        if part in ("", ".", "..") or ":" in part or _reserved(part) or part.endswith((".", " ")):
            raise ValueError("That path isn't allowed.")  # a name ending in a dot or space is spelled differently by Windows
    if PureWindowsPath(raw).drive or raw.startswith("//"):
        raise ValueError("That path isn't allowed.")
    return parts


def open_shared(path):
    """A shared file opened for reading. On Linux the last step cannot be a link put there after the check, a pipe cannot hang the
    reader, and what was opened must be an ordinary file."""
    if sys.platform == "win32":
        return open(path, "rb")  # noqa: SIM115
    descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
    if not stat.S_ISREG(os.fstat(descriptor).st_mode):
        os.close(descriptor)
        raise PermissionError("Only ordinary files can be used.")
    return os.fdopen(descriptor, "rb")


def resolve(share_id, rel="", must_exist=True):
    """(share, absolute path) for a path inside a shared folder, after every check (module docstring)."""
    _refuse_on_macos()
    entry = share(share_id)
    root = canon(entry["path"])
    if not root.is_dir():
        raise FileNotFoundError("That shared folder isn't available right now.")
    current = root
    if is_link(root):
        raise PermissionError("Links and junctions can't be used.")
    for part in _clean_rel(rel):
        current = current / part
        if is_link(current):
            raise PermissionError("Links and junctions can't be used.")
    resolved = canon(current)  # links were refused above, so this only expands short names
    if not _inside(resolved, root):
        raise PermissionError("That path is outside the shared folder.")
    for guarded in _guarded():
        if _inside(resolved, guarded):
            raise PermissionError(f"That holds {ASSISTANT_NAME}'s own files.")
    if _private(resolved):
        raise PermissionError("That's private on this PC (app data, keys or system files).")
    if must_exist and not resolved.exists():
        raise FileNotFoundError("Not found.")
    if resolved.exists() and not (resolved.is_file() or resolved.is_dir()):
        raise PermissionError("Only ordinary files and folders can be used.")     # a pipe, socket or device
    if sys.platform != "win32" and resolved.exists() and os.stat(resolved).st_dev != os.stat(root).st_dev:
        raise PermissionError("Another drive or network folder inside the shared folder can't be used.")
    return entry, resolved


def check_name(name):
    name = str(name or "").strip()
    if not name or len(name) > 200 or re.search(r'[\\/:*?"<>|\x00-\x1f]', name) or name.endswith((".", " ")):
        raise ValueError("That name isn't allowed.")
    if name.startswith("."):
        raise ValueError("Names starting with a dot aren't allowed.")
    if _reserved(name):
        raise ValueError("That name is reserved by Windows.")
    return name


def _entry(item):
    info = item.stat(follow_symlinks=False)
    attrs = getattr(info, "st_file_attributes", 0)
    return {"name": item.name, "dir": item.is_dir(follow_symlinks=False), "size": info.st_size if item.is_file(follow_symlinks=False) else 0,
            "modified": int(info.st_mtime), "hidden": bool(attrs & (stat.FILE_ATTRIBUTE_HIDDEN | stat.FILE_ATTRIBUTE_SYSTEM)),
            "cloud": bool(attrs & (0x400000 | 0x40000 | 0x1000))}  # online-only (downloading fetches it first)


def listing(share_id, rel=""):
    entry, folder = resolve(share_id, rel)
    if not folder.is_dir():
        raise NotADirectoryError("That's a file.")
    items = []
    fence = _fence()
    with os.scandir(folder) as found:
        for item in found:
            if len(items) >= LIST_LIMIT:
                break
            try:
                if is_link(item.path) or item.name.startswith(".jarvis-upload-"):
                    continue  # links and junctions (incl. legacy "Application Data") are skipped, not followed
                if _private(item.path, fence):
                    continue  # Jarvis's own folders and private places inside a share: not shown
                items.append(_entry(item))
            except OSError:
                continue
    items.sort(key=lambda e: (not e["dir"], e["name"].casefold()))
    return {"share": public_shares_by_id(share_id), "path": "/".join(_clean_rel(rel)), "items": items,
            "truncated": len(items) >= LIST_LIMIT}


def public_shares_by_id(share_id):
    return next((s for s in public_shares() if s["id"] == share_id), None)


def search(share_id, rel, query):
    query = str(query or "").strip().casefold()
    if len(query) < 2:
        raise ValueError("Type at least two letters.")
    entry, folder = resolve(share_id, rel)
    root = canon(entry["path"])
    fence = _fence()
    found, seen, stopped = [], 0, False
    deadline = time.monotonic() + SEARCH_SECONDS
    stack = [folder]
    while stack and not stopped:
        try:
            entries = list(os.scandir(stack.pop()))
        except OSError:
            continue
        for item in entries:
            seen += 1
            if seen > 200_000 or time.monotonic() > deadline or len(found) >= SEARCH_LIMIT:
                stopped = True  # a whole drive: stop rather than keep the phone waiting
                break
            try:
                if is_link(item.path) or _private(item.path, fence):
                    continue  # never walk into private places
                if item.is_dir(follow_symlinks=False):
                    if item.name not in {"node_modules", "__pycache__", "venv"}:
                        stack.append(item.path)
                if query in item.name.casefold():
                    found.append({**_entry(item), "path": canon(item.path).relative_to(root).as_posix()})
            except (OSError, ValueError):
                continue
    return {"items": found, "truncated": stopped}


def preview(share_id, rel):
    """{"kind": "image", "jpeg": bytes} (re-encoded, never the original bytes) or {"kind": "text", "text"} or
    {"kind": "none"}."""
    entry, path = resolve(share_id, rel)
    if not path.is_file():
        raise IsADirectoryError("That's a folder.")
    suffix = path.suffix.casefold()
    if suffix in IMAGE_TYPES:
        from io import BytesIO

        from PIL import Image

        with open_shared(path) as handle, Image.open(handle) as image:
            image.thumbnail((480, 480))
            out = BytesIO()
            image.convert("RGB").save(out, "JPEG", quality=80)
        return {"kind": "image", "jpeg": out.getvalue()}
    if suffix in tools_files.TEXT_EXTENSIONS or suffix in {".log", ".md", ".csv", ".txt"}:
        with open_shared(path) as handle:
            data = handle.read(PREVIEW_TEXT)
        return {"kind": "text", "text": data.decode("utf-8", errors="replace"), "truncated": path.stat().st_size > PREVIEW_TEXT}
    return {"kind": "none"}


def sha256(path):
    info = path.stat()
    key = (str(path), info.st_size, info.st_mtime_ns)
    if key in _hash_cache:
        return _hash_cache[key]
    digest = hashlib.sha256()
    with open_shared(path) as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    value = digest.hexdigest()
    _hash_cache[key] = value
    return value


# ---------------------------------------------------------------- history

def record(kind, share_id, rel, size, device, outcome):
    entry = {"time": time.strftime("%Y-%m-%dT%H:%M:%S"), "kind": kind, "share": share_id, "path": str(rel)[:300],
             "size": int(size or 0), "device": device, "outcome": outcome}
    with _lock:
        try:
            items = json.loads(HISTORY.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            items = []
        items = (items if isinstance(items, list) else [])[-199:] + [entry]
        HISTORY.parent.mkdir(parents=True, exist_ok=True)
        state.atomic_write(HISTORY, json.dumps(items))
    from . import companion_sources

    companion_sources.transfer(kind, size, device, outcome)  # the Companion feed (no-op while it is off)


def history():
    try:
        items = json.loads(HISTORY.read_text(encoding="utf-8"))
        return list(reversed(items)) if isinstance(items, list) else []
    except (OSError, ValueError):
        return []


# ---------------------------------------------------------------- uploads

def _meta_path(upload_id):
    if not re.fullmatch(r"[0-9a-f]{24}", str(upload_id)):
        raise LookupError("No such upload.")
    return UPLOADS / f"{upload_id}.json"


def _load_meta(upload_id):
    try:
        return json.loads(_meta_path(upload_id).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise LookupError("No such upload (it may have expired).") from None


def _hide(path):
    try:
        ctypes.windll.kernel32.SetFileAttributesW(str(path), 0x2)  # FILE_ATTRIBUTE_HIDDEN
    except (AttributeError, OSError):
        pass


def _unhide(path):
    try:
        ctypes.windll.kernel32.SetFileAttributesW(str(path), 0x80)  # FILE_ATTRIBUTE_NORMAL
    except (AttributeError, OSError):
        pass


def clean_stale(now=None):
    now = now or time.time()
    if not UPLOADS.is_dir():
        return
    for meta_file in UPLOADS.glob("*.json"):
        try:
            meta = json.loads(meta_file.read_text(encoding="utf-8"))
            if now - meta.get("created", 0) > STALE_SECONDS:
                Path(meta["part"]).unlink(missing_ok=True)
                meta_file.unlink(missing_ok=True)
        except (OSError, ValueError, KeyError):
            continue


def _drive(folder):
    """Which drive a folder is on: only there is finishing an upload a plain rename."""
    if sys.platform != "win32":
        folder = Path(folder)
        while not folder.exists() and folder != folder.parent:
            folder = folder.parent
        return str(os.stat(folder).st_dev)
    return os.path.splitdrive(str(folder))[0].casefold()


def start_upload(share_id, rel_dir, name, size, digest, device):
    """A new upload into a writable share. Returns {"id", "offset": 0}."""
    clean_stale()
    _no_dot_parts(rel_dir)
    entry, folder = resolve(share_id, rel_dir)
    if not entry.get("write"):
        raise PermissionError("That shared folder is read-only.")
    if not folder.is_dir():
        raise NotADirectoryError("Choose a folder to upload into.")
    name = check_name(name)
    if Path(name).suffix.casefold() in tools_files.EXECUTABLE_EXTENSIONS:
        raise PermissionError("Programs and scripts can't be uploaded to the PC.")
    size = int(size)
    if not 0 <= size <= UPLOAD_MAX:
        raise ValueError("That file is too big.")
    if digest and not re.fullmatch(r"[0-9a-fA-F]{64}", str(digest)):
        raise ValueError("The SHA-256 must be 64 hexadecimal characters.")
    UPLOADS.mkdir(parents=True, exist_ok=True)
    mine = 0
    drive = _drive(canon(folder))
    promised = 0  # bytes the unfinished uploads (any device) still have to write on this drive (phase 6 review #8)
    wanted = {"share": share_id, "dir": "/".join(_clean_rel(rel_dir)), "name": name, "size": size,
              "sha256": (digest or "").lower()}
    for meta_file in UPLOADS.glob("*.json"):
        try:
            meta = json.loads(meta_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        try:
            part_path = Path(meta["part"])
            if _drive(part_path) == drive:
                done = part_path.stat().st_size if part_path.exists() else 0
                promised += max(0, int(meta.get("size", 0)) - done)
        except (KeyError, TypeError, ValueError, OSError):
            pass
        if meta.get("device") != device:
            continue
        if all(meta.get(key) == value for key, value in wanted.items()) and Path(meta["part"]).exists():
            return {"id": meta["id"], "offset": Path(meta["part"]).stat().st_size, "resumed": True}  # a retry
        mine += 1
    if mine >= UNFINISHED_PER_DEVICE:
        raise OSError(f"{UNFINISHED_PER_DEVICE} uploads are already unfinished. Finish or cancel one first.")
    # The free space must cover this upload AND what the other unfinished ones still owe, not just this one on its own: three
    # 20 GiB uploads started one after another each passed a per-upload check against the same free space.
    if shutil.disk_usage(folder).free < size + promised + 200 * 1024 * 1024:
        raise OSError("There isn't enough free space on that drive (counting the uploads already in progress).")
    upload_id = secrets.token_hex(12)
    # Staged where finishing is a rename on the same drive, and outside OneDrive when possible (a growing file in a
    # synced folder would upload again and again): Jarvis's own folder if it is on that drive, else beside the target.
    same_drive = _drive(canon(folder)) == _drive(canon(UPLOADS))
    part = (UPLOADS / f"{upload_id}.part") if same_drive else folder / f".jarvis-upload-{upload_id}.part"
    part.write_bytes(b"")
    if not same_drive:
        _hide(part)
    meta = {"id": upload_id, "device": device, "share": share_id, "dir": "/".join(_clean_rel(rel_dir)), "name": name,
            "size": size, "sha256": (digest or "").lower(), "part": str(part), "created": time.time()}
    state.atomic_write(_meta_path(upload_id), json.dumps(meta))
    return {"id": upload_id, "offset": 0}


def upload_state(upload_id, device):
    meta = _load_meta(upload_id)
    if meta["device"] != device:
        raise PermissionError("That upload belongs to another device.")
    offset = Path(meta["part"]).stat().st_size if Path(meta["part"]).exists() else 0
    return meta, offset


def write_chunk(upload_id, device, offset, data):
    """Append one chunk at `offset` (must be where the upload is). Returns the new offset."""
    meta, current = upload_state(upload_id, device)
    entry, _ = resolve(meta["share"], meta["dir"])  # the share and folder are still allowed
    if not entry.get("write"):
        raise PermissionError("That shared folder is read-only now.")
    if offset != current:
        raise ValueError(f"offset:{current}")
    if len(data) > CHUNK_MAX or current + len(data) > meta["size"]:
        raise ValueError("That chunk doesn't fit the upload.")
    with open(meta["part"], "ab") as handle:
        handle.write(data)
    return current + len(data)


def finish_upload(upload_id, device, conflict="rename"):
    """Check size and SHA-256, then move into place. conflict: rename | replace | skip. Returns the result."""
    meta, current = upload_state(upload_id, device)
    entry, folder = resolve(meta["share"], meta["dir"])
    if not entry.get("write"):
        raise PermissionError("That shared folder is read-only now.")
    part = Path(meta["part"])
    if current != meta["size"]:
        raise ValueError(f"The upload has {current} of {meta['size']} bytes.")
    digest = hashlib.sha256()
    with open(part, "rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    actual = digest.hexdigest()
    if meta["sha256"] and actual != meta["sha256"]:
        cancel_upload(upload_id, device)
        record("upload", meta["share"], f"{meta['dir']}/{meta['name']}", meta["size"], device, "checksum mismatch")
        raise ValueError("The file arrived damaged (SHA-256 mismatch). Send it again.")
    target = folder / meta["name"]
    if target.exists():
        if conflict == "skip":
            cancel_upload(upload_id, device)
            record("upload", meta["share"], f"{meta['dir']}/{meta['name']}", meta["size"], device, "skipped")
            return {"skipped": True, "sha256": actual}
        if conflict != "replace":
            stem, suffix, n = target.stem, target.suffix, 1
            while target.exists():
                target = folder / f"{stem} ({n}){suffix}"
                n += 1
        elif target.is_dir():
            raise IsADirectoryError("A folder has that name.")
    _unhide(part)
    os.replace(part, target)
    _meta_path(upload_id).unlink(missing_ok=True)
    rel = "/".join([*_clean_rel(meta["dir"]), target.name])
    record("upload", meta["share"], rel, meta["size"], device, "done")
    state.audit("connect_files", "uploaded", {"share": meta["share"], "size": meta["size"], "device": device})
    return {"path": rel, "name": target.name, "sha256": actual, "size": meta["size"]}


def cancel_upload(upload_id, device):
    meta, _ = upload_state(upload_id, device)
    Path(meta["part"]).unlink(missing_ok=True)
    _meta_path(upload_id).unlink(missing_ok=True)


# ---------------------------------------------------------------- changes

def _no_dot_parts(rel):
    if any(part.startswith(".") for part in _clean_rel(rel)):
        raise PermissionError("Hidden dot-folders (like .git) are never changed from a device.")


def _writable(share_id, rel, must_exist=True):
    _no_dot_parts(rel)
    entry, path = resolve(share_id, rel, must_exist=must_exist)
    if not entry.get("write"):
        raise PermissionError("That shared folder is read-only.")
    tools_files.check_writable(path)
    return entry, path


def make_folder(share_id, rel_dir, name):
    entry, folder = _writable(share_id, rel_dir)
    target = folder / check_name(name)
    target.mkdir()
    return {"path": "/".join([*_clean_rel(rel_dir), target.name])}


def rename(share_id, rel, new_name):
    entry, path = _writable(share_id, rel)
    if not _clean_rel(rel):
        raise PermissionError("The shared folder itself can't be renamed.")
    tools_files.check_contains_nothing_protected(path)
    target = path.with_name(check_name(new_name))
    if path.is_file():
        tools_files.check_extension_change(path, target)
    if target.exists():
        raise FileExistsError("Something already has that name.")
    path.rename(target)
    return {"path": "/".join([*_clean_rel(rel)[:-1], target.name])}


def _recycle(path):
    class SHFILEOPSTRUCTW(ctypes.Structure):
        _fields_ = [("hwnd", ctypes.c_void_p), ("wFunc", ctypes.c_uint), ("pFrom", ctypes.c_wchar_p),
                    ("pTo", ctypes.c_wchar_p), ("fFlags", ctypes.c_ushort), ("fAnyOperationsAborted", ctypes.c_int),
                    ("hNameMappings", ctypes.c_void_p), ("lpszProgressTitle", ctypes.c_wchar_p)]

    FO_DELETE, FOF_SILENT, FOF_NOCONFIRMATION, FOF_ALLOWUNDO, FOF_NOERRORUI = 3, 0x4, 0x10, 0x40, 0x400
    operation = SHFILEOPSTRUCTW(None, FO_DELETE, str(path) + "\0", None,
                                FOF_SILENT | FOF_NOCONFIRMATION | FOF_ALLOWUNDO | FOF_NOERRORUI, 0, None, None)
    result = ctypes.windll.shell32.SHFileOperationW(ctypes.byref(operation))
    if result or operation.fAnyOperationsAborted:
        raise OSError(f"Windows couldn't move it to the Recycle Bin (code {result}).")


def delete(share_id, rel):
    """Move a file or folder to the Recycle Bin (fixed drives only, so it can be restored)."""
    if sys.platform != "win32":
        raise PermissionError(f"Deleting shared files is not available on {system_name()} yet.")
    entry, path = _writable(share_id, rel)
    if not _clean_rel(rel):
        raise PermissionError("The shared folder itself can't be deleted.")
    tools_files.check_contains_nothing_protected(path)
    drive = os.path.splitdrive(str(path))[0] + "\\"
    if ctypes.windll.kernel32.GetDriveTypeW(drive) != 3:  # DRIVE_FIXED: has a Recycle Bin
        raise PermissionError("Deleting is only allowed on this PC's own drives (where the Recycle Bin can restore it).")
    _recycle(path)
    if path.exists():
        raise OSError("It is still there.")
    state.audit("connect_files", "deleted", {"share": share_id})
    return {"deleted": "/".join(_clean_rel(rel))}
