"""What Iris does on a Mac through Apple's own command line tools: open things, notifications, volume, clipboard, app list,
Tailscale. Standard library only.

Every command is a fixed path and argument list, never a shell string, with a time limit. Text that comes from a person or the
model is only ever an argument or standard input, never part of an AppleScript or JavaScript program, so nothing in it can be
run. Clipboard contents are never logged. Evidence so far: unit tests with fakes on Windows; nothing here has run on a real Mac.
"""
import json
import os
from pathlib import Path
import shutil
import subprocess

from .winapi import NotAvailableHere

TIMEOUT = 10
CLIP_CHARS = 20_000
OPEN, OSASCRIPT, TRASH = "/usr/bin/open", "/usr/bin/osascript", "/usr/bin/trash"
PBCOPY, PBPASTE, SYSCTL = "/usr/bin/pbcopy", "/usr/bin/pbpaste", "/usr/sbin/sysctl"
VOLUME_STEP = 6


def _run(argv, data=None, env=None, run=subprocess.run):
    """Run a fixed tool. OSError when it is missing, too slow or says no (its own words, shortened)."""
    try:
        result = run(argv, **({"input": data} if data is not None else {"stdin": subprocess.DEVNULL}), capture_output=True,
                     timeout=TIMEOUT, check=False, env=None if env is None else {**os.environ, **env},
                     creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except FileNotFoundError:
        raise NotAvailableHere(f"{argv[0]} is not on this Mac") from None
    except subprocess.TimeoutExpired:
        raise OSError(f"{Path(argv[0]).name} did not answer within {TIMEOUT} seconds") from None
    if result.returncode:
        why = (result.stderr or b"").decode("utf-8", errors="replace").strip()[:200]
        raise OSError(f"{Path(argv[0]).name} failed: {why or f'exit {result.returncode}'}")
    return result.stdout or b""


def _script(source, *args, language=(), run=subprocess.run):
    """Run a fixed script read from standard input ("-"). `args` reach its run handler as plain text."""
    return _run([OSASCRIPT, *language, "-", *args], data=source.encode("utf-8"), run=run)


# ------------------------------------------------------------------------------------------------ opening things

def open_link(url, run=subprocess.run):
    """Open an already checked link with the app that handles it."""
    scheme = url.partition(":")[0].casefold()
    if scheme not in ("https", "http", "mailto"):
        raise ValueError("Only web and email links can be opened.")
    _run([OPEN, url], run=run)


def open_path(path, run=subprocess.run):
    """Open a document with its default app, or a folder in Finder. `open` starts an app when it is given an app's folder
    (Something.app), and other bundles open in their own app, so a folder that could be one is only shown in Finder."""
    path = Path(path)
    if not path.is_absolute():
        raise ValueError("Use a full path.")
    bundle = path.is_dir() and (bool(path.suffix) or (path / "Contents").exists())
    _run([OPEN, *(["-R"] if bundle else []), str(path)], run=run)


def app_folders(home=None):
    return [Path("/Applications"), Path("/Applications/Utilities"), Path("/System/Applications"),
            Path("/System/Applications/Utilities"), (home or Path.home()) / "Applications"]


def installed_apps(folders=None):
    """[{"Name", "AppID"}], the shape tools_desktop.start_apps() has on Windows. AppID is the app's folder."""
    found = {"finder": {"Name": "Finder", "AppID": "/System/Library/CoreServices/Finder.app"}}
    for folder in folders if folders is not None else app_folders():
        try:
            entries = sorted(folder.iterdir())
        except OSError:
            continue
        for entry in entries:
            if entry.suffix.casefold() == ".app" and entry.is_dir():
                found.setdefault(entry.stem.casefold(), {"Name": entry.stem, "AppID": str(entry)})
    return list(found.values())


def open_app(app, run=subprocess.run):
    """Start (or bring forward) an app from installed_apps()."""
    _run([OPEN, "-a", app["AppID"]], run=run)
    return {"ok": True, "app": app["Name"], "note": "macOS accepted the request. Whether a window opened was not checked."}


def move_to_trash(path, run=subprocess.run, exists=os.path.isfile):
    """Move to the Trash with Apple's own tool (it comes with newer versions of macOS). Never a permanent delete."""
    if not exists(TRASH):
        raise NotAvailableHere("Moving to the Trash needs a newer macOS (it has the trash command); nothing was deleted")
    _run([TRASH, str(path)], run=run)


# ------------------------------------------------------------------------------------------------ notifications and sound

NOTIFY = """on run argv
    display notification (item 2 of argv) with title (item 1 of argv)
end run
"""


def notify(title, message, run=subprocess.run):
    """Show a notification. True when macOS accepted it; never raises (the reminder itself is already saved and sent)."""
    try:
        _script(NOTIFY, str(title)[:80], str(message)[:300], run=run)
        return True
    except (OSError, ValueError, subprocess.SubprocessError):
        return False


_VOLUME = {
    "volume_up": f"set volume output volume ((output volume of (get volume settings)) + {VOLUME_STEP})",
    "volume_down": f"set volume output volume ((output volume of (get volume settings)) - {VOLUME_STEP})",
    "mute": "set volume output muted (not (output muted of (get volume settings)))",
}


def press_media(key, times=1, run=subprocess.run):
    if key not in _VOLUME:
        raise NotAvailableHere("Play, pause and track keys are not available on macOS yet; volume and mute are")
    times = max(1, min(int(times), 20))
    for _ in range(times):
        _script(_VOLUME[key], run=run)
    return {"ok": True, "pressed": key, "times": times}


# ------------------------------------------------------------------------------------------------ clipboard

CLIP_TYPES = """ObjC.import('AppKit');
JSON.stringify(ObjC.deepUnwrap($.NSPasteboard.generalPasteboard.types) || []);
"""
# Password managers mark what they copy with these (http://nspasteboard.org).
PRIVATE_TYPES = {"org.nspasteboard.concealedtype", "org.nspasteboard.transienttype", "com.agilebits.onepassword"}
_UTF8 = {"LC_CTYPE": "UTF-8"}   # pbcopy and pbpaste read it; a program started by launchd has no language set


def clipboard_read(run=subprocess.run):
    """{"text"} / {"held": why} / {"empty": True}. When the marks can't be read, the text is held: it could be a password."""
    try:
        types = {str(name).casefold() for name in json.loads(_script(CLIP_TYPES, language=("-l", "JavaScript"), run=run))}
    except (ValueError, TypeError):
        return {"held": "macOS did not say whether it is private"}
    if types & PRIVATE_TYPES:
        return {"held": "a password manager marked it private"}
    if "public.file-url" in types:
        return {"held": "copied files are not sent"}
    text = _run([PBPASTE], env=_UTF8, run=run).decode("utf-8", errors="replace")
    if not text.strip():
        return {"empty": True}
    if len(text) > CLIP_CHARS:
        return {"held": f"longer than {CLIP_CHARS} characters"}
    return {"text": text}


def clipboard_write(text, run=subprocess.run):
    _run([PBCOPY], data=str(text or "")[:CLIP_CHARS].encode("utf-8"), env=_UTF8, run=run)


# ------------------------------------------------------------------------------------------------ battery

def on_ac_power():
    """1 plugged in, 0 on battery, None when unknown or there is no battery (a desktop Mac)."""
    import psutil

    battery = psutil.sensors_battery()
    return None if battery is None or battery.power_plugged is None else int(bool(battery.power_plugged))


def chip(run=subprocess.run):
    """"Apple M2", or None."""
    return _run([SYSCTL, "-n", "machdep.cpu.brand_string"], run=run).decode("utf-8", errors="replace").strip() or None


# ------------------------------------------------------------------------------------------------ programs from elsewhere

TAILSCALE_APP = "/Applications/Tailscale.app/Contents/MacOS/Tailscale"
TAILSCALE_PLACES = ("/usr/local/bin/tailscale", "/opt/homebrew/bin/tailscale", TAILSCALE_APP)
OLLAMA_PLACES = ("/Applications/Ollama.app/Contents/Resources/ollama", "/usr/local/bin/ollama", "/opt/homebrew/bin/ollama")


def tailscale(which=shutil.which, exists=os.path.isfile):
    """Tailscale's command line, or None. A server started by launchd has a short PATH, so the usual places are tried too. The
    app's own program is the window and the command line in one: TAILSCALE_BE_CLI makes it the command line."""
    found = which("tailscale") or next((place for place in TAILSCALE_PLACES if exists(place)), None)
    if found:
        os.environ["TAILSCALE_BE_CLI"] = "1"
    return found


def ollama(exists=os.path.isfile):
    return next((place for place in OLLAMA_PLACES if exists(place)), None)


def open_tailscale(run=subprocess.run):
    """Start the Tailscale app: its command line only answers while the app runs. Best effort."""
    try:
        _run([OPEN, "-a", "Tailscale"], run=run)
    except (OSError, subprocess.SubprocessError):
        pass
