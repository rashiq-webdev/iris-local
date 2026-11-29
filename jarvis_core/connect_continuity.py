"""Continuity between the phone and the PC (Jarvis Connect C9).

PC -> phone (Jarvis Desktop): a link or text (a notification on the phone), a file (a one-time download), ringing
the phone, its media controls. These go as device commands (device_commands: an expiry each, the device's
"continuity" grant re-checked at delivery); ringing and media control also need the phone's own switch.

Phone -> PC (the device's "continuity" grant): open a link on the PC, the PC's media keys. Never while the PC is
locked, Jarvis is paused or in safe mode, or the other Windows account is on screen; rate-limited; audited by host
only.
"""
from collections import deque
import functools
import ipaddress
import os
import re
from pathlib import Path
import secrets
import socket
import threading
import time
from urllib.parse import urlsplit, urlunsplit

from . import state

URL_MAX = 2000
OPEN_PER_MINUTE = 10
OUTBOX_SECONDS = 600
BATTERY_LOW, BATTERY_REARM = 20, 30
MEDIA_KEYS = {"play_pause": 0xB3, "next": 0xB0, "previous": 0xB1, "volume_up": 0xAF, "volume_down": 0xAE,
              "mute": 0xAD}

_lock = threading.Lock()
_opened = deque(maxlen=OPEN_PER_MINUTE * 2)
_outbox = {}     # token -> {"path", "device", "expires", "name"}
_battery = {}    # device id -> "low" when an alert was shown and not re-armed yet


# ---------------------------------------------------------------- open a link on the PC

@functools.lru_cache(maxsize=1)
def _own_names():
    """This PC's own names (asked once: the full name needs a DNS lookup)."""
    names = {"localhost", socket.gethostname().casefold()}
    try:
        names.add(socket.getfqdn().casefold())
    except OSError:
        pass
    return names


def _refuse_address(address):
    """ValueError for an address that is this PC, link-local, unspecified, multicast or the tailnet."""
    if address.version == 6 and address.ipv4_mapped:  # ::ffff:127.0.0.1 is 127.0.0.1
        address = address.ipv4_mapped
    if address.is_loopback or address.is_link_local or address.is_unspecified or address.is_multicast:
        raise ValueError("Links to this PC don't open from a phone.")
    if address.version == 4 and address in ipaddress.ip_network("100.64.0.0/10"):
        raise ValueError("Links to the tailnet don't open from a phone.")
    if address.version == 6 and address in ipaddress.ip_network("fd7a:115c:a1e0::/48"):
        raise ValueError("Links to the tailnet don't open from a phone.")


def check_url(raw):
    """The URL rebuilt from its parts, or ValueError: http/https only, no credentials, no control characters, not
    this PC (loopback, its own names, the tailnet: a signed-in Jarvis page may be open there), not link-local."""
    text = str(raw or "").strip()
    if not text or len(text) > URL_MAX or any(ord(ch) < 32 or ord(ch) == 127 for ch in text):
        raise ValueError("That isn't a link Jarvis opens.")
    parts = urlsplit(text)
    if parts.scheme.lower() not in ("http", "https") or not parts.hostname:
        raise ValueError("Only web links (http or https) open on the PC.")
    if parts.username or parts.password or "@" in parts.netloc:
        raise ValueError("Links with a name or password in them don't open on the PC.")
    host = parts.hostname.casefold().rstrip(".")
    if host in _own_names() or host.endswith(".ts.net") or host.endswith(".localhost"):
        raise ValueError("Links to this PC don't open from a phone.")
    # Browsers read 2130706433, 127.1 or 0x7f.0.0.1 as 127.0.0.1: a host made only of digits, dots or hex parts must
    # be a plain four-part address, or it isn't opened.
    if re.fullmatch(r"[0-9a-fx.]+", host) and re.search(r"\d", host) and ":" not in host:
        if not re.fullmatch(r"(25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)(\.(25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)){3}", host):
            raise ValueError("That address isn't a plain one, so it isn't opened.")
    try:
        _refuse_address(ipaddress.ip_address(host))
        literal = True
    except ValueError as error:
        if "open" in str(error):
            raise
        literal = False
    if not literal:
        # A public name can point at this PC (localtest.me and the like): look it up first. The browser looks it up
        # again when it opens, so a name whose DNS answers differently the second time is still the residual risk
        # (docs/connect/SECURITY_REVIEW.md); the device grant and the rate limit stay the other guards.
        try:
            found = {info[4][0].split("%")[0] for info in socket.getaddrinfo(host, None)}
        except (socket.gaierror, UnicodeError, OSError):
            found = set()  # doesn't resolve: the browser can't open it either
        for value in found:
            _refuse_address(ipaddress.ip_address(value))
    shown = f"[{host}]" if ":" in host else host  # IPv6 keeps its brackets
    netloc = shown if parts.port is None else f"{shown}:{parts.port}"
    return urlunsplit((parts.scheme.lower(), netloc, parts.path, parts.query, parts.fragment)), host


