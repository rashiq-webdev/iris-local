"""AnyDesk-style remote screen for the phone: a continuous picture of the PC with the mouse pointer drawn on it, and
the phone's taps, scrolls and typing played back on the PC.

Positions come from the phone as fractions (0..1) of the picture, which covers every monitor (the Windows virtual
screen), so they work at any zoom on the phone. Runs in the session that owns the screen: the server's own, or the
other Windows account's through its session helper (sessions.py).
"""
import ctypes
from ctypes import wintypes
import hashlib
import io
import re
import time

from . import state
from . import winapi
from . import screen_lock
from .branding import ASSISTANT_NAME

user32 = winapi.load("user32")

# Mouse and keyboard events (SendInput / mouse_event flags).
LEFT_DOWN, LEFT_UP, RIGHT_DOWN, RIGHT_UP, WHEEL = 0x0002, 0x0004, 0x0008, 0x0010, 0x0800
MOVE, ABSOLUTE, VIRTUALDESK = 0x0001, 0x8000, 0x4000
# Keys the phone's key row may press (pywinauto send_keys syntax): nothing else is accepted.
KEYS = {"enter": "{ENTER}", "backspace": "{BACKSPACE}", "escape": "{ESC}", "tab": "{TAB}", "delete": "{DELETE}",
        "up": "{UP}", "down": "{DOWN}", "left": "{LEFT}", "right": "{RIGHT}", "home": "{HOME}", "end": "{END}",
        "pageup": "{PGUP}", "pagedown": "{PGDN}", "win": "{VK_LWIN}", "alt_tab": "%{TAB}", "copy": "^c",
        "paste": "^v", "undo": "^z", "select_all": "^a", "show_desktop": "{VK_LWIN down}d{VK_LWIN up}"}
_last = {"sig": None}


class _DpiAware:
    """Physical pixels for this thread (like grab_screen), so pointer positions match the picture."""

    def __enter__(self):
        try:
            self.previous = user32.SetThreadDpiAwarenessContext(ctypes.c_void_p(-4))
        except (AttributeError, OSError):
            self.previous = None
        return self

    def __exit__(self, *_):
        if self.previous:
            user32.SetThreadDpiAwarenessContext(ctypes.c_void_p(self.previous))


def virtual_screen():
    """(left, top, width, height) of all monitors together, in physical pixels."""
    with _DpiAware():
        return (user32.GetSystemMetrics(76), user32.GetSystemMetrics(77),
                user32.GetSystemMetrics(78), user32.GetSystemMetrics(79))


