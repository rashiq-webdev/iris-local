"""Linux backends. Each group sits behind an experimental flag (default off, state.DEFAULTS): linux_capture, linux_input
(input, clipboard and system controls), linux_a11y (elements).

Capture and pointer/keyboard input are real on X11 (x11.py over xlib.py, ctypes only). They connect lazily on first use:
flag off -> NotAvailableHere naming the flag; Wayland -> NotAvailableHere saying the portal path is not implemented
(session.py, docs/linux/WAYLAND_DESIGN.md) unless the experimental flag linux_wayland is also on, which uses the
xdg-desktop-portal backends (wayland.py, portal.py; optional jeepney); no DISPLAY -> NotAvailableHere. Elements use the AT-SPI backend (atspi.py) when linux_a11y is on. Clipboard and system controls use jarvis_core/linux_system.py
(fixed argv tools; a missing tool is NotAvailableHere) when linux_input is on."""
import threading

from .base import Capture, Clipboard, Elements, Input, NotAvailableHere, Platform, SystemControls
from .session import detect_session, require_x11


def _closed(group, flag, flags):
    if flags.get(flag):
        return NotAvailableHere(f"Linux {group} is not implemented yet (flag {flag} is on, but no backend exists)")
    return NotAvailableHere(f"Linux {group} is turned off (experimental flag {flag})")


def _stub(base, group, flag):
    class Stub(base):
        def __init__(self, flags):
            self._flags = flags

        def __getattribute__(self, name):
            attribute = object.__getattribute__(self, name)
            if name.startswith("_") or not callable(attribute):
                return attribute

            def refuse(*_args, **_kwargs):
                raise _closed(group, flag, object.__getattribute__(self, "_flags"))
            return refuse
    Stub.__name__ = f"Linux{base.__name__}"
    return Stub


LinuxElements = _stub(Elements, "accessibility", "linux_a11y")
class LinuxClipboard(Clipboard):
    """Real backend (wl-clipboard / xclip / xsel) only with flag linux_input on; otherwise fail closed."""

    def __init__(self, flags):
        self._flags = flags

    def _gate(self):
        if not self._flags.get("linux_input"):
            raise _closed("clipboard", "linux_input", self._flags)
        from .. import linux_system
        return linux_system

    def read(self):
        return self._gate().clipboard_read()

    def write(self, text):
        return self._gate().clipboard_write(text)


class LinuxSystem(SystemControls):
    """Volume, media keys, lock, power through fixed argv lists, only with flag linux_input on."""

    def __init__(self, flags):
        self._flags = flags

    def _gate(self):
        if not self._flags.get("linux_input"):
            raise _closed("system controls", "linux_input", self._flags)
        from .. import linux_system
        return linux_system

    def press_media(self, key, times=1):
        return self._gate().press_media(key, times)

    def lock(self):
        return self._gate().lock()

    def power(self, action, delay_seconds=60):
        return self._gate().power(action, delay_seconds)

    def cancel_power(self):
        return self._gate().cancel_power()


class _Connection:
    """One X11 connection shared by capture and input, opened on first use."""

    def __init__(self, env, server_factory):
        self.env, self.server_factory, self.server, self.lock = env, server_factory, None, threading.Lock()

    def get(self):
        with self.lock:
            if self.server is None:
                display = require_x11(self.env)
                factory = self.server_factory
                if factory is None:
                    from .xlib import XServer as factory
                self.server = factory(display)
            return self.server


class _Lazy:
    """Resolves the real backend per call; refuses first if the flag is off."""

    def __init__(self, flag, group, flags, connection):
        self._flag, self._group, self._flags, self._connection, self._backend = flag, group, flags, connection, None

    def _real(self):
        if not self._flags.get(self._flag):
            raise NotAvailableHere(f"Linux {self._group} is turned off (experimental flag {self._flag})")
        if self._backend is None:
            if self._wayland():
                self._backend = self._make_wayland()  # portal path (flag linux_wayland); consent is the compositor's dialog
            else:
                self._backend = self._make(self._connection.get())
        return self._backend

    def _wayland(self):
        return bool(self._flags.get("linux_wayland")) and detect_session(self._connection.env)["type"] == "wayland"


class LinuxCapture(_Lazy, Capture):
    def __init__(self, flags, connection):
        super().__init__("linux_capture", "screen capture", flags, connection)

    def _make(self, server):
        from .x11 import X11Capture
        return X11Capture(server)

    def _make_wayland(self):
        from .wayland import WaylandCapture
        return WaylandCapture()

    def grab(self, monitor=None):
        return self._real().grab(monitor)

    def virtual_screen(self):
        return self._real().virtual_screen()

    def monitors(self):
        return self._real().monitors()

    def primary_monitor(self):
        return self._real().primary_monitor()


class LinuxInput(_Lazy, Input):
    def __init__(self, flags, connection):
        super().__init__("linux_input", "keyboard and mouse input", flags, connection)

    def _make(self, server):
        from .x11 import X11Input
        return X11Input(server)

    def _make_wayland(self):
        from .wayland import WaylandInput
        return WaylandInput()

    def pointer(self, action, x=None, y=None, **options):
        return self._real().pointer(action, x=x, y=y, **options)

    def type_text(self, window, text, submit=False):
        return self._real().type_text(window, text, submit)

    def hotkey(self, window, keys):
        return self._real().hotkey(window, keys)


def _elements(flags):
    """AT-SPI backend when linux_a11y is on (the bus is only opened on first use); the fail-closed stub otherwise."""
    if not flags.get("linux_a11y"):
        return LinuxElements(flags)
    from . import atspi, atspi_dbus
    return atspi.AtspiElements(lambda: atspi_dbus.open_source())


def build(flags, env=None, server_factory=None):
    connection = _Connection(env, server_factory)
    platform = Platform(LinuxCapture(flags, connection), _elements(flags), LinuxInput(flags, connection),
                        LinuxClipboard(flags), LinuxSystem(flags))
    platform.name = "linux"
    return platform