def open_on_pc(raw, now=None):
    """Open a checked web link in the PC's default browser. Returns the host (for the audit)."""
    url, host = check_url(raw)
    now = now or time.time()
    with _lock:
        while _opened and now - _opened[0] > 60:
            _opened.popleft()
        if len(_opened) >= OPEN_PER_MINUTE:
            raise ValueError("Too many links in a minute. Wait a moment.")
        _opened.append(now)
    os.startfile(url)  # the default browser; no shell, so nothing in the link is run as a command
    return host


def press_media(action):
    """One of the PC's media keys (a fixed set)."""
    import ctypes

    code = MEDIA_KEYS.get(action)
    if code is None:
        raise ValueError(f"Unknown media action. Use one of: {', '.join(MEDIA_KEYS)}.")
    user32 = ctypes.windll.user32
    user32.keybd_event(code, 0, 0, 0)
    user32.keybd_event(code, 0, 2, 0)  # KEYEVENTF_KEYUP


# ---------------------------------------------------------------- a file from the PC to the phone

def outbox_add(device_id, path, now=None):
    """A one-time download for one device of a file the owner picked at the PC: C5's path rules (canonical path,
    no links, nothing in Jarvis's folders). Returns {"token", "name", "size"}."""
    from . import connect_files

    now = now or time.time()
    raw = str(path or "").strip().strip('"')
    if not raw or raw.startswith(("\\\\", "//")):
        raise ValueError("Choose a file on this PC.")
    target = Path(os.path.abspath(raw))
    current = Path(target.anchor)
    for part in target.parts[1:]:
        current = current / part
        if connect_files.is_link(current):
            raise PermissionError("Links and junctions can't be sent.")
    target = connect_files.canon(target)
    if not target.is_file():
        raise FileNotFoundError("That file doesn't exist.")
    for guarded in connect_files._guarded():  # noqa: SLF001
        if connect_files._inside(target, guarded):  # noqa: SLF001
            raise PermissionError("Jarvis's own files can't be sent.")
    token = secrets.token_urlsafe(24)
    with _lock:
        for old in [t for t, item in _outbox.items() if item["expires"] < now]:
            del _outbox[old]
        _outbox[token] = {"path": str(target), "device": device_id, "expires": now + OUTBOX_SECONDS,
                          "name": target.name}
    return {"token": token, "name": target.name, "size": target.stat().st_size}


def outbox_get(token, now=None):
    now = now or time.time()
    with _lock:
        item = _outbox.get(str(token))
    if not item or item["expires"] < now:
        return None
    return item


# ---------------------------------------------------------------- battery alerts

def battery_check(device_id, name, status):
    """A Windows toast once when a phone drops below BATTERY_LOW% and isn't charging; again only after it went
    back above BATTERY_REARM% or was charging. Setting connect_battery_alerts (default on)."""
    level, charging = status.get("battery"), status.get("charging") is True
    if not isinstance(level, int):
        return False
    with _lock:
        if charging or level >= BATTERY_REARM:
            _battery.pop(device_id, None)
            return False
        if level >= BATTERY_LOW or _battery.get(device_id) == "low":
            return False
        _battery[device_id] = "low"
    if state.load_settings().get("connect_battery_alerts") is False:
        return False

    def show():
        try:
            import notify

            notify.toast(f"{name}: battery {level}%", "Your phone is running low and isn't charging.")
        except Exception:  # noqa: BLE001
            pass

    threading.Thread(target=show, daemon=True, name="jarvis-battery-toast").start()
    return True
