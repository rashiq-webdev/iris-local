"""Esc twice, or touching the keyboard or mouse, stops what Iris is doing on the screen.

Idea taken from Freefall (MIT, github.com/walidboulanouar/freefall), rewritten for Iris: a listen-only low-level
keyboard and mouse hook (Windows) that never blocks input and ignores injected events, so Iris's own typing and
clicking, and the phone's remote control, never count as "the user".

* Esc pressed twice within a second while a request is running stops that request (the same stop as the phone card's
  Stop: approvals are declined, running commands killed). Iris keeps listening and is not paused.
* While Iris itself is typing or clicking (screen_lock.acting()), any key, mouse button, wheel turn or a real mouse
  movement by the user stops the request, so Iris never types over what the person is doing.

Hold-to-talk (flag `ptt`, jarvis_core/ptt.py) shares this keyboard hook: `Watcher(arbiter, chord=ChordTracker)` also sees
key-ups and swallows the push-to-talk chord, and only that exact chord, nothing else. Docs: docs/voice/HOLD_TO_TALK.md.

The decision logic is `Arbiter` (no operating system code, tested directly); `start()` installs the hooks.
"""
import ctypes
import sys
import threading
import time

ESC_WINDOW_S = 1.0
MOVE_EVENTS = 3      # this many real mouse-move events ...
MOVE_WINDOW_S = 0.25  # ... inside this long count as the user moving the mouse
MODIFIERS = {0x10, 0x11, 0x12, 0x5B, 0x5C, 0xA0, 0xA1, 0xA2, 0xA3, 0xA4, 0xA5}
VK_ESCAPE = 0x1B


class Arbiter:
    """Turns physical input events into "stop the request" decisions."""

    def __init__(self, stop, busy, acting, now=time.monotonic):
        self.stop = stop        # stop(reason)
        self.busy = busy        # a request is running
        self.acting = acting    # Iris is typing or clicking right now
        self.now = now
        self._last_escape = None
        self._moves = []

    def key(self, vk, injected=False):
        if injected:
            return
        at = self.now()
        if vk == VK_ESCAPE:
            double = self._last_escape is not None and at - self._last_escape <= ESC_WINDOW_S
            self._last_escape = None if double else at
            if double and self.busy():
                self.stop("Esc pressed twice")
                return
        if vk in MODIFIERS:
            return  # holding Ctrl or Shift is not typing
        if self.acting():
            self.stop("keyboard used while Iris was acting")

    def button(self, injected=False):
        """A mouse button press or a wheel turn."""
        if not injected and self.acting():
            self.stop("mouse used while Iris was acting")

    def move(self, injected=False):
        if injected or not self.acting():
            self._moves.clear()
            return
        at = self.now()
        self._moves = [t for t in self._moves if at - t <= MOVE_WINDOW_S] + [at]
        if len(self._moves) >= MOVE_EVENTS:
            self._moves.clear()
            self.stop("mouse moved while Iris was acting")


def _default_stop(reason):
    """Runs from the hook: hand the work to a thread so the hook returns at once."""
    def work():
        from . import state

        if state.cancel_requests():
            state.audit("input_guard", "stopped", {"reason": reason})

    threading.Thread(target=work, daemon=True, name="iris-input-guard-stop").start()


def make_arbiter(stop=None):
    from . import screen_lock, state

    return Arbiter(stop or _default_stop, lambda: state.active_requests() > 0, screen_lock.acting)


