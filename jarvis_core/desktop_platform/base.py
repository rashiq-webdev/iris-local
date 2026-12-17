"""Interfaces every desktop platform adapter implements (capture, elements, input, clipboard, system controls).

Small on purpose: they name what the tools need, not how Windows or Linux do it. An adapter that cannot do a thing raises
NotAvailableHere (an OSError), so the tool fails closed with a clear message.
"""
from ..winapi import NotAvailableHere

__all__ = ["NotAvailableHere", "Capture", "Elements", "Input", "Clipboard", "SystemControls", "Platform"]


class Capture:
    def grab(self):
        """The whole desktop (every monitor) as an RGB PIL image."""
        raise NotImplementedError

    def virtual_screen(self):
        """(left, top, width, height) of all monitors together, in physical pixels."""
        raise NotImplementedError


class Elements:
    def list_windows(self, filter=""):
        raise NotImplementedError

    def elements(self, window="", contains=""):
        """Numbered, clickable/typeable controls of a window (default: the one in front). Read-only."""
        raise NotImplementedError

    def act(self, number, action="click", text="", submit=False):
        """Press (or focus and type into) the control numbered by the last elements() call."""
        raise NotImplementedError


class Input:
    def pointer(self, action, x=None, y=None, **options):
        """One pointer gesture: move, click, double, right, scroll, down, up."""
        raise NotImplementedError

    def type_text(self, window, text, submit=False):
        raise NotImplementedError

    def hotkey(self, window, keys):
        raise NotImplementedError


class Clipboard:
    def read(self):
        raise NotImplementedError

    def write(self, text):
        raise NotImplementedError


class SystemControls:
    def press_media(self, key, times=1):
        raise NotImplementedError

    def lock(self):
        raise NotImplementedError

    def power(self, action, delay_seconds=60):
        raise NotImplementedError

    def cancel_power(self):
        raise NotImplementedError


class Platform:
    """The adapter set for one operating system."""

    name = "unknown"

    def __init__(self, capture, elements, input, clipboard, system):
        self.capture, self.elements, self.input, self.clipboard, self.system = capture, elements, input, clipboard, system
