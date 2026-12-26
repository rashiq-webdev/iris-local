"""Read and briefly cache the Windows AC line status. On battery Jarvis stops keeping the local model loaded
(no pre-load at start or per call, 2-minute keep-alive): the owner chose "Save power on battery" (2026-12-01)."""
import ctypes
import sys
import time


class _SystemPowerStatus(ctypes.Structure):
    _fields_ = [
        ("ACLineStatus", ctypes.c_ubyte),
        ("BatteryFlag", ctypes.c_ubyte),
        ("BatteryLifePercent", ctypes.c_ubyte),
        ("SystemStatusFlag", ctypes.c_ubyte),
        ("BatteryLifeTime", ctypes.c_uint32),
        ("BatteryFullLifeTime", ctypes.c_uint32),
    ]


_cache = {}


def _read_ac_line():
    if sys.platform == "darwin":
        from . import macos_system

        return macos_system.on_ac_power()
    if sys.platform != "win32":
        return None
    status = _SystemPowerStatus()
    if ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(status)):
        return status.ACLineStatus
    return None


def on_battery() -> bool:
    """Return whether Windows reports that the AC line is offline."""
    now = time.monotonic()
    checked_at, battery = _cache.get("status", (float("-inf"), False))
    if now - checked_at >= 10:
        try:
            battery = _read_ac_line() == 0
        except Exception:
            battery = False
        _cache["status"] = (now, battery)
    return battery
