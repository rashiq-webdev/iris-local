"""Phone notifications on the PC (Jarvis Connect C6).

- Off unless the owner allows it twice: the phone's own switch (the data leaves the phone) and the device's
  "notifications" grant at the PC. Notification access on the phone is granted in Android's settings.
- Only the title and text of each notification, already redacted on the phone; redacted again here (best effort:
  one-time codes and verification numbers). Password managers and authenticator apps are never forwarded.
- **Memory only**, at most STORE_PER_DEVICE per device and RETENTION_SECONDS old: nothing is written to disk,
  nothing goes to the audit log, the assistant or any cloud model. Only Jarvis Desktop on this PC lists them.
- Windows toasts are optional and off by default (a toast can stay in Windows' notification centre), suppressed
  while the PC is locked, and bursts are coalesced.
- The PC can dismiss a notification on the phone (a per-device command on the app's events feed). Replies come
  with calls and messages (C10).
"""
from collections import deque
import re
import threading
import time

from . import state

STORE_PER_DEVICE = 200
RETENTION_SECONDS = 24 * 3600
RATE_PER_MINUTE = 60
MAX_BATCH = 20
FIELD = {"title": 120, "text": 500, "app": 60, "package": 120, "key": 200}
SENSITIVE_PACKAGES = {
    "com.x8bit.bitwarden", "com.onepassword.android", "com.agilebits.onepassword", "com.lastpass.lpandroid",
    "com.dashlane", "keepass2android.keepass2android", "com.kunzisoft.keepass.free", "com.kunzisoft.keepass.libre",
    "com.google.android.apps.authenticator2", "com.azure.authenticator", "com.authy.authy", "org.fedorahosted.freeotp",
    "com.beemdevelopment.aegis", "proton.android.pass", "com.enpass.passwordmanager",
}
KEYWORDS = re.compile(r"\b(otp|code|verification|verify|passcode|password|pin|2fa|one[- ]time|login|log in|sign[- ]in|"
                      r"security|authenticat\w*|token)\b", re.IGNORECASE)
# a period or comma only blocks a match when it is part of a number (1,250.00), not a sentence end
DIGIT_GROUP = re.compile(r"(?<!\w)(?<!\d[.,])\d{2,4}[ -]?\d{2,4}(?!\w|[.,]\d)")
LONG_CODE = re.compile(r"(?<!\w)(?<!\d[.,])\d{6,8}(?!\w|[.,]\d)")
MASK = "••••"

_lock = threading.Lock()
_items = {}       # device id -> deque of notifications
_sent = {}        # device id -> deque of arrival times (rate limit)
_last_toast = {}  # device id -> time


def redact(text):
    """Hide one-time codes: with a keyword (code, OTP, verification...) every 4-8 digit group; without one, still
    any standalone 6-8 digit number. Best effort (the same rules run on the phone; see tests/fixtures)."""
    if not text:
        return ""
    if KEYWORDS.search(text):
        def mask(match):
            digits = re.sub(r"\D", "", match.group(0))
            return MASK if 4 <= len(digits) <= 8 else match.group(0)

        return DIGIT_GROUP.sub(mask, text)
    return LONG_CODE.sub(MASK, text)


def _settings():
    data = state.load_settings()
    muted = data.get("connect_notifications_muted") or []
    return {"muted": [m for m in muted if isinstance(m, str)][:500], "toast": data.get("connect_notifications_toast") is True}


def _clean(item):
    if not isinstance(item, dict):
        return None
    out = {key: str(item.get(key) or "")[:limit] for key, limit in FIELD.items()}
    if not out["key"] or not out["package"]:
        return None
    if out["package"] in SENSITIVE_PACKAGES:
        return None
    out["title"], out["text"] = redact(out["title"]), redact(out["text"])
    out["hidden"] = item.get("hidden") is True
    out["reply"] = item.get("reply") is True and not out["hidden"]  # C10: it has its own reply action
    if out["hidden"]:
        out["title"], out["text"] = "", ""
    return out


def receive(device_id, posted=(), removed=(), now=None):
    """What the phone sent: new notifications and removed keys. Returns {"stored": n, "dropped": n}."""
    now = now or time.time()
    settings = _settings()
    stored = dropped = 0
    with _lock:
        recent = _sent.setdefault(device_id, deque(maxlen=RATE_PER_MINUTE * 2))
        while recent and now - recent[0] > 60:
            recent.popleft()
        items = _items.setdefault(device_id, deque(maxlen=STORE_PER_DEVICE))
        for key in list(removed)[:MAX_BATCH * 2]:
            key = str(key)[:FIELD["key"]]
            for existing in [i for i in items if i["key"] == key]:
                items.remove(existing)
        fresh = []
        for raw in list(posted)[:MAX_BATCH]:
            if len(recent) >= RATE_PER_MINUTE:
                dropped += 1
                continue
            item = _clean(raw)
            if item is None or item["package"] in settings["muted"]:
                dropped += 1
                continue
            recent.append(now)
            for existing in [i for i in items if i["key"] == item["key"]]:
                items.remove(existing)  # an update replaces the old one
            item["time"] = now
            items.append(item)
            fresh.append(item)
            stored += 1
        _expire(now)
    if fresh and settings["toast"]:
        _toast(device_id, fresh, now)
    return {"stored": stored, "dropped": dropped}


def _expire(now):
    for items in _items.values():
        while items and now - items[0]["time"] > RETENTION_SECONDS:
            items.popleft()


def _toast(device_id, fresh, now):
    """Windows toasts, at most one per device every 5 seconds (bursts are summed up), never while locked."""
    import voice_call_server as srv

    if srv.pc_locked() or now - _last_toast.get(device_id, 0) < 5:
        return
    _last_toast[device_id] = now
    first = fresh[-1]
    title = first["app"] or "Phone"
    body = "New notification (hidden on the phone)" if first["hidden"] else (first["title"] + ": " + first["text"]).strip(": ")
    if len(fresh) > 1:
        body = f"{body} (+{len(fresh) - 1} more)"

    def show():
        try:
            import notify

            notify.toast(title, body)
        except Exception:  # noqa: BLE001 - a toast is a nice-to-have
            pass

    threading.Thread(target=show, daemon=True, name="jarvis-phone-toast").start()


def listing(now=None):
    """For Jarvis Desktop on this PC only: {device id: [notifications, newest first]}."""
    now = now or time.time()
    with _lock:
        _expire(now)
        return {device: list(reversed(items)) for device, items in _items.items() if items}


def clear(device_id=None):
    with _lock:
        if device_id:
            _items.pop(device_id, None)
        else:
            _items.clear()


def set_muted(package, muted):
    package = str(package or "")[:FIELD["package"]]
    if not package:
        raise ValueError("Which app?")
    current = _settings()["muted"]
    current = sorted(set(current) | {package}) if muted else [m for m in current if m != package]
    state.save_settings({"connect_notifications_muted": current})
    if muted:
        with _lock:
            for items in _items.values():
                for existing in [i for i in items if i["package"] == package]:
                    items.remove(existing)
    return current


def set_toast(on):
    state.save_settings({"connect_notifications_toast": bool(on)})


def dismiss(device_id, key):
    """Ask the phone to dismiss one notification (and forget it here). Wakes the phone's events poll."""
    from . import device_commands

    key = str(key or "")[:FIELD["key"]]
    with _lock:
        items = _items.get(device_id) or deque()
        for existing in [i for i in items if i["key"] == key]:
            items.remove(existing)
    device_commands.queue(device_id, "dismiss", key=key)



def settings():
    return _settings()
