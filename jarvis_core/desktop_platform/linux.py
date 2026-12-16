"""Linux backends: fail-closed stubs. Nothing here touches the screen, keyboard, mouse or clipboard yet.

Each group sits behind an experimental flag (default off, state.DEFAULTS): linux_capture, linux_input (input, clipboard and
system controls), linux_a11y (elements). Off or on, every call raises NotAvailableHere; the message says which.
Real X11/Wayland backends replace these one at a time (docs/linux/PLATFORM_LAYER.md)."""
from .base import Capture, Clipboard, Elements, Input, NotAvailableHere, Platform, SystemControls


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


LinuxCapture = _stub(Capture, "screen capture", "linux_capture")
LinuxElements = _stub(Elements, "accessibility", "linux_a11y")
LinuxInput = _stub(Input, "keyboard and mouse input", "linux_input")
LinuxClipboard = _stub(Clipboard, "clipboard", "linux_input")
LinuxSystem = _stub(SystemControls, "system controls", "linux_input")


def build(flags):
    platform = Platform(LinuxCapture(flags), LinuxElements(flags), LinuxInput(flags), LinuxClipboard(flags),
                        LinuxSystem(flags))
    platform.name = "linux"
    return platform
