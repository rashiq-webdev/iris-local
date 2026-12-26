"""Ask the SYSTEM unlock helper (unlock_agent.py, installed by scripts/setup-unlock.ps1) to unlock the PC.

The request is a signed one-time file; the helper types the saved PIN on the lock screen and writes the result.
"""
import hashlib
import hmac
import json
import os
from pathlib import Path
import secrets
import time

from . import state
from .branding import ASSISTANT_NAME

HOME = Path(os.environ.get("ProgramData", r"C:\ProgramData")) / "JarvisUnlock"


def available():
    return (HOME / "key").exists() and (HOME / "requests").is_dir()


SETUP = Path(__file__).resolve().parent.parent / "scripts" / "setup-unlock.ps1"


def can_set_up():
    """The public download leaves the stored-PIN helper out: there the app offers no set-up that could only fail."""
    return SETUP.is_file()


def how_to_set_up():
    """What to do when the helper is missing, stopped or too old, for the phone and the desktop app."""
    if can_set_up():
        return f"On the PC, open {ASSISTANT_NAME}: Settings, General, Lock screen on your phone, and press the unlock button there."
    return f"This version of {ASSISTANT_NAME} doesn't include it. Unlock the PC with its own keyboard."


TASK = "Iris-Unlocker"
_helper = {"at": -1e9, "state": "missing"}