def _show_pointer(px, py):
    """Put the pointer at (px, py) AND make sure Windows shows it. After touch or pen input, or while typing, Windows keeps the
    pointer hidden ("suppressed"), and SetCursorPos does not bring it back, so the phone's Trackpad mode moved a pointer nobody could
    see, on the PC or in the video. A real absolute mouse move does bring it back; the exact position is then set again."""
    left, top, width, height = virtual_screen()
    nx = min(65535, max(0, (px - left) * 65535 // max(1, width - 1)))
    ny = min(65535, max(0, (py - top) * 65535 // max(1, height - 1)))
    user32.mouse_event(MOVE | ABSOLUTE | VIRTUALDESK, nx, ny, 0, 0)
    user32.SetCursorPos(px, py)


def _cursor():
    point = wintypes.POINT()
    with _DpiAware():
        user32.GetCursorPos(ctypes.byref(point))
    return point.x, point.y


def shot():
    """The whole screen (every monitor) at full size, with the mouse pointer drawn on it."""
    from PIL import ImageDraw

    from .tools_misc import grab_screen

    image = grab_screen()
    left, top, width, height = virtual_screen()
    x, y = _cursor()
    if image.width and width:
        x, y = (x - left) * image.width / width, (y - top) * image.height / height
    draw = ImageDraw.Draw(image)
    radius = max(6, image.width // 220)
    draw.ellipse((x - radius, y - radius, x + radius, y + radius), outline=(255, 255, 255), width=3)
    draw.ellipse((x - radius + 3, y - radius + 3, x + radius - 3, y + radius - 3), fill=(79, 134, 255))
    return image


class TileStream:
    """The live view over a WebSocket (2026-11-26): only the 64-pixel tiles that changed since the last message are
    sent (JPEG each), and the phone acknowledges every message, so at most two are ever in flight: no backlog, no
    growing lag (the MJPEG stream used to queue seconds of frames on the Tailscale relay).

    Picture quality, like AnyDesk/VNC: changes go out quickly at a "motion" quality; an area that then stays still
    for STILL seconds is sent again sharp (REFINE quality, full colour detail, so coloured text isn't blurred).
    The level (size + motion quality) drops when the phone's link is slow and comes back when it keeps up."""

    LEVELS = [(1920, 78), (1920, 65), (1920, 50), (1600, 45), (1280, 40), (960, 35), (800, 30)]
    REFINE = 90
    STILL = 0.4
    REFINE_BYTES = 120_000  # sharpening goes out in pieces of about this size, so the view stays responsive
    TILE = 64

    def __init__(self, best=0):
        self.best = max(0, min(best, len(self.LEVELS) - 1))  # the user's quality choice: never above it
        self.level = self.best
        self.previous = None
        self.blurry = None   # tiles sent at motion quality, not yet sharpened
        self.changed_at = None  # when each tile last changed

    def set_level(self, level):
        level = max(self.best, min(level, len(self.LEVELS) - 1))
        if level != self.level:
            self.level, self.previous = level, None  # a new size: the next message is a whole picture

    @staticmethod
    def _runs(mask, size, width, height):
        """Rectangles for runs of marked tiles in each row."""
        rows, cols = mask.shape
        rects = []
        for row in range(rows):
            col = 0
            while col < cols:
                if not mask[row, col]:
                    col += 1
                    continue
                start = col
                while col < cols and mask[row, col]:
                    col += 1
                x, y = start * size, row * size
                rects.append((x, y, min(col * size, width) - x, min(size, height - y)))
        return rects

    def encode(self, image, force=False, now=None):
        """(header, payload) for this picture, or None when there is nothing to send. header = {"w", "h", "full",
        "level", "sharp", "tiles": [[x, y, w, h, bytes], ...]}; payload = the tiles' JPEGs one after another."""
        import numpy
        from PIL import Image

        now = time.monotonic() if now is None else now
        side, quality = self.LEVELS[self.level]
        image = image.copy()
        if max(image.size) > side:
            image.thumbnail((side, side), Image.BILINEAR)
        pixels = numpy.asarray(image)
        height, width = pixels.shape[:2]
        size = self.TILE
        rows, cols = -(-height // size), -(-width // size)
        fresh = self.previous is None or self.previous.shape != pixels.shape or force
        if fresh:
            changed = numpy.ones((rows, cols), bool)
            self.blurry = numpy.zeros((rows, cols), bool)
        else:
            moved = numpy.any(numpy.abs(pixels.astype(numpy.int16) - self.previous) > 3, axis=2)
            padded = numpy.zeros((rows * size, cols * size), bool)
            padded[:height, :width] = moved
            changed = padded.reshape(rows, size, cols, size).any(axis=(1, 3))
        self.previous = pixels.astype(numpy.int16)
        if fresh or self.changed_at is None or self.changed_at.shape != changed.shape:
            self.changed_at = numpy.full(changed.shape, now)
        self.changed_at[changed] = now
        self.blurry |= changed
        # Changes go out at motion quality (one whole picture when most of the screen changed).
        motion = []
        if changed.any():
            motion = [(0, 0, width, height)] if changed.mean() > 0.45 else self._runs(changed, size, width, height)
        whole = motion == [(0, 0, width, height)]
        # Areas still for STILL seconds are sent again sharp, a piece at a time (top rows first), even while other
        # parts of the screen keep moving (a blinking cursor or spinner never stops).
        ready = self.blurry & ~changed & (now - self.changed_at >= self.STILL)
        mask = numpy.zeros_like(ready)
        if ready.any() and not whole:  # a whole new picture goes alone; sharpen after it
            budget = self.REFINE_BYTES
            for row in range(rows):
                if not ready[row].any():
                    continue
                mask[row] = ready[row]
                budget -= int(ready[row].sum()) * size * size // 3  # ~1 byte per 3 pixels at this quality (measured)
                if budget <= 0:
                    break
            self.blurry &= ~mask
        sharp_rects = self._runs(mask, size, width, height) if mask.any() else []
        if not motion and not sharp_rects:
            return None
        tiles, parts, sharp_bytes = [], [], 0
        for rects, crisp in ((motion, False), (sharp_rects, True)):
            for x, y, w, h in rects:
                buffer = io.BytesIO()
                image.crop((x, y, x + w, y + h)).save(buffer, "JPEG", quality=self.REFINE if crisp else quality,
                                                      subsampling=0 if crisp else 2)
                data = buffer.getvalue()
                tiles.append([x, y, w, h, len(data)])
                parts.append(data)
                sharp_bytes += len(data) if crisp else 0
        rects = motion + sharp_rects
        # "sharp": mostly sharpening, which is big and slow by nature (the server doesn't judge the link by it).
        sharp = sharp_bytes > max(20_000, sum(len(part) for part in parts) // 2)
        header = {"w": width, "h": height, "full": len(rects) == 1 and rects[0][2:] == (width, height),
                  "level": self.level, "sharp": sharp, "tiles": tiles}
        return header, b"".join(parts)


def pack(header, payload):
    """One WebSocket message: 4-byte big-endian header length, the JSON header, then the JPEG bytes."""
    import json

    head = json.dumps(header, separators=(",", ":")).encode()
    return len(head).to_bytes(4, "big") + head + payload


def frame(max_side=1280, quality=60, only_if_changed=False):
    """JPEG of the whole screen with the pointer drawn on it. With only_if_changed, None when nothing moved since
    the last frame (saves the phone's data while the screen is still)."""
    from PIL import ImageDraw

    from .tools_misc import grab_screen

    image = grab_screen()
    left, top, width, height = virtual_screen()
    x, y = _cursor()
    if image.width and width:  # the picture and the virtual screen should match; scale just in case
        x, y = (x - left) * image.width / width, (y - top) * image.height / height
    draw = ImageDraw.Draw(image)
    radius = max(6, image.width // 220)
    draw.ellipse((x - radius, y - radius, x + radius, y + radius), outline=(255, 255, 255), width=3)
    draw.ellipse((x - radius + 3, y - radius + 3, x + radius - 3, y + radius - 3), fill=(79, 134, 255))
    image.thumbnail((max_side, max_side))
    small = image.resize((48, 30)).tobytes()
    signature = hashlib.blake2b(small, digest_size=8).digest()
    if only_if_changed and signature == _last["sig"]:
        return None
    _last["sig"] = signature
    buffer = io.BytesIO()
    image.save(buffer, "JPEG", quality=quality)  # no "optimize": it doubles the encode time
    return buffer.getvalue()


def _point(x, y):
    left, top, width, height = virtual_screen()
    x = min(max(float(x), 0.0), 1.0)
    y = min(max(float(y), 0.0), 1.0)
    return int(left + x * (width - 1)), int(top + y * (height - 1))


HOLD_SECONDS = 10.0  # a held button (a drag) is let go by itself when no input comes for this long
_held = {"timer": None}
# One lock for the held state and the button events that go with it: the safety timer fires on its own thread, and
# without the lock a late timer could let go of a newer drag, or send its LEFT_UP after a new LEFT_DOWN
# (security review 2026-11-28).
_hold_lock = __import__("threading").RLock()


def _release_held(reason="timeout", timer=None):
    """Let go of a held left button (end of a drag, a lost connection, or a pause). `timer`: only if that timer is
    still the current one (a timer that fired late must not end a newer drag)."""
    with _hold_lock:
        current = _held["timer"]
        if current is None or (timer is not None and timer is not current):
            return
        _held["timer"] = None
        current.cancel()
        user32.mouse_event(LEFT_UP, 0, 0, 0, 0)
        if reason != "up":
            state.audit("remote_control", "released", {"why": reason})


def _arm_hold():
    """(Re)start the safety timer while the left button is held down."""
    import threading

    with _hold_lock:
        if _held["timer"] is not None:
            _held["timer"].cancel()
        timer = threading.Timer(HOLD_SECONDS, lambda: _release_held("no input for %d s" % HOLD_SECONDS, timer))
        timer.daemon = True
        _held["timer"] = timer
        try:
            timer.start()
        except RuntimeError:  # couldn't start the safety timer: never leave the button down without one
            _held["timer"] = None
            user32.mouse_event(LEFT_UP, 0, 0, 0, 0)
            raise


def holding():
    return _held["timer"] is not None


@screen_lock.exclusive(wait=5.0)
def do_input(action, x=None, y=None, text="", key="", amount=0, dx=0.0, dy=0.0):
    """Play one phone gesture on the PC. Returns {"ok": True} or raises ValueError for anything not allowed.

    Pointer actions: move (to x, y), move_by (dx, dy: fractions of the whole desktop, for the phone's trackpad mode),
    click, double, right, scroll, down / up (hold and let go of the left button: a drag). click, double, right, scroll,
    down and up happen at x, y when given, else where the pointer already is. A held button is let go by itself after
    HOLD_SECONDS without input, so a lost phone can't leave it pressed."""
    from pywinauto.keyboard import send_keys

    if state.paused() and action != "up":
        raise ValueError(f"{ASSISTANT_NAME} is paused.")
    pointer = ("click", "double", "right", "move", "move_by", "scroll", "down", "up")
    if action in pointer:
        if action == "move" and (x is None or y is None):
            raise ValueError("A position is needed")
        if action == "move_by":
            try:
                fx, fy = max(-1.0, min(1.0, float(dx))), max(-1.0, min(1.0, float(dy)))
            except (TypeError, ValueError):
                raise ValueError("Bad movement") from None
            left, top, width, height = virtual_screen()
            cx, cy = _cursor()
            px = int(min(max(cx + fx * width, left), left + width - 1))
            py = int(min(max(cy + fy * height, top), top + height - 1))
            with _DpiAware():
                _show_pointer(px, py)
        elif x is not None and y is not None:
            px, py = _point(x, y)
            with _DpiAware():
                _show_pointer(px, py)
            time.sleep(0.03)
        if holding() and action in ("click", "double"):
            _release_held("click during a drag")  # a click ends the drag first, so the held state stays true
        if holding() and action != "up":
            _arm_hold()  # still dragging: keep the button down a while longer
        if action == "down":
            with _hold_lock:
                if not holding():
                    user32.mouse_event(LEFT_DOWN, 0, 0, 0, 0)
                _arm_hold()
        elif action == "up":
            with _hold_lock:
                if holding():
                    _release_held("up")
                else:
                    user32.mouse_event(LEFT_UP, 0, 0, 0, 0)
        elif action == "click":
            user32.mouse_event(LEFT_DOWN, 0, 0, 0, 0)
            user32.mouse_event(LEFT_UP, 0, 0, 0, 0)
        elif action == "double":
            for _ in range(2):
                user32.mouse_event(LEFT_DOWN, 0, 0, 0, 0)
                user32.mouse_event(LEFT_UP, 0, 0, 0, 0)
                time.sleep(0.06)
        elif action == "right":
            user32.mouse_event(RIGHT_DOWN, 0, 0, 0, 0)
            user32.mouse_event(RIGHT_UP, 0, 0, 0, 0)
        elif action == "scroll":
            steps = max(-15, min(15, int(amount)))  # + scrolls up, - down, like the wheel
            user32.mouse_event(WHEEL, 0, 0, ctypes.c_uint32(steps * 120).value, 0)
    elif action == "type":
        if not text or len(text) > 2000:
            raise ValueError("Type 1-2000 characters")
        from .tools_desktop import unicode_type

        unicode_type(text)
    elif action == "key":
        combo = re.fullmatch(r"ctrl_([a-z0-9])", key) if isinstance(key, str) else None
        if combo:  # Ctrl + one letter or digit (the keyboard's Ctrl button); never with Alt or Delete
            send_keys("^" + combo.group(1))
        elif key in KEYS:
            send_keys(KEYS[key])
        else:
            raise ValueError(f"Unknown key: {key}")
    else:
        raise ValueError(f"Unknown action: {action}")
    return {"ok": True}


def audit_action(action, channel="phone"):
    state.audit("remote_control", action, {"channel": channel})
