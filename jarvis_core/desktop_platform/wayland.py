"""Wayland capture and input through xdg-desktop-portal (flags linux_capture / linux_input AND linux_wayland, all off by default).

Capture: one-shot org.freedesktop.portal.Screenshot (the compositor asks the owner the first time; Iris never answers for
them). PipeWire streaming (ScreenCast frames) is a documented later step: the session and `open_pipewire_remote()` exist, but
no frame is read from the fd. Per-monitor capture needs that path, so only the whole desktop is offered.
Input: org.freedesktop.portal.RemoteDesktop Notify* calls on a user-consented session (portal.py).

Gaps, stated plainly (docs/linux/WAYLAND_DESIGN.md):
  * No "the user is using the mouse" detection exists on Wayland (no global pointer query). The pause switch (state.paused())
    is honoured; `activity` is an optional hook for a future idle/input source. Until one exists, Drive mode on Wayland should
    be treated as Guide mode (confirm each step) by the caller.
  * The focused window cannot be read, so a `window` argument is refused unless an `active_title` hook is supplied.
"""
import os
import threading
import time
from pathlib import Path
from urllib.parse import urlparse
from urllib.request import url2pathname

from .base import Capture, Input, NotAvailableHere
from .portal import SCREENSHOT, JeepneyBus, PortalError, PortalSession

BTN_LEFT, BTN_RIGHT, BTN_MIDDLE = 0x110, 0x111, 0x112
AXIS_VERTICAL = 0
HOLD_SECONDS = 10.0
SCREENSHOT_TIMEOUT = 180.0

MODIFIER_KEYSYMS = {"ctrl": 0xFFE3, "control": 0xFFE3, "shift": 0xFFE1, "alt": 0xFFE9, "super": 0xFFEB, "win": 0xFFEB,
                    "meta": 0xFFEB, "cmd": 0xFFEB}
NAMED_KEYSYMS = {"enter": 0xFF0D, "return": 0xFF0D, "esc": 0xFF1B, "escape": 0xFF1B, "tab": 0xFF09, "space": 0x20,
                 "backspace": 0xFF08, "delete": 0xFFFF, "del": 0xFFFF, "home": 0xFF50, "left": 0xFF51, "up": 0xFF52,
                 "right": 0xFF53, "down": 0xFF54, "pageup": 0xFF55, "pagedown": 0xFF56, "end": 0xFF57, "print": 0xFF61,
                 "insert": 0xFF63, "menu": 0xFF67}
FORBIDDEN_CHORDS = ({"ctrl", "alt", "delete"}, {"ctrl", "alt", "del"}, {"ctrl", "alt", "backspace"})


def _default_bus():
    return JeepneyBus()


def keysym_for(char):
    point = ord(char)
    return point if point < 0x100 else 0x01000000 + point  # Latin-1 keysyms equal code points; the rest are Unicode keysyms


class WaylandCapture(Capture):
    def __init__(self, bus_factory=None):
        self._bus_factory, self._bus = bus_factory or _default_bus, None
        self._lock = threading.Lock()

    def _get_bus(self):
        with self._lock:
            if self._bus is None:
                self._bus = self._bus_factory()
            return self._bus

    def grab(self, monitor=None):
        if monitor is not None:
            raise NotAvailableHere("Per-monitor capture on Wayland needs the PipeWire stream path, which is not built yet")
        code, results = self._get_bus().request(SCREENSHOT, "Screenshot", "s", ("",), {"interactive": ("b", False)},
                                                SCREENSHOT_TIMEOUT)
        if code == 1:
            raise PortalError("Permission was not granted: the screenshot was cancelled at the desktop's dialog")
        if code != 0:
            raise PortalError(f"The desktop portal could not take a screenshot ({code})")
        uri = results.get("uri")
        uri = uri[1] if isinstance(uri, tuple) else uri
        return self._load(uri)

    @staticmethod
    def _load(uri):
        parsed = urlparse(uri) if isinstance(uri, str) else None
        if parsed is None or parsed.scheme != "file" or parsed.netloc not in ("", "localhost"):
            raise PortalError("The desktop portal returned an unexpected screenshot location")
        path = Path(url2pathname(parsed.path))
        try:
            if not path.is_absolute() or path.is_symlink() or not path.is_file():
                raise PortalError("The desktop portal returned an unusable screenshot file")
            from PIL import Image
            with Image.open(path) as opened:
                image = opened.convert("RGB")  # convert() loads the pixels, so the file can go straight away
        except PortalError:
            raise
        except Exception:  # noqa: BLE001
            raise PortalError("The screenshot from the desktop portal could not be read") from None
        try:
            os.remove(path)  # the portal wrote it for Iris; leave nothing behind in the owner's Pictures folder
        except OSError:
            pass
        return image

    def virtual_screen(self):
        width, height = self.grab().size  # the top-left is not reported by the Screenshot portal: assumed (0, 0)
        return 0, 0, width, height

    def monitors(self):
        raise NotAvailableHere("The monitor list on Wayland comes from the PipeWire stream path, which is not built yet")

    def primary_monitor(self):
        return self.monitors()


