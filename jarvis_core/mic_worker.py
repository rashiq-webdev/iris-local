"""Default Windows recording endpoint and its compulsory local listening notice."""
from contextlib import ExitStack
import ctypes as C
from ctypes import wintypes as W
import os
import sys
import threading
import time

from . import audio_worker as audio
from .audio_stream import MIC_LIMIT_SECONDS
from .input_capture_win import bind


class Microphone:
    # The engine supplies C13's stereo float format, including for mono microphones.
    read = audio.Loopback.read

    def __init__(self, stack):
        ptr, ref, u32 = audio.PTR, C.byref, audio.U32
        method, guid, checked = audio.method, audio.guid, audio.checked
        ole = C.WinDLL("ole32")
        checked(ole.CoInitializeEx(None, 2))
        stack.callback(ole.CoUninitialize)

        def own(interface):
            stack.callback(method(interface, 2), interface)
            return interface

        enum, endpoint, client, capture = ptr(), ptr(), ptr(), ptr()
        clsid = guid("bcde0395-e52f-467c-8e3d-c4579291692e")
        iid = guid("a95664d2-9614-4f35-a746-de8db63617e6")
        checked(ole.CoCreateInstance(ref(clsid), None, 1, ref(iid), ref(enum)))
        own(enum)
        checked(method(enum, 4, u32, u32, ptr)(enum, 1, 1, ref(endpoint)))  # eCapture, eMultimedia
        own(endpoint)
        iid = guid("1cb9ad4c-dbfa-4c32-b178-c2f568a703b2")
        checked(method(endpoint, 3, ptr, u32, ptr, ptr)(endpoint, ref(iid), 1, None, ref(client)))
        own(client)
        fmt = audio.WaveFormat(0xfffe, 2, audio.RATE, audio.RATE * 8, 8, 32, 22, 32, 3,
                               guid("00000003-0000-0010-8000-00aa00389b71"))
        initialize = method(client, 3, u32, u32, C.c_int64, C.c_int64, ptr, ptr)
        checked(initialize(client, 0, 0x88000000, 300000, 0, ref(fmt), None))  # shared, auto-convert
        capacity = u32()
        checked(method(client, 4, ptr)(client, ref(capacity)))
        if not 0 < capacity.value <= audio.RATE // 5:
            raise OSError("Unsupported microphone buffer")
        self.capacity = capacity.value
        iid = guid("c8adbd64-e71e-48a0-a4de-185c395cd317")
        checked(method(client, 14, ptr, ptr)(client, ref(iid), ref(capture)))
        self.capture = own(capture)
        self.packet_size = method(capture, 5, ptr)
        self.get_buffer = method(capture, 3, ptr, ptr, ptr, ptr, ptr)
        self.release = method(capture, 4, u32)
        self.counter = C.windll.kernel32.QueryPerformanceCounter
        frequency = C.c_int64()
        if not C.windll.kernel32.QueryPerformanceFrequency(ref(frequency)):
            raise OSError("Performance counter unavailable")
        self.frequency = frequency.value
        checked(method(client, 10)(client))
        stack.callback(method(client, 11), client)


