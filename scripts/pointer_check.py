"""Check that the native video worker draws the mouse pointer, on the real screen, through VideoSession.

    <venv python> scripts/pointer_check.py [profile] [out_dir]

It opens a still gray full-screen window (a second copy of this script) with three regions: the normal arrow
everywhere, an I-beam region (Tk cursor "xterm") and a region whose cursor is Tk "none" (on Windows that is a blank cursor image, not a hidden pointer). It then moves the real
pointer with SetCursorPos along known targets, takes keyframes from the worker, decodes them with PyAV and finds the
pointer as the pixels that differ from the gray. It also checks the pacing rules: a still pointer on a still desktop is
idle, a pointer-only move produces a frame, and continuous pointer motion never exceeds the profile's frame rate.
The pointer is put back where it started. Needs a desktop session, Desktop Duplication and the built exe.
"""
import ctypes
import ctypes.wintypes as wt
import json
import subprocess
import sys
import threading
import time
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[1]
GRAY = 128
user32 = ctypes.windll.user32
user32.GetCursorInfo.argtypes = [ctypes.c_void_p]
user32.GetIconInfo.argtypes = [wt.HANDLE, ctypes.c_void_p]


def window_mode():
    """The still gray window. Closes itself after a while."""
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        pass
    import tkinter as tk

    root = tk.Tk()
    root.attributes("-fullscreen", True)
    root.attributes("-topmost", True)
    root.configure(bg="#808080", cursor="arrow")
    for (x, y, w, h, cursor) in ((1200, 700, 500, 300, "xterm"), (100, 700, 400, 300, "none")):
        tk.Frame(root, bg="#303030" if cursor == "xterm" else "#808080", cursor=cursor).place(x=x, y=y, width=w, height=h)
    root.after(int(float(sys.argv[2]) * 1000), root.destroy)
    root.mainloop()


class Pointer:
    def __init__(self):
        user32.SetProcessDPIAware()
        point = wt.POINT()
        user32.GetCursorPos(ctypes.byref(point))
        self.start = (point.x, point.y)

    def move(self, x, y):
        user32.SetCursorPos(int(x), int(y))

    def restore(self):
        user32.SetCursorPos(*self.start)


def cursor_truth():
    """What Windows says the current cursor is: (showing, hotspot_x, hotspot_y) from GetCursorInfo + GetIconInfo."""

    class CursorInfo(ctypes.Structure):
        _fields_ = [("cbSize", wt.DWORD), ("flags", wt.DWORD), ("hCursor", wt.HANDLE), ("pt", wt.POINT)]

    class IconInfo(ctypes.Structure):
        _fields_ = [("fIcon", wt.BOOL), ("xHotspot", wt.DWORD), ("yHotspot", wt.DWORD), ("hbmMask", wt.HANDLE), ("hbmColor", wt.HANDLE)]

    info = CursorInfo()
    info.cbSize = ctypes.sizeof(info)
    user32.GetCursorInfo(ctypes.byref(info))
    result = {"showing": bool(info.flags & 1)}
    icon = IconInfo()
    if info.hCursor and user32.GetIconInfo(info.hCursor, ctypes.byref(icon)):
        result["hotspot"] = [icon.xHotspot, icon.yHotspot]
        result["color_bitmap"] = bool(icon.hbmColor)  # False: a monochrome cursor
        for bitmap in (icon.hbmMask, icon.hbmColor):
            if bitmap:
                ctypes.windll.gdi32.DeleteObject(ctypes.c_void_p(bitmap))
    return result


def decode(payloads):
    import av

    decoder = av.CodecContext.create("h264", "r")
    frames = []
    for data in list(payloads) + [None]:
        for packet in decoder.parse(data):
            frames.extend(decoder.decode(packet))
    frames.extend(decoder.decode(None))
    return frames


def pointer_box(image, scale, around, radius=80):
    """Bounding box (left, top, right, bottom, pixel count) in output pixels of the pixels in a window around `around`
    that differ from that window's median colour (the background), or None."""
    import numpy as np

    array = image.to_ndarray(format="rgb24").astype(int)
    cx, cy = int(around[0] * scale), int(around[1] * scale)
    r = int(radius * scale)
    top, left = max(0, cy - r), max(0, cx - r)
    crop = array[top:cy + r, left:cx + r]
    background = np.median(crop.reshape(-1, 3), axis=0)
    diff = abs(crop - background).max(axis=2) > 40
    ys, xs = np.nonzero(diff)
    if len(xs) == 0:
        return None
    return int(xs.min()) + left, int(ys.min()) + top, int(xs.max()) + 1 + left, int(ys.max()) + 1 + top, int(diff.sum())


