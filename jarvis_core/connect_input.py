"""Platform-independent C11 input stream, version 1.

Construct one instance per authorized session. Serialize its calls on one owner loop.
Times are local, nondecreasing monotonic milliseconds. Send returned frames in order.
"""

from dataclasses import dataclass
from enum import IntEnum
from struct import Struct


GRANT = "input_share"
DWELL_MS = 250
# A minute without input hands control back (owner's choice 2026-11-30; was 5 s, which ended sharing whenever the owner
# paused to read the phone). A quiet link still ends it at once: the phone stops after 1.5 s without a server ping
# (InputShare.kt SOCKET_TIMEOUT_MS) and the PC capture exits after 500 ms without the server.
IDLE_MS = 60_000
MOVE_MS = 17
FRAME = Struct("!IBHH")
LAST_SEQ = (1 << 32) - 1
EDGES = {"left": "right", "right": "left", "top": "bottom", "bottom": "top"}


class Kind(IntEnum):
    MOVE = 1
    KEY = 2
    BUTTON = 3
    WHEEL = 4
    RELEASE = 5


def _uint(value, limit):
    return type(value) is int and 0 <= value <= limit


def _valid(kind, a, b):
    if not (_uint(a, 65535) and _uint(b, 65535)):
        return False
    if kind == Kind.MOVE:
        return True
    if kind == Kind.KEY:
        return (4 <= a <= 115 or 224 <= a <= 231) and b in (0, 1)
    if kind == Kind.BUTTON:
        return 1 <= a <= 3 and b in (0, 1)
    if kind == Kind.WHEEL:
        return 1 <= a <= 15 and b in (0, 1)
    return kind == Kind.RELEASE and a == b == 0


def pack_event(seq, kind, a=0, b=0):
    kind = Kind(kind)
    if not _uint(seq, LAST_SEQ) or seq == 0 or not _valid(kind, a, b):
        raise ValueError("Invalid input frame")
    return FRAME.pack(seq, kind, a, b)


def unpack_event(frame):
    if type(frame) is not bytes or len(frame) != FRAME.size:
        raise ValueError("Expected a nine-byte input frame")
    seq, code, a, b = FRAME.unpack(frame)
    kind = Kind(code)
    if not seq or not _valid(kind, a, b):
        raise ValueError("Invalid input frame")
    return seq, kind, a, b


@dataclass(frozen=True)
class Screen:
    width: int
    height: int

    def __post_init__(self):
        if not all(_uint(n, 65536) and n for n in (self.width, self.height)):
            raise ValueError("Screen dimensions must be 1 to 65536 pixels")

    def clamp(self, x, y):
        if type(x) is not int or type(y) is not int:
            raise ValueError("Expected integer pixels")
        return min(max(x, 0), self.width - 1), min(max(y, 0), self.height - 1)


