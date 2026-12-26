"""Windows system inspection and control using measured data."""
import ctypes
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time

from . import state
from .tooling import Assessment, ToolDef
from .branding import ASSISTANT_NAME
from .winapi import system_name

SYSTEM32 = Path(os.environ.get("SystemRoot", "")) / "System32"  # Windows only; on Linux these tools report "not available"
# Jarvis often runs without a console (pythonw, the call server, the dashboard). Without this flag every
# console tool it starts opens a visible Windows Terminal window.
HIDDEN = getattr(subprocess, "CREATE_NO_WINDOW", 0)
SETTINGS_PAGES = {
    "display": "ms-settings:display", "sound": "ms-settings:sound", "bluetooth": "ms-settings:bluetooth",
    "wifi": "ms-settings:network-wifi", "network": "ms-settings:network-status", "battery": "ms-settings:batterysaver",
    "storage": "ms-settings:storagesense", "apps": "ms-settings:appsfeatures", "updates": "ms-settings:windowsupdate",
    "notifications": "ms-settings:notifications", "power": "ms-settings:powersleep", "privacy": "ms-settings:privacy",
    "home": "ms-settings:",
}
MEDIA_KEYS = {"volume_up": 0xAF, "volume_down": 0xAE, "mute": 0xAD, "play_pause": 0xB3,
              "next_track": 0xB0, "previous_track": 0xB1, "stop_media": 0xB2}


def gpu():
    executable = SYSTEM32 / "nvidia-smi.exe"
    if not executable.is_file():
        return {"ok": False, "error": "nvidia-smi is unavailable"}
    result = subprocess.run(
        [str(executable), "--query-gpu=name,temperature.gpu,memory.used,memory.total,utilization.gpu,power.draw",
         "--format=csv,noheader,nounits"], check=True, capture_output=True, text=True, timeout=5, creationflags=HIDDEN)
    keys = ("name", "temperature_c", "vram_used_mib", "vram_total_mib", "utilization_percent", "power_w")
    return {"gpus": [dict(zip(keys, (value.strip() for value in line.split(",")), strict=True))
                     for line in result.stdout.splitlines() if line.strip()]}


