"""Load win32ui before this process has any other thread (2026-12-29).

pywinauto imports win32ui (pywin32's MFC part) the first time a window is read or typed into. If another thread is
running Python at that moment, a garbage collection there can meet win32ui's half-made objects and the whole process
dies with an access violation: answering Claude from the phone right after a restart took the server down. Loaded
first, while there is only the main thread, it is safe. Call load() at the very top of a program that has threads.
"""
import sys


def load():
    """True when win32ui is loaded. Never raises: without pywin32 only the desktop tools are missing."""
    if sys.platform != "win32":
        return False
    try:
        import win32ui  # noqa: F401
    except Exception:  # noqa: BLE001 - not installed, or MFC missing: the desktop tools say so when used
        return False
    return True
