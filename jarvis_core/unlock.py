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

HOME = Path(os.environ.get("ProgramData", r"C:\ProgramData")) / "JarvisUnlock"


def available():
    return (HOME / "key").exists() and (HOME / "requests").is_dir()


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
        return {"ok": False, "detail": "Unlock isn't set up on this PC yet (scripts\\setup-unlock.ps1)."}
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
        return {"ok": False, "detail": "The unlock helper isn't running (restart the PC, or run setup-unlock.ps1)."}
    return {"ok": False, "detail": "The unlock helper didn't answer in time."}
