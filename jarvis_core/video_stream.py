"""Remote desktop v2 for Jarvis Connect (C3): the PC screen as H.264 video.

- Capture: DXGI Desktop Duplication through FFmpeg's ddagrab (PyAV's lavfi input), followed by PyAV's swscale
  reformatter; GDI (remote_screen.shot) when duplication isn't available for that screen (another adapter, the
  other Windows account's screen, a secure desktop that duplication can't see; never bypassed).
- Encode: NVENC, then Quick Sync, then x264, low-latency settings (no B-frames, one frame in flight). Keyframes come
  on demand (a new viewer, a decoder error); SPS/PPS go with every keyframe so a decoder can start there.
- The browser decodes with WebCodecs (VideoDecoder, Annex B); codec_string() makes its "avc1.PPCCLL" from the SPS.

Capture and encoding run in a child process per viewer (video_worker, driven by VideoSession here), on one
thread, so a native crash or hang never reaches the voice server. The WebSocket that carries it
(jarvis_server/screen.py: screen_video) acknowledges every frame, so frames are only captured and encoded when the
viewer keeps up: no backlog, no dropped delta frames. An unchanged screen isn't encoded at all.
"""
import ctypes
import ctypes.wintypes
from collections import deque
from fractions import Fraction
import json
import math
import os
import struct
import subprocess
import sys
import threading
import time

ENCODERS = ("h264_nvenc", "h264_qsv", "libx264")

# Quality profiles (the viewer picks one; the server steps down within it when the link is slow).
# name: (longest side, frames per second, bits per second)
PROFILES = {
    "high": (1920, 60, 12_000_000),
    "smooth": (1280, 60, 6_000_000),
    "balanced": (1920, 30, 6_000_000),
    "low": (1280, 30, 2_500_000),
    "saver": (960, 15, 900_000),
}
LADDER = ("high", "balanced", "low", "saver")

_encoder_choice = {"name": None}
_choice_lock = threading.Lock()


def _monitor_dpi(handle):
    """Effective DPI of one monitor (96 = 100 %), 96 when Windows does not say."""
    x, y = ctypes.c_uint(), ctypes.c_uint()
    try:
        if ctypes.windll.shcore.GetDpiForMonitor(ctypes.c_void_p(handle), 0, ctypes.byref(x), ctypes.byref(y)) == 0 and x.value:
            return int(x.value)
    except (AttributeError, OSError):
        pass
    return 96


def monitors(*, devices=False):
    """The PC's monitors: [{"index", "x", "y", "w", "h", "primary"}], primary first (Windows display coordinates,
    physical pixels)."""
    from jarvis_core import remote_screen

    found = []
    user32 = ctypes.windll.user32

    class MONITORINFO(ctypes.Structure):
        _fields_ = [("cbSize", ctypes.wintypes.DWORD), ("rcMonitor", ctypes.wintypes.RECT),
                    ("rcWork", ctypes.wintypes.RECT), ("dwFlags", ctypes.wintypes.DWORD)]

    class MONITORINFOEX(MONITORINFO):
        _fields_ = [("szDevice", ctypes.c_wchar * 32)]

    def callback(handle, _dc, _rect, _data):
        info = MONITORINFOEX() if devices else MONITORINFO()
        info.cbSize = ctypes.sizeof(info)
        if user32.GetMonitorInfoW(ctypes.c_void_p(handle), ctypes.byref(info)):
            r = info.rcMonitor
            found.append({"x": r.left, "y": r.top, "w": r.right - r.left, "h": r.bottom - r.top,
                          "primary": bool(info.dwFlags & 1)})
            if devices:
                found[-1]["device"] = info.szDevice
                found[-1]["dpi"] = _monitor_dpi(handle)
        return True

    proc = ctypes.WINFUNCTYPE(ctypes.c_int, ctypes.wintypes.HMONITOR, ctypes.wintypes.HDC,
                              ctypes.POINTER(ctypes.wintypes.RECT), ctypes.wintypes.LPARAM)
    with remote_screen._DpiAware():  # noqa: SLF001 - physical pixels, like every other capture here
        user32.EnumDisplayMonitors(None, None, proc(callback), 0)
    found.sort(key=lambda m: (not m["primary"], m["x"], m["y"]))
    for index, monitor in enumerate(found):
        monitor["index"] = index
    return found