class Notice:
    def __init__(self, device, message="Your phone ({name}) is listening to this PC's microphone",
                 button="Stop listening", corner="left"):
        """corner: "left" (top-left, the PC microphone), "right" (top-right, Talk through PC) or "center" (the PC camera). Each notice must
        stay uncovered, so the two never share a spot: both can run at once (owner, 2026-12-02)."""
        import tkinter as tk
        from . import display_topology

        user = C.windll.user32
        if not bind(user, "SetProcessDpiAwarenessContext", W.BOOL, W.HANDLE)(-4):
            raise OSError("Cannot verify screen coordinates")
        self.ancestor = bind(user, "GetAncestor", W.HWND, W.HWND, W.UINT)
        self.hit = bind(user, "WindowFromPoint", W.HWND, W.POINT)
        self.style = bind(user, "GetWindowLongW", W.LONG, W.HWND, C.c_int)
        self.rect = bind(user, "GetWindowRect", W.BOOL, W.HWND, C.POINTER(W.RECT))
        self.physical = lambda: display_topology.summary()["physical"]
        monitor = next(p for p in self.physical() if p["device"] and p["w"] and p["h"])
        root = self.root = tk.Tk()
        root.withdraw()
        root.overrideredirect(True)
        root.attributes("-topmost", True)
        name = "".join(c for c in device if c.isprintable())[:60] or "Paired phone"
        self.label = tk.Label(root, text=message.format(name=name),
                              wraplength=min(420, monitor["w"]))
        self.label.pack(padx=8, pady=4)
        self.button = tk.Button(root, text=button, command=self.stop)
        self.button.pack(pady=4)
        root.protocol("WM_DELETE_WINDOW", self.stop)
        root.report_callback_exception = lambda *_: os._exit(21)
        root.deiconify()
        root.update_idletasks()
        self.hwnd = self.ancestor(root.winfo_id(), 2)
        position = bind(user, "SetWindowPos", W.BOOL, W.HWND, W.HWND, C.c_int, C.c_int,
                        C.c_int, C.c_int, W.UINT)
        x = monitor["x"] + 8
        if corner == "right":
            x = monitor["x"] + max(8, monitor["w"] - root.winfo_reqwidth() - 8)
        elif corner == "center":  # the PC camera's notice: top-centre, never over the other two
            x = monitor["x"] + max(8, (monitor["w"] - root.winfo_reqwidth()) // 2)
        if not position(self.hwnd, -1, x, monitor["y"] + 8, 0, 0, 0x11):
            raise OSError("Cannot position microphone notice")
        root.update()
        root.bind("<Unmap>", lambda event: self.stop() if event.widget is root else None)
        root.bind("<Destroy>", lambda event: self.stop() if event.widget is root else None)

    @staticmethod
    def stop():
        os._exit(20)  # Release WASAPI even if a native capture call or IPC write is blocked.

    def check(self):
        from . import sessions

        rect = W.RECT()
        if (sessions.active_session() != sessions.own_session() or not self.root.winfo_viewable()
                or not self.style(self.hwnd, -20) & 8 or not self.rect(self.hwnd, C.byref(rect))):
            raise OSError("Microphone notice unavailable")
        if not any(p["device"] and p["x"] <= rect.left < rect.right <= p["x"] + p["w"]
                   and p["y"] <= rect.top < rect.bottom <= p["y"] + p["h"] for p in self.physical()):
            raise OSError("Microphone notice is off screen")
        points = [(x, y) for x in (rect.left + 2, rect.right - 3)
                  for y in (rect.top + 2, rect.bottom - 3)]
        for widget in (self.label, self.button):
            points.append((widget.winfo_rootx() + widget.winfo_width() // 2,
                           widget.winfo_rooty() + widget.winfo_height() // 2))
        if any(self.ancestor(self.hit(W.POINT(x, y)), 2) != self.hwnd for x, y in points):
            raise OSError("Microphone notice is covered")


def listen(notice, start):
    heartbeat = time.monotonic()
    ended = threading.Event()

    def watchdog():
        while not ended.wait(0.1):
            if time.monotonic() - heartbeat > 0.5:
                os._exit(21)

    def tick():
        nonlocal heartbeat
        notice.check()
        heartbeat = time.monotonic()
        notice.root.after(50, tick)

    tick()  # No capture thread until the actual, mapped notice passes the visibility check.
    threading.Thread(target=watchdog, daemon=True).start()
    try:
        start()
        notice.root.mainloop()
    finally:
        ended.set()


def main(device):
    # Load numpy and PyAV (FFmpeg) first, before the stdin reader thread starts: on Windows, loading their native
    # libraries while another thread is blocked reading the stdin pipe hung for ever (the notice showed, the
    # microphone never opened and every phone attempt timed out; 2026-12-01, owner's first try).
    import av  # noqa: F401
    import numpy  # noqa: F401

    from . import echo_cancel

    cancel_echo = echo_cancel.available()  # loads the LiveKit SDK's native library now too, for the same reason

    # The LAN listener and loopback server may accept requests on different event loops.
    # The kernel also excludes workers left running by a previous server instance.
    kernel = C.WinDLL("kernel32", use_last_error=True)
    C.set_last_error(0)
    mutex = bind(kernel, "CreateMutexW", W.HANDLE, W.HANDLE, W.BOOL, W.LPCWSTR)(
        None, False, r"Global\OpenJarvisLocal.PcMicrophone")
    if not mutex or C.get_last_error() == 183:
        return 24
    wanted = threading.Event()

    def requests():
        try:
            while os.read(sys.stdin.fileno(), 1) == b"N":
                wanted.set()
        finally:
            os._exit(0)  # Parent gone, including during startup or a blocked write.

    def capture():
        try:
            with ExitStack() as stack:
                encoder = audio.Encoder()
                source = Microphone(stack)
                if cancel_echo:
                    # What the PC's speakers play (e.g. the phone's voice with Talk through PC) is removed from the
                    # microphone, so the phone doesn't hear itself (owner, 2026-12-02).
                    try:
                        speakers = audio.Loopback(stack)
                    except Exception:  # noqa: BLE001 - no output to listen to: noise and loudness are still improved
                        speakers = None
                    try:
                        source = echo_cancel.EchoCancelled(source, speakers)
                    except Exception:  # noqa: BLE001 - the plain microphone as before
                        pass
                audio.serve(source, encoder, wanted, threading.Event(), sys.stdout.buffer)
        finally:
            os._exit(23)

    threading.Thread(target=requests, daemon=True).start()
    if MIC_LIMIT_SECONDS is not None:  # no limit by default
        deadline = threading.Timer(MIC_LIMIT_SECONDS, lambda: os._exit(22))
        deadline.daemon = True
        deadline.start()
    try:
        listen(Notice(device), threading.Thread(target=capture, daemon=True).start)
    finally:
        os._exit(21)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
