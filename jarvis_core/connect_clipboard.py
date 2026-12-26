"""Clipboard between the phone and the PC (Jarvis Connect C7): text and links; images go as files (C5).

- Per device: the device's "clipboard" grant, and, for the PC sending its own copies to the phone by itself, a
  second switch at the PC (off by default). Otherwise only on request: the phone sends its clipboard, or asks for
  the PC's.
- Never leaves the PC: anything a password manager marked as excluded from clipboard history or monitoring, a
  copied file list, more than TEXT_MAX characters, or text that looks like a password, a one-time code or a card
  number (held back, best effort). Never while the PC is locked, Jarvis is paused, or the other Windows account is
  on screen.
- Text from the phone is put on the PC's clipboard marked "not for clipboard history or cloud clipboard", so Windows
  doesn't keep it; and Jarvis ignores its own writes (by clipboard sequence number), so nothing bounces back.
- Sending by itself is "latest only": one pending item per device, expiring after PENDING_SECONDS, only to a device
  that is online; the PC is watched only while some device has it on and Jarvis isn't paused.
- History: memory only, what crossed between devices (no content for anything held back), RETENTION_SECONDS.
"""
from collections import deque
import re
import sys
import threading
import time

from . import state, winapi

TEXT_MAX = 20_000
PENDING_SECONDS = 60
RETENTION_SECONDS = 3600
SETTING = "connect_clipboard_auto"  # device ids the PC sends its copies to by itself

_lock = threading.Lock()
_history = deque(maxlen=20)
_pending = {}            # device id -> {"text", "time"}
_own = {"sequence": -1}  # the clipboard sequence number after Jarvis's own last write
_watch = {"thread": None, "stop": threading.Event()}


# ---------------------------------------------------------------- what counts as sensitive (best effort)

CARD = re.compile(r"^(?:\d[ -]?){13,19}$")
URL = re.compile(r"^https?://\S+$", re.IGNORECASE)
SECRET_LINK = re.compile(r"(reset|token|signin|sign-in|login|magic|verify|auth|password|otp|code|session)", re.IGNORECASE)


def _luhn(digits):
    total, flip = 0, False
    for ch in reversed(digits):
        d = int(ch)
        if flip:
            d = d * 2 - 9 if d > 4 else d * 2
        total, flip = total + d, not flip
    return total % 10 == 0


def sensitive(text):
    """Why this text is held back, or "" (best effort): a password-like single token, a one-time code, a card
    number, or a sign-in / reset link."""
    value = (text or "").strip()
    if not value:
        return ""
    if CARD.match(value) and _luhn(re.sub(r"\D", "", value)):
        return "looks like a card number"
    if re.fullmatch(r"\d{4,8}", value):
        return "looks like a one-time code"
    if URL.match(value):  # a link with a query or fragment and a sign-in/reset/token word: it may carry a secret
        return "looks like a sign-in or reset link" if ("?" in value or "#" in value) and SECRET_LINK.search(value) else ""
    if " " not in value and 8 <= len(value) <= 128:
        classes = sum(bool(re.search(pattern, value)) for pattern in (r"[a-z]", r"[A-Z]", r"\d", r"[^\w]"))
        if classes >= 3 and not value.startswith(("http", "www.")) and "/" not in value and "\\" not in value:
            return "looks like a password"
    return ""


# ---------------------------------------------------------------- the Windows clipboard

_EXCLUDE_FORMATS = ("ExcludeClipboardContentFromMonitorProcessing", "Clipboard Viewer Ignore")


def _open(clipboard):
    for attempt in range(10):  # another program may hold it for a moment
        try:
            clipboard.OpenClipboard()
            return
        except Exception:  # noqa: BLE001
            time.sleep(0.05 * (attempt + 1))
    raise OSError("The clipboard is busy.")


def _require_windows():
    """Clipboard sync reads and writes the Windows clipboard (pywin32, history/cloud opt-out formats). On Linux it is off
    on purpose: a Wayland/X11 clipboard has no sequence number or per-item privacy flags, so it fails closed."""
    if sys.platform != "win32":
        raise OSError(f"Clipboard sync is not available on {winapi.system_name()} yet.")


def sequence():
    _require_windows()
    import win32clipboard

    return win32clipboard.GetClipboardSequenceNumber()


def _linux(call, *args):
    """Linux clipboard (flag linux_input, wl-clipboard/xclip/xsel): fail closed with the same message when off."""
    if sys.platform == "darwin":  # off unless the owner sets macos_clipboard: whether the Mac is locked is not known yet
        from . import macos_system
        if not state.load_settings().get("macos_clipboard"):
            raise OSError("Clipboard sync is not available on macOS yet.")
        return call(macos_system, *args)
    from . import linux_system
    if not linux_system.flag_on():
        raise OSError("Clipboard sync is not available on Linux yet.")
    return call(linux_system, *args)


