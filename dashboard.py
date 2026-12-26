"""Jarvis desktop HUD: native window, tray menu and global emergency-stop hotkey.

The window shows the same holographic HUD as the phone (served by
voice_call_server.py on 127.0.0.1:8765) inside Microsoft WebView2. It signs in
with a one-time local token that only this Windows account can read. Settings,
tasks, memory and security live in Jarvis Desktop (desktop/, v2 Phase 6); the
classic Tk dashboard was retired in v2 6.6 (see docs/v2/DESKTOP_PARITY.md), so
the tray's "Jarvis Desktop" item opens the new app.
"""
import argparse
import ctypes
from ctypes import wintypes
import json
import msvcrt
import os
from pathlib import Path
import secrets
import subprocess
import sys
import threading
import time
import urllib.request

from PIL import Image, ImageDraw
import pystray

import assistant
from jarvis_core import state
from ollama_runtime import managed_server
from jarvis_core.branding import ASSISTANT_NAME

HERE = Path(__file__).resolve().parent
SERVER = HERE / "voice_call_server.py"
# Iris Desktop: the per-user install (NSIS puts it in %LOCALAPPDATA%\Iris; before the 2026-12 rename it was
# %LOCALAPPDATA%\Jarvis\jarvis-desktop.exe, kept as a fallback), else this checkout's own build.
_LOCAL = Path(os.environ.get("LOCALAPPDATA", ""))
RELEASE = HERE / "desktop" / "src-tauri" / "target" / "release"
DESKTOP_APP = [_LOCAL / "Iris" / "iris-desktop.exe", _LOCAL / "Jarvis" / "jarvis-desktop.exe",
               RELEASE / "iris-desktop.exe", RELEASE / "jarvis-desktop.exe"]
DESKTOP_INSTALLER = HERE / "desktop" / "src-tauri" / "target" / "release" / "bundle" / "nsis"
BASE = "http://127.0.0.1:8765"
TOKEN = state.ROOT / "local-hud-token"
HOTKEY_ID = 0x4A41
ACCENT = "#4fd8ff"


def pythonw():
    candidate = Path(sys.executable).with_name("pythonw.exe")
    return str(candidate if candidate.exists() else sys.executable)


def server_up():
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(f"{BASE}/status", timeout=2) as response:
            return response.status == 200
    except OSError:
        return False


def ensure_server():
    if server_up():
        return
    subprocess.Popen([pythonw(), str(SERVER)], cwd=str(HERE), creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)
                     | getattr(subprocess, "DETACHED_PROCESS", 0), close_fds=True)
    deadline = time.monotonic() + 40
    while time.monotonic() < deadline:
        if server_up():
            return
        time.sleep(0.5)
    raise RuntimeError(f"The {ASSISTANT_NAME} HUD server did not start on 127.0.0.1:8765")


def new_token():
    token = secrets.token_urlsafe(32)
    state.atomic_write(TOKEN, token)
    return token


def sign_in_script(token):
    """Run once in the window's own page: the token goes in the body of a same-origin request, never in an address."""
    body = json.dumps(json.dumps({"token": token}))
    return ('fetch("/local-login", {method: "POST", headers: {"Content-Type": "application/json"}, body: ' + body + '})'
            '.then((reply) => { if (reply.ok) location.replace("/?pc=1"); });')


