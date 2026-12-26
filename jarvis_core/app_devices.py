"""The Jarvis Android app: device keys and the notification feed it listens on.

After the user signs in once with the call PIN inside the app, the app asks for a device key (POST /app/register).
Only a hash of the key is kept here (%LOCALAPPDATA%\\OpenJarvisLocal\\app-devices.json); the app stores the key in its
private storage and sends it as X-Jarvis-Device. Keys last 180 days and can all be revoked at once
(`iris-settings app-devices clear`, or "Forget app devices" in the HUD).

Jarvis Connect (C1, 2026-11-27): each paired device also has a type, what it reports about itself (OS, model, battery),
the owner's settings for it (name, trusted, preferred) and its own permission grants (CAPABILITIES). A device can do
only what it was granted; permissions.authorize and web.capability_refused check it. Devices paired before Connect
keep exactly what the phone app could do (LEGACY_GRANTS). A new pairing can only talk to the assistant (DEFAULT_GRANTS)
until the owner switches more on in My devices.

C2: a device paired with a pairing code (connect_pairing) has its public key pinned ("public_key"); one paired the
old way can offer a key (offer_key), which the owner accepts at the PC. Presence (online, over which connection) is
kept in memory from every request the device makes; the app's events long-poll keeps it fresh.

Notifications: everything jarvis_push sends (Claude needs you, task finished, reminders, approvals) is also put on an
in-memory feed that the app's background service long-polls over Tailscale, so it doesn't depend on Chrome push.
"""
from collections import deque
from datetime import datetime, timedelta
import hashlib
import hmac
import json
import secrets
import threading
import time

from . import state
from .branding import ASSISTANT_NAME

FILE = state.ROOT / "app-devices.json"
KEY_DAYS = 180
_lock = threading.Lock()
_events = deque(maxlen=200)
_event_cond = threading.Condition()
# Event ids start at the clock, so they keep growing over a restart: a phone that still holds an id from before it gets the
# events it has not seen, instead of an empty answer that skips them.
_counter = {"id": int(time.time())}