def overview():
    import psutil

    memory = psutil.virtual_memory()
    battery = psutil.sensors_battery()
    disks = []
    for part in psutil.disk_partitions(all=False):
        if "cdrom" in part.opts or not part.fstype:
            continue
        try:
            usage = psutil.disk_usage(part.mountpoint)
        except OSError:
            continue
        disks.append({"drive": part.mountpoint, "total_gib": round(usage.total / 2**30, 1),
                      "free_gib": round(usage.free / 2**30, 1), "used_percent": usage.percent})
    interfaces = {name: stats.isup for name, stats in psutil.net_if_stats().items()
                  if not name.lower().startswith(("loopback", "vethernet"))}
    result = {
        "cpu_percent": psutil.cpu_percent(interval=0.5),
        "cpu_cores_logical": psutil.cpu_count(),
        "ram_used_gib": round(memory.used / 2**30, 1),
        "ram_total_gib": round(memory.total / 2**30, 1),
        "ram_percent": memory.percent,
        "disks": disks,
        "battery": None if battery is None else {
            "percent": round(battery.percent), "charging": battery.power_plugged,
            "minutes_left": None if battery.secsleft in (psutil.POWER_TIME_UNLIMITED, psutil.POWER_TIME_UNKNOWN)
            else battery.secsleft // 60},
        "network_up_interfaces": sorted(name for name, up in interfaces.items() if up),
        "uptime_hours": round((time.time() - psutil.boot_time()) / 3600, 1),
    }
    try:
        result["gpu"] = gpu().get("gpus")
    except (OSError, subprocess.SubprocessError) as error:
        result["gpu"] = f"unavailable: {error}"
    return result


def top_processes(sort_by="memory", limit=8):
    import psutil

    rows = []
    for process in psutil.process_iter(["pid", "name", "memory_info", "cpu_percent"]):
        info = process.info
        if info["memory_info"] is None:
            continue
        rows.append({"pid": info["pid"], "name": info["name"],
                     "memory_mib": round(info["memory_info"].rss / 2**20), "cpu_percent": info["cpu_percent"] or 0})
    if sort_by == "cpu":
        psutil.cpu_percent(None)
        for process in psutil.process_iter():
            try:
                process.cpu_percent(None)
            except (psutil.Error, OSError):
                pass
        time.sleep(0.5)
        cpu = {}
        for process in psutil.process_iter(["pid"]):
            try:
                cpu[process.pid] = process.cpu_percent(None)
            except (psutil.Error, OSError):
                pass
        for row in rows:
            row["cpu_percent"] = cpu.get(row["pid"], 0)
    key = "cpu_percent" if sort_by == "cpu" else "memory_mib"
    return {"processes": sorted(rows, key=lambda row: row[key], reverse=True)[:limit]}


def network():
    import psutil
    import socket

    result = {"interfaces": {name: stats.isup for name, stats in psutil.net_if_stats().items()}}
    try:
        socket.create_connection(("1.1.1.1", 443), timeout=3).close()
        result["internet_reachable"] = True
    except OSError:
        result["internet_reachable"] = False
    if sys.platform == "darwin":
        result["wifi"] = "Wi-Fi details are not available on macOS yet"
        return result
    wlan = subprocess.run([str(SYSTEM32 / "netsh.exe"), "wlan", "show", "interfaces"],
                          capture_output=True, text=True, timeout=5, check=False, creationflags=HIDDEN)
    fields = {}
    for line in wlan.stdout.splitlines():
        if ":" in line:
            key, value = (part.strip() for part in line.split(":", 1))
            if key in {"State", "SSID", "Signal", "Radio type"}:
                fields[key.lower().replace(" ", "_")] = value
    result["wifi"] = fields or "no wireless interface reported"
    return result


def _macos():
    from . import macos_system
    return macos_system


def _linux_system():
    """The Linux system controls from the platform layer (flag linux_input, off by default: they refuse with a message)."""
    from . import desktop_platform
    return desktop_platform.get_platform().system


def press_media(key, times=1):
    if sys.platform != "win32":
        if state.paused():
            raise RuntimeError(f"{ASSISTANT_NAME} is paused")
        if sys.platform == "darwin":
            return _macos().press_media(key, times)
        return _linux_system().press_media(key, times)
    user = ctypes.windll.user32
    code = MEDIA_KEYS[key]
    for _ in range(times):
        if state.paused():
            raise RuntimeError(f"{ASSISTANT_NAME} is paused")
        user.keybd_event(code, 0, 1, 0)
        user.keybd_event(code, 0, 3, 0)
        time.sleep(0.03)
    return {"ok": True, "pressed": key, "times": times}


def open_settings(page):
    os.startfile(SETTINGS_PAGES[page])
    return {"ok": True, "opened": f"Windows Settings: {page}"}


def session_lock_flag():
    """Windows' own lock flag for this process's session: True locked, False unlocked, None unknown.
    Windows 11 shows the lock "curtain" (LockApp) on the normal desktop, so the desktop check below said
    "unlocked" while the PC was locked (2026-11-25)."""
    from ctypes import wintypes

    class INFO1(ctypes.Structure):
        _fields_ = [("SessionId", wintypes.ULONG), ("SessionState", ctypes.c_int), ("SessionFlags", wintypes.LONG),
                    ("rest", ctypes.c_byte * 1024)]

    class INFO(ctypes.Structure):
        _fields_ = [("Level", wintypes.DWORD), ("Data", INFO1)]

    kernel32, wts = ctypes.windll.kernel32, ctypes.windll.wtsapi32
    wts.WTSQuerySessionInformationW.argtypes = [wintypes.HANDLE, wintypes.DWORD, ctypes.c_int,
                                                ctypes.POINTER(ctypes.c_void_p), ctypes.POINTER(wintypes.DWORD)]
    wts.WTSFreeMemory.argtypes = [ctypes.c_void_p]
    session = wintypes.DWORD()
    if not kernel32.ProcessIdToSessionId(kernel32.GetCurrentProcessId(), ctypes.byref(session)):
        return None
    buffer, size = ctypes.c_void_p(), wintypes.DWORD()
    if not wts.WTSQuerySessionInformationW(None, session, 25, ctypes.byref(buffer), ctypes.byref(size)):
        return None
    try:
        flag = ctypes.cast(buffer, ctypes.POINTER(INFO)).contents.Data.SessionFlags
    finally:
        wts.WTSFreeMemory(buffer)
    return {0: True, 1: False}.get(flag)


def lock_app_in_front():
    """Is Windows 11's lock curtain (LockApp.exe) the window in front? (It stays running after unlocking, and the
    session lock flag above read "locked" both before and after unlocking on this PC, so neither works alone.)"""
    if sys.platform != "win32":
        return False
    from ctypes import wintypes

    user32, kernel32 = ctypes.windll.user32, ctypes.windll.kernel32
    user32.GetForegroundWindow.restype = wintypes.HWND
    kernel32.OpenProcess.restype = wintypes.HANDLE
    hwnd = user32.GetForegroundWindow()
    if not hwnd:
        return False
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    process = kernel32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not process:
        return False
    try:
        name = ctypes.create_unicode_buffer(520)
        size = wintypes.DWORD(len(name))
        if not kernel32.QueryFullProcessImageNameW(wintypes.HANDLE(process), 0, name, ctypes.byref(size)):
            return False
        return name.value.rsplit("\\", 1)[-1].casefold() == "lockapp.exe"
    finally:
        kernel32.CloseHandle(wintypes.HANDLE(process))


def is_locked():
    """True while the Windows lock screen is showing: the curtain (LockApp in front) or the sign-in box (the
    secure desktop). Read-only check."""
    if sys.platform != "win32":
        # Not known on Linux yet. An OSError is "unknown": callers that need the answer (typing into a window) refuse,
        # and pc_locked() turns it into None, which the microphone route treats as "not safe".
        raise OSError(f"Lock detection is not available on {system_name()} yet")
    try:
        if lock_app_in_front():
            return True
    except OSError:
        pass
    user32 = ctypes.windll.user32
    user32.OpenInputDesktop.restype = ctypes.c_void_p
    desktop = user32.OpenInputDesktop(0, False, 0x0100)  # DESKTOP_SWITCHDESKTOP
    if not desktop:
        return True
    try:
        return not user32.SwitchDesktop(ctypes.c_void_p(desktop))
    finally:
        user32.CloseDesktop(ctypes.c_void_p(desktop))


class KeepAwake:
    """Ask Windows not to sleep or turn the display off while enabled. Does not touch the lock screen."""

    ES_CONTINUOUS, ES_SYSTEM_REQUIRED, ES_DISPLAY_REQUIRED = 0x80000000, 0x1, 0x2

    def __init__(self):
        import threading

        self._lock = threading.Lock()
        self._until = 0.0
        self._thread = None

    def status(self):
        remaining = self._until - time.monotonic()
        return {"on": remaining > 0, "minutes_left": max(0, round(remaining / 60))}

    def enable(self, hours=4):
        import threading

        with self._lock:
            self._until = time.monotonic() + hours * 3600
            if self._thread is None or not self._thread.is_alive():
                self._thread = threading.Thread(target=self._run, daemon=True, name="jarvis-keep-awake")
                self._thread.start()
        return self.status()

    def disable(self):
        self._until = 0.0
        return self.status()

    def _run_macos(self):
        # Apple's own tool: -d display, -i idle sleep, -w ends with this process whatever happens to it.
        awake = subprocess.Popen(["/usr/bin/caffeinate", "-d", "-i", "-w", str(os.getpid())], creationflags=HIDDEN)
        try:
            while time.monotonic() < self._until and not state.paused():
                time.sleep(1)
        finally:
            awake.terminate()
            awake.wait()
            self._until = 0.0

    def _run(self):
        if sys.platform == "darwin":
            return self._run_macos()
        kernel = ctypes.windll.kernel32
        flags = self.ES_CONTINUOUS | self.ES_SYSTEM_REQUIRED | self.ES_DISPLAY_REQUIRED
        try:
            while time.monotonic() < self._until and not state.paused():
                kernel.SetThreadExecutionState(flags)
                time.sleep(30)
        finally:
            kernel.SetThreadExecutionState(self.ES_CONTINUOUS)
            self._until = 0.0


def lock_computer():
    if sys.platform != "win32":
        return _linux_system().lock()
    if not ctypes.windll.user32.LockWorkStation():
        raise OSError("Windows refused to lock the session")
    return {"ok": True, "locked": True}


def power(action, delay_seconds=60):
    if sys.platform != "win32":
        return _linux_system().power(action, delay_seconds)
    flag = {"shutdown": "/s", "restart": "/r"}[action]
    result = subprocess.run([str(SYSTEM32 / "shutdown.exe"), flag, "/t", str(delay_seconds)],
                            capture_output=True, text=True, timeout=10, check=False, creationflags=HIDDEN)
    if result.returncode:
        raise OSError(result.stderr.strip() or "shutdown.exe failed")
    return {"ok": True, "scheduled": action, "in_seconds": delay_seconds, "cancel_with": "cancel_shutdown"}


def cancel_shutdown():
    if sys.platform != "win32":
        return _linux_system().cancel_power()
    result = subprocess.run([str(SYSTEM32 / "shutdown.exe"), "/a"], capture_output=True, text=True, timeout=10,
                            check=False, creationflags=HIDDEN)
    return {"ok": result.returncode == 0, "detail": (result.stderr or result.stdout).strip() or "cancelled"}


def disk_space():
    if sys.platform != "win32":
        from . import linux_system
        return linux_system.disk_space()
    usage = shutil.disk_usage(Path.home().anchor)
    return {"drive": Path.home().anchor, "total_gib": round(usage.total / 2**30, 2), "free_gib": round(usage.free / 2**30, 2)}


TOOLS = [
    ToolDef("system_overview", "Measured CPU, RAM, disks, battery, network, uptime and GPU.", overview,
            groups=("system",)),
    ToolDef("gpu_metrics", "NVIDIA GPU temperature, VRAM, utilization and power.", gpu, groups=("system", "models")),
    ToolDef("disk_space", "Free and total space on the Windows user drive.", disk_space, groups=("system", "files")),
    ToolDef("top_processes", "Processes using the most memory or CPU.", top_processes,
            {"sort_by": {"type": "string", "enum": ["memory", "cpu"]},
             "limit": {"type": "integer", "minimum": 1, "maximum": 25}}, groups=("system",)),
    ToolDef("network_status", "Network interfaces, Wi-Fi state and internet reachability.", network, groups=("system",)),
    ToolDef("media_key", "Volume up/down, mute, play/pause, next/previous track.", press_media,
            {"key": {"type": "string", "enum": list(MEDIA_KEYS)},
             "times": {"type": "integer", "minimum": 1, "maximum": 20}}, ("key",), "routine", ("system",)),
    ToolDef("open_windows_settings", "Open a Windows Settings page.", open_settings,
            {"page": {"type": "string", "enum": list(SETTINGS_PAGES)}}, ("page",), "routine", ("system",)),
    ToolDef("lock_computer", "Lock the Windows session.", lock_computer, risk="routine", groups=("system",)),
    ToolDef("schedule_power_action", "Schedule a shutdown or restart after a delay.", power,
            {"action": {"type": "string", "enum": ["shutdown", "restart"]},
             "delay_seconds": {"type": "integer", "minimum": 30, "maximum": 3600}}, ("action",),
            lambda args: Assessment("consequential", f"Schedule a Windows {args['action']} in "
                                    f"{args.get('delay_seconds', 60)} seconds."), ("system",)),
    ToolDef("cancel_shutdown", "Cancel a scheduled shutdown or restart.", cancel_shutdown, risk="routine",
            groups=("system",)),
]
