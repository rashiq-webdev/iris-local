"""X11 capture and input backends (flags linux_capture / linux_input). Logic only: every call to the X server goes through
an `XServer`-shaped object (xlib.XServer on a real display, a fake in the unit tests).

Safety carried over from the Windows side (input_watch / remote_screen):
  * UserGuard: Iris refuses to act while the real user holds a modifier, a mouse button or a key, or has moved the pointer
    since Iris last put it somewhere. Detection is polling XQueryPointer / XQueryKeymap at the moment of each action (not
    XInput2 raw events): synthetic XTest events never show up as "the user", because Iris remembers where it left the pointer
    and only holds keys inside one call.
  * Emergency stop: when state.paused() is true, nothing is sent (except releasing a held button).
  * Same coordinate convention as the Windows remote control: x, y are fractions 0..1 of the whole desktop.
"""
import threading
import time

from .base import Capture, Input, NotAvailableHere

SHIFT, CONTROL, MOD1, MOD4 = 0x1, 0x4, 0x8, 0x40  # XQueryPointer mask bits; lock (0x2) and numlock (0x10) never count
MODIFIER_MASK = SHIFT | CONTROL | MOD1 | MOD4
BUTTON_MASK = 0x100 | 0x200 | 0x400 | 0x800 | 0x1000  # buttons 1..5
BUTTON_BIT = {1: 0x100, 2: 0x200, 3: 0x400}
HOLD_SECONDS = 10.0  # a held button (a drag) lets go by itself when no input comes for this long

MODIFIER_KEYSYMS = {"ctrl": "Control_L", "control": "Control_L", "shift": "Shift_L", "alt": "Alt_L",
                    "super": "Super_L", "win": "Super_L", "meta": "Super_L", "cmd": "Super_L"}
KEY_ALIASES = {"enter": "Return", "return": "Return", "esc": "Escape", "escape": "Escape", "tab": "Tab", "space": "space",
               "backspace": "BackSpace", "delete": "Delete", "del": "Delete", "up": "Up", "down": "Down", "left": "Left",
               "right": "Right", "home": "Home", "end": "End", "pageup": "Prior", "pagedown": "Next",
               "insert": "Insert", "menu": "Menu", "print": "Print"}
FORBIDDEN_CHORDS = ({"ctrl", "alt", "delete"}, {"ctrl", "alt", "del"}, {"ctrl", "alt", "backspace"})


class UserActive(ValueError):
    """The real user is touching the keyboard or mouse, so Iris does not act (a ValueError: 'not allowed', as on Windows)."""


class UserGuard:
    """Detects that the real user is on the keyboard or mouse. `check()` returns the reason, or None when it is clear."""

    def __init__(self, server, tolerance=3):
        self.server, self.tolerance = server, tolerance
        self.expected = None   # (x, y) where Iris last left the pointer
        self.own_buttons = 0   # mask bits of buttons Iris itself holds down (a drag)

    def remember(self, x, y):
        self.expected = (x, y)

    def forget(self):
        self.expected = None

    def check(self):
        x, y, mask = self.server.query_pointer()
        if mask & MODIFIER_MASK:
            return "a modifier key (Shift, Ctrl, Alt or Super) is held down"
        if mask & BUTTON_MASK & ~self.own_buttons:
            return "a mouse button is held down"
        if self.server.keys_down():
            return "a key is held down"
        if self.expected is not None and (abs(x - self.expected[0]) > self.tolerance
                                          or abs(y - self.expected[1]) > self.tolerance):
            return "the mouse was moved by the user"
        return None

    def require_clear(self):
        reason = self.check()
        if reason:
            self.forget()  # the user has the pointer now: next action starts from wherever it is
            raise UserActive(f"The user is using the keyboard or mouse ({reason}), so Iris is not acting")


def _bounds(monitors, fallback):
    if not monitors:
        return (0, 0) + tuple(fallback)
    left = min(m["x"] for m in monitors)
    top = min(m["y"] for m in monitors)
    right = max(m["x"] + m["width"] for m in monitors)
    bottom = max(m["y"] + m["height"] for m in monitors)
    return left, top, right - left, bottom - top