def map_point(x, y, source, target):
    """Map inclusive pixel endpoints, rounding to the nearest target pixel."""
    x, y = source.clamp(x, y)

    def scale(pixel, size, dest_size):
        if size == 1:
            return 0
        return (pixel * (dest_size - 1) + (size - 1) // 2) // (size - 1)

    return scale(x, source.width, target.width), scale(y, source.height, target.height)


def _across(edge, point, source, target):
    x, y = map_point(*point, source, target)
    if edge == "right":
        return 0, y
    if edge == "left":
        return target.width - 1, y
    if edge == "bottom":
        return x, 0
    return x, target.height - 1


class _Budget:
    """One frame costs 1000 credits. Integer accounting preserves partial refills."""

    def __init__(self):
        self.at = None
        self.credit = 32000

    def take(self, now):
        if self.at is not None:
            self.credit = min(32000, self.credit + (now - self.at) * 120)
        self.at = now
        if self.credit < 1000:
            return False
        self.credit -= 1000
        return True


class InputShare:
    """Sender for one PC-selected target. The adapter owns authorization and capture."""

    def __init__(self, edge, local, remote):
        if edge not in EDGES:
            raise ValueError("Choose left, right, top or bottom")
        self.edge = edge
        self.local = local
        self.remote = remote
        self.phase = "armed"
        self.reason = None
        self.return_point = None
        self.position = None
        self._edge_since = None
        self._last_input = None
        self._last_move = None
        self._sent_point = None
        self._seq = 0
        self._budget = _Budget()

    def stop(self, reason):
        """Immediate local release for either hotkey, disconnect, revoke or shutdown."""
        if self.phase == "closed":
            return ()
        self.phase = "closed"
        self.reason = reason
        if self._seq == 0:
            return ()
        self._seq += 1
        return (pack_event(self._seq, Kind.RELEASE),)

    def local_point(self, x, y, now):
        """Sample monitor-relative pixels. A sample outside the monitor cancels dwell."""
        if self.phase != "armed":
            return ()
        inside = self.local.clamp(x, y) == (x, y)
        on_edge = {"left": x == 0, "right": x == self.local.width - 1,
                   "top": y == 0, "bottom": y == self.local.height - 1}
        if not inside or not on_edge[self.edge]:
            self._edge_since = None
        elif self._edge_since is None:
            self._edge_since = now
        elif now - self._edge_since >= DWELL_MS:
            self.phase = "sharing"
            self.position = _across(self.edge, (x, y), self.local, self.remote)
            self._last_input = now
            return self._move(now)
        return ()

    def _send(self, kind, a, b, now):
        if self._seq >= LAST_SEQ - 1 or not self._budget.take(now):
            return self.stop("limit")
        # Entry establishes sequence 1. Absolute positions within the same
        # discrete sequence can replace one another, including the entry move.
        if kind != Kind.MOVE or self._seq == 0:
            self._seq += 1
        return (pack_event(self._seq, kind, a, b),)

    def _move(self, now):
        if self.position == self._sent_point:
            return ()
        self._sent_point = self.position
        self._last_move = now
        return self._send(Kind.MOVE, *self.position, now)

    def _expired(self, now):
        return self.phase == "sharing" and now - self._last_input >= IDLE_MS

    def poll(self, now):
        if self._expired(now):
            return self.stop("timeout")
        if self.phase == "sharing" and now - self._last_move >= MOVE_MS:
            return self._move(now)
        return ()

    def motion(self, x, y, now):
        """Proposed target pixels before clamping, computed from PC mouse movement."""
        if self.phase != "sharing":
            return ()
        if self._expired(now):
            return self.stop("timeout")
        point = self.remote.clamp(x, y)
        crossed = {"right": x < 0, "left": x >= self.remote.width,
                   "bottom": y < 0, "top": y >= self.remote.height}
        if crossed[self.edge]:
            self.return_point = _across(EDGES[self.edge], point, self.remote, self.local)
            return self.stop("edge")
        self._last_input = now
        self.position = point
        return self.poll(now)

    def input(self, kind, a, b, now):
        """Forward a discrete transition at the most recent pointer position."""
        if self.phase != "sharing":
            return ()
        if self._expired(now):
            return self.stop("timeout")
        if kind not in (Kind.KEY, Kind.BUTTON, Kind.WHEEL) or not _valid(kind, a, b):
            return self.stop("invalid")
        self._last_input = now
        frames = self._move(now)
        if self.phase == "closed":
            return frames
        return frames + self._send(kind, a, b, now)


class Receiver:
    """Adapter applies accepted events and supplies idempotent cleanup of all held input."""

    def __init__(self, screen, apply, release_all):
        self.screen = screen
        self.apply = apply
        self.release_all = release_all
        self.closed = False
        self._seq = 0
        self._last = None
        self._budget = _Budget()

    def close(self):
        if not self.closed:
            self.closed = True
            self.release_all()

    def poll(self, now):
        if self._last is not None and now - self._last >= IDLE_MS:
            self.close()

    def receive(self, frame, now):
        self.poll(now)
        if self.closed:
            return
        try:
            seq, kind, a, b = unpack_event(frame)
            expected = max(1, self._seq) if kind == Kind.MOVE else self._seq + 1
            if seq != expected:
                raise ValueError("Input sequence interrupted")
            if kind == Kind.RELEASE:
                self.close()
                return
            if seq == LAST_SEQ or not self._budget.take(now):
                raise ValueError("Input stream limit reached")
            if not self._seq and kind != Kind.MOVE:
                raise ValueError("Missing entry position")
            if kind == Kind.MOVE and self.screen.clamp(a, b) != (a, b):
                raise ValueError("Position outside target screen")
            self._seq = seq
            self._last = now
            self.apply(kind, a, b)
        except Exception:
            self.close()
            raise