def scaled_size(width, height, longest):
    """Even dimensions no larger than `longest` on the long side (H.264 needs even sizes)."""
    scale = min(1.0, longest / max(width, height))
    return max(2, int(width * scale) // 2 * 2), max(2, int(height * scale) // 2 * 2)


class _GdiOutput:
    """A DC opened by monitor device name. The bitmap always reads from that same DC."""

    def __init__(self, device, width, height):
        from contextlib import ExitStack

        self.device = device
        self.size = width, height
        self.gdi = gdi = ctypes.WinDLL("gdi32", use_last_error=True)
        for name in ("CreateDCW", "CreateCompatibleDC", "CreateDIBSection", "SelectObject"):
            getattr(gdi, name).restype = ctypes.c_void_p

        def owned(handle, release):
            if not handle:
                raise ctypes.WinError(ctypes.get_last_error())
            handle = ctypes.c_void_p(handle)
            stack.callback(release, handle)
            return handle

        with ExitStack() as stack:
            self.source = owned(gdi.CreateDCW("DISPLAY", device, None, None), gdi.DeleteDC)
            self.dest = owned(gdi.CreateCompatibleDC(self.source), gdi.DeleteDC)
            # Top-down, 32-bit BI_RGB DIB. Source coordinates are local to the named DC.
            info = struct.pack("<IiiHHIIiiII", 40, width, -height, 1, 32, 0, 0, 0, 0, 0, 0)
            self.bits = ctypes.c_void_p()
            bitmap = owned(gdi.CreateDIBSection(self.source, info, 0, ctypes.byref(self.bits),
                                                None, 0), gdi.DeleteObject)
            if not self.bits:
                raise OSError("Could not map the monitor capture bitmap.")
            old = gdi.SelectObject(self.dest, bitmap)
            if not old:
                raise OSError("Could not select the monitor capture bitmap.")
            stack.callback(gdi.SelectObject, self.dest, ctypes.c_void_p(old))
            self.resources = stack.pop_all()

    def read(self):
        from PIL import Image

        w, h = self.size
        if not self.gdi.BitBlt(self.dest, 0, 0, w, h, self.source, 0, 0, 0x40cc0020):
            raise OSError("The monitor capture failed.")
        if not self.gdi.GdiFlush():
            raise OSError("The monitor capture did not finish.")
        return Image.frombytes("RGB", self.size, ctypes.string_at(self.bits, w * h * 4), "raw", "BGRX")

    def close(self):
        self.resources.close()


def _display_generation():
    # DdQueryDisplaySettingsUniqueness changes on a display mode or desktop switch.
    try:
        return ctypes.windll.gdi32.GdiEntry13()
    except (AttributeError, OSError):
        return None


def _dxgi_outputs():
    """Read IDXGIOutput::GetDesc on every adapter, retaining adapter-local ordinals."""
    from contextlib import ExitStack
    from uuid import UUID

    ptr = ctypes.c_void_p

    class OutputDesc(ctypes.Structure):
        _fields_ = [("device", ctypes.c_wchar * 32), ("rect", ctypes.wintypes.RECT),
                    ("attached", ctypes.wintypes.BOOL), ("rotation", ctypes.c_uint),
                    ("monitor", ctypes.wintypes.HMONITOR)]

    def method(obj, slot, *types):
        table = ctypes.cast(obj, ctypes.POINTER(ctypes.POINTER(ptr)))[0]
        return ctypes.WINFUNCTYPE(ctypes.c_long, ptr, *types)(table[slot])

    def enumerate_com(parent, slot, stack):
        enum = method(parent, slot, ctypes.c_uint, ctypes.POINTER(ptr))
        index = 0
        while True:
            child = ptr()
            hr = enum(parent, index, ctypes.byref(child))
            if hr & 0xffffffff == 0x887a0002:  # DXGI_ERROR_NOT_FOUND
                return
            if hr < 0:
                raise OSError(hr, "DXGI enumeration failed.")
            stack.callback(method(child, 2), child)  # IUnknown::Release
            yield index, child
            index += 1

    iid = ctypes.create_string_buffer(UUID("770aae78-f26f-4dba-a829-253c83d1b387").bytes_le)
    factory = ptr()
    hr = ctypes.windll.dxgi.CreateDXGIFactory1(ctypes.byref(iid), ctypes.byref(factory))
    if hr < 0:
        raise OSError(hr, "Could not open the DXGI factory.")
    rows = []
    with ExitStack() as stack:
        stack.callback(method(factory, 2), factory)
        for _, adapter in enumerate_com(factory, 12, stack):  # IDXGIFactory1::EnumAdapters1
            for ordinal, output in enumerate_com(adapter, 7, stack):  # IDXGIAdapter::EnumOutputs
                desc = OutputDesc()
                hr = method(output, 7, ctypes.POINTER(OutputDesc))(output, ctypes.byref(desc))
                if hr < 0:
                    raise OSError(hr, "Could not identify a DXGI output.")
                rows.append((ordinal, desc.device if desc.attached else None))
    return rows


def _dxgi_selection(device):
    # Select by device name. The caller verifies the ordinal across adapters after open.
    matches = [i for i, name in _dxgi_outputs() if name and name.casefold() == device.casefold()]
    if len(matches) == 1:
        return matches[0]
    raise RuntimeError("No unambiguous DXGI output for this monitor.")


class Capture:
    """Frames of one monitor, already scaled and in the encoder's pixel format. DXGI duplication when it works for
    this monitor, else GDI. `kind` says which."""

    def __init__(self, index=0, fps=30, longest=1920, pix_fmt="nv12", force_gdi=False, *, identify=False):
        self.capture_target = self._gdi = None
        self._generation = _display_generation() if identify else None
        screens = monitors(devices=True) if identify else monitors()
        if not screens:
            raise RuntimeError("No monitor found.")
        if identify and not 0 <= index < len(screens):
            # never substitute another screen for the one that was authorised (the Rust worker refuses the same way)
            raise RuntimeError(f"monitor {index} does not exist ({len(screens)} found)")
        self.monitor = screens[index] if 0 <= index < len(screens) else screens[0]
        self.fps, self.pix_fmt = fps, pix_fmt
        self.width, self.height = scaled_size(self.monitor["w"], self.monitor["h"], longest)
        self.kind, self.container, self.frames, self._pending = "gdi", None, None, None
        self.timing_ms = {}
        if not force_gdi:
            try:
                if identify:
                    output = _dxgi_selection(self.monitor["device"])
                    self._open_dxgi(output)
                    # Resolve the running graph's output_idx independently of the requested screen.
                    names = [name for i, name in _dxgi_outputs() if i == output]
                    if len(names) != 1 or not names[0] or names[0].casefold() != self.monitor["device"].casefold():
                        raise RuntimeError("Could not verify the opened DXGI output.")
                    self._identify(names[0])
                else:
                    self._open_dxgi(self.monitor["index"])
            except Exception:  # noqa: BLE001 - duplication unavailable here: GDI below
                self.close()
                self.kind = "gdi"
        if identify and self.kind == "gdi":
            device = self.monitor["device"]
            if device:
                from jarvis_core import remote_screen

                with remote_screen._DpiAware():
                    self._gdi = _GdiOutput(device, self.monitor["w"], self.monitor["h"])
                self._identify(self._gdi.device)

    def _identify(self, device):
        from jarvis_core import extended_display

        if self._generation is None:
            return
        try:
            target = extended_display.capture_path(device, self.monitor)
        except (OSError, RuntimeError, ValueError):
            return
        if self._generation == _display_generation():
            self.capture_target = target

    def _open_dxgi(self, output):
        import av

        # ddagrab numbers DXGI outputs of the first adapter; check that this output really has this monitor's
        # size before trusting it (unscaled), else use GDI for this monitor.
        probe = av.open(f"ddagrab=output_idx={output}:framerate=5,hwdownload,format=bgra", format="lavfi")
        try:
            first = next(probe.decode(video=0))
            size = (first.width, first.height)
        finally:
            probe.close()
        if size != (self.monitor["w"], self.monitor["h"]):
            raise RuntimeError(f"output {output} is {size}, the monitor is {self.monitor['w']}x{self.monitor['h']}")
        graph = (f"ddagrab=output_idx={output}:framerate={self.fps}:draw_mouse=1:dup_frames=1,hwdownload,"
                 "format=bgra")
        self.container = av.open(graph, format="lavfi")
        self.frames = self.container.decode(video=0)
        self._reformatter = av.video.reformatter.VideoReformatter()
        self._pending = self._dxgi_frame()
        self.kind = "dxgi"

    def _dxgi_frame(self):
        from av.video.reformatter import Interpolation

        started = time.perf_counter()
        source = next(self.frames)
        captured = time.perf_counter()
        frame = self._reformatter.reformat(source, width=self.width, height=self.height,
                                           format=self.pix_fmt, interpolation=Interpolation.FAST_BILINEAR)
        self.timing_ms = {
            "capture": (captured - started) * 1000,
            "convert_scale": (time.perf_counter() - captured) * 1000,
        }
        return frame

    def read(self):
        """The next frame (an av.VideoFrame). Raises when the capture source is gone (re-create the Capture)."""
        if self.kind == "dxgi":
            if self._pending is not None:
                frame, self._pending = self._pending, None
            else:
                frame = self._dxgi_frame()
        else:
            frame = self._gdi_frame()
        if self.capture_target and self._generation != _display_generation():
            self.capture_target = None
            raise RuntimeError("The capture output changed.")
        return frame

    def _gdi_frame(self):
        import av
        from PIL import Image

        from jarvis_core import remote_screen

        started = time.monotonic()
        grabbing = time.perf_counter()
        if self._gdi is None:
            image = remote_screen.shot()
        else:
            image = self._gdi.read()
        captured = time.perf_counter()
        if self._gdi is None:
            left, top, *_ = remote_screen.virtual_screen()
            m = self.monitor
            image = image.crop((m["x"] - left, m["y"] - top, m["x"] - left + m["w"], m["y"] - top + m["h"]))
        if image.size != (self.width, self.height):
            image = image.resize((self.width, self.height), Image.BILINEAR)
        frame = av.VideoFrame.from_image(image.convert("RGB")).reformat(format=self.pix_fmt)
        converted = time.perf_counter()
        time.sleep(max(0.0, 1 / self.fps - (time.monotonic() - started)))
        self.timing_ms = {
            "capture": (captured - grabbing) * 1000,
            "convert_scale": (converted - captured) * 1000,
            "pacing": (time.perf_counter() - converted) * 1000,
        }
        return frame

    def close(self):
        self.capture_target = None
        if self._gdi is not None:
            self._gdi.close()
            self._gdi = None
        if self.container is not None:
            try:
                self.container.close()
            except Exception:  # noqa: BLE001
                pass
        self.container, self.frames, self._pending = None, None, None


def _options(name, fps):
    if name == "h264_nvenc":  # capped VBR: CBR padded a still screen to the full rate (measured 6.8 Mbps)
        return {"preset": "p2", "tune": "ull", "zerolatency": "1", "rc": "vbr", "delay": "0", "forced-idr": "1"}
    if name == "h264_qsv":
        return {"preset": "veryfast", "look_ahead": "0", "async_depth": "1", "forced_idr": "1"}
    return {"preset": "ultrafast", "tune": "zerolatency", "x264-params": "repeat-headers=1:keyint=infinite"}


class Encoder:
    """One H.264 encoder session. encode(frame, key=False) returns the packets for that frame (Annex B)."""

    def __init__(self, name, width, height, fps, bitrate):
        import av

        self.name = name
        context = av.CodecContext.create(name, "w")
        context.width, context.height = width, height
        context.pix_fmt = "yuv420p" if name == "libx264" else "nv12"
        context.time_base = Fraction(1, fps)
        context.framerate = Fraction(fps, 1)
        context.bit_rate = bitrate * 2 // 3
        context.gop_size = fps * 600  # keyframes on demand only
        context.max_b_frames = 0
        # Capped: a peak of `bitrate`, a buffer of about half a second (low latency).
        context.options = {**_options(name, fps), "maxrate": str(bitrate), "bufsize": str(bitrate // 2)}
        context.open()
        self.context, self.pts, self.pix_fmt = context, 0, context.pix_fmt

    def encode(self, frame, key=False):
        import av

        if frame.format.name != self.pix_fmt or frame.width != self.context.width:
            frame = frame.reformat(width=self.context.width, height=self.context.height, format=self.pix_fmt)
        frame.pts = self.pts
        self.pts += 1
        frame.pict_type = av.video.frame.PictureType.I if key else av.video.frame.PictureType.NONE
        return self.context.encode(frame)

    def close(self):
        try:
            for _ in self.context.encode(None):
                pass
        except Exception:  # noqa: BLE001
            pass


def best_encoder(width=1280, height=720, fps=30):
    """The first encoder in ENCODERS that opens on this PC (remembered)."""
    with _choice_lock:
        if _encoder_choice["name"]:
            return _encoder_choice["name"]
        for name in ENCODERS:
            try:
                Encoder(name, width, height, fps, 2_000_000).close()
            except Exception:  # noqa: BLE001
                continue
            _encoder_choice["name"] = name
            return name
    raise RuntimeError("No H.264 encoder works on this PC.")


def nal_units(data):
    """The NAL units of an Annex B buffer: [(type, payload bytes)]."""
    units, i, n = [], 0, len(data)
    starts = []
    while i < n - 3:
        if data[i] == 0 and data[i + 1] == 0 and (data[i + 2] == 1 or (data[i + 2] == 0 and i + 3 < n and data[i + 3] == 1)):
            length = 3 if data[i + 2] == 1 else 4
            starts.append((i, i + length))
            i += length
        else:
            i += 1
    for k, (_begin, payload) in enumerate(starts):
        end = starts[k + 1][0] if k + 1 < len(starts) else n
        if payload < end:
            units.append((data[payload] & 0x1F, bytes(data[payload:end])))
    return units


def codec_string(data):
    """WebCodecs' codec string ("avc1.PPCCLL") from the SPS in a keyframe, or None without an SPS."""
    for kind, unit in nal_units(data):
        if kind == 7 and len(unit) >= 4:
            return f"avc1.{unit[1]:02X}{unit[2]:02X}{unit[3]:02X}"
    return None


def console_python():
    """The interpreter for the worker: python.exe next to this one. The server runs under pythonw.exe, which has no
    console streams; the worker talks over stdin/stdout."""
    from pathlib import Path

    current = Path(sys.executable)
    if current.name.lower() == "pythonw.exe" and (current.parent / "python.exe").is_file():
        return str(current.parent / "python.exe")
    return str(current)


def native_worker_path():
    """The native (Rust) worker exe, or None: <app>/bin/jarvis-video.exe in the installed layout, else the development
    build at <project>/native/target/release/jarvis-video.exe."""
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    for candidate in (root / "bin" / "jarvis-video.exe", root / "native" / "target" / "release" / "jarvis-video.exe"):
        if candidate.is_file():
            return str(candidate)
    return None


LOG_LIMIT_BYTES = 1 << 20  # video-worker.log is rotated before a session opens it once it passes this size
LOG_BACKUPS = 3


def _rotate_log(path, limit=LOG_LIMIT_BYTES, backups=LOG_BACKUPS):
    """video-worker.log -> .1 -> .2 -> .3 (the oldest is dropped) once it is over `limit`. Never raises: another live
    session may hold the file open (Windows refuses the rename), and then the log just grows until the next try."""
    from pathlib import Path

    path = Path(path)
    try:
        if not path.is_file() or path.stat().st_size <= limit:
            return
        for index in range(backups, 0, -1):
            older = path.with_name(f"{path.name}.{index}")
            newer = path if index == 1 else path.with_name(f"{path.name}.{index - 1}")
            if newer.exists():
                newer.replace(older)
    except OSError:
        pass


_native_check = {}   # exe -> (stamp, verdict): re-checked when the file's size or modified time changes
_native_why = {}     # exe -> why the last check refused it (shown to the owner as the fallback reason)


def _installed_layout(exe):
    """True for an exe in a `bin` folder (<app>/bin/jarvis-video.exe, what the installer lays down). The development
    build (native/target/release) is the only other place native_worker_path looks."""
    from pathlib import Path

    return Path(exe).parent.name.casefold() == "bin"


def _stamp(exe):
    """(size, mtime_ns) of the exe and its sidecar: a change in either means the earlier verdict no longer applies."""
    import os

    def one(path):
        try:
            info = os.stat(path)
            return (info.st_size, info.st_mtime_ns)
        except OSError:
            return None

    return (one(exe), one(str(exe) + ".sha256"))


def _hash_matches(exe):
    """An installed exe ships with bin/jarvis-video.exe.sha256 and must match it (a swapped or damaged exe is never
    run). An installed exe WITHOUT that file is refused: nothing says what it should be. A development build
    (native/target/release) has no sidecar and is checked only by running its capability probe."""
    import hashlib
    from pathlib import Path

    sidecar = Path(str(exe) + ".sha256")
    if not sidecar.is_file():
        return not _installed_layout(exe)
    try:
        return hashlib.sha256(Path(exe).read_bytes()).hexdigest() == sidecar.read_text(encoding="ascii").strip().lower()
    except OSError:
        return False


def native_capable(exe):
    """Capability check per exe: its hash (installed layout needs the sidecar), it starts, and its profile table is
    exactly PROFILES. The verdict is remembered only while the exe's size and modified time are unchanged, so a file
    replaced between sessions is hashed and probed again."""
    stamp = _stamp(exe)
    cached = _native_check.get(exe)
    if cached is not None and cached[0] == stamp:
        return cached[1]
    verdict, why = False, "the native video worker failed its capability check"
    if not _hash_matches(exe):
        from pathlib import Path

        why = ("the native video worker has no checksum file next to it, so it is not trusted"
               if _installed_layout(exe) and not Path(str(exe) + ".sha256").is_file()
               else "the native video worker does not match its checksum")
    else:
        try:
            done = subprocess.run([exe, "profiles"], capture_output=True, timeout=10, text=True,
                                  creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            table = json.loads(done.stdout) if done.returncode == 0 else None
            verdict = table == {name: list(values) for name, values in PROFILES.items()}
        except (OSError, ValueError, subprocess.SubprocessError):
            verdict = False
    _native_check[exe] = (stamp, verdict)
    _native_why[exe] = "" if verdict else why
    return verdict


def choose_engine(synthetic=False, extra=()):
    """(backend, exe, reason): which worker a new session starts. The Python worker unless the setting and the
    checks say otherwise; `reason` says why when the native worker was wanted but not used."""
    if synthetic or extra:
        return "python", None, ""
    try:
        from . import state

        settings = state.load_settings()
        engine = settings.get("video_engine", "python")
        accepted = bool(settings.get("video_engine_native_accepted", False))
    except Exception:  # noqa: BLE001 - unreadable settings: the default engine
        return "python", None, ""
    if engine not in ("rust", "auto"):
        return "python", None, ""
    exe = native_worker_path()
    if exe is None:
        return "python", None, "the native video worker is not installed"
    if engine == "auto" and not accepted:
        return "python", None, "the native video worker is not yet accepted by the owner"
    if not native_capable(exe):
        return "python", None, _native_why.get(exe) or "the native video worker failed its capability check"
    if _native_tripped():
        return "python", None, (f"the native video worker failed {NATIVE_FAILURE_LIMIT} times in "
                                f"{NATIVE_FAILURE_WINDOW // 60} minutes; using the Python worker for a while")
    return "rust", exe, ""


# Circuit breaker: a native worker that keeps failing is not started again for a while (every failed session already
# fell back to Python once, so the viewer was served; this only stops the cycle of start, fail, restart).
NATIVE_FAILURE_LIMIT = 3
NATIVE_FAILURE_WINDOW = 600  # seconds
_native_failures = deque(maxlen=NATIVE_FAILURE_LIMIT)


def _native_tripped(now=None):
    now = time.monotonic() if now is None else now
    return len(_native_failures) >= NATIVE_FAILURE_LIMIT and now - _native_failures[0] < NATIVE_FAILURE_WINDOW


def engine_status():
    """What the owner's Settings shows: the chosen engine, whether the owner accepted `auto`, whether the exe is there
    and passes its checks, and which worker a new session would really use (with the reason when it is Python)."""
    from . import state

    settings = state.load_settings()
    exe = native_worker_path()
    backend, _, why = choose_engine(False, ())
    return {"engine": settings.get("video_engine", "python"),
            "accepted": bool(settings.get("video_engine_native_accepted", False)),
            "installed": exe is not None, "capable": bool(exe and native_capable(exe)),
            "using": backend, "reason": why}


MAX_VIEWERS = 2  # concurrent video viewers (each is a worker process and an encoder session)
_viewers = threading.BoundedSemaphore(MAX_VIEWERS)


class VideoTimings:
    """Rolling wall-clock measurements. Missing stages have zero samples and null percentiles."""

    WINDOW_SECONDS = 10
    STAGES = ("capture", "convert_scale", "change_check", "encode", "pacing",
              "send", "ack_wait", "ack_window_wait")

    def __init__(self):
        self._started = time.monotonic()
        self._samples = {stage: deque() for stage in self.STAGES}
        self._sent = deque()
        self._lock = threading.Lock()

    def _trim(self, samples, now):
        cutoff = now - self.WINDOW_SECONDS
        while samples and samples[0][0] <= cutoff:
            samples.popleft()

    def record(self, **timing_ms):
        """Record durations in milliseconds at completion."""
        with self._lock:
            now = time.monotonic()
            for stage, duration in timing_ms.items():
                samples = self._samples.get(stage)
                if samples is None or not isinstance(duration, (int, float)):
                    continue  # a newer worker's stage, or a bad value: never break the stream over a measurement
                self._trim(samples, now)
                samples.append((now, duration))

    def sent(self):
        """Count a successfully sent frame (a locally emitted frame in the benchmark)."""
        with self._lock:
            now = time.monotonic()
            self._trim(self._sent, now)
            self._sent.append((now, None))

    def snapshot(self):
        with self._lock:
            now = time.monotonic()
            elapsed = min(now - self._started, self.WINDOW_SECONDS)
            self._trim(self._sent, now)
            fps = round(len(self._sent) / elapsed, 2) if elapsed > 0 else 0.0
            recent = {}
            for stage, samples in self._samples.items():
                self._trim(samples, now)
                recent[stage] = tuple(samples)

        # Recording can continue while the reporting thread computes percentiles.
        stages = {}
        for stage, samples in recent.items():
            values = sorted(value for _, value in samples)
            count = len(values)
            stages[stage] = {
                "samples": count,
                "p50": round(values[math.ceil(count * .50) - 1], 2) if count else None,
                "p95": round(values[math.ceil(count * .95) - 1], 2) if count else None,
            }
        return {"window_seconds": self.WINDOW_SECONDS, "fps": fps, "stages_ms": stages}


class VideoSession:
    """The server's side of one viewer's worker process (blocking calls: run them in a thread).

    next(key) returns (header, payload) for one frame; set_profile(name) switches the profile (the next frame is
    a keyframe); close() stops the worker (and kills it if it doesn't stop)."""

    TIMEOUT = 8.0  # seconds one frame may take (opening capture + encoder takes about 1 s): longer means it hangs

    def __init__(self, monitor=0, profile="balanced", synthetic=False, extra=(), *, identify=False):
        self.timings = VideoTimings()
        if not _viewers.acquire(blocking=False):
            raise RuntimeError(f"{MAX_VIEWERS} people are already watching. Try again in a moment.")
        self._held = True
        self._monitor, self._profile, self._identify = int(monitor), profile, identify
        self._synthetic, self._extra = synthetic, tuple(extra)
        self._got_frame, self._fell_back = False, False
        self.fallback_reason = ""
        self.backend, exe, why = choose_engine(synthetic, extra)
        self._exe = exe
        from . import state

        state.ROOT.mkdir(parents=True, exist_ok=True)
        _rotate_log(state.ROOT / "video-worker.log")
        self._log = open(state.ROOT / "video-worker.log", "ab")  # noqa: SIM115 - the worker's errors, for diagnosis
        if why:
            self._log.write(f"video engine: using the Python worker: {why}\n".encode())
            self._log.flush()
        try:
            self.process = self._spawn()
        except Exception:
            if self.backend == "rust":  # the exe would not even start: the Python worker, once
                self._note_fallback("start", "the native worker did not start")
                self.process = self._spawn_python_fallback()
            else:
                self._log.close()
                self._held = False
                _viewers.release()
                raise
        self._lock = threading.Lock()

    def _command(self, backend):
        """The worker's command line. The same identify and monitor rules for both workers."""
        profile = self._profile if self._profile in PROFILES else "balanced"
        if backend == "rust":
            args = [self._exe, "worker", str(self._monitor), profile, "--parent-pid", str(os.getpid())]
        else:
            args = [console_python(), "-m", "jarvis_core.video_worker", str(self._monitor), profile, *self._extra]
            if self._synthetic:
                args.append("--synthetic")
        if self._identify:
            args.append("--identify-output")
        return args

    def _spawn(self):
        from pathlib import Path

        return subprocess.Popen(self._command(self.backend), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                stderr=self._log, cwd=str(Path(__file__).resolve().parents[1]),
                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))

    def _spawn_python_fallback(self):
        self.backend, self._fell_back = "python", True
        try:
            return self._spawn()
        except Exception:
            self._log.close()
            self._held = False
            _viewers.release()
            raise

    def _note_fallback(self, kind, reason):
        """Audit (kind and a short reason, never content) that the native worker was replaced by the Python one."""
        self.fallback_reason = f"{kind}: {str(reason)[:120]}"  # shown to the viewer in the stats message
        _native_failures.append(time.monotonic())
        try:
            from . import state

            state.audit("video_engine", "native_fallback", {"kind": kind, "reason": str(reason)[:160],
                                                             "monitor": self._monitor, "identify": self._identify})
        except Exception:  # noqa: BLE001 - the audit must never break the stream
            pass

    def _fall_back(self, kind, reason):
        """Replace a native worker that failed before delivering any frame with the Python worker (once per session).
        Nothing is weakened: the Python worker gets the same monitor, profile and identify flag."""
        self._note_fallback(kind, reason)
        self._kill_tree()
        try:
            self.process.wait(3)
        except subprocess.TimeoutExpired:
            pass
        for pipe in (self.process.stdin, self.process.stdout):
            try:
                pipe.close()
            except OSError:
                pass
        self.process = self._spawn_python_fallback()

    def _ask(self, request):
        self.process.stdin.write((json.dumps(request) + "\n").encode("utf-8"))
        self.process.stdin.flush()

    def _read(self, size):
        data = b""
        while len(data) < size:
            chunk = self.process.stdout.read(size - len(data))
            if not chunk:
                raise EOFError("the video worker stopped")
            data += chunk
        return data

    def _can_fall_back(self):
        return getattr(self, "backend", "python") == "rust" and not self._got_frame and not self._fell_back

    def _can_recover(self):
        """A native worker that dies, hangs or sends garbage is replaced by the Python worker once per session, even after
        frames were delivered (the viewer gets a keyframe from the new worker). An `error` answer after a frame is still
        passed on as an error, not hidden."""
        return getattr(self, "backend", "python") == "rust" and not self._fell_back

    def _timed(self, key, timeout):
        watchdog = threading.Timer(timeout or self.TIMEOUT, self._kill_tree)
        watchdog.daemon = True
        watchdog.start()
        try:
            return self._next(key)
        finally:
            watchdog.cancel()

    def next(self, key=False, timeout=None):
        """One frame. A worker that takes longer than `timeout` is killed (EOFError): a hang never parks the stream.
        A native worker that answers with an error or dies before it delivered any frame (idle answers do not count) is
        replaced once by the Python worker, which is asked for a keyframe; the audit records `native_fallback`."""
        with self._lock:
            failure = None
            try:
                result = self._timed(key, timeout)
            except (EOFError, OSError, ValueError) as error:
                if not self._can_recover():
                    raise
                failure = ("exit" if not self._got_frame else "exit_midstream", error)
            else:
                if self._can_fall_back() and result[0].get("type") == "error":
                    failure = ("error", result[0].get("message", ""))
                else:
                    if result[0].get("type") == "frame":
                        self._got_frame = True
                    return result
            self._fall_back(*failure)
            return self._timed(True, timeout)

    def _next(self, key):
        self._ask({"op": "next", "key": bool(key)})
        length = struct.unpack(">I", self._read(4))[0]
        if length > 1_000_000:
            raise EOFError("bad message from the video worker")
        header = json.loads(self._read(length))
        if not isinstance(header, dict):  # valid JSON of the wrong shape is a broken worker, not an AttributeError
            raise EOFError("bad message from the video worker")
        size = header.get("size", 0)
        if type(size) is not int or not 0 <= size <= 20_000_000:
            raise EOFError("bad frame from the video worker")
        payload = self._read(size) if size else b""
        timing = header.pop("timing_ms", None)
        if isinstance(timing, dict) and timing:  # a measurement must never break the stream
            self.timings.record(**timing)
        return header, payload

    def set_profile(self, name):
        if name in PROFILES:
            with self._lock:
                self._profile = name  # a fallback worker starts on the viewer's current profile
                try:
                    self._ask({"op": "profile", "name": name})
                except OSError as error:  # the worker is gone: the next frame request says so
                    raise EOFError("the video worker stopped") from error

    def _kill_tree(self):
        """The venv's python.exe is a launcher that runs the real interpreter as its child: stop both."""
        try:
            import psutil

            launcher = psutil.Process(self.process.pid)
            for child in launcher.children(recursive=True):
                child.kill()
        except Exception:  # noqa: BLE001
            pass
        self.process.kill()

    def close(self):
        try:
            if self.process.poll() is None:
                try:
                    self._ask({"op": "stop"})
                except OSError:
                    pass
                try:
                    self.process.wait(3)
                except subprocess.TimeoutExpired:
                    self._kill_tree()
        finally:
            for pipe in (self.process.stdin, self.process.stdout, self._log):
                try:
                    pipe.close()
                except OSError:
                    pass
            if self._held:
                self._held = False
                _viewers.release()
