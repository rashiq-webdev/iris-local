"""Interactive-desktop C11 helper. Importing this module does not start capture."""
import ctypes as C
from ctypes import wintypes as W
import os
import sys
import threading
import time

from . import connect_input as ci


def indicator_text(device):
    name = "".join(c for c in device if c.isprintable())[:64] or "device"
    return f"Sharing keyboard and mouse with {name} - press Ctrl+Alt+Shift+Esc to stop"


def escape(held, vk):
    if not held.intersection((0x11, 0xA2, 0xA3)) or not held.intersection((0x12, 0xA4, 0xA5)):
        return None
    if vk == 0x7B:
        return "takeback"
    if held.intersection((0x10, 0xA0, 0xA1)):
        return {0x1B: "takeback", 0x4A: "emergency"}.get(vk)
    return None


# PC/AT set-1 scan codes to USB keyboard-page usages.
_BASE = bytes.fromhex(
    "00 29 1e 1f 20 21 22 23 24 25 26 27 2d 2e 2a 2b "
    "14 1a 08 15 17 1c 18 0c 12 13 2f 30 28 e0 04 16 "
    "07 09 0a 0b 0d 0e 0f 33 34 35 e1 31 1d 1b 06 19 "
    "05 11 10 36 37 38 e5 55 e2 2c 39 3a 3b 3c 3d 3e "
    "3f 40 41 42 43 53 47 5f 60 61 56 5c 5d 5e 57 59 "
    "5a 5b 62 63 00 00 64 44 45"
)
_EXT = {0x1C: 88, 0x1D: 228, 0x35: 84, 0x37: 70, 0x38: 230,
        0x47: 74, 0x48: 82, 0x49: 75, 0x4B: 80, 0x4D: 79,
        0x4F: 77, 0x50: 81, 0x51: 78, 0x52: 73, 0x53: 76,
        0x5B: 227, 0x5C: 231, 0x5D: 101}


class Routing:
    def __init__(self, edge, local, remote, emit, install, stop):
        self.sender = ci.InputShare(edge, local, remote)
        self.emit = emit
        self.install = install
        self.stop = stop
        self.dirty = False

    def sample(self, x, y, free, now):
        if not free:
            x = y = -1
        if self.sender.local_point(x, y, now):
            self.install()
            self.emit("enter", x, y)

    def check(self):
        if self.sender.phase == "closed":
            self.stop(self.sender.reason, self.sender.return_point)
            return False
        return True

    def motion(self, dx, dy, now):
        x, y = self.sender.position
        self.sender.motion(x + dx, y + dy, now)
        if self.check():
            self.dirty = True

    def flush(self):
        if self.dirty:
            self.emit("motion", *self.sender.position)
            self.dirty = False

    def discrete(self, kind, a, b, now):
        self.sender.input(kind, a, b, now)
        if self.check():
            self.flush()
            self.emit("input", int(kind), a, b)

    def poll(self, now):
        self.sender.poll(now)
        if self.check():
            self.flush()


def millis():
    return time.monotonic_ns() // 1_000_000


def emit(*words):
    data = (" ".join(map(str, (millis(), *words))) + "\n").encode("ascii")
    if os.write(1, data) != len(data):
        os._exit(1)


class Monitor(C.Structure):
    _fields_ = [("size", W.DWORD), ("bounds", W.RECT), ("work", W.RECT), ("flags", W.DWORD)]


class Mouse(C.Structure):
    _fields_ = [("pt", W.POINT), ("data", W.DWORD), ("flags", W.DWORD)]


class Keyboard(C.Structure):
    _fields_ = [("vk", W.DWORD), ("scan", W.DWORD), ("flags", W.DWORD)]


def bind(dll, name, result, *args):
    fn = getattr(dll, name)
    fn.restype, fn.argtypes = result, args
    return fn