class Desktop:
    def __init__(self, smoke=False):
        import webview

        self.webview = webview
        self.smoke = smoke
        self.smoke_result = None
        self.quitting = False
        self.signed_in = False
        self.window = webview.create_window(
            ASSISTANT_NAME, f"{BASE}/", width=1440, height=920, min_size=(960, 640),
            background_color="#02060d", text_select=True)
        self.window.events.closing += self.on_closing
        self.window.events.loaded += self.on_loaded
        self.tray = self.create_tray()
        self.hotkey_tid = None
        self.hotkey_ok = self.register_hotkey()

    # -------------------------------------------------------------- window
    def on_closing(self):
        if self.quitting or self.smoke:
            return True
        self.window.hide()  # keep Jarvis running in the tray
        return False

    def on_loaded(self):
        if not self.signed_in and (self.window.get_current_url() or "").startswith(f"{BASE}/"):
            self.signed_in = True
            self.window.run_js(sign_in_script(new_token()))  # not evaluate_js: the page's policy refuses its eval()
        if not self.smoke:
            return

        def check():
            for _ in range(40):
                try:
                    ready = self.window.evaluate_js(
                        "(() => { const app = document.getElementById('app'); const c = document.getElementById('core');"
                        " return !!(app && !app.hidden && c && (c.getContext('webgl2') || c.getContext('webgl')"
                        " || c.width > 0) && document.getElementById('gauges').children.length > 0); })()")
                except Exception:  # noqa: BLE001 - page still loading
                    ready = False
                if ready:
                    self.smoke_result = True
                    break
                time.sleep(0.5)
            self.quit()

        threading.Thread(target=check, daemon=True).start()

    def show(self):
        self.window.show()
        self.window.restore()

    def quit(self):
        self.quitting = True
        if self.hotkey_tid:
            ctypes.windll.user32.PostThreadMessageW(self.hotkey_tid, 0x0012, 0, 0)
        try:
            self.tray.stop()
        finally:
            self.window.destroy()

    # -------------------------------------------------------------- tray and hotkey
    def create_tray(self):
        icon = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
        draw = ImageDraw.Draw(icon)
        draw.ellipse((4, 4, 60, 60), outline=ACCENT, width=5)
        draw.ellipse((22, 22, 42, 42), fill=ACCENT)

        def desktop_app():
            app = next((path for path in DESKTOP_APP if path.is_file()), None)
            if app is not None:
                subprocess.Popen([str(app)], creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            elif DESKTOP_INSTALLER.is_dir():
                os.startfile(str(DESKTOP_INSTALLER))  # not installed yet: show the installer


        def mute(flag):
            path = state.ROOT / "microphone-muted"
            path.touch() if flag else path.unlink(missing_ok=True)

        menu = pystray.Menu(
            pystray.MenuItem(f"Open {ASSISTANT_NAME}", lambda: self.show(), default=True),
            pystray.MenuItem(f"{ASSISTANT_NAME} Desktop (settings, tasks, memory)", lambda: desktop_app()),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Enable microphone", lambda: mute(False)),
            pystray.MenuItem("Disable microphone", lambda: mute(True)),
            pystray.MenuItem("Pause assistant (emergency stop)", lambda: assistant.emergency_stop()),
            pystray.MenuItem("Resume assistant", lambda: state.resume()),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem(f"Exit {ASSISTANT_NAME}", lambda: self.quit()),
        )
        tray = pystray.Icon("local-jarvis", icon, ASSISTANT_NAME, menu)
        tray.run_detached()
        return tray

    def register_hotkey(self):
        """Ctrl+Alt+Shift+J anywhere in Windows triggers the emergency stop."""
        ready = threading.Event()
        result = {"ok": False}

        def loop():
            user32 = ctypes.windll.user32
            result["ok"] = bool(user32.RegisterHotKey(None, HOTKEY_ID, 0x0002 | 0x0001 | 0x0004 | 0x4000, ord("J")))
            self.hotkey_tid = ctypes.windll.kernel32.GetCurrentThreadId()
            ready.set()
            if not result["ok"]:
                return
            message = wintypes.MSG()
            while user32.GetMessageW(ctypes.byref(message), None, 0, 0) > 0:
                if message.message == 0x0312 and message.wParam == HOTKEY_ID:
                    assistant.emergency_stop()
            user32.UnregisterHotKey(None, HOTKEY_ID)

        threading.Thread(target=loop, daemon=True, name="jarvis-hotkey").start()
        ready.wait(2)
        return result["ok"]

    def run(self):
        storage = state.ROOT / "webview"
        storage.mkdir(parents=True, exist_ok=True)
        if self.smoke:
            threading.Timer(45, self.quit).start()
        self.webview.start(gui="edgechromium", private_mode=True, storage_path=str(storage))
        return 0 if not self.smoke or self.smoke_result else 1


def bring_to_front():
    """Restore and focus the open Iris HUD window (it may be minimized or hidden in the tray)."""
    try:
        import win32con
        import win32gui
    except ImportError:
        return False
    found = []

    def match(handle, _):
        if win32gui.GetWindowText(handle) == ASSISTANT_NAME and win32gui.GetClassName(handle).startswith("WindowsForms"):
            found.append(handle)

    win32gui.EnumWindows(match, None)
    for handle in found:
        win32gui.ShowWindow(handle, win32con.SW_SHOW)
        win32gui.ShowWindow(handle, win32con.SW_RESTORE)
        try:
            win32gui.SetForegroundWindow(handle)
        except Exception:  # noqa: BLE001 - Windows may refuse focus stealing; the window is still shown
            pass
    return bool(found)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--smoke", action="store_true", help="Open, verify the HUD loaded with live data, and exit.")
    args = parser.parse_args()
    if sys.stdout is None or sys.stderr is None:  # pythonw: give stray output a home
        log = open(state.ROOT / "dashboard.log", "a", encoding="utf-8", buffering=1)  # noqa: SIM115
        sys.stdout = sys.stdout or log
        sys.stderr = sys.stderr or log
    try:
        state.ROOT.mkdir(exist_ok=True)
        with (state.ROOT / "dashboard.lock").open("a+b") as lock:
            try:
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            except OSError as error:
                if bring_to_front():  # launched again (desktop icon): show the window that's already open
                    return 0
                raise RuntimeError(f"{ASSISTANT_NAME} is already open. Use the tray icon to show it.") from error
            with managed_server():
                ensure_server()
                code = Desktop(smoke=args.smoke).run()
                if args.smoke:
                    print("Desktop HUD opened, signed in locally and rendered live data." if code == 0
                          else "Desktop HUD smoke test failed.")
                return code
    except (OSError, RuntimeError) as error:
        print(f"{ASSISTANT_NAME} dashboard error: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