class WaylandInput(Input):
    def __init__(self, bus_factory=None, store=None, paused=None, activity=None, active_title=None, pace=0.004,
                 sleep=time.sleep):
        self._bus_factory, self._store = bus_factory or _default_bus, store
        self._paused, self._activity, self._active_title = paused, activity, active_title
        self.pace, self.sleep = pace, sleep
        self._session = None
        self._timer = None
        self._held = False
        self._lock = threading.RLock()

    # -- session and gates ---------------------------------------------------------------------------------------
    def _portal(self):
        if self._session is None or not self._session.alive:
            self._session = PortalSession(self._bus_factory(), self._store, want_input=True).start()  # shows the owner's dialog
        return self._session

    def close(self):
        with self._lock:
            self._release("closed")
            if self._session is not None:
                self._session.close()
                self._session = None

    def _is_paused(self):
        if self._paused is not None:
            return self._paused()
        from .. import state
        return state.paused()

    def _gate(self, releasing=False):
        if self._is_paused() and not releasing:
            raise ValueError("Iris is paused.")
        if self._activity is not None and not releasing:
            reason = self._activity()
            if reason:
                from .x11 import UserActive
                raise UserActive(f"The user is using the keyboard or mouse ({reason}), so Iris is not acting")

    def _desktop(self, session):
        known = [s for s in session.streams if s["width"] and s["height"] and s["x"] is not None]
        if not known:
            raise NotAvailableHere("The compositor did not report the screen size, so pointer positions cannot be mapped")
        left = min(s["x"] for s in known)
        top = min(s["y"] for s in known)
        right = max(s["x"] + s["width"] for s in known)
        bottom = max(s["y"] + s["height"] for s in known)
        return known, left, top, right - left, bottom - top

    # -- pointer -------------------------------------------------------------------------------------------------
    def _button(self, session, code, down):
        session.notify("NotifyPointerButton", "iu", code, 1 if down else 0)

    def _click(self, session, code, times=1):
        for index in range(times):
            self._button(session, code, True)
            self._button(session, code, False)
            if index + 1 < times:
                self.sleep(0.06)

    def pointer(self, action, x=None, y=None, amount=0, dx=0.0, dy=0.0, **_ignored):
        known_actions = ("move", "move_by", "click", "double", "right", "scroll", "down", "up")
        if action not in known_actions:
            raise ValueError(f"Unknown action: {action}")
        with self._lock:
            self._gate(releasing=action == "up")
            if action == "move" and (x is None or y is None):
                raise ValueError("A position is needed")
            if action == "up" and not self._held and (self._session is None or not self._session.alive):
                return {"ok": True}  # nothing is held and no session exists: do not open a consent dialog just to release
            session = self._portal()
            streams, left, top, width, height = self._desktop(session)
            if action == "move_by":
                try:
                    fx, fy = max(-1.0, min(1.0, float(dx))), max(-1.0, min(1.0, float(dy)))
                except (TypeError, ValueError):
                    raise ValueError("Bad movement") from None
                session.notify("NotifyPointerMotion", "dd", fx * width, fy * height)
            elif x is not None and y is not None:
                try:
                    fx, fy = min(max(float(x), 0.0), 1.0), min(max(float(y), 0.0), 1.0)
                except (TypeError, ValueError):
                    raise ValueError("Bad position") from None
                px, py = left + fx * (width - 1), top + fy * (height - 1)
                stream = next((s for s in streams if s["x"] <= px < s["x"] + s["width"] and s["y"] <= py < s["y"] + s["height"]),
                              streams[0])
                session.notify("NotifyPointerMotionAbsolute", "udd", stream["node"], px - stream["x"], py - stream["y"])
            if self._held and action in ("click", "double"):
                self._release("click during a drag")
            elif self._held and action != "up":
                self._arm()
            if action == "down":
                if not self._held:
                    self._button(session, BTN_LEFT, True)
                    self._held = True
                self._arm()
            elif action == "up":
                self._release("up")
            elif action == "click":
                self._click(session, BTN_LEFT)
            elif action == "double":
                self._click(session, BTN_LEFT, 2)
            elif action == "right":
                self._click(session, BTN_RIGHT)
            elif action == "scroll":
                steps = max(-15, min(15, int(amount)))  # + up, - down, like the wheel; the portal counts down as positive
                if steps:
                    session.notify("NotifyPointerAxisDiscrete", "ui", AXIS_VERTICAL, -steps)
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
            if self._held:
                self._held = False
                if self._session is not None and self._session.alive:
                    try:
                        self._button(self._session, BTN_LEFT, False)
                    except NotAvailableHere:
                        pass  # the session is gone, so nothing is held any more

    # -- keyboard ------------------------------------------------------------------------------------------------
    def _check_window(self, window):
        if not window:
            return
        if self._active_title is None:
            raise NotAvailableHere("Wayland does not tell Iris which window is in front, so typing into a named window is "
                                   "refused; call without a window name, or use the elements path")
        if window.lower() not in (self._active_title() or "").lower():
            raise ValueError(f"The window in front is not {window!r}; bring it to the front first")

    def _tap(self, session, keysym):
        session.notify("NotifyKeyboardKeysym", "iu", keysym, 1)
        session.notify("NotifyKeyboardKeysym", "iu", keysym, 0)

    def type_text(self, window, text, submit=False):
        if not isinstance(text, str) or not text or len(text) > 2000:
            raise ValueError("Type 1-2000 characters")
        with self._lock:
            self._gate()
            self._check_window(window)
            session = self._portal()
            for char in text.replace("\r\n", "\n"):
                if char == "\n":
                    keysym = NAMED_KEYSYMS["return"]
                elif char == "\t":
                    keysym = NAMED_KEYSYMS["tab"]
                else:
                    if ord(char) < 0x20 or ord(char) == 0x7F:
                        continue
                    keysym = keysym_for(char)
                self._tap(session, keysym)
                if self.pace:
                    self.sleep(self.pace)
            if submit:
                self._tap(session, NAMED_KEYSYMS["return"])
        return f"Typed {len(text)} characters"

    @staticmethod
    def _keysym(token):
        if token in MODIFIER_KEYSYMS:
            return MODIFIER_KEYSYMS[token]
        if token in NAMED_KEYSYMS:
            return NAMED_KEYSYMS[token]
        if len(token) == 1:
            return keysym_for(token)
        if token.startswith("f") and token[1:].isdigit() and 1 <= int(token[1:]) <= 24:
            return 0xFFBE + int(token[1:]) - 1
        raise ValueError(f"Unknown key: {token}")

    def hotkey(self, window, keys):
        tokens = [t.strip().lower() for t in (keys if isinstance(keys, (list, tuple)) else str(keys).split("+")) if t.strip()]
        if not tokens or len(tokens) > 5:
            raise ValueError("Give a key chord like ctrl+shift+t")
        if any(set(tokens) >= forbidden for forbidden in FORBIDDEN_CHORDS):
            raise ValueError("That key combination is not allowed")
        *mods, final = tokens
        if any(m not in MODIFIER_KEYSYMS for m in mods):
            raise ValueError("Only ctrl, shift, alt and super can be held with another key")
        symbols = [self._keysym(m) for m in mods], self._keysym(final)  # validate every key before any is pressed
        with self._lock:
            self._gate()
            self._check_window(window)
            session = self._portal()
            held = []
            try:
                for keysym in symbols[0]:
                    session.notify("NotifyKeyboardKeysym", "iu", keysym, 1)
                    held.append(keysym)
                self._tap(session, symbols[1])
            finally:
                for keysym in reversed(held):  # never leave a modifier stuck down
                    try:
                        session.notify("NotifyKeyboardKeysym", "iu", keysym, 0)
                    except NotAvailableHere:
                        break
        return f"Pressed {'+'.join(tokens)}"