def to_image(raw, stride, bits, masks, byte_order, size):
    """Raw ZPixmap bytes from XGetImage -> RGB PIL image. Only the formats real servers use; anything else is refused."""
    from PIL import Image

    width, height = size
    red, green, blue = masks
    little = byte_order == 0
    if bits == 32 and (red, green, blue) == (0xFF0000, 0xFF00, 0xFF):
        mode = "BGRX" if little else "XRGB"
    elif bits == 32 and (red, green, blue) == (0xFF, 0xFF00, 0xFF0000):
        mode = "RGBX" if little else "XBGR"
    elif bits == 24 and (red, green, blue) == (0xFF0000, 0xFF00, 0xFF):
        mode = "BGR" if little else "RGB"
    else:
        raise NotAvailableHere(f"Unsupported X11 pixel format ({bits} bits, masks {red:#x}/{green:#x}/{blue:#x})")
    return Image.frombuffer("RGB", (width, height), raw, "raw", mode, stride, 1)


class X11Capture(Capture):
    def __init__(self, server):
        self.server = server

    def monitors(self):
        """[{"name", "x", "y", "width", "height", "primary"}]; one entry for the whole root window if RandR says nothing."""
        found = self.server.monitors()
        if found:
            return found
        width, height = self.server.root_size()
        return [{"name": "screen", "x": 0, "y": 0, "width": width, "height": height, "primary": True}]

    def primary_monitor(self):
        found = self.monitors()
        return next((m for m in found if m["primary"]), found[0])

    def virtual_screen(self):
        return _bounds(self.server.monitors(), self.server.root_size())

    def grab(self, monitor=None):
        """RGB PIL image of the whole desktop, or of one monitor (index into monitors(), or "primary")."""
        if monitor is None:
            left, top, width, height = self.virtual_screen()
        else:
            found = self.monitors()
            chosen = self.primary_monitor() if monitor == "primary" else found[monitor] if 0 <= monitor < len(found) else None
            if chosen is None:
                raise ValueError(f"No monitor {monitor!r}; there are {len(found)}")
            left, top, width, height = chosen["x"], chosen["y"], chosen["width"], chosen["height"]
        raw, stride, bits, masks, order = self.server.get_image(left, top, width, height)
        return to_image(raw, stride, bits, masks, order, (width, height))