def helper_state(refresh=False):
    """"running", "stopped" (installed, not started) or "missing" (no scheduled task: the helper was never installed, or was lost),
    from the Windows task that starts the SYSTEM helper at boot. Cached for 10 s: the status snapshot asks every few seconds."""
    if not refresh and time.monotonic() - _helper["at"] < 10:
        return _helper["state"]
    import subprocess

    result = "missing"
    try:
        out = subprocess.run(["schtasks.exe", "/query", "/tn", TASK, "/fo", "LIST"], capture_output=True, text=True, timeout=8,
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        if out.returncode == 0:
            result = "running" if "running" in out.stdout.casefold() else "stopped"
        elif "access is denied" in (out.stderr + out.stdout).casefold():
            # A standard user can't read a task owned by SYSTEM, but "denied" proves the task exists (a missing one says "cannot find").
            result = "running"
    except (OSError, subprocess.SubprocessError):
        pass
    _helper.update(at=time.monotonic(), state=result)
    return result


def ready():
    """Files in place AND the helper is actually there to answer (a missing task is what "Unlock PC" silently failed on, 2026-12-09)."""
    return available() and helper_state() != "missing"


def launch_setup():
    """Open the installer with Windows' administrator prompt (scripts/setup-unlock.ps1 elevates itself). First install: it asks for
    the Windows PIN in its own window; once the PIN is saved, -Update only re-registers and restarts the helper (the PIN is kept).
    Returns {"ok", "detail"}. Needs a person at the PC to approve: nothing here can skip that prompt."""
    import subprocess
    import sys

    if not can_set_up():
        return {"ok": False, "detail": how_to_set_up()}
    arguments = ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(SETUP),
                 "-Caller", os.environ.get("USERNAME", ""), "-Account", os.environ.get("USERNAME", "")]
    if (HOME / "pin.dat").exists() or any(HOME.glob("pin-*.dat")):
        arguments.append("-Update")
    try:
        # The elevated copy opens its own window for the administrator prompt; this launcher stays hidden.
        subprocess.Popen(arguments, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except OSError as error:
        return {"ok": False, "detail": f"Couldn't start the setup: {error}"}
    state.audit("unlock", "setup_started", {"update": "-Update" in arguments})
    _helper["at"] = -1e9
    return {"ok": True, "detail": "Approve the Windows administrator prompt on this PC."}


def launch_enrol(remove=False, home=None, show_key=False):
    """Open the admin-only enrolment script (trust-phone.ps1 in the helper's own folder) so a phone can tap on the lock screen and
    UAC prompts. Same guarantees as before, not weaker: the script elevates itself (Windows' administrator prompt on this PC), and
    the person types the fingerprint the PHONE shows, so nothing here can enrol a phone by itself. Returns {"ok", "detail"}."""
    import subprocess

    home = home or HOME
    script = home / "trust-phone.ps1"  # the copy only an administrator can edit: the script refuses to run from anywhere else
    if not script.exists():
        return {"ok": False, "detail": "Set up unlock first: it installs the enrolment script too."}
    arguments = ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script),
                 "-Caller", os.environ.get("USERNAME", "")]
    if remove:
        arguments.append("-Remove")
    if show_key:  # prints the fingerprint of the helper's typing key in the elevated window (the phone's pin is compared with it)
        arguments.append("-ShowKey")
    try:
        subprocess.Popen(arguments, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except OSError as error:
        return {"ok": False, "detail": f"Couldn't start the enrolment: {error}"}
    state.audit("unlock", "enrol_started", {"remove": bool(remove), "show_key": bool(show_key)})
    return {"ok": True, "detail": "Approve the Windows administrator prompt, then type the fingerprint your phone shows "
                                  "(Lock screen control on the phone)."}


def sign(key, nonce, stamp, action="unlock", account="", tile=""):
    """Same as unlock_agent.sign: covers the action, account and click spot too, so none can be swapped in."""
    return hmac.new(key, f"{nonce}|{stamp}|{action}|{account}|{tile}".encode(), hashlib.sha256).hexdigest()


def tile_for(account):
    """Where the account's tile is on this PC's sign-in screen ("x,y" as fractions), set in switch-tiles.json."""
    try:
        spots = json.loads((state.ROOT / "switch-tiles.json").read_text(encoding="utf-8"))
        x, y = spots[account.casefold()]
        return f"{float(x):.4f},{float(y):.4f}"
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return ""


def accounts(home=None):
    """Windows accounts with a saved PIN (names only), for the phone's Switch buttons."""
    import getpass

    home = home or HOME
    try:
        names = list(json.loads((home / "accounts.json").read_text(encoding="utf-8")).get("accounts", []))
    except (OSError, ValueError, AttributeError):
        names = []
    # The first PIN (pin.dat) was saved for this account (the one Jarvis runs in) before PINs were named.
    me = getpass.getuser()
    if (home / "pin.dat").exists() and me.casefold() not in [name.casefold() for name in names]:
        names.append(me)
    return names


def request_switch(account, timeout=75.0, home=None):
    """Show the sign-in screen, pick this account and type its PIN (like Switch user)."""
    return request_unlock(timeout, home, action="switch", account=account, tile=tile_for(account))


def request_unlock(timeout=40.0, home=None, action="unlock", account="", tile=""):
    """Returns {"ok": bool, "detail": str}."""
    home = home or HOME
    try:
        key = (home / "key").read_bytes().strip()
    except OSError:
        return {"ok": False, "detail": "Unlock isn't set up on this PC. " + how_to_set_up()}
    nonce, stamp = secrets.token_hex(16), time.time()
    request = {"nonce": nonce, "time": stamp, "action": action, "account": account, "tile": tile,
               "mac": sign(key, nonce, stamp, action, account, tile)}
    temporary = home / "requests" / f"{nonce}.tmp"
    temporary.write_text(json.dumps(request), encoding="utf-8")
    temporary.rename(temporary.with_suffix(".json"))  # appears complete, never half-written
    state.audit("unlock", "requested", {"action": action, "account": account})
    result_file = home / "results" / f"{nonce}.json"
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if result_file.exists():
            try:
                result = json.loads(result_file.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                time.sleep(0.2)
                continue
            state.audit("unlock", "unlocked" if result.get("ok") else "failed", {"detail": result.get("detail", "")})
            return result
        time.sleep(0.3)
    if (home / "requests" / f"{nonce}.json").exists():
        (home / "requests" / f"{nonce}.json").unlink(missing_ok=True)
        return {"ok": False, "detail": "The unlock helper isn't running. Restart the PC; if that doesn't help: " + how_to_set_up()}
    return {"ok": False, "detail": "The unlock helper didn't answer in time."}