def read_pc():
    """{"text"} from the PC's clipboard, or {"held": why}, or {"empty": True}."""
    if sys.platform != "win32":
        found = _linux(lambda m: m.clipboard_read())
        if "text" in found:
            why = sensitive(found["text"])
            return {"held": why} if why else found
        return found
    _require_windows()
    import win32clipboard
    import win32con

    _open(win32clipboard)
    try:
        for name in _EXCLUDE_FORMATS:
            if win32clipboard.IsClipboardFormatAvailable(win32clipboard.RegisterClipboardFormat(name)):
                return {"held": "a password manager marked it private"}
        history = win32clipboard.RegisterClipboardFormat("CanIncludeInClipboardHistory")
        if win32clipboard.IsClipboardFormatAvailable(history):
            try:
                flag = win32clipboard.GetClipboardData(history)
                if isinstance(flag, (bytes, bytearray)) and flag[:4] == b"\x00\x00\x00\x00":
                    return {"held": "a password manager marked it private"}
            except Exception:  # noqa: BLE001
                return {"held": "a password manager marked it private"}
        if win32clipboard.IsClipboardFormatAvailable(win32con.CF_HDROP):
            return {"held": "copied files go through Files"}
        if not win32clipboard.IsClipboardFormatAvailable(win32con.CF_UNICODETEXT):
            return {"empty": True}
        text = win32clipboard.GetClipboardData(win32con.CF_UNICODETEXT) or ""
    finally:
        win32clipboard.CloseClipboard()
    if not text.strip():
        return {"empty": True}
    if len(text) > TEXT_MAX:
        return {"held": f"longer than {TEXT_MAX} characters"}
    why = sensitive(text)
    return {"held": why} if why else {"text": text}


def write_pc(text):
    """Put text from a device on the PC's clipboard, kept out of clipboard history and cloud clipboard."""
    import struct

    if sys.platform != "win32":
        _linux(lambda m: m.clipboard_write(str(text or "")[:TEXT_MAX]))
        return
    _require_windows()
    import win32clipboard
    import win32con

    text = str(text or "")[:TEXT_MAX]
    _open(win32clipboard)
    try:
        win32clipboard.EmptyClipboard()
        win32clipboard.SetClipboardData(win32con.CF_UNICODETEXT, text)
        zero = struct.pack("<I", 0)
        win32clipboard.SetClipboardData(win32clipboard.RegisterClipboardFormat("CanIncludeInClipboardHistory"), zero)
        win32clipboard.SetClipboardData(win32clipboard.RegisterClipboardFormat("CanUploadToCloudClipboard"), zero)
        # Any value marks it; an empty one made Windows refuse ("The segment is already unlocked", error 158), which
        # failed every "Send phone clipboard" after the text was already on the clipboard (2026-12-02).
        win32clipboard.SetClipboardData(win32clipboard.RegisterClipboardFormat("ExcludeClipboardContentFromMonitorProcessing"), zero)
    finally:
        win32clipboard.CloseClipboard()
    _own["sequence"] = sequence()


def record(direction, device, text, held=""):
    entry = {"time": time.time(), "direction": direction, "device": device, "held": held,
             "text": "" if held else (text or "")[:300], "length": len(text or "")}
    with _lock:
        _history.append(entry)


def history(now=None):
    now = now or time.time()
    with _lock:
        while _history and now - _history[0]["time"] > RETENTION_SECONDS:
            _history.popleft()
        return list(reversed(_history))


def clear():
    with _lock:
        _history.clear()
        _pending.clear()


# ---------------------------------------------------------------- the PC sending its copies by itself

def auto_devices():
    items = state.load_settings().get(SETTING) or []
    return [d for d in items if isinstance(d, str)]


def set_auto(device_id, on):
    current = set(auto_devices())
    current = current | {device_id} if on else current - {device_id}
    state.save_settings({SETTING: sorted(current)})
    with _lock:
        _pending.pop(device_id, None)
    if current:
        start_watch()
    return sorted(current)


def offer(text, now=None):
    """A new copy on the PC: the latest pending item for every device with auto-send on (replacing older ones)."""
    from . import app_devices

    now = now or time.time()
    with _lock:
        for device in auto_devices():
            _pending[device] = {"text": text, "time": now}
    app_devices.wake()


def take_pending(device_id, now=None):
    """The command for this device, if a fresh copy waits and the device still may have it."""
    from . import app_devices

    now = now or time.time()
    with _lock:
        item = _pending.pop(device_id, None)
    if not item or now - item["time"] > PENDING_SECONDS or state.paused():
        return []
    if device_id not in auto_devices() or not app_devices.allowed(device_id, "clipboard"):
        return []
    record("to phone", device_id, item["text"])
    return [{"type": "clipboard", "text": item["text"]}]


def has_pending(device_id):
    with _lock:
        return device_id in _pending


def _watch_loop(stop):
    from . import app_devices

    last = -1
    while not stop.is_set():
        stop.wait(1.0)
        devices = auto_devices()
        if not devices:
            break
        try:
            current = sequence()
        except Exception:  # noqa: BLE001
            continue
        if current == last:
            continue
        last = current
        if current == _own["sequence"] or state.paused():
            continue  # Jarvis's own write (from a phone), or paused
        import voice_call_server as srv
        from . import sessions

        if srv.pc_locked() or sessions.delegate(sessions.SCREEN):
            continue
        online = [d for d in devices if app_devices.presence(d)["online"]]
        if not online:
            continue
        try:
            found = read_pc()
        except OSError:
            continue
        if "text" in found:
            offer(found["text"])
    _watch["thread"] = None


def start_watch():
    """Watch the PC's clipboard (once a second, by sequence number) while some device has auto-send on."""
    if sys.platform != "win32":
        return  # no clipboard to watch on Linux yet
    if _watch["thread"] is not None and _watch["thread"].is_alive():
        return
    if not auto_devices():
        return
    stop = threading.Event()
    _watch.update(stop=stop, thread=threading.Thread(target=_watch_loop, args=(stop,), daemon=True,
                                                     name="jarvis-clipboard-watch"))
    _watch["thread"].start()
