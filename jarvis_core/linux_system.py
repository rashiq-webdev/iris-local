"""Linux system controls, clipboard and the file-sharing root check (experimental, flag `linux_input`, default off).

Everything here runs a fixed argv list (never a shell string), with a timeout, and only when the tool exists. A missing
tool is a clear NotAvailableHere message, never a guess. Clipboard contents are never logged. File sharing is NOT enabled
by this module: `check_linux_share_root` is a tested pure function for the gate that stays closed (docs/linux/UPDATES.md,
docs/linux/CONNECT_LINUX_AUDIT.md). Evidence: unit tests with fakes; real tool resolution in WSL (tools absent).
"""
import os
import shutil
import subprocess
import threading
from pathlib import Path, PurePosixPath

from .winapi import NotAvailableHere

FLAG = "linux_input"
TIMEOUT = 5
STEP_PERCENT = 5
CLIP_CHARS = 20_000
CLIP_BYTES = CLIP_CHARS * 4 + 16
PRIVATE_HINT = "x-kde-passwordManagerHint"
MEDIA_PLAYERCTL = {"play_pause": "play-pause", "next_track": "next", "previous_track": "previous", "stop_media": "stop"}
VOLUME_KEYS = ("volume_up", "volume_down", "mute")


def flag_on():
    try:
        from . import state
        return bool(state.load_settings().get(FLAG))
    except Exception:  # noqa: BLE001 - unreadable settings: off
        return False


def require_flag(what="system controls", flag_on=flag_on):
    if not flag_on():
        raise NotAvailableHere(f"Linux {what} is turned off (experimental flag {FLAG})")


def _run(argv, which=shutil.which, run=subprocess.run, input_bytes=None):
    """Run argv[0] (resolved with `which`, must exist) with a timeout. Returns the CompletedProcess (bytes)."""
    exe = which(argv[0])
    if not exe:
        raise NotAvailableHere(f"{argv[0]} is not installed")
    try:
        return run([exe, *argv[1:]], input=input_bytes, capture_output=True, timeout=TIMEOUT, check=False, shell=False)
    except subprocess.TimeoutExpired:
        raise OSError(f"{argv[0]} did not answer within {TIMEOUT} seconds") from None


def _must(argv, **kw):
    result = _run(argv, **kw)
    if result.returncode:
        raise OSError(f"{argv[0]} failed (exit {result.returncode})")
    return result


