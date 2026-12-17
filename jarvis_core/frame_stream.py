"""A model-facing, change-gated screen frame source (lane R4, flag `screen_stream`; docs/intelligence/SCREEN_STREAM.md).

The model never needs every frame of the screen, only a recent one that is known to be current. This keeps a few
downscaled frames in memory, keeps a new one only when the screen changed (a 96x60 grayscale thumbnail compare) or a
heartbeat is due, and tells the caller how old the newest one is and where it changed.

The change-gate and ring-buffer ideas come from Freefall (MIT, github.com/walidboulanouar/freefall, capture/gate.py and
capture/ring.py); this module is written fresh for Iris and copies none of that code.

Rules this module keeps:
  * Frames live in memory only. Nothing here writes a frame to disk or to a log; the ring is emptied by stop().
  * Pipeline order: grab -> downscale -> Private mask -> gate -> ring. The mask is applied before anything is gated or
    stored, so neither the gate nor the changed rectangle can leak activity outside the shared app.
  * Private mode (one app, by process name): everything outside that app's visible window regions is black. When the
    app has no visible window, or the window list cannot be read, the frame is black or the step fails. It never falls
    back to the full screen.
  * Hard limits: a frames-per-second cap that applies to every caller, a maximum run time, and an idle stop.
  * Every frame carries its scale and the virtual-screen origin, so a point in the frame maps back to a physical pixel
    (Frame.to_screen) and a point on the screen maps to the frame (Frame.from_screen).

Pure Python plus Pillow; the screen grab, window list and monitor list are injected (jarvis_core/screen_probe.py has the
Windows ones), so every rule here is tested with fake ones.
"""
from collections import deque
from dataclasses import dataclass, field
import math
import threading
import time

from PIL import Image, ImageChops

THUMB = (96, 60)
CELL_DELTA = 24            # a thumbnail pixel counts as changed when it moved by at least this (0-255)
MIN_CHANGED_CELLS = 2      # ...and this many of them count as a change even when the mean difference is tiny
HARD_MAX_FPS = 5.0
HARD_MAX_MINUTES = 30.0


class StreamStopped(RuntimeError):
    """The stream is not running (stopped, or a hard limit ended it)."""


class PrivateModeError(RuntimeError):
    """Private mode could not be applied, so no frame is produced (it never shows the full screen instead)."""


@dataclass(frozen=True)
class Limits:
    fps: float = 2.0
    max_minutes: float = 10.0
    heartbeat_s: float = 2.0
    ring: int = 4
    long_edge: int = 1280
    idle_stop_s: float = 60.0
    threshold: float = 1.5

    def clamped(self):
        return Limits(fps=min(max(float(self.fps), 0.2), HARD_MAX_FPS),
                      max_minutes=min(max(float(self.max_minutes), 0.1), HARD_MAX_MINUTES),
                      heartbeat_s=min(max(float(self.heartbeat_s), 0.5), 30.0), ring=min(max(int(self.ring), 1), 8),
                      long_edge=min(max(int(self.long_edge), 320), 1280), idle_stop_s=max(float(self.idle_stop_s), 5.0),
                      threshold=min(max(float(self.threshold), 0.1), 50.0))


@dataclass
class Frame:
    seq: int
    taken_at: float                      # wall clock (time.time), for the user's timeline
    mono: float                          # monotonic, for ages
    image: Image.Image = field(repr=False)
    origin: tuple                        # (left, top) of the captured desktop in physical pixels
    source_size: tuple                   # physical pixels of the captured desktop
    kind: str                            # "first", "change" or "heartbeat"
    score: float = 0.0
    changed_rect: tuple | None = None    # frame pixels (l, t, r, b), an estimate from the thumbnail
    displays: tuple = ()                 # monitor numbers the change touched
    private_app: str = ""
    allowed_rects: tuple | None = None   # Private mode: visible app regions in frame pixels; None = not private

    @property
    def size(self):
        return self.image.size

    @property
    def scale(self):
        return self.image.width / max(1, self.source_size[0])

    def to_screen(self, x, y):
        """A point in this frame -> physical virtual-screen pixels."""
        scale = self.scale
        return int(round(self.origin[0] + x / scale)), int(round(self.origin[1] + y / scale))

    def from_screen(self, px, py):
        scale = self.scale
        return (px - self.origin[0]) * scale, (py - self.origin[1]) * scale

    def in_private_area(self, x, y):
        if self.allowed_rects is None:
            return True
        return any(l <= x < r and t <= y < b for l, t, r, b in self.allowed_rects)

    def meta(self, now=None):
        data = {"seq": self.seq, "width": self.image.width, "height": self.image.height, "kind": self.kind,
                "scale": round(self.scale, 4), "origin": list(self.origin)}
        if now is not None:
            data["age_s"] = round(max(0.0, now - self.mono), 2)
        if self.changed_rect:
            data["changed_rect"] = list(self.changed_rect)
        if self.displays:
            data["displays"] = list(self.displays)
        if self.private_app:
            data["private_app"] = self.private_app
        return data


