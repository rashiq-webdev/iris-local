"""Commands from the PC to one paired device (Jarvis Connect), delivered on the app's events feed.

One queue per device. Every command has a kind (which decides the grant it needs, re-checked at delivery) and an
expiry: a ring queued while the phone was offline never goes off hours later. Queuing wakes the device's waiting
events poll. Memory only.
"""
from collections import deque
import threading
import time

from . import app_devices, connect_input, state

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
    "input": ("input_share", 1),         # C11: live session only, including the opening handshake
}


def grants():
    """Every grant some command kind needs (the events feed hands out commands to a device with any of them)."""
    return sorted({grant for grant, _ in KINDS.values()})


MAX_PER_DEVICE = 50
# While Jarvis is paused (emergency stop) only commands that end something are delivered.
WHILE_PAUSED = {"ring_stop", "hangup"}

_lock = threading.Lock()
_queues = {}
_inputs = {}


class InputChannel:
    """Feed lifecycle messages and an application-acknowledged socket for one local start."""

    WINDOW = 4  # Four ordinary moves in flight and one replaceable position (~85 ms at 60 Hz).
    ACK_SECONDS = 1.5

    def __init__(self, device, session):
        self.device = device
        self.session = session
        self.period = app_devices.online_period(device)
        self.pending = []
        self.deadline = 0
        self.closed = False
        self.notify = None
        self.ack_deadline = None
        self.move = None
        # Each discrete transition retains the absolute position it needs.
        self.transitions = deque()
        # Deadlines stay live until the phone acknowledges application.
        self.inflight = deque()
        self.sent = 0
        self.acked = 0
        self.failed = False
        with _lock:
            for target, old in tuple(_inputs.items()):
                if old.closed and time.monotonic() >= old.deadline:
                    del _inputs[target]
            _inputs[device] = self

    def _eligible(self):
        return (self.period is not None and app_devices.online_period(self.device) == self.period
                and app_devices.allowed(self.device, KINDS["input"][0]))

    _CHECK_SECONDS = 0.25  # settings and the device registry are read from disk: at most four times a second

    def _ready(self, fresh=False):
        if not (_inputs.get(self.device) is self and not self.failed and not self.closed
                and (not self.pending or time.monotonic() < self.deadline)):
            return False
        now = time.monotonic()
        if ((self.ack_deadline is not None and now >= self.ack_deadline)
                or (self.transitions and now >= self.transitions[0][0])
                or any(due is not None and now >= due for due in self.inflight)):
            return False
        if fresh or now >= getattr(self, "_checked_until", 0.0):
            # Grant, presence, pause and safe mode: re-checked every 250 ms instead of on every input event (100+
            # a second), which made the server fall behind and end sessions (hardware test 2026-11-30).
            self._checked_ok = (self._eligible() and not state.paused()
                                and state.load_settings().get("mode") != "safe")
            self._checked_until = now + self._CHECK_SECONDS
        return self._checked_ok

    def ready(self):
        with _lock:
            return self._ready()

    def expect_socket(self):
        with _lock:
            self.ack_deadline = time.monotonic() + self.ACK_SECONDS

    def attach(self, notify):
        with _lock:
            if self.notify is not None or self.ack_deadline is None or not self._ready(fresh=True):
                return False
            self.notify = notify
            self.ack_deadline = time.monotonic() + self.ACK_SECONDS
            return True

    def send_frames(self, frames):
        with _lock:
            if self.notify is None or not self._ready():
                return False
            due = time.monotonic() + KINDS["input"][1]
            for frame in frames:
                if connect_input.unpack_event(frame)[1] == connect_input.Kind.MOVE:
                    self.move = frame
                else:
                    packet = (self.move or b"") + frame
                    self.transitions.append((due, packet))
                    self.move = None
            self.notify()
            return True

    def next_packet(self):
        """One or two nine-byte frames. Only the socket writer reserves packets."""
        with _lock:
            if not self._ready():
                raise ValueError("Input channel ended")
            if len(self.inflight) >= self.WINDOW:
                return None
            if self.transitions:
                due, packet = self.transitions.popleft()
            elif self.move is not None:
                due, packet = None, self.move
                self.move = None
            else:
                return None
            self.inflight.append(due)
            self.sent += 1
            return packet

    def acknowledge(self, number):
        with _lock:
            if (not self._ready() or self.notify is None
                    or not self.acked <= number <= self.sent):
                return False
            if number > self.acked:
                for _ in range(number - self.acked):
                    self.inflight.popleft()
                self.acked = number
                self.notify()
            self.ack_deadline = time.monotonic() + self.ACK_SECONDS
            return True

    def _close_socket(self):
        self.transitions.clear()
        self.inflight.clear()
        self.move = None
        if self.notify is not None:
            self.notify()
            self.notify = None

    def _append(self, op, data):
        if not self.pending:
            self.deadline = time.monotonic() + KINDS["input"][1]
        self.pending.append({"type": "input", "session": self.session, "op": op, **data})

    def send(self, op, **data):
        with _lock:
            if op != "start":
                raise ValueError("Only start opens an input feed session.")
            if not self._ready() or len(self.pending) >= MAX_PER_DEVICE:
                self.failed = True
                self.pending.clear()
                return False
            self._append(op, data)
        app_devices.wake()
        return True

    def close(self, frames=()):
        with _lock:
            if self.closed or _inputs.get(self.device) is not self:
                return
            self.closed = True
            self._close_socket()
            self.pending.clear()
            if not self._eligible():
                del _inputs[self.device]
                return
            self._append("close", {"frames": [frame.hex() for frame in frames]})
        app_devices.wake()

    def _take(self):
        if self.closed:
            deliver = time.monotonic() < self.deadline and self._eligible()
            del _inputs[self.device]
        else:
            deliver = self._ready(fresh=True)
            if not deliver:
                self.failed = True
        items, self.pending = self.pending, []
        return items if deliver else []


def queue(device_id, kind, **data):
    """Queue a command for this device (ValueError for an unknown kind). Wakes its events poll."""
    from . import app_devices

    if kind not in KINDS:
        raise ValueError(f"unknown command {kind!r}")
    if kind == "input":
        raise ValueError("Input requires a live input-sharing session.")
    with _lock:
        _queues.setdefault(device_id, deque(maxlen=MAX_PER_DEVICE)).append(
            {"type": kind, **data, "_expires": time.time() + KINDS[kind][1]})
    app_devices.wake()


def has(device_id):
    with _lock:
        channel = _inputs.get(device_id)
        return bool(_queues.get(device_id) or (channel and channel.pending))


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
    with _lock:
        channel = _inputs.get(device_id)
        if channel and channel.pending:
            out.extend(channel._take())
    return out


def clear(device_id=None):
    with _lock:
        if device_id:
            _queues.pop(device_id, None)
            _inputs.pop(device_id, None)
        else:
            _queues.clear()
            _inputs.clear()