def open_link(url, which=shutil.which, popen=subprocess.Popen):
    """Open an already checked link in the app chosen for it (xdg-open). Some browsers keep xdg-open waiting until they
    are closed, so no answer within a few seconds means it opened; only a quick failure is an error."""
    if url.partition(":")[0].casefold() not in ("https", "http", "mailto"):
        raise ValueError("Only web and email links can be opened.")
    exe = which("xdg-open")
    if not exe:
        raise NotAvailableHere("Links can't be opened: xdg-open (package xdg-utils) is not installed")
    opened = popen([exe, url], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    try:
        code = opened.wait(timeout=3)
    except subprocess.TimeoutExpired:
        return
    if code:
        raise OSError("This PC has no app set up to open that link.")


# ------------------------------------------------------------------------------------------------ system controls

def volume_argv(key, which=shutil.which):
    """The argv list for volume_up / volume_down / mute with wpctl (PipeWire) or else pactl (PulseAudio)."""
    if key not in VOLUME_KEYS:
        raise ValueError(f"Not a volume key: {key}")
    if which("wpctl"):
        sink = "@DEFAULT_AUDIO_SINK@"
        return {"volume_up": ["wpctl", "set-volume", "-l", "1.0", sink, f"{STEP_PERCENT}%+"],
                "volume_down": ["wpctl", "set-volume", sink, f"{STEP_PERCENT}%-"],
                "mute": ["wpctl", "set-mute", sink, "toggle"]}[key]
    if which("pactl"):
        sink = "@DEFAULT_SINK@"
        return {"volume_up": ["pactl", "set-sink-volume", sink, f"+{STEP_PERCENT}%"],
                "volume_down": ["pactl", "set-sink-volume", sink, f"-{STEP_PERCENT}%"],
                "mute": ["pactl", "set-sink-mute", sink, "toggle"]}[key]
    raise NotAvailableHere("Volume control needs wpctl (PipeWire) or pactl (PulseAudio); neither is installed")


def media_argv(key, which=shutil.which):
    if key in VOLUME_KEYS:
        return volume_argv(key, which)
    if key in MEDIA_PLAYERCTL:
        if not which("playerctl"):
            raise NotAvailableHere("Media keys need playerctl; it is not installed")
        return ["playerctl", MEDIA_PLAYERCTL[key]]
    raise ValueError(f"Unknown media key: {key}")


def press_media(key, times=1, **kw):
    argv = media_argv(key, kw.get("which", shutil.which))
    times = max(1, min(int(times), 20))
    for _ in range(times):
        _must(argv, **kw)
    return {"ok": True, "pressed": key, "times": times}


def lock(**kw):
    _must(["loginctl", "lock-session"], **kw)
    return {"ok": True, "locked": True}


_POWER = {"shutdown": ["systemctl", "poweroff"], "restart": ["systemctl", "reboot"], "suspend": ["systemctl", "suspend"]}
_pending = {"timer": None}
_power_lock = threading.Lock()


def power(action, delay_seconds=60, **kw):
    """Schedule shutdown / restart / suspend after a delay (an in-process timer: cancel_power stops it; a server restart
    drops it). Only reachable through the consequential-tier tool, which asks the owner first."""
    if action not in _POWER:
        raise ValueError(f"Unknown power action: {action}")
    delay = max(0, min(int(delay_seconds), 3600))
    argv = _POWER[action]
    if not kw.get("which", shutil.which)(argv[0]):
        raise NotAvailableHere("systemctl is not installed")

    def fire():
        with _power_lock:
            _pending["timer"] = None
        _run(argv, **kw)

    with _power_lock:
        if _pending["timer"] is not None:
            _pending["timer"].cancel()
        timer = threading.Timer(delay, fire)
        timer.daemon = True
        _pending["timer"] = timer
        timer.start()
    return {"ok": True, "scheduled": action, "in_seconds": delay, "cancel_with": "cancel_shutdown"}


def cancel_power():
    with _power_lock:
        timer, _pending["timer"] = _pending["timer"], None
    if timer is None:
        return {"ok": False, "detail": "nothing was scheduled"}
    timer.cancel()
    return {"ok": True, "detail": "cancelled"}


def disk_space(path=None):
    target = Path(path) if path else Path.home()
    usage = shutil.disk_usage(target)
    return {"drive": str(target), "total_gib": round(usage.total / 2**30, 2), "free_gib": round(usage.free / 2**30, 2)}


# ------------------------------------------------------------------------------------------------ clipboard

def clipboard_backend(env=None, which=shutil.which):
    """("wayland"|"x11", tool-name) or NotAvailableHere. Wayland needs WAYLAND_DISPLAY and wl-clipboard; X11 needs DISPLAY
    and xclip or xsel. No display variable or no tool: fail closed."""
    env = os.environ if env is None else env
    if env.get("WAYLAND_DISPLAY"):
        if which("wl-paste") and which("wl-copy"):
            return "wayland", "wl-clipboard"
        raise NotAvailableHere("Clipboard needs wl-clipboard (wl-paste, wl-copy) on Wayland; it is not installed")
    if env.get("DISPLAY"):
        for tool in ("xclip", "xsel"):
            if which(tool):
                return "x11", tool
        raise NotAvailableHere("Clipboard needs xclip or xsel on X11; neither is installed")
    raise NotAvailableHere("Clipboard needs a desktop session (no WAYLAND_DISPLAY or DISPLAY is set)")


def _read_argv(kind, tool):
    if kind == "wayland":
        return ["wl-paste", "--no-newline", "--type", "text/plain"], ["wl-paste", "--list-types"]
    if tool == "xclip":
        return ["xclip", "-selection", "clipboard", "-out", "-target", "UTF8_STRING"], \
            ["xclip", "-selection", "clipboard", "-out", "-target", "TARGETS"]
    return ["xsel", "--clipboard", "--output"], None


def clipboard_read(env=None, **kw):
    """{"text"} / {"held": why} / {"empty": True}. Text is cut off never: over CLIP_CHARS it is held. Not logged."""
    kind, tool = clipboard_backend(env, kw.get("which", shutil.which))
    read, types = _read_argv(kind, tool)
    if types:
        listed = _run(types, **kw)
        if listed.returncode == 0 and PRIVATE_HINT.lower().encode() in (listed.stdout or b"").lower():
            return {"held": "a password manager marked it private"}
    result = _run(read, **kw)
    if result.returncode:
        return {"empty": True}  # no text on the clipboard (wl-paste and xclip exit non-zero then)
    data = result.stdout or b""
    if len(data) > CLIP_BYTES:
        return {"held": f"longer than {CLIP_CHARS} characters"}
    text = data.decode("utf-8", errors="replace")
    if not text.strip():
        return {"empty": True}
    if len(text) > CLIP_CHARS:
        return {"held": f"longer than {CLIP_CHARS} characters"}
    return {"text": text}


def clipboard_write(text, env=None, **kw):
    kind, tool = clipboard_backend(env, kw.get("which", shutil.which))
    text = str(text or "")[:CLIP_CHARS]
    if kind == "wayland":
        argv = ["wl-copy", "--type", "text/plain"]
    elif tool == "xclip":
        argv = ["xclip", "-selection", "clipboard", "-in"]
    else:
        argv = ["xsel", "--clipboard", "--input"]
    _must(argv, input_bytes=text.encode("utf-8"), **kw)
    return {"ok": True}


# ------------------------------------------------------------------------------------------------ file sharing root

DENY_OUTSIDE_HOME = ("/etc", "/proc", "/sys", "/dev", "/run", "/boot", "/root", "/var", "/usr", "/bin", "/sbin", "/lib",
                     "/lib32", "/lib64", "/libx32", "/mnt/c", "/mnt/d", "/home")


def _inside(path, folder):
    return path == folder or folder in path.parents


def check_linux_share_root(path, home, protected=(), extra_roots=(), xdg_dirs=(), realpath=os.path.realpath,
                           islink=os.path.islink, isdir=os.path.isdir):
    """The canonical folder the owner may share, or ValueError / PermissionError with the reason. Pure apart from the
    three injected filesystem probes. connect_files.check_share_root uses it on Linux.

    Rules: absolute path with no `..`; no symlink on any component; realpath equals the spelled path; inside $HOME or an
    owner-confirmed root in `extra_roots`; not $HOME itself; no dot-folder component under the root (.ssh, .gnupg, .config,
    .mozilla ...); not inside any `protected` folder (the Iris data and config folders), not snap/flatpak app data; never a
    system folder or another user's home or a WSL Windows drive. `xdg_dirs` are the known XDG folders: they are allowed
    even when `extra_roots` is empty (they are under $HOME anyway). Callers must still open with O_NOFOLLOW on every access.
    """
    raw = str(path or "").strip()
    if not raw or "\x00" in raw:
        raise ValueError("Choose a folder on this PC.")
    if not raw.startswith("/"):
        raise ValueError("The folder must be an absolute path.")
    if ".." in PurePosixPath(raw).parts:
        raise PermissionError("Paths with '..' can't be shared.")
    spelled = PurePosixPath(os.path.normpath(raw) if os.sep == "/" else raw)
    home_p = PurePosixPath(str(home))
    for depth in range(1, len(spelled.parts) + 1):
        prefix = str(PurePosixPath(*spelled.parts[:depth]))
        if islink(prefix):
            raise PermissionError("Links can't be shared (a symlink is on the path).")
    resolved = PurePosixPath(str(realpath(raw)))
    if resolved != spelled:
        raise PermissionError("That path resolves somewhere else (link or mount trick), so it can't be shared.")
    if not isdir(raw):
        raise ValueError("That folder doesn't exist.")
    roots = [home_p] + [PurePosixPath(str(r)) for r in extra_roots]
    base = next((r for r in roots if _inside(resolved, r)), None)
    if base is None:
        raise PermissionError("Only folders under your home folder (or a folder you confirmed) can be shared.")
    if resolved == home_p:
        raise PermissionError("Your whole home folder can't be shared; choose a folder inside it.")
    for deny in DENY_OUTSIDE_HOME:
        if _inside(resolved, PurePosixPath(deny)) and not _inside(resolved, home_p):
            raise PermissionError("System folders and other users' folders can't be shared.")
    for guarded in protected:
        if _inside(resolved, PurePosixPath(str(guarded))) or _inside(PurePosixPath(str(guarded)), resolved):
            raise PermissionError("That folder is, or contains, Iris's own files, so it can't be shared.")
    relative = resolved.relative_to(base).parts
    if any(part.startswith(".") for part in relative):
        raise PermissionError("Hidden folders (starting with a dot) hold keys and settings and can't be shared.")
    if relative and relative[0] in ("snap", "Trash"):
        raise PermissionError("App data and the Trash can't be shared.")
    return Path(str(resolved))