def fit_size(width, height, long_edge):
    longest = max(width, height)
    if longest <= long_edge:
        return width, height
    factor = long_edge / longest
    return max(1, round(width * factor)), max(1, round(height * factor))


def thumbnail(image):
    return image.convert("L").resize(THUMB, Image.Resampling.BILINEAR)


class ChangeGate:
    """Keeps a frame when it differs enough from the last kept one, or when the heartbeat is due."""

    def __init__(self, threshold=1.5, heartbeat_s=2.0):
        self.threshold, self.heartbeat_s = threshold, heartbeat_s
        self.last = None
        self.last_kept = None

    def reset(self):
        self.last = self.last_kept = None

    def check(self, image, now):
        """(keep, kind, score, bbox) where bbox is the changed area in thumbnail cells, or None."""
        thumb = thumbnail(image)
        if self.last is None:
            self.last, self.last_kept = thumb, now
            return True, "first", 255.0, (0, 0, THUMB[0], THUMB[1])
        diff = ImageChops.difference(self.last, thumb)
        histogram = diff.histogram()
        total = sum(histogram) or 1
        score = sum(value * count for value, count in enumerate(histogram)) / total
        mask = diff.point(lambda v: 255 if v >= CELL_DELTA else 0)
        cells = mask.histogram()[255]
        changed = score >= self.threshold or cells >= MIN_CHANGED_CELLS
        beat = now - self.last_kept >= self.heartbeat_s
        if not (changed or beat):
            return False, "", score, None
        bbox = mask.getbbox() if cells else None
        self.last, self.last_kept = thumb, now
        return True, "change" if changed else "heartbeat", score, bbox


def private_mask(image, windows, process, origin, scale):
    """The frame with everything black except `process`'s visible window regions. Returns (image, allowed_rects).

    `windows` lists every top-level window from the top of the z-order down, each {"process", "rect": (l, t, r, b) in
    physical pixels, "minimized"}. Painting goes bottom-up: a window of another process blacks its area, a window of
    the shared app pastes its pixels back, so an overlapping window, a dialog or a toast of another app stays black.
    """
    target = process.casefold()
    black = Image.new("RGB", image.size, (0, 0, 0))
    allowed = []
    width, height = image.size
    for window in reversed(list(windows)):
        if window.get("minimized"):
            continue
        l, t, r, b = window["rect"]
        # Rounded inward for the app and outward for the others, so scaling never shows a pixel of another window.
        mine = str(window.get("process", "")).casefold() == target
        fx, fy = (l - origin[0]) * scale, (t - origin[1]) * scale
        gx, gy = (r - origin[0]) * scale, (b - origin[1]) * scale
        if mine:
            box = (math.ceil(fx), math.ceil(fy), math.floor(gx), math.floor(gy))
        else:
            box = (math.floor(fx), math.floor(fy), math.ceil(gx), math.ceil(gy))
        box = (max(0, box[0]), max(0, box[1]), min(width, box[2]), min(height, box[3]))
        if box[2] <= box[0] or box[3] <= box[1]:
            continue
        if mine:
            black.paste(image.crop(box), box[:2])
            allowed.append(box)
        else:
            black.paste((0, 0, 0), box)
            allowed = _subtract_all(allowed, box)
    return black, tuple(allowed)


def _subtract_all(rects, hole):
    out = []
    for rect in rects:
        out.extend(_subtract(rect, hole))
    return out


