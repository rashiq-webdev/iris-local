"""Commands from the PC to one paired device (Jarvis Connect), delivered on the app's events feed.

One queue per device. Every command has a kind (which decides the grant it needs, re-checked at delivery) and an
expiry: a ring queued while the phone was offline never goes off hours later. Queuing wakes the device's waiting
events poll. Memory only.
"""
from collections import deque
import threading
import time

# kind -> (grant the device needs at delivery, seconds the command stays valid)
KINDS = {
    "dismiss": ("notifications", 300),   # C6: dismiss one notification on the phone
    "link": ("continuity", 3600),        # C9: a link from the PC (a notification on the phone)
    "text": ("continuity", 3600),        # C9: text from the PC (a notification with Copy)
    "file": ("continuity", 600),         # C9: a file from the PC (a one-time download)
    "ring": ("continuity", 60),          # C9: ring the phone (the phone's own switch decides)
    "ring_stop": ("continuity", 60),
    "media": ("continuity", 30),         # C9: play/pause/next/previous on the phone (the phone's switch decides)
    "dial": ("calls", 60),               # C10: call a number from the phone (confirmed at the PC; the phone's switch)
    "answer": ("calls", 30),             # C10: answer the ringing call
    "decline": ("calls", 30),            # C10: decline the ringing call
    "hangup": ("calls", 60),             # C10: end the call
    "reply": ("calls", 300),             # C10: reply through a notification's own reply action
}


def grants():
    """Every grant some command kind needs (the events feed hands out commands to a device with any of them)."""
    return sorted({grant for grant, _ in KINDS.values()})


MAX_PER_DEVICE = 50
# While Jarvis is paused (emergency stop) only commands that end something are delivered.
WHILE_PAUSED = {"ring_stop", "hangup"}

_lock = threading.Lock()
_queues = {}


def queue(device_id, kind, **data):
    """Queue a command for this device (ValueError for an unknown kind). Wakes its events poll."""
    from . import app_devices

    if kind not in KINDS:
        raise ValueError(f"unknown command {kind!r}")
    with _lock:
        _queues.setdefault(device_id, deque(maxlen=MAX_PER_DEVICE)).append(
            {"type": kind, **data, "_expires": time.time() + KINDS[kind][1]})
    app_devices.wake()


def has(device_id):
    with _lock:
        return bool(_queues.get(device_id))


def take(device_id, now=None):
    """The device's commands that are still fresh and still allowed (each kind's grant, checked now)."""
    from . import app_devices

    from . import state

    now = now or time.time()
    with _lock:
        items = list(_queues.pop(device_id, ()))
    paused = state.paused()
    out = []
    allowed = {}
    for item in items:
        if item["_expires"] < now:
            continue
        if paused and item["type"] not in WHILE_PAUSED:
            continue  # emergency stop: dropped, not held (it must not go off after Resume either)
        grant = KINDS[item["type"]][0]
        if grant not in allowed:
            allowed[grant] = app_devices.allowed(device_id, grant)
        if allowed[grant]:
            out.append({key: value for key, value in item.items() if not key.startswith("_")})
    return out


def clear(device_id=None):
    with _lock:
        if device_id:
            _queues.pop(device_id, None)
        else:
            _queues.clear()
