"""Bounded IPC for one PC-camera viewer. The worker returns only the newest JPEG frame, never writes one to disk."""
import json
from pathlib import Path
import re
import struct
import subprocess

from .video_stream import console_python

LENGTH = struct.Struct(">I")
MAX_FRAME = 400_000          # a 640x480 JPEG at quality 60 is about 30 KB; anything near this is wrong
CAM_LIMIT_SECONDS = None  # no time limit (owner decision 2026-12-20)
WIDTH, HEIGHT, FPS = 640, 480, 8
FIRST_FRAME_SECONDS = 8
# Worker exit codes (the server turns them into plain sentences).
EXIT_STOPPED, EXIT_NOTICE, EXIT_LIMIT, EXIT_OPEN, EXIT_BUSY, EXIT_NO_FRAME = 20, 21, 22, 23, 24, 25


def write_record(pipe, data):
    if len(data) > MAX_FRAME:
        raise ValueError("Oversized camera record")
    pipe.write(LENGTH.pack(len(data)) + data)
    pipe.flush()


def read_record(pipe):
    def exact(size):
        parts = bytearray()
        while len(parts) < size:
            part = pipe.read(size - len(parts))
            if not part:
                raise EOFError("PC camera worker stopped")
            parts.extend(part)
        return bytes(parts)

    size, = LENGTH.unpack(exact(LENGTH.size))
    if size > MAX_FRAME:
        raise ValueError("Oversized camera record")
    return exact(size)


_DEVICE = re.compile(r'"([^"]{1,120})"\s*\(video\)')


def parse_devices(log_text):
    """Camera names from FFmpeg's DirectShow device listing (only video devices, no duplicates, no alternative-name lines)."""
    names = []
    for name in _DEVICE.findall(log_text or ""):
        if name not in names and not name.startswith("@device"):
            names.append(name)
    return names


def list_devices():
    """The PC's cameras, by name. Opens nothing: DirectShow only lists them."""
    import av
    import av.logging

    av.logging.set_level(av.logging.INFO)  # the listing is logged at info level
    with av.logging.Capture() as captured:
        try:
            av.open("video=none", format="dshow", options={"list_devices": "true"})
        except Exception:  # noqa: BLE001 - FFmpeg always "fails" after listing
            pass
        # FFmpeg logs a line in pieces ('"Integrated Camera"', ' (video', ')'): join the pieces as they came.
        text = "".join(entry[2] if isinstance(entry, tuple) else str(entry) for entry in captured)
    return parse_devices(text)


class CamSession:
    def __init__(self, camera, name):
        self.process = subprocess.Popen(
            [console_python(), "-m", "jarvis_core.cam_worker", camera, name],
            cwd=Path(__file__).resolve().parents[1], stdin=subprocess.PIPE,
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )

    def hello(self):
        return json.loads(read_record(self.process.stdout))

    def next(self):
        self.process.stdin.write(b"N")
        self.process.stdin.flush()
        return read_record(self.process.stdout)

    def close(self):
        proc = self.process
        try:
            proc.stdin.close()
        except OSError:
            pass
        try:
            proc.wait(timeout=0.4)
        except subprocess.TimeoutExpired:
            import psutil

            try:
                for child in reversed(psutil.Process(proc.pid).children(recursive=True)):
                    try:
                        child.kill()
                    except psutil.NoSuchProcess:
                        pass
            except psutil.NoSuchProcess:
                pass
            finally:
                proc.kill()
                proc.wait(timeout=2)
        finally:
            proc.stdout.close()
