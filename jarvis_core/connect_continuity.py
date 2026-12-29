"""Continuity between the phone and the PC (Iris Connect C9).

PC -> phone (Iris Desktop): a link or text (a notification on the phone), a file (a one-time download), ringing
the phone, its media controls. These go as device commands (device_commands: an expiry each, the device's
"continuity" grant re-checked at delivery); ringing and media control also need the phone's own switch.

Phone -> PC (the device's "continuity" grant): open a link on the PC, the PC's media keys. Never while the PC is
locked, Iris is paused or in safe mode, or the other Windows account is on screen; rate-limited; audited by host
only.
"""
from collections import deque
import functools
import ipaddress
import os
import sys
import re
from pathlib import Path
import secrets
import socket
import threading
import time
from urllib.parse import urlsplit, urlunsplit

from . import state
from .branding import ASSISTANT_NAME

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
    """Return the rebuilt HTTP(S) URL and its host, or raise ValueError.

    Refused: this PC (loopback, its own names), link-local, the tailnet (a signed-in Iris page may be open there),
    local-network name suffixes, non-standard ports, names that don't resolve. The home network stays allowed on
    purpose (the owner's router page, a printer). For a hostname, both resolver calls must pass those checks and
    return the same IP versions. The system resolver may cache the first answer. The
    browser resolves the name again later and can receive a private address.
    It can also follow redirects to private destinations. Full protection
    would need an enforcing proxy that connects only to validated addresses
    and applies the same restrictions to redirected requests.
    """
    text = str(raw or "").strip()
    if not text or len(text) > URL_MAX or any(ord(ch) < 32 or ord(ch) == 127 for ch in text):
        raise ValueError(f"That isn't a link {ASSISTANT_NAME} opens.")
    parts = urlsplit(text)
    if parts.scheme.lower() not in ("http", "https") or not parts.hostname:
        raise ValueError("Only web links (http or https) open on the PC.")
    if parts.username or parts.password or "@" in parts.netloc:
        raise ValueError("Links with a name or password in them don't open on the PC.")
    if "\\" in text or "%" in parts.netloc or any(ch.isspace() for ch in parts.netloc):
        raise ValueError(f"That isn't a link {ASSISTANT_NAME} opens.")
    scheme = parts.scheme.lower()
    port = parts.port
    if port is not None and port != {"http": 80, "https": 443}[scheme]:
        raise ValueError("Only standard web ports open from a phone.")
    try:
        host = parts.hostname.encode("idna").decode("ascii").lower().rstrip(".")
    except UnicodeError as error:
        raise ValueError("That isn't a valid web hostname.") from error
    local_suffixes = (".ts.net", ".local", ".internal", ".lan", ".home", ".arpa", ".localhost")
    if not host or host.casefold() in _own_names() or ("." + host).endswith(local_suffixes):
        raise ValueError("Links to this PC don't open from a phone.")
    # Browsers read 2130706433, 127.1 or 0x7f.0.0.1 as 127.0.0.1: a host made only of digits, dots or hex parts must
    # be a plain four-part address, or it isn't opened.
    if re.fullmatch(r"[0-9a-fx.]+", host) and re.search(r"\d", host) and ":" not in host:
        if not re.fullmatch(r"(25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)(\.(25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)){3}", host):
            raise ValueError("That address isn't a plain one, so it isn't opened.")
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        if parts.netloc.startswith("["):
            raise ValueError("That isn't a valid IP address.") from None
        versions = []
        for attempt in range(2):
            if attempt:
                time.sleep(0.05)
            try:
                found = {ipaddress.ip_address(info[4][0].split("%", 1)[0])
                         for info in socket.getaddrinfo(host, None)}
            except OSError as error:
                raise ValueError(f"{ASSISTANT_NAME} couldn't resolve that web hostname.") from error
            if not found:
                raise ValueError(f"{ASSISTANT_NAME} couldn't resolve that web hostname.")
            for resolved in found:
                _refuse_address(resolved)
            versions.append({resolved.version for resolved in found})
        if versions[0] != versions[1]:
            raise ValueError("The web hostname returned different address families.")
    else:
        _refuse_address(address)
    shown = f"[{host}]" if ":" in host else host  # IPv6 keeps its brackets
    netloc = shown if port is None else f"{shown}:{port}"
    return urlunsplit((scheme, netloc, parts.path, parts.query, parts.fragment)), host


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
    if sys.platform == "darwin":
        from . import macos_system

        macos_system.open_link(url)
        return host
    if sys.platform.startswith("linux"):
        from . import linux_system

        linux_system.open_link(url)
        return host
    if not hasattr(os, "startfile"):
        raise OSError("Opening links on the PC is not available on this system.")
    os.startfile(url)  # the default browser; no shell, so nothing in the link is run as a command
    return host


def press_media(action):
    """One of the PC's media keys (a fixed set)."""
    import ctypes

    code = MEDIA_KEYS.get(action)
    if code is None:
        raise ValueError(f"Unknown media action. Use one of: {', '.join(MEDIA_KEYS)}.")
    if sys.platform == "darwin":
        from . import macos_system

        macos_system.press_media(action)
        return
    if not hasattr(ctypes, "windll"):
        raise OSError("The PC's media keys are not available on Linux yet.")
    user32 = ctypes.windll.user32
    user32.keybd_event(code, 0, 0, 0)
    user32.keybd_event(code, 0, 2, 0)  # KEYEVENTF_KEYUP


# ---------------------------------------------------------------- a file from the PC to the phone

def outbox_add(device_id, path, now=None):
    """A one-time download for one device of a file the owner picked at the PC: C5's path rules (canonical path,
    no links, nothing in Iris's folders). Returns {"token", "name", "size"}."""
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
            raise PermissionError(f"{ASSISTANT_NAME}'s own files can't be sent.")
    token = secrets.token_urlsafe(24)
    with _lock:
        for old in [t for t, item in _outbox.items() if item["expires"] < now]:
            del _outbox[old]
        _outbox[token] = {"path": str(target), "device": device_id, "expires": now + OUTBOX_SECONDS,
                          "name": target.name}
    return {"token": token, "name": target.name, "size": target.stat().st_size}


def send_file(device_id, path):
    """Offer a PC file to one device: a one-time address, queued as a notification there. Returns {"name", "size"}."""
    from . import device_commands

    sent = outbox_add(device_id, path)
    device_commands.queue(device_id, "file", url=f"/app/outbox/{sent['token']}", name=sent["name"], size=sent["size"])
    return {"name": sent["name"], "size": sent["size"]}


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

    threading.Thread(target=show, daemon=True, name="iris-battery-toast").start()
    return True
