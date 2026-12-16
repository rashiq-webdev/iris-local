"""Any other operating system (macOS, BSD): every call fails closed."""
from .base import Capture, Clipboard, Elements, Input, NotAvailableHere, Platform, SystemControls


def _stub(base):
    class Stub(base):
        def __getattribute__(self, name):
            attribute = object.__getattribute__(self, name)
            if name.startswith("_") or not callable(attribute):
                return attribute

            def refuse(*_args, **_kwargs):
                raise NotAvailableHere("Desktop automation is not available on this operating system")
            return refuse
    return Stub


def build():
    platform = Platform(*(_stub(base)() for base in (Capture, Elements, Input, Clipboard, SystemControls)))
    platform.name = "unsupported"
    return platform
