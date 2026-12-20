"""See the PC's lock screen and Windows permission prompts (UAC) on a paired device: view only.

Windows draws those on a protected desktop that no normal program can capture. The SYSTEM helper (unlock_agent.py,
installed by scripts/setup-unlock.ps1) can, so this asks it for one JPEG at a time with a signed one-time request, the
same way jarvis_core/unlock.py asks it to unlock. The helper answers only while the PC is really locked or a secure prompt
is up (never for the normal desktop), writes the frame to a folder only SYSTEM, administrators and this Jarvis account can
read, and deletes it after 15 seconds.

Trust note: the helper's key is readable by the Jarvis Windows account, so ANY program running as that account can ask the
helper for these frames directly; the setting, the grants and the pause check only constrain the HTTP route. The frames can
show a password or PIN field as it is typed. That is the same trust the unlock helper already needs.

Nothing here sends a click or a key. Off by default (setting secure_screen_view) and a separate per-device grant
(screen.secure); pause and emergency stop refuse it (jarvis_server/api_v1.secure_screen).
"""
import hashlib
import json
import os
from pathlib import Path
import secrets
import threading
import time

from . import state
from .unlock import sign

HOME = Path(os.environ.get("ProgramData", r"C:\ProgramData")) / "JarvisUnlock"
MIN_GAP = 0.7  # seconds between two requests to the helper: a looping client cannot keep the helper's queue full
_last = [0.0]
MAX_FRAME_BYTES = 2_000_000  # a frame bigger than this is refused (the helper makes ~100-300 KB)
_lock = threading.Lock()  # one request to the helper at a time: it works through its queue in order anyway


def enabled():
    return bool(state.load_settings().get("secure_screen_view"))


# Typing on the lock screen stays OFF until the text can be encrypted to the helper (a phone-side step, not built yet): a typed PIN
# would otherwise wait as readable hex in a folder the owner's own account can read, and a program running as the owner could take it.
# Taps work today, including on the lock screen's own PIN pad, and so do Enter, Tab, Esc, Backspace and the arrows.
TEXT_ENABLED = False
LOCK_WAIT = 3.0  # seconds a request waits for the one before it; more than that is answered "busy", not queued


def requests_private(home=None):
    """True only when nobody but SYSTEM, administrators, the owner of the folder and this server's own account can read the helper's
    `requests` folder (an allowlist: any other Allow entry that includes reading, such as Users or another account, means no). Typed
    text would be written there until the helper picks it up. Anything unclear counts as not private."""
    folder = str((home or HOME) / "requests")
    try:
        import win32security

        descriptor = win32security.GetNamedSecurityInfo(folder, win32security.SE_FILE_OBJECT, win32security.DACL_SECURITY_INFORMATION)
        dacl = descriptor.GetSecurityDescriptorDacl()
        if dacl is None:  # no DACL at all means everyone
            return False
        me = win32security.ConvertSidToStringSid(win32security.LookupAccountName(None, os.environ.get("USERNAME", ""))[0])
        allowed = {"S-1-5-18", "S-1-5-32-544", "S-1-3-0", me}  # SYSTEM, Administrators, CREATOR OWNER, this account
        for index in range(dacl.GetAceCount()):
            (kind, _flags), mask, sid = dacl.GetAce(index)
            if kind == 0 and win32security.ConvertSidToStringSid(sid) not in allowed and mask & (0x1 | 0x20 | 0x10000000 | 0x80000000):
                return False  # an Allow entry for anyone else that includes read / list / execute (traverse) or a generic right
        return True
    except Exception:  # noqa: BLE001 - fail closed
        return False


def control_enabled():
    return bool(state.load_settings().get("secure_screen_control"))


def status():
    """What the phone needs to decide what to offer (no secrets: three booleans). `control` is only true while viewing is on too."""
    on = enabled()
    from . import unlock

    return {"on": on, "installed": available(), "control": on and control_enabled(), "helper": unlock.helper_state()}


def available(home=None):
    """The helper is installed and has its frames folder (an older helper without it needs setup-unlock.ps1 -Update)."""
    home = home or HOME
    return (home / "key").exists() and (home / "requests").is_dir() and (home / "shots").is_dir()


def text_key(home=None):
    """The helper's typing PUBLIC key as {"public": 130 hex digits, "fingerprint": ...}, or None while it has none (an older helper:
    scripts\\setup-unlock.ps1 -Update). Only a public key is read here. The phone pins it after the owner compared the fingerprint
    with the one the elevated enrolment window shows, so a changed key on this PC (this server runs as the owner) is noticed."""
    import re

    home = home or HOME
    try:
        text = (home / "enc.pub").read_text(encoding="utf-8").strip().lower()
    except OSError:
        return None
    if not re.fullmatch(r"04[0-9a-f]{128}", text):
        return None
    digest = hashlib.sha256(bytes.fromhex(text)).hexdigest().upper()[:20]
    return {"public": text, "fingerprint": "-".join(digest[i:i + 4] for i in range(0, 20, 4))}


