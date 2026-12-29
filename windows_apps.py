"""Launch a fixed Windows desktop app and verify its visible window."""
from ctypes import wintypes
import ctypes
import os
from pathlib import Path
import re
import time
from jarvis_core.branding import ASSISTANT_NAME

APPS = {
    "calculator": ("calc.exe", {"calculatorapp.exe", "calculator.exe"}),
    "notepad": ("notepad.exe", {"notepad.exe"}),
    "task manager": ("Taskmgr.exe", {"taskmgr.exe"}),
    "paint": ("mspaint.exe", {"mspaint.exe"}),
}
PACKAGED_APPS = {
    "paint": "Microsoft.Paint_8wekyb3d8bbwe!App",
}


def requested_app(prompt):  # some people still say the old name
    match = re.fullmatch(r"(?:(?:hey )?(?:iris|jarvis)[, ]+)?(?:please )?(?:open|start|launch) (?:the )?(.+?)[.!]?", prompt.strip(), re.I)
    name = match.group(1).casefold() if match else None
    return name if name in APPS else None


def windows_for(image_names):
    user = ctypes.WinDLL("user32", use_last_error=True)
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    user.GetWindowThreadProcessId.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.DWORD))
    user.IsWindowVisible.argtypes = (wintypes.HWND,)
    kernel.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    kernel.OpenProcess.restype = wintypes.HANDLE
    kernel.CloseHandle.argtypes = (wintypes.HANDLE,)
    kernel.QueryFullProcessImageNameW.argtypes = (
        wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD),
    )
    matching = []
    callback_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    @callback_type
    def visit(window, _):
        if user.IsWindowVisible(window):
            pid = wintypes.DWORD()
            user.GetWindowThreadProcessId(window, ctypes.byref(pid))
            handle = kernel.OpenProcess(0x1000, False, pid.value)
            if handle:
                try:
                    path = ctypes.create_unicode_buffer(1024)
                    size = wintypes.DWORD(len(path))
                    if kernel.QueryFullProcessImageNameW(handle, 0, path, ctypes.byref(size)):
                        if Path(path.value).name.casefold() in image_names:
                            matching.append(int(window))
                finally:
                    kernel.CloseHandle(handle)
        return True

    user.EnumWindows.argtypes = (callback_type, wintypes.LPARAM)
    user.EnumWindows(visit, 0)
    return matching


def open_app(name, should_stop):
    executable, image_names = APPS[name]
    if should_stop():
        raise ValueError(f"{ASSISTANT_NAME} is paused")
    before = windows_for(image_names)
    if before:
        return {"ok": True, "app": name, "window": "already visible"}
    system_path = Path(os.environ["SystemRoot"]) / "System32" / executable
    if name in PACKAGED_APPS and not system_path.is_file():
        os.startfile("shell:AppsFolder\\" + PACKAGED_APPS[name])
    else:
        os.startfile(system_path)
    expiry = time.monotonic() + 8
    while time.monotonic() < expiry and not should_stop():
        if windows_for(image_names):
            return {"ok": True, "app": name, "window": "visible"}
        time.sleep(0.2)
    return {"ok": False, "app": name, "error": "A visible window could not be verified"}