class Desktop:
    def __init__(self, edge, device):
        import msvcrt
        import tkinter as tk

        self.edge = edge
        self.route = None
        self.target = None
        self.last_ack = millis()
        self.last_ping = 0
        self.held = set()
        self.hooks = []
        self.wheel = 0
        self.stopping = False
        u, k, a = C.windll.user32, C.windll.kernel32, C.windll.advapi32
        wts = C.windll.wtsapi32
        handle, ptr, word, number = W.HANDLE, C.c_void_p, W.DWORD, C.c_ssize_t
        self.proc = C.WINFUNCTYPE(number, C.c_int, C.c_size_t, number)
        self.windowproc = C.WINFUNCTYPE(number, handle, W.UINT, C.c_size_t, number)
        self.closehandle = bind(k, "CloseHandle", W.BOOL, handle)
        self.get_cursor = bind(u, "GetCursorPos", W.BOOL, ptr)
        self.set_cursor = bind(u, "SetCursorPos", W.BOOL, C.c_int, C.c_int)
        self.monitor_at = bind(u, "MonitorFromPoint", handle, W.POINT, word)
        self.monitor_info = bind(u, "GetMonitorInfoW", W.BOOL, handle, ptr)
        self.key_state = bind(u, "GetAsyncKeyState", C.c_short, C.c_int)
        self.install_hook = bind(u, "SetWindowsHookExW", handle, C.c_int, self.proc, handle, word)
        self.unhook = bind(u, "UnhookWindowsHookEx", W.BOOL, handle)
        self.chain = bind(u, "CallNextHookEx", number, handle, C.c_int, C.c_size_t, number)
        self.open_desktop = bind(u, "OpenInputDesktop", handle, word, W.BOOL, word)
        self.close_desktop = bind(u, "CloseDesktop", W.BOOL, handle)
        self.object_info = bind(u, "GetUserObjectInformationW", W.BOOL, handle, C.c_int, ptr, word, ptr)
        self.station = bind(u, "GetProcessWindowStation", handle)
        self.thread_desktop = bind(u, "GetThreadDesktop", handle, word)
        self.thread_id = bind(k, "GetCurrentThreadId", word)
        self.console_id = bind(k, "WTSGetActiveConsoleSessionId", word)
        pid_to_session = bind(k, "ProcessIdToSessionId", W.BOOL, word, ptr)
        self.session_id = word()
        if not pid_to_session(os.getpid(), C.byref(self.session_id)):
            raise OSError("Unknown Windows session")
        self.foreground = bind(u, "GetForegroundWindow", handle)
        self.owner_pid = bind(u, "GetWindowThreadProcessId", word, handle, ptr)
        self.open_process = bind(k, "OpenProcess", handle, word, W.BOOL, word)
        self.image = bind(k, "QueryFullProcessImageNameW", W.BOOL, handle, word, ptr, ptr)
        self.open_token = bind(a, "OpenProcessToken", W.BOOL, handle, word, ptr)
        self.token_info = bind(a, "GetTokenInformation", W.BOOL, handle, C.c_int, ptr, word, ptr)
        self.visible = bind(u, "IsWindowVisible", W.BOOL, handle)
        self.minimized = bind(u, "IsIconic", W.BOOL, handle)
        self.style = bind(u, "GetWindowLongW", W.LONG, handle, C.c_int)
        self.hit = bind(u, "WindowFromPoint", handle, W.POINT)
        self.root_of = bind(u, "GetAncestor", handle, handle, W.UINT)
        self.window_rect = bind(u, "GetWindowRect", W.BOOL, handle, ptr)
        self.module = bind(k, "GetModuleHandleW", handle, W.LPCWSTR)(None)
        self.hwnd = None
        self.ui_thread = self.thread_id()
        self.interactive_station = self.name(self.station()) == "winsta0"
        if not bind(u, "SetProcessDpiAwarenessContext", W.BOOL, handle)(-4):
            raise OSError("Physical pixel coordinates unavailable")
        if not self.ordinary_process(-1) or not self.safe():
            raise OSError("Interactive desktop unavailable")
        mode = word(1)  # PIPE_NOWAIT. A full pipe ends capture at the producer.
        set_pipe = bind(k, "SetNamedPipeHandleState", W.BOOL, handle, ptr, ptr, ptr)
        if not set_pipe(msvcrt.get_osfhandle(1), C.byref(mode), None, None):
            raise OSError("Nonblocking capture pipe unavailable")
        p = self.point()
        self.monitor = self.monitor_at(p, 0)
        mi = Monitor(C.sizeof(Monitor))
        if not self.monitor or not self.monitor_info(self.monitor, C.byref(mi)):
            raise OSError("Unknown monitor")
        self.bounds = mi.bounds
        b = self.bounds
        self.local = ci.Screen(b.right - b.left, b.bottom - b.top)
        self.anchor = ((b.left + b.right) // 2, (b.top + b.bottom) // 2)
        self.root = tk.Tk()
        self.root.withdraw()
        self.root.overrideredirect(True)
        self.root.attributes("-topmost", True)
        tk.Label(self.root, text=indicator_text(device), wraplength=min(480, self.local.width)).pack()
        tk.Button(self.root, text="Take back input", command=lambda: self.stop("takeback")).pack()
        self.root.deiconify()
        self.root.update_idletasks()
        self.hwnd = self.root_of(self.root.winfo_id(), 2)
        set_pos = bind(u, "SetWindowPos", W.BOOL, handle, handle, C.c_int, C.c_int, C.c_int, C.c_int, W.UINT)
        if not self.hwnd or not set_pos(self.hwnd, -1, mi.work.left + 8, mi.work.top + 8, 0, 0, 0x11):
            raise OSError("Sharing indicator unavailable")
        self.root.update()
        if not self.safe():
            raise OSError("Sharing indicator unavailable")
        set_proc = bind(u, "SetWindowLongPtrW" if C.sizeof(ptr) == 8 else "SetWindowLongW", ptr, handle, C.c_int, ptr)
        self.call_proc = bind(u, "CallWindowProcW", number, ptr, handle, W.UINT, C.c_size_t, number)
        self.wnd_callback = self.windowproc(self.window)
        self.previous = set_proc(self.hwnd, -4, C.cast(self.wnd_callback, ptr))
        if not self.previous or not bind(wts, "WTSRegisterSessionNotification", W.BOOL, handle, word)(self.hwnd, 0):
            raise OSError("Session notifications unavailable")
        register = bind(u, "RegisterHotKey", W.BOOL, handle, C.c_int, W.UINT, W.UINT)
        for ident, mods, key in ((1, 3, 0x7B), (2, 7, 0x1B)):
            if not register(self.hwnd, ident, mods | 0x4000, key):
                raise OSError("Take-back hotkey unavailable")
        eventproc = C.WINFUNCTYPE(None, handle, word, handle, W.LONG, W.LONG, word, word)
        self.switch_callback = eventproc(lambda *_: self.stop("desktop"))
        hook_event = bind(u, "SetWinEventHook", handle, word, word, handle, eventproc, word, word, word)
        if not hook_event(0x20, 0x20, None, self.switch_callback, 0, 0, 0):
            raise OSError("Desktop switch notifications unavailable")
        self.callbacks = (self.proc(self.keyboard), self.proc(self.mouse))
        self.root.report_callback_exception = lambda *_: os._exit(1)

    def name(self, handle):
        buf = C.create_unicode_buffer(256)
        needed = W.DWORD()
        if handle and self.object_info(handle, 2, buf, C.sizeof(buf), C.byref(needed)):
            return buf.value.casefold()
        return ""

    def ordinary_process(self, process):
        token = W.HANDLE()
        if not self.open_token(process, 8, C.byref(token)):
            return False
        try:
            for kind in (20, 26):  # TokenElevation, TokenUIAccess
                value, size = W.DWORD(), W.DWORD()
                if not self.token_info(token, kind, C.byref(value), C.sizeof(value), C.byref(size)):
                    return False
                if value.value:
                    return False
            return True
        finally:
            self.closehandle(token)

    def safe(self):
        if not self.interactive_station or self.console_id() != self.session_id.value:
            return False
        desktop = self.open_desktop(0, False, 1)  # DESKTOP_READOBJECTS
        if not desktop:
            return False
        try:
            if self.name(desktop) != "default" or self.name(self.thread_desktop(self.ui_thread)) != "default":
                return False
        finally:
            self.close_desktop(desktop)
        window = self.foreground()
        pid = W.DWORD()
        if not window or not self.owner_pid(window, C.byref(pid)):
            return False
        process = self.open_process(0x1000, False, pid.value)
        if not process:
            return False
        try:
            path = C.create_unicode_buffer(1024)
            length = W.DWORD(len(path))
            if not self.image(process, 0, path, C.byref(length)):
                return False
            if os.path.basename(path.value).lower() in ("consent.exe", "logonui.exe", "lockapp.exe", "credentialuibroker.exe"):
                return False
            if not self.ordinary_process(process) or self.foreground() != window:
                return False
        finally:
            self.closehandle(process)
        if self.hwnd is None:
            return True
        rect = W.RECT()
        if not (self.visible(self.hwnd) and not self.minimized(self.hwnd)
                and self.style(self.hwnd, -20) & 8 and self.window_rect(self.hwnd, C.byref(rect))):
            return False
        points = ((rect.left + 2, rect.top + 2), (rect.right - 3, rect.bottom - 3),
                  ((rect.left + rect.right) // 2, (rect.top + rect.bottom) // 2))
        return all(self.root_of(self.hit(W.POINT(x, y)), 2) == self.hwnd for x, y in points)

    def point(self):
        p = W.POINT()
        if not self.get_cursor(C.byref(p)):
            raise OSError("Pointer unavailable")
        return p

    def window(self, hwnd, msg, w, l):
        if msg in (0x312, 0x2B1, 0x7E, 0x2E0, 0x1A, 0x10):
            self.stop("takeback" if msg == 0x312 else "desktop")
        return self.call_proc(self.previous, hwnd, msg, w, l)

    def free(self):
        return not any(self.key_state(code) & 0x8000 for code in range(1, 255))

    def install(self):
        p = self.point()
        if not self.safe() or not self.free() or not self.edge_here(p):
            self.stop("changed")
        for hook, callback in zip((13, 14), self.callbacks):
            h = self.install_hook(hook, callback, self.module, 0)
            if not h:
                self.stop("unavailable")
            self.hooks.append(h)
        if not self.free() or not self.set_cursor(*self.anchor):
            self.stop("changed")

    def edge_here(self, p):
        steps = {"left": (-1, 0), "right": (1, 0), "top": (0, -1), "bottom": (0, 1)}
        dx, dy = steps[self.edge]
        return self.monitor_at(p, 0) == self.monitor and not self.monitor_at(W.POINT(p.x + dx, p.y + dy), 0)

    def stop(self, reason, point=None):
        if self.stopping:
            os._exit(1)
        self.stopping = True
        for h in self.hooks:
            self.unhook(h)
        if reason == "emergency":
            os._exit(42)  # Independent of space in the output pipe.
        if point is not None and self.safe():
            self.set_cursor(self.bounds.left + point[0], self.bounds.top + point[1])
        emit("end", reason)
        os._exit(0)

    def keyboard(self, n, msg, data):
        if n < 0:
            return self.chain(None, n, msg, data)
        try:
            if not self.safe():
                self.stop("desktop")
            key = Keyboard.from_address(data)
            if key.flags & 0x10:
                return self.chain(None, n, msg, data)
            down = msg in (0x100, 0x104)
            if down:
                why = escape(self.held, key.vk)
                if why:
                    self.stop(why)
                self.held.add(key.vk)
            else:
                if key.vk not in self.held:
                    return 1
                self.held.remove(key.vk)
            if key.vk in (0x13, 0x2C):
                hid = 72 if key.vk == 0x13 else 70
            elif key.flags & 1:
                hid = _EXT.get(key.scan)
            else:
                hid = _BASE[key.scan] if key.scan < len(_BASE) else 0
            if hid:
                self.route.discrete(ci.Kind.KEY, hid, int(down), millis())
            return 1
        except BaseException:
            os._exit(1)

    def mouse(self, n, msg, data):
        if n < 0:
            return self.chain(None, n, msg, data)
        try:
            if not self.safe():
                self.stop("desktop")
            m = Mouse.from_address(data)
            if m.flags & 1:
                return self.chain(None, n, msg, data)
            now = millis()
            if msg == 0x200:
                p = self.point()
                dx, dy = m.pt.x - p.x, m.pt.y - p.y
                if dx or dy:
                    self.route.motion(dx, dy, now)
            elif msg in (0x201, 0x202, 0x204, 0x205, 0x207, 0x208):
                button = 1 + (msg - 0x201) // 3
                self.route.discrete(ci.Kind.BUTTON, button, int(msg in (0x201, 0x204, 0x207)), now)
            elif msg == 0x20A:
                self.wheel += C.c_short(m.data >> 16).value
                steps = abs(self.wheel) // 120
                if steps:
                    up = self.wheel > 0
                    self.wheel -= steps * (120 if up else -120)
                    self.route.discrete(ci.Kind.WHEEL, min(15, steps), int(up), now)
            return 1
        except BaseException:
            os._exit(1)

    def read_parent(self):
        try:
            for line in sys.stdin.buffer:
                fields = line.split()
                if fields == [b"ok"]:
                    self.last_ack = millis()
                elif len(fields) == 3 and fields[0] == b"arm" and self.target is None:
                    self.target = ci.Screen(*map(int, fields[1:]))
                    self.last_ack = millis()
                else:
                    break
        finally:
            os._exit(0)

    def tick(self):
        now = millis()
        if now - self.last_ack > 500 or not self.safe():
            self.stop("unavailable")
        if self.target is not None and self.route is None:
            self.route = Routing(self.edge, self.local, self.target, emit, self.install, self.stop)
        if self.route is not None:
            if self.route.sender.phase == "armed":
                p = self.point()
                self.route.sample(p.x - self.bounds.left, p.y - self.bounds.top,
                                  self.edge_here(p) and self.free(), now)
            else:
                self.route.poll(now)
        if now - self.last_ping >= 100:
            emit("ping")
            self.last_ping = now
        self.root.after(8, self.tick)

    def run(self):
        self.last_ack = millis()
        threading.Thread(target=self.read_parent, daemon=True).start()
        emit("ready", self.local.width, self.local.height)
        self.tick()
        self.root.mainloop()


if __name__ == "__main__":
    if sys.platform != "win32" or len(sys.argv) != 3 or sys.argv[1] not in ci.EDGES:
        raise SystemExit(2)
    try:
        Desktop(sys.argv[1], sys.argv[2]).run()
    finally:
        os._exit(1)
