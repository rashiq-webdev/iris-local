"""What is on the screen, and where (Windows): the window list in z-order, the monitors, and the window under a point.

Read-only helpers for jarvis_core/frame_stream.py (Private mode, per-display awareness) and the grounded click
(jarvis_core/tools_screen_stream.py). All coordinates are physical pixels of the virtual screen. Anywhere else these
raise NotAvailableHere, so the tools fail closed. Nothing here captures pixels.
"""
import ctypes
from ctypes import wintypes
import sys

from . import winapi

user32 = winapi.load("user32")
dwmapi = winapi.load("dwmapi")
DWMWA_EXTENDED_FRAME_BOUNDS = 9
DWMWA_CLOAKED = 14
GA_ROOT = 2


class _Rect(ctypes.Structure):
    _fields_ = [("left", ctypes.c_long), ("top", ctypes.c_long), ("right", ctypes.c_long), ("bottom", ctypes.c_long)]


def _need_windows():
    if sys.platform != "win32":
        raise winapi.NotAvailableHere("screen probing is a Windows feature and is not available on this system")


def _dpi_aware():
    from .remote_screen import _DpiAware

    return _DpiAware()


def _process(hwnd, cache):
    from . import tools_desktop

    pid = tools_desktop._pid(hwnd)
    if pid not in cache:
        cache[pid] = tools_desktop._process_name(pid)
    return cache[pid]


def _frame_rect(hwnd):
    """The visible window box (without the invisible resize border Windows 10/11 adds), physical pixels."""
    rect = _Rect()
    try:
        if dwmapi.DwmGetWindowAttribute(wintypes.HWND(hwnd), DWMWA_EXTENDED_FRAME_BOUNDS, ctypes.byref(rect),
                                        ctypes.sizeof(rect)) == 0:
            return rect.left, rect.top, rect.right, rect.bottom
    except OSError:
        pass
    user32.GetWindowRect(wintypes.HWND(hwnd), ctypes.byref(rect))
    return rect.left, rect.top, rect.right, rect.bottom


def windows_top_down():
    """Every visible top-level window, topmost first: {"hwnd", "process", "title", "rect", "minimized"}."""
    _need_windows()
    found, cache = [], {}
    callback_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    @callback_type
    def visit(hwnd, _):
        if not user32.IsWindowVisible(hwnd):
            return True
        cloaked = ctypes.c_int(0)
        try:
            dwmapi.DwmGetWindowAttribute(wintypes.HWND(hwnd), DWMWA_CLOAKED, ctypes.byref(cloaked), 4)
        except OSError:
            pass
        if cloaked.value:  # on another virtual desktop, or a suspended store app: not on screen
            return True
        rect = _frame_rect(int(hwnd))
        if rect[2] - rect[0] <= 0 or rect[3] - rect[1] <= 0:
            return True
        found.append({"hwnd": int(hwnd), "process": _process(hwnd, cache), "rect": rect,
                      "minimized": bool(user32.IsIconic(hwnd)), "title": ""})
        return True

    user32.EnumWindows.argtypes = (callback_type, wintypes.LPARAM)
    with _dpi_aware():
        user32.EnumWindows(visit, 0)
    return found


def monitors():
    """[{"number", "primary", "x", "y", "width", "height"}] for every monitor, numbered like Windows Settings."""
    _need_windows()
    from . import monitor_facts

    rows = []
    callback_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HANDLE, wintypes.HDC, ctypes.POINTER(_Rect),
                                       wintypes.LPARAM)

    @callback_type
    def visit(handle, _dc, _rect, _data):
        info = monitor_facts.MONITORINFOEXW()
        info.cbSize = ctypes.sizeof(monitor_facts.MONITORINFOEXW)
        if user32.GetMonitorInfoW(handle, ctypes.byref(info)):
            box = info.rcMonitor
            rows.append({"number": monitor_facts.number_from_gdi(info.szDevice),
                         "primary": bool(info.dwFlags & monitor_facts.MONITORINFOF_PRIMARY),
                         "x": box.left, "y": box.top, "width": box.right - box.left, "height": box.bottom - box.top})
        return True

    user32.GetMonitorInfoW.argtypes = (wintypes.HANDLE, ctypes.POINTER(monitor_facts.MONITORINFOEXW))
    user32.EnumDisplayMonitors.argtypes = (wintypes.HDC, ctypes.POINTER(_Rect), callback_type, wintypes.LPARAM)
    with _dpi_aware():
        user32.EnumDisplayMonitors(None, None, visit, 0)
    return rows


def window_at(x, y):
    """The top-level window under a physical point: {"hwnd", "process", "title"}, or None when nothing is there."""
    _need_windows()
    from . import tools_desktop

    user32.WindowFromPoint.restype = wintypes.HWND
    user32.GetAncestor.restype = wintypes.HWND
    user32.GetAncestor.argtypes = (wintypes.HWND, wintypes.UINT)
    with _dpi_aware():
        hwnd = user32.WindowFromPoint(wintypes.POINT(int(x), int(y)))
    if not hwnd:
        return None
    root = user32.GetAncestor(hwnd, GA_ROOT) or hwnd
    return {"hwnd": int(root), "process": _process(root, {}), "title": tools_desktop._title(root)[:120]}


def password_at(x, y):
    """True when a password box is under the point (UI Automation IsPassword), False when the control there is not
    one, None when it can't be told (no UI Automation provider for that window; many browser pages are like that)."""
    try:
        from pywinauto import Desktop

        element = Desktop(backend="uia").from_point(int(x), int(y))
        return bool(element.element_info.element.CurrentIsPassword)
    except Exception:  # noqa: BLE001 - no provider, no element, no pywinauto: unknown
        return None
