"""Windows DLL handles that can be imported anywhere (standard library only).

On Windows `load("user32")` is `ctypes.WinDLL("user32", use_last_error=True)`, exactly as before. On other systems it is a
stub: modules that set function types at import time still import, and calling any Windows function raises
NotAvailableHere (an OSError), so a Windows-only tool fails closed with a clear message instead of crashing the server.
"""
import ctypes
import sys


class NotAvailableHere(OSError):
    """A Windows-only function was called on another operating system."""


def system_name():
    """This system's name for "not available on ... yet" messages off Windows."""
    return "macOS" if sys.platform == "darwin" else "Linux"


class _Stub:
    def __init__(self, name):
        self._name = name

    def __getattr__(self, attribute):
        if attribute.startswith("__"):
            raise AttributeError(attribute)
        child = _Stub(f"{self._name}.{attribute}")
        object.__setattr__(self, attribute, child)
        return child

    def __call__(self, *args, **kwargs):
        raise NotAvailableHere(f"{self._name} is a Windows feature and is not available on this system")


def load(name):
    if sys.platform == "win32":
        return ctypes.WinDLL(name, use_last_error=True)
    return _Stub(name)
