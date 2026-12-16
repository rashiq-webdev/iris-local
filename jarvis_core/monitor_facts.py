"""Which display a window is on, for the model (additive keys on active_window / screen_elements).

facts_for_window(hwnd) -> {"display": {"number", "of", "primary", "width", "height", "x", "y", "name"}} or {} when
Windows can't say. Read-only. The pure part (build, number_from_gdi) is separate so it can be tested anywhere.
"""
import ctypes
import re
from ctypes import wintypes

from . import winapi

MONITOR_DEFAULTTONEAREST = 2
MONITORINFOF_PRIMARY = 1
_user32 = winapi.load("user32")


class MONITORINFOEXW(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT), ("rcWork", wintypes.RECT),
                ("dwFlags", wintypes.DWORD), ("szDevice", wintypes.WCHAR * 32)]


def number_from_gdi(device):
    """'\\\\.\\DISPLAY2' -> 2 (the number Windows Settings shows), or None."""
    match = re.search(r"DISPLAY(\d+)", device or "", re.I)
    return int(match.group(1)) if match else None


def build(device, left, top, right, bottom, primary, count, friendly=""):
    facts = {"number": number_from_gdi(device), "of": count, "primary": bool(primary),
             "width": right - left, "height": bottom - top, "x": left, "y": top}
    if friendly:
        facts["name"] = friendly[:60]
    return {"display": facts}


def monitor_count():
    return int(_user32.GetSystemMetrics(80))  # SM_CMONITORS: monitors on the desktop


def _friendly(device):
    try:
        from . import display_topology

        for path in display_topology.paths():
            if path.get("gdi") == device and not path.get("virtual"):
                return path.get("name", "")
    except Exception:  # noqa: BLE001 - the friendly name is a bonus
        pass
    return ""


def facts_for_window(hwnd):
    try:
        _user32.MonitorFromWindow.argtypes = (wintypes.HWND, wintypes.DWORD)
        _user32.MonitorFromWindow.restype = wintypes.HANDLE
        _user32.GetMonitorInfoW.argtypes = (wintypes.HANDLE, ctypes.POINTER(MONITORINFOEXW))
        monitor = _user32.MonitorFromWindow(hwnd, MONITOR_DEFAULTTONEAREST)
        if not monitor:
            return {}
        info = MONITORINFOEXW()
        info.cbSize = ctypes.sizeof(MONITORINFOEXW)
        if not _user32.GetMonitorInfoW(monitor, ctypes.byref(info)):
            return {}
        box = info.rcMonitor
        return build(info.szDevice, box.left, box.top, box.right, box.bottom, info.dwFlags & MONITORINFOF_PRIMARY,
                     monitor_count(), _friendly(info.szDevice))
    except Exception:  # noqa: BLE001 - never break the tool this decorates
        return {}