def _hash(token):
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _load():
    try:
        data = json.loads(FILE.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except (OSError, ValueError):
        return []


MAX_DEVICES = 5  # default limit (v2 2.8): a stolen session can't mint keys without limit; setting connect_max_devices
SEEN_EVERY = 300  # seconds between last_seen updates (a write per request would be wasteful)


# What a paired device may be allowed to do (Jarvis Connect C1). The labels are shown in Jarvis Desktop > Devices.
CAPABILITIES = {
    "assistant": f"Talk to {ASSISTANT_NAME} and answer its questions",
    "screen.view": "See the PC screen",
    "screen.input": "Control the PC with mouse and keyboard",
    "screen.secure": "See the PC's lock screen and Windows permission prompts (view only)",  # off by default
    "screen.secure.control": "Tap and type on the PC's lock screen (the phone must also be enrolled by an administrator)",  # off by default
    "agents": "Message and answer Claude Code and Codex",
    "pc.power": "Unlock or switch the PC's account (personal feature)",
    "privacy": "Turn Privacy Mode on and off",
    "files.read": "Browse and download shared PC files",
    "files.write": "Upload, rename and delete in shared PC folders",
    "clipboard": "Share the clipboard",
    "notifications": "Show phone notifications on the PC",
    "calls": "Calls and messages from the PC",
    "audio": "Stream audio between devices",
    "camera": "Use the camera from the PC",
    "microphone": "Use the microphone as the PC's microphone",
    "mirror": "Show this phone's screen on the PC",
    "phone.control": "Let the PC control this phone (taps, swipes, Back/Home)",
    "input_share": "Share keyboard and mouse",
    "pc_audio": "Listen to PC sound",                                   # C13 (preview)
    "pc_mic": "Hear this PC's microphone",
    "pc_cam": "See this PC's camera",                                  # off by default; needs the PC-side switch too
    "pc_speak": "Talk through this PC's speakers",                      # off by default (owner, 2026-12-01)
    "extended_display": "Use this device as an extended display",       # C12 (preview, routes not registered yet)
    "continuity": "Send links, text and files; ring the phone; media controls",
    "models": "Download, delete and switch AI models on the PC",       # AI Hub on the phone; off by default
}
DEFAULT_GRANTS = ("assistant",)  # what a new pairing starts with
# What the phone app could do before Connect: only for devices paired back then, whose entry has no "grants" at all.
LEGACY_GRANTS = ("assistant", "screen.view", "screen.input", "agents", "pc.power")
TYPES = ("phone", "tablet", "pc")
ONLINE_SECONDS = 90  # a device that made a request this recently is shown as online
_presence = {}  # device id -> {"at": unix time, "transport": "tailscale" | "lan" | "local"}


def max_devices():
    """The paired-device limit (setting connect_max_devices, 1-20; default MAX_DEVICES)."""
    try:
        value = int(state.load_settings().get("connect_max_devices") or MAX_DEVICES)
    except (TypeError, ValueError):
        value = MAX_DEVICES
    return max(1, min(20, value))


def grants_of(item):
    if "grants" not in item:
        return list(LEGACY_GRANTS)
    grants = item["grants"]  # anything but a list is a damaged entry: nothing is allowed
    return [g for g in grants if isinstance(g, str) and g in CAPABILITIES] if isinstance(grants, list) else []


def _id(device):
    return device.get("id") or device["hash"][:12]  # devices paired before v2 get a stable id from their hash


def _active(now=None):
    now = now or datetime.now(state.IST)
    return [d for d in _load() if datetime.fromisoformat(d["expires"]) > now]


def register(name, kind=None, public_key=None, grants=None, by_pin=False):
    """A new device key (shown to the app once). ValueError when the device limit is reached.

    Called with a kind and a pinned public key by pairing (connect_pairing.redeem), which gets (key, id) back;
    the old PIN sign-in (/app/register) calls it with a name and gets the key. `grants`: exactly these instead of the
    default ones. `by_pin`: only the PIN, typed on another device, stands behind it (see by_pin)."""
    if kind is not None and kind not in TYPES:
        raise ValueError(f"type must be one of {', '.join(TYPES)}")
    token = secrets.token_urlsafe(32)
    device_id = secrets.token_hex(6)
    now = datetime.now(state.IST)
    with _lock:
        devices = _active(now)
        limit = max_devices()
        if len(devices) >= limit:
            raise ValueError(f"{limit} devices are already paired. Remove one in Settings first.")
        item = {"id": device_id, "hash": _hash(token), "name": str(name or "Android")[:60],
                "created": now.isoformat(timespec="seconds"),
                "expires": (now + timedelta(days=KEY_DAYS)).isoformat(timespec="seconds"), "last_seen": "",
                "type": kind or "phone", "grants": [g for g in (DEFAULT_GRANTS if grants is None else grants) if g in CAPABILITIES],
                "trusted": False, "preferred": False}
        if public_key:
            item["public_key"] = public_key
            item["sig"] = 2  # paired since requests are signed with their body: the older signature is never accepted
        if by_pin:
            item["by_pin"] = True
        devices.append(item)
        state.atomic_write(FILE, json.dumps(devices, indent=1))
    state.audit("app_device", "registered", {"name": str(name or "Android")[:60], "pinned_key": bool(public_key)})
    return (token, device_id) if kind is not None else token


def device(token):
    """The paired device this key belongs to ({"id", "name", ...}), or None. Notes when it was last seen."""
    if not token or len(token) > 200:
        return None
    digest, now = _hash(token), datetime.now(state.IST)
    for item in _active(now):
        if hmac.compare_digest(item["hash"], digest):
            seen = item.get("last_seen") or ""
            if not seen or (now - datetime.fromisoformat(seen)).total_seconds() > SEEN_EVERY:
                _touch(_id(item), now)
            return {**item, "id": _id(item)}
    return None


def check(token):
    return device(token) is not None


def exists(device_id):
    """Whether this device is still paired (web sessions opened by a device end when it is removed)."""
    return any(_id(item) == device_id for item in _active())


def _touch(device_id, now):
    with _lock:
        devices = _load()
        for item in devices:
            if _id(item) == device_id:
                item["id"] = device_id
                item["last_seen"] = now.isoformat(timespec="seconds")
        state.atomic_write(FILE, json.dumps(devices, indent=1))


def mark_seen(device_id, transport):
    """Presence: this device just made a request over this connection (memory only; no write per request)."""
    import time

    with _lock:
        now = time.time()
        old = _presence.get(device_id)
        same = old and old["transport"] == transport and 0 <= now - old["at"] < ONLINE_SECONDS
        period = old.get("period", old["at"]) if same else object()
        _presence[device_id] = {"at": now, "transport": transport, "period": period}


def online_period(device_id):
    """An in-memory identity for one uninterrupted period of presence on one transport."""
    import time

    seen = _presence.get(device_id)
    if seen and 0 <= time.time() - seen["at"] < ONLINE_SECONDS:
        return seen.get("period", seen["at"])
    return None


def presence(device_id):
    import time

    seen = _presence.get(device_id)
    online = bool(seen and time.time() - seen["at"] < ONLINE_SECONDS)
    return {"online": online, "transport": seen["transport"] if online else ""}


def signs_v2(device_id):
    """This device has sent a signature that covers the body: from now on the older form is refused for it."""
    with _lock:
        items = _load()
        target = next((d for d in items if _id(d) == device_id), None)
        if target is not None and target.get("sig") != 2:
            target["sig"] = 2
            state.atomic_write(FILE, json.dumps(items, indent=1))


def identity(item):
    """The pinned key's state for the owner: pinned (with fingerprint), offered (waiting for the owner), or none."""
    from . import connect_identity

    if item.get("public_key"):
        return {"state": "pinned", "fingerprint": connect_identity.fingerprint(item["public_key"])}
    if item.get("offered_key"):
        return {"state": "offered", "fingerprint": connect_identity.fingerprint(item["offered_key"])}
    return {"state": "none", "fingerprint": ""}


def public_key(device_id):
    item = next((d for d in _active() if _id(d) == device_id), None)
    return (item or {}).get("public_key") or ""


def offer_key(device_id, key):
    """A device paired the old way offers its public key. It is pinned only when the owner accepts it at the PC
    (update(accept_key=True)); a device that already has a pinned key can't swap it (pair again instead)."""
    from . import connect_identity

    key = connect_identity.normalize(key)
    with _lock:
        items = _load()
        target = next((d for d in items if _id(d) == device_id), None)
        if target is None:
            raise LookupError("No such device.")
        if target.get("public_key"):
            if target["public_key"] == key:
                return "pinned"
            raise ValueError("This device already has a pinned key. Remove it and pair it again to change it.")
        if target.get("declined_key") == key:
            return "declined"  # the owner said no to this key: no new offer, no new notification
        target["id"] = device_id
        target["offered_key"] = key
        state.atomic_write(FILE, json.dumps(items, indent=1))
    state.audit("connect_device", "key_offered", {"id": device_id[:20], "key": connect_identity.fingerprint(key)})
    return "offered"


def _public(item):
    """A device as shown to the owner (never the key hash or the keys themselves)."""
    return {"id": _id(item), "name": item["name"], "created": item["created"], "expires": item["expires"],
            "last_seen": item.get("last_seen", ""), "type": item.get("type", "phone"),
            "trusted": bool(item.get("trusted")), "by_pin": bool(item.get("by_pin")), "preferred": bool(item.get("preferred")),
            "grants": grants_of(item), "status": item.get("status") or {}, "identity": identity(item),
            **presence(_id(item))}


def devices():
    return [_public(d) for d in _active()]


def info(device_id):
    return next((_public(d) for d in _active() if _id(d) == device_id), None)


def allowed(device_id, capability):
    """Whether this paired device was granted this capability (False for an unknown or removed device)."""
    if capability not in CAPABILITIES:
        raise ValueError(f"unknown capability {capability!r}")
    item = next((d for d in _active() if _id(d) == device_id), None)
    return item is not None and capability in grants_of(item)


def by_pin(device_id):
    """Whether this device got its key with only the PIN and the owner has not vouched for it at the PC yet (Trusted on, or its
    security key accepted). It may not say yes to a waiting action. Devices from before this mark have none."""
    item = next((d for d in _active() if _id(d) == device_id), None)
    return item is not None and bool(item.get("by_pin"))


def mic_grant(device_id):
    """Name and revocation generation from one registry snapshot."""
    item = next((d for d in _active() if _id(d) == device_id), None)
    if item is None or "pc_mic" not in grants_of(item):
        return None
    return str(item.get("name") or "Paired phone"), item.get("pc_mic_epoch")


def cam_grant(device_id):
    """Name and revocation generation of a device that may see the PC camera, from one registry snapshot (else None)."""
    item = next((d for d in _active() if _id(d) == device_id), None)
    if item is None or "pc_cam" not in grants_of(item):
        return None
    return str(item.get("name") or "Paired phone"), item.get("pc_cam_epoch")


def update(device_id, *, name=None, trusted=None, preferred=None, grants=None, kind=None, accept_key=None):
    """The owner's changes to one device (only from the PC: see permissions "connect.device"). Returns the device."""
    if grants is not None and (not isinstance(grants, list) or any(g not in CAPABILITIES for g in grants)):
        raise ValueError(f"grants must be from: {', '.join(CAPABILITIES)}")
    if kind is not None and kind not in TYPES:
        raise ValueError(f"type must be one of {', '.join(TYPES)}")
    if name is not None and not str(name).strip():
        raise ValueError("Give the device a name.")
    with _lock:
        items = _load()
        target = next((d for d in items if _id(d) == device_id), None)
        if target is None:
            raise LookupError("No such device.")
        before = grants_of(target)
        if name is not None:
            target["name"] = str(name).strip()[:60]
        if trusted is not None:
            target["trusted"] = bool(trusted)
            if trusted is True:
                target.pop("by_pin", None)
        if kind is not None:
            target["type"] = kind
        if grants is not None:
            if "pc_mic" in before and "pc_mic" not in grants:
                target["pc_mic_epoch"] = secrets.token_hex(12)
            if "pc_cam" in before and "pc_cam" not in grants:
                target["pc_cam_epoch"] = secrets.token_hex(12)
            target["grants"] = sorted(set(grants))
        if preferred is not None:
            for item in items:  # one preferred device at a time
                item["preferred"] = False
            target["preferred"] = bool(preferred)
        key_change = ""
        if accept_key is not None:
            if not target.get("offered_key"):
                raise ValueError("This device hasn't offered a key.")
            if accept_key is True:
                target["public_key"] = target["offered_key"]
                target["sig"] = 2  # a newly pinned key, as in register: the older signature is never accepted
                target.pop("declined_key", None)
                target.pop("by_pin", None)  # the owner compared the key's code at the PC
                key_change = "accepted"
            else:
                target["declined_key"] = target["offered_key"]
                key_change = "declined"
            del target["offered_key"]
        target["id"] = device_id
        state.atomic_write(FILE, json.dumps(items, indent=1))
    detail = {"id": device_id[:20]}
    if grants is not None:
        detail.update(added=sorted(set(grants) - set(before)), removed=sorted(set(before) - set(grants)))
    if key_change:
        detail["key"] = key_change
    state.audit("connect_device", "updated", detail)
    return info(device_id)


STATUS_FIELDS = {"battery": int, "charging": bool, "os": str, "model": str, "app_version": str, "network": str}


def report(device_id, status):
    """What a device says about itself (battery, OS, model, app version, network), checked and kept short."""
    clean = {}
    for key, kind in STATUS_FIELDS.items():
        value = (status or {}).get(key)
        if value is None:
            continue
        if kind is int:
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                continue
            value = max(0, min(100, int(value)))
        elif kind is bool:
            value = value is True
        else:
            value = str(value)[:60]
        clean[key] = value
    clean["at"] = datetime.now(state.IST).isoformat(timespec="seconds")
    with _lock:
        items = _load()
        for item in items:
            if _id(item) == device_id:
                item["id"] = device_id
                item["status"] = clean
        state.atomic_write(FILE, json.dumps(items, indent=1))
    return clean


def revoke(device_id):
    """Remove one paired device (its key stops working at once). False when there was no such device."""
    with _lock:
        devices = _load()
        kept = [item for item in devices if _id(item) != device_id]
        if len(kept) == len(devices):
            return False
        state.atomic_write(FILE, json.dumps(kept, indent=1))
    state.audit("app_device", "revoked", {"id": str(device_id)[:20]})
    return True


def revoke_all():
    with _lock:
        state.atomic_write(FILE, "[]")
    state.audit("app_device", "revoked_all", {})


def publish(kind, title, body, speak=""):
    """Put a notification on the app feed (called for everything Jarvis would push)."""
    with _event_cond:
        _counter["id"] += 1
        _events.append({"id": _counter["id"], "kind": kind, "title": title[:80], "body": body[:240],
                        "speak": (speak or "")[:400], "time": datetime.now(state.IST).strftime("%H:%M")})
        _event_cond.notify_all()


def wake():
    """Wake every waiting events poll (a device-specific command was queued: Connect C6)."""
    with _event_cond:
        _event_cond.notify_all()


def wait(since, timeout=25.0, ready=None):
    """Events newer than `since` (an event id), waiting up to `timeout` seconds for the first one, or until
    `ready()` is true (a command waits for this device).

    The returned "latest" lets a new app start from now instead of replaying old events (since=-1)."""
    import time

    deadline = time.monotonic() + timeout
    with _event_cond:
        if since < 0:
            return {"events": [], "latest": _counter["id"]}
        while True:
            fresh = [event for event in _events if event["id"] > since]
            if fresh or since > _counter["id"] or (ready is not None and ready()):
                return {"events": fresh, "latest": _counter["id"]}
            left = deadline - time.monotonic()
            if left <= 0:
                return {"events": [], "latest": _counter["id"]}
            _event_cond.wait(left)
