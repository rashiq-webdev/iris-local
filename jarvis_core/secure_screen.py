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


def status():
    """What the phone's page needs to decide whether to offer 'View lock screen' (no secrets: two booleans)."""
    return {"on": enabled(), "installed": available()}


def available(home=None):
    """The helper is installed and has its frames folder (an older helper without it needs setup-unlock.ps1 -Update)."""
    home = home or HOME
    return (home / "key").exists() and (home / "requests").is_dir() and (home / "shots").is_dir()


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