class Watcher:
    """The Windows hooks on their own thread. `stop()` removes them."""

    def __init__(self, arbiter, chord=None):
        self.arbiter = arbiter  # may be None when only hold-to-talk is on
        self.chord = chord      # a ptt.ChordTracker, or None
        self.ok = False
        self._thread_id = None
        self._ready = threading.Event()
        self._thread = None

    def start(self):
        if sys.platform != "win32":
            return False
        self._thread = threading.Thread(target=self._run, daemon=True, name="iris-input-guard")
        self._thread.start()
        self._ready.wait(3)
        return self.ok

    def stop(self):
        if self._thread_id:
            ctypes.windll.user32.PostThreadMessageW(self._thread_id, 0x0012, 0, 0)  # WM_QUIT
        if self._thread:
            self._thread.join(2)

    def _run(self):
        from ctypes import wintypes

        user32, kernel32 = ctypes.windll.user32, ctypes.windll.kernel32
        lresult, lparam, wparam = ctypes.c_ssize_t, ctypes.c_ssize_t, ctypes.c_size_t
        proc = ctypes.WINFUNCTYPE(lresult, ctypes.c_int, wparam, lparam)
        user32.SetWindowsHookExW.argtypes = (ctypes.c_int, proc, wintypes.HINSTANCE, wintypes.DWORD)
        user32.SetWindowsHookExW.restype = wintypes.HHOOK
        user32.CallNextHookEx.argtypes = (wintypes.HHOOK, ctypes.c_int, wparam, lparam)
        user32.CallNextHookEx.restype = lresult
        user32.UnhookWindowsHookEx.argtypes = (wintypes.HHOOK,)
        kernel32.GetModuleHandleW.restype = wintypes.HMODULE

        class Keyboard(ctypes.Structure):
            _fields_ = [("vk", wintypes.DWORD), ("scan", wintypes.DWORD), ("flags", wintypes.DWORD),
                        ("time", wintypes.DWORD), ("extra", ctypes.c_size_t)]

        class Mouse(ctypes.Structure):
            _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long), ("data", wintypes.DWORD),
                        ("flags", wintypes.DWORD), ("time", wintypes.DWORD), ("extra", ctypes.c_size_t)]

        hooks = []

        def keyboard(code, w, l):
            try:
                if code == 0 and w in (0x100, 0x101, 0x104, 0x105):
                    event = ctypes.cast(l, ctypes.POINTER(Keyboard)).contents
                    injected = bool(event.flags & 0x10)  # LLKHF_INJECTED
                    down = w in (0x100, 0x104)
                    if down and self.arbiter:
                        self.arbiter.key(event.vk, injected)
                    if self.chord and self.chord.key(event.vk, down, injected):
                        return 1  # the exact push-to-talk chord: eaten so Space is not typed
            except Exception:  # noqa: BLE001 - a hook must never raise into Windows
                pass
            return user32.CallNextHookEx(None, code, w, l)

        def mouse(code, w, l):
            try:
                if code == 0:
                    event = ctypes.cast(l, ctypes.POINTER(Mouse)).contents
                    injected = bool(event.flags & 0x01)  # LLMHF_INJECTED
                    if w in (0x201, 0x204, 0x207, 0x20A):
                        self.arbiter.button(injected)
                    elif w == 0x200:
                        self.arbiter.move(injected)
            except Exception:  # noqa: BLE001
                pass
            return user32.CallNextHookEx(None, code, w, l)

        self._callbacks = (proc(keyboard), proc(mouse))  # kept alive for as long as the hooks are installed
        module = kernel32.GetModuleHandleW(None)
        hooks.append(user32.SetWindowsHookExW(13, self._callbacks[0], module, 0))
        if self.arbiter:
            hooks.append(user32.SetWindowsHookExW(14, self._callbacks[1], module, 0))
        self.ok = all(hooks)
        self._thread_id = kernel32.GetCurrentThreadId()
        self._ready.set()
        if self.ok:
            message = wintypes.MSG()
            while user32.GetMessageW(ctypes.byref(message), None, 0, 0) > 0:
                pass
        for hook in hooks:
            if hook:
                user32.UnhookWindowsHookEx(hook)


_watcher = None


def start(ptt_sink=None):
    """Install the hooks unless both the guard setting and hold-to-talk are off, or they are already running.

    `ptt_sink` (a callable taking "down", "up" or "cancel") turns on the push-to-talk chord from the `ptt_hotkey`
    setting, only while the `ptt` setting is on. Returns the Watcher, or None."""
    global _watcher
    from . import ptt, state

    if _watcher is not None:
        return _watcher
    settings = state.load_settings()
    guard = settings.get("input_guard", True)
    chord = None
    if ptt_sink is not None and settings.get("ptt"):
        chord = ptt.ChordTracker(ptt.hotkey_or_default(settings.get("ptt_hotkey")), ptt_sink, _async_key_down)
    if not guard and chord is None:
        return None
    watcher = Watcher(make_arbiter() if guard else None, chord)
    _watcher = watcher if watcher.start() else None
    return _watcher


def _async_key_down(vk):
    return bool(ctypes.windll.user32.GetAsyncKeyState(vk) & 0x8000)