def main():
    from jarvis_core import state, video_stream
    from unittest import mock

    profile = sys.argv[1] if len(sys.argv) > 1 else "balanced"
    out_dir = Path(sys.argv[2]) if len(sys.argv) > 2 else None
    window = subprocess.Popen([sys.executable, __file__, "--window", "75"],
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    pointer = Pointer()
    report = {"profile": profile, "pointer_start": pointer.start, "targets": [], "checks": {}}
    session = None
    try:
        time.sleep(7)  # Windows shows the animated arrow-and-ring cursor for a few seconds after a process starts
        pointer.move(960, 540)
        with mock.patch.object(state, "load_settings", return_value={"video_engine": "rust", "video_engine_native_accepted": True}):
            session = video_stream.VideoSession(0, profile)
        header, payload = session.next(key=True)
        assert header["type"] == "frame" and session.backend == "rust", header
        w, h = header["w"], header["h"]
        scale = w / 1920
        report["encoded_size"] = [w, h]

        def keyframe(x, y, name, cap=None):
            pointer.move(x, y)
            time.sleep(0.4)
            for _ in range(8):  # drain a pointer-only frame or two
                session.next()
            head, data = session.next(key=True)
            assert head["type"] == "frame" and head["key"], head
            image = decode([data])[0]
            box = pointer_box(image, scale, around=(x, y))
            entry = {"name": name, "target": [x, y], "expected_in_frame": [round(x * scale, 1), round(y * scale, 1)], "box": box}
            if box:
                entry["box_top_left_vs_target_px"] = [round(box[0] - x * scale, 1), round(box[1] - y * scale, 1)]
                entry["box_center_vs_target_px"] = [round((box[0] + box[2]) / 2 - x * scale, 1), round((box[1] + box[3]) / 2 - y * scale, 1)]
            entry["windows_says"] = cursor_truth()
            report["targets"].append(entry)
            if out_dir:
                out_dir.mkdir(parents=True, exist_ok=True)
                image.to_image().save(out_dir / f"{name}.png")
            return entry

        for x, y, name in ((300, 200, "arrow_300_200"), (960, 540, "arrow_960_540"), (1500, 150, "arrow_1500_150"),
                           (1914, 1074, "arrow_edge_bottom_right"), (0, 0, "arrow_origin")):
            keyframe(x, y, name)
        keyframe(1400, 850, "ibeam_1400_850")
        keyframeX
        keyframe(1000, 300, "arrow_again")

        # Pacing. 1: a still pointer on a still desktop is idle.
        pointer.move(700, 400)
        time.sleep(0.5)
        for _ in range(4):
            session.next()
        idle = [session.next()[0]["type"] for _ in range(10)]
        report["checks"]["still_pointer_replies"] = {"idle": idle.count("idle"), "of": len(idle)}
        # 2: a pointer-only move produces one non-key frame, then idle again.
        pointer.move(720, 410)
        got = None
        began = time.perf_counter()
        for _ in range(10):
            head, data = session.next()
            if head["type"] == "frame":
                got = (head, data)
                break
        report["checks"]["pointer_only_move"] = {"frame": bool(got), "key": bool(got and got[0]["key"]), "seconds": round(time.perf_counter() - began, 3)}
        # 3: continuous motion (a circle) for 4 s: frames per second must not exceed the profile's rate.
        stop = threading.Event()

        def circle():
            import math

            t0 = time.perf_counter()
            while not stop.is_set():
                t = time.perf_counter() - t0
                pointer.move(960 + 300 * math.cos(t * 3), 540 + 200 * math.sin(t * 3))
                time.sleep(0.002)

        head, first = session.next(key=True)
        payloads, times = [first], []
        thread = threading.Thread(target=circle, daemon=True)
        thread.start()
        began = time.perf_counter()
        while time.perf_counter() - began < 4:
            head, data = session.next()
            if head["type"] == "frame":
                payloads.append(data)
                times.append(time.perf_counter())
        stop.set()
        thread.join()
        seconds = time.perf_counter() - began
        report["checks"]["circle_motion"] = {"frames": len(times), "seconds": round(seconds, 2), "fps": round(len(times) / seconds, 1),
                                             "profile_fps": video_stream.PROFILES[profile][1] if profile in video_stream.PROFILES else None,
                                             "decoded_frames": len(decode(payloads))}
        # The last frame of that stream must have the pointer at the last position: park, drain, compare.
        pointer.move(500, 300)
        time.sleep(0.3)
        tail = []
        for _ in range(12):
            head, data = session.next()
            if head["type"] == "frame":
                tail.append(data)
        frames = decode(payloads + tail)
        box = pointer_box(frames[-1], scale, around=(500, 300))
        report["checks"]["pointer_in_last_delta_frame"] = {"box": box, "expected_top_left": [round(500 * scale, 1), round(300 * scale, 1)], "decoded": len(frames), "sent_after_move": len(tail)}
        header, _ = session.next()
        report["checks"]["last_header_ms_example"] = header.get("ms")
    finally:
        if session:
            session.close()
        pointer.restore()
        window.terminate()
    print(json.dumps(report, indent=1))


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "--window":
        window_mode()
    else:
        sys.path.insert(0, str(PROJECT))
        main()