class X11Input(Input):
    def __init__(self, server, paused=None, pace=0.004, sleep=time.sleep):
        self.server, self.pace, self.sleep = server, pace, sleep
        self.guard = UserGuard(server)
        self._paused = paused
        self._timer = None
        self._lock = threading.RLock()

    # -- gates --------------------------------------------------------------------------------------------------
    def _is_paused(self):
        if self._paused is not None:
            return self._paused()
        from .. import state
        return state.paused()

    def _gate(self, releasing=False):
        if self._is_paused() and not releasing:
            raise ValueError("Iris is paused.")
        self.guard.require_clear()

    def _desktop(self):
        return _bounds(self.server.monitors(), self.server.root_size())

    # -- pointer ------------------------------------------------------------------------------------------------
    def _move_to(self, px, py):
        self.server.fake_motion(px, py)
        self.server.sync()
        x, y, _ = self.server.query_pointer()
        self.guard.remember(x, y)  # where the server really put it (it clamps), so a later real move is noticed

    def _click(self, button, times=1):
        for index in range(times):
            self.server.fake_button(button, True)
            self.server.fake_button(button, False)
            if index + 1 < times:
                self.sleep(0.06)

    def pointer(self, action, x=None, y=None, amount=0, dx=0.0, dy=0.0, **_ignored):
        known = ("move", "move_by", "click", "double", "right", "scroll", "down", "up")
        if action not in known:
            raise ValueError(f"Unknown action: {action}")
        with self._lock:
            self._gate(releasing=action == "up")
            if action == "move" and (x is None or y is None):
                raise ValueError("A position is needed")
            left, top, width, height = self._desktop()
            if action == "move_by":
                try:
                    fx, fy = max(-1.0, min(1.0, float(dx))), max(-1.0, min(1.0, float(dy)))
                except (TypeError, ValueError):
                    raise ValueError("Bad movement") from None
                cx, cy, _ = self.server.query_pointer()
                self._move_to(int(min(max(cx + fx * width, left), left + width - 1)),
                              int(min(max(cy + fy * height, top), top + height - 1)))
            elif x is not None and y is not None:
                try:
                    fx, fy = min(max(float(x), 0.0), 1.0), min(max(float(y), 0.0), 1.0)
                except (TypeError, ValueError):
                    raise ValueError("Bad position") from None
                self._move_to(int(left + fx * (width - 1)), int(top + fy * (height - 1)))
            if self._timer is not None and action in ("click", "double"):
                self._release("click during a drag")
            elif self._timer is not None and action != "up":
                self._arm()
            if action == "down":
                if self._timer is None:
                    self.server.fake_button(1, True)
                    self.guard.own_buttons |= BUTTON_BIT[1]
                self._arm()
            elif action == "up":
                if self._timer is not None:
                    self._release("up")
                else:
                    self.server.fake_button(1, False)
            elif action == "click":
                self._click(1)
            elif action == "double":
                self._click(1, 2)
            elif action == "right":
                self._click(3)
            elif action == "scroll":
                steps = max(-15, min(15, int(amount)))  # + up, - down, like the wheel
                for _ in range(abs(steps)):
                    self._click(4 if steps > 0 else 5)
        return {"ok": True}

    def _arm(self):
        if self._timer is not None:
            self._timer.cancel()
        self._timer = threading.Timer(HOLD_SECONDS, self._release, args=("held too long",))
        self._timer.daemon = True
        self._timer.start()

    def _release(self, _why):
        with self._lock:
            if self._timer is not None:
                self._timer.cancel()
                self._timer = None
            self.server.fake_button(1, False)
            self.guard.own_buttons &= ~BUTTON_BIT[1]

    # -- keyboard -----------------------------------------------------------------------------------------------
    def _check_window(self, window):
        if window and window.lower() not in self.server.active_window_title().lower():
            raise ValueError(f"The window in front is not {window!r}; bring it to the front first (X11 types into the focused window)")

    def _tap(self, keysym):
        code, shift = self.server.keycode_for(keysym)
        shift_code = self.server.keycode_for(self.server.keysym_from_name("Shift_L"))[0] if shift else None
        if shift_code:
            self.server.fake_key(shift_code, True)
        self.server.fake_key(code, True)
        self.server.fake_key(code, False)
        if shift_code:
            self.server.fake_key(shift_code, False)

    def type_text(self, window, text, submit=False):
        if not isinstance(text, str) or not text or len(text) > 2000:
            raise ValueError("Type 1-2000 characters")
        with self._lock:
            self._gate()
            self._check_window(window)
            for char in text.replace("\r\n", "\n"):
                if char == "\n":
                    keysym = self.server.keysym_from_name("Return")
                elif char == "\t":
                    keysym = self.server.keysym_from_name("Tab")
                else:
                    point = ord(char)
                    if point < 0x20 or point == 0x7F:
                        continue
                    keysym = point if point < 0x100 else 0x01000000 + point  # Latin-1 keysyms equal code points
                self._tap(keysym)
                if self.pace:
                    self.sleep(self.pace)
            if submit:
                self._tap(self.server.keysym_from_name("Return"))
            self.server.sync()
        return f"Typed {len(text)} characters"

    def _keysym(self, token):
        if token in MODIFIER_KEYSYMS:
            name = MODIFIER_KEYSYMS[token]
        elif token in KEY_ALIASES:
            name = KEY_ALIASES[token]
        elif len(token) == 1:
            return ord(token) if ord(token) < 0x100 else 0x01000000 + ord(token)
        else:
            name = token.upper() if token.startswith("f") and token[1:].isdigit() else token
        keysym = self.server.keysym_from_name(name) or self.server.keysym_from_name(name.capitalize())
        if not keysym:
            raise ValueError(f"Unknown key: {token}")
        return keysym

    def hotkey(self, window, keys):
        tokens = [t.strip().lower() for t in (keys if isinstance(keys, (list, tuple)) else str(keys).split("+")) if t.strip()]
        if not tokens or len(tokens) > 5:
            raise ValueError("Give a key chord like ctrl+shift+t")
        if any(set(tokens) >= forbidden for forbidden in FORBIDDEN_CHORDS):
            raise ValueError("That key combination is not allowed")
        *mods, final = tokens
        if any(m not in MODIFIER_KEYSYMS for m in mods):
            raise ValueError("Only ctrl, shift, alt and super can be held with another key")
        with self._lock:
            self._gate()
            self._check_window(window)
            held = []
            try:
                for mod in mods:
                    code = self.server.keycode_for(self._keysym(mod))[0]
                    self.server.fake_key(code, True)
                    held.append(code)
                self._tap(self._keysym(final))
            finally:
                for code in reversed(held):  # never leave a modifier stuck down
                    self.server.fake_key(code, False)
                self.server.sync()
        return f"Pressed {'+'.join(tokens)}"