def _subtract(rect, hole):
    l, t, r, b = rect
    hl, ht, hr, hb = hole
    if hr <= l or hl >= r or hb <= t or ht >= b:
        return [rect]
    pieces = []
    if ht > t:
        pieces.append((l, t, r, ht))
    if hb < b:
        pieces.append((l, hb, r, b))
    top, bottom = max(t, ht), min(b, hb)
    if hl > l:
        pieces.append((l, top, hl, bottom))
    if hr < r:
        pieces.append((hr, top, r, bottom))
    return [p for p in pieces if p[2] > p[0] and p[3] > p[1]]


def _monitors_hit(monitors, rect, origin, scale):
    if not rect or not monitors:
        return ()
    l, t, r, b = rect
    sl, st = origin[0] + l / scale, origin[1] + t / scale
    sr, sb = origin[0] + r / scale, origin[1] + b / scale
    hits = []
    for monitor in monitors:
        ml, mt = monitor["x"], monitor["y"]
        mr, mb = ml + monitor["width"], mt + monitor["height"]
        if sl < mr and sr > ml and st < mb and sb > mt and monitor.get("number") is not None:
            hits.append(monitor["number"])
    return tuple(sorted(set(hits)))


class FrameStream:
    def __init__(self, grab, virtual_screen, windows=None, monitors=None, private_app="", limits=None,
                 clock=time.monotonic, wall=time.time, should_stop=None, sleep=time.sleep):
        self.grab = grab                      # () -> RGB PIL image of the whole desktop
        self.virtual_screen = virtual_screen  # () -> (left, top, width, height)
        self.windows = windows                # () -> top-down window dicts (needed for Private mode)
        self.monitors = monitors              # () -> [{"number","x","y","width","height"}]
        self.private_app = (private_app or "").strip().casefold()
        self.limits = (limits or Limits()).clamped()
        self.clock, self.wall, self.sleep = clock, wall, sleep
        self.should_stop = should_stop or (lambda: False)
        self.gate = ChangeGate(self.limits.threshold, self.limits.heartbeat_s)
        self._ring = deque(maxlen=self.limits.ring)
        self._lock = threading.RLock()
        self._seq = 0
        self._running = False
        self._started = self._last_grab = self._last_used = None
        self._stop_event = threading.Event()
        self._thread = None
        self.planned = None                   # the frame the model last looked at (set by the tools)
        self.last_error = ""
        self.grabs = self.kept = 0

    # ---- lifecycle -------------------------------------------------------------------------------------------
    def start(self, thread=False):
        with self._lock:
            if self._running:
                return
            if self.private_app and self.windows is None:
                raise PrivateModeError("Private mode needs the window list, which is not available here")
            self._running = True
            self._started = self._last_used = self.clock()
            self._stop_event.clear()
        if thread:
            self._thread = threading.Thread(target=self._loop, name="frame-stream", daemon=True)
            self._thread.start()

    def stop(self):
        """Stop and drop every frame (memory only: nothing was ever written)."""
        with self._lock:
            self._running = False
            self._stop_event.set()
            self._ring.clear()
            self.planned = None
            self.gate.reset()
        thread, self._thread = self._thread, None
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=2.0)

    @property
    def running(self):
        return self._running

    def touch(self):
        """A caller is still using the stream (resets the idle timer)."""
        self._last_used = self.clock()

    def _check_alive(self):
        now = self.clock()
        if not self._running:
            raise StreamStopped("the screen stream is not running")
        if self.should_stop():
            self.stop()
            raise StreamStopped("stopped (paused or emergency stop)")
        if now - self._started >= self.limits.max_minutes * 60:
            self.stop()
            raise StreamStopped(f"the screen stream reached its {self.limits.max_minutes:g} minute limit")
        if now - self._last_used >= self.limits.idle_stop_s:
            self.stop()
            raise StreamStopped("the screen stream stopped after being unused")

    def _loop(self):
        interval = 1.0 / self.limits.fps
        while not self._stop_event.is_set():
            try:
                self.step()
            except StreamStopped:
                return
            except Exception as error:  # noqa: BLE001 - a locked screen or a failed grab: note it, keep going
                self.last_error = type(error).__name__
            self._stop_event.wait(interval)

    # ---- one cycle ---------------------------------------------------------------------------------------------
    def step(self, force=False):
        """One capture cycle. Returns the new Frame, or None when the fps cap held it back or the gate dropped it.

        force=True keeps the frame whatever the gate says (a caller that needs a fresh view), but the fps cap still
        applies to every caller."""
        with self._lock:
            self._check_alive()
            now = self.clock()
            if self._last_grab is not None and now - self._last_grab < 1.0 / self.limits.fps:
                return None
            self._last_grab = now
            self.grabs += 1
            raw = self.grab()
            left, top, width, height = self.virtual_screen()
            source = (raw.width, raw.height)
            size = fit_size(raw.width, raw.height, self.limits.long_edge)
            image = raw if size == raw.size else raw.resize(size, Image.Resampling.BILINEAR)
            scale = image.width / max(1, source[0])
            allowed = None
            if self.private_app:
                try:
                    windows = self.windows()
                except Exception as error:  # noqa: BLE001 - fail closed: no frame rather than the whole screen
                    raise PrivateModeError("Private mode could not read the window list") from error
                image, allowed = private_mask(image, windows, self.private_app, (left, top), scale)
            keep, kind, score, bbox = self.gate.check(image, now)
            if not keep and not force:
                return None
            if not keep:
                kind = "change"
                self.gate.last, self.gate.last_kept = thumbnail(image), now
            rect = self._frame_rect(bbox, image.size)
            self._seq += 1
            frame = Frame(self._seq, self.wall(), now, image, (left, top), source, kind, round(score, 2), rect,
                          _monitors_hit(self.monitors() if self.monitors else (), rect, (left, top), scale),
                          self.private_app, allowed)
            self._ring.append(frame)
            self.kept += 1
            return frame

    @staticmethod
    def _frame_rect(bbox, size):
        if not bbox:
            return None
        sx, sy = size[0] / THUMB[0], size[1] / THUMB[1]
        l, t, r, b = bbox
        return (int(l * sx), int(t * sy), min(size[0], math.ceil(r * sx)), min(size[1], math.ceil(b * sy)))

    # ---- reading -----------------------------------------------------------------------------------------------
    def latest(self):
        with self._lock:
            return self._ring[-1] if self._ring else None

    def get(self, seq):
        with self._lock:
            return next((f for f in self._ring if f.seq == seq), None)

    def newest(self, max_age_s=None):
        """The newest frame; when it is older than max_age_s, take a fresh one first (subject to the fps cap)."""
        self.touch()
        frame = self.latest()
        if frame is None or (max_age_s is not None and self.clock() - frame.mono > max_age_s):
            fresh = self.step(force=True)
            frame = fresh or self.latest()
        return frame

    def fresh(self):
        """A frame taken now whatever the gate says. The fps cap still holds: when a grab happened a moment ago this waits
        out the rest of the interval (at most 1/fps seconds) instead of skipping it."""
        self.touch()
        with self._lock:
            if self._last_grab is not None:
                wait = self._last_grab + 1.0 / self.limits.fps - self.clock()
                if wait > 0:
                    self.sleep(wait)
            return self.step(force=True)

    def status(self):
        with self._lock:
            return {"running": self._running, "frames": len(self._ring), "grabs": self.grabs, "kept": self.kept,
                    "private_app": self.private_app, "fps_cap": self.limits.fps, "last_error": self.last_error}


def patch_changed(before, after, x, y, radius=48, mean_threshold=3.0, cell_fraction=0.02):
    """Whether the area around frame point (x, y) differs between two frames of the same geometry. Different geometry
    (another resolution, origin or Private target) counts as changed."""
    if before.size != after.size or before.origin != after.origin or before.source_size != after.source_size:
        return True
    width, height = before.size
    box = (max(0, int(x) - radius), max(0, int(y) - radius), min(width, int(x) + radius), min(height, int(y) + radius))
    if box[2] <= box[0] or box[3] <= box[1]:
        return True
    diff = ImageChops.difference(before.image.crop(box).convert("L"), after.image.crop(box).convert("L"))
    histogram = diff.histogram()
    total = sum(histogram) or 1
    mean = sum(value * count for value, count in enumerate(histogram)) / total
    moved = sum(histogram[CELL_DELTA:]) / total
    return mean >= mean_threshold or moved >= cell_fraction