def request_input(control, timeout=25.0, home=None):
    """Pass ONE phone-signed tap, key or text to the helper, unchanged, and return its answer {"ok", "detail"}. This side cannot
    alter or invent input: the helper verifies the phone's signature against keys only an administrator can enrol, so what is
    relayed here is worth nothing without it. The answer never contains what was typed."""
    home = home or HOME
    try:
        key = (home / "key").read_bytes().strip()
    except OSError:
        return {"ok": False, "detail": "Lock screen control isn't set up on this PC (scripts\\setup-unlock.ps1)."}
    if isinstance(control, dict) and control.get("action") == "text":
        if not TEXT_ENABLED:
            return {"ok": False, "reason": "text_off", "detail": "Typing isn't available yet: use the lock screen's own PIN pad (taps)."}
        if not requests_private(home):
            return {"ok": False, "reason": "unsafe_folder", "detail": "Typing is blocked: other accounts on this PC can read the helper's "
                    "request folder. Run scripts\\setup-unlock.ps1 -Update once."}
    if not _lock.acquire(timeout=LOCK_WAIT):
        return {"ok": False, "reason": "busy", "detail": "The lock screen is busy with another request."}
    try:
        nonce, stamp = secrets.token_hex(16), time.time()
        request = {"nonce": nonce, "time": stamp, "action": "input", "account": "", "tile": "", "control": control,
                   "mac": sign(key, nonce, stamp, "input", "", "")}
        temporary = home / "requests" / f"{nonce}.tmp"
        temporary.write_text(json.dumps(request), encoding="utf-8")
        temporary.rename(temporary.with_suffix(".json"))
        result_file = home / "results" / f"{nonce}.json"
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if result_file.exists():
                try:
                    result = json.loads(result_file.read_text(encoding="utf-8"))
                except (OSError, ValueError):
                    time.sleep(0.05)
                    continue
                return {"ok": bool(result.get("ok")), "detail": str(result.get("detail", ""))[:80],
                        "reason": str(result.get("reason", ""))[:20]} if isinstance(result, dict) else {"ok": False, "detail": "no answer"}
            time.sleep(0.05)
        (home / "requests" / f"{nonce}.json").unlink(missing_ok=True)
        return {"ok": False, "detail": "The unlock helper didn't answer in time."}
    finally:
        _lock.release()


def request_shot(timeout=12.0, home=None):
    """One frame: {"ok": True, "jpeg": bytes, "w", "h", "desktop"} or {"ok": False, "detail", "reason"?}.
    reason "not_locked" means Windows is showing the normal desktop (use the ordinary screen view)."""
    home = home or HOME
    try:
        key = (home / "key").read_bytes().strip()
    except OSError:
        return {"ok": False, "reason": "not_installed",
                "detail": "Lock screen viewing isn't set up on this PC (scripts\\setup-unlock.ps1)."}
    if not (home / "shots").is_dir():
        return {"ok": False, "reason": "not_installed",
                "detail": "The unlock helper is too old for lock screen viewing: run scripts\\setup-unlock.ps1 -Update."}
    with _lock:
        if time.monotonic() - _last[0] < MIN_GAP:
            return {"ok": False, "reason": "too_fast", "detail": "Slow down: one frame per second at most."}
        _last[0] = time.monotonic()
        nonce, stamp = secrets.token_hex(16), time.time()
        request = {"nonce": nonce, "time": stamp, "action": "shot", "account": "", "tile": "",
                   "mac": sign(key, nonce, stamp, "shot", "", "")}
        temporary = home / "requests" / f"{nonce}.tmp"
        temporary.write_text(json.dumps(request), encoding="utf-8")
        temporary.rename(temporary.with_suffix(".json"))  # appears complete, never half-written
        result_file = home / "results" / f"{nonce}.json"
        deadline = time.monotonic() + timeout
        result = None
        while time.monotonic() < deadline and result is None:
            if result_file.exists():
                try:
                    result = json.loads(result_file.read_text(encoding="utf-8"))
                except (OSError, ValueError):
                    time.sleep(0.1)
                    continue
            else:
                time.sleep(0.1)
        if result is None:
            (home / "requests" / f"{nonce}.json").unlink(missing_ok=True)
            return {"ok": False, "reason": "no_answer", "detail": "The unlock helper didn't answer in time."}
    if not isinstance(result, dict) or not result.get("ok"):
        return {"ok": False, "reason": (result or {}).get("reason", "failed") if isinstance(result, dict) else "failed",
                "detail": str((result or {}).get("detail", "no frame"))[:200] if isinstance(result, dict) else "no frame"}
    name = str(result.get("file", ""))
    if name != f"{nonce}.jpg":  # the helper names the file after this request; anything else is not ours
        return {"ok": False, "reason": "failed", "detail": "The helper returned an unexpected file."}
    try:
        jpeg = (home / "shots" / name).read_bytes()
    except OSError:
        return {"ok": False, "reason": "failed", "detail": "The frame could not be read."}
    if not jpeg.startswith(b"\xff\xd8") or len(jpeg) > MAX_FRAME_BYTES:
        return {"ok": False, "reason": "failed", "detail": "The helper returned something that isn't a normal frame."}
    return {"ok": True, "jpeg": jpeg, "w": int(result.get("w", 0)), "h": int(result.get("h", 0)),
            "desktop": str(result.get("desktop", ""))[:32]}
