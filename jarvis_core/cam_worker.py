"""The PC camera for one phone: opens the camera, encodes small JPEG frames, and only ever runs under its compulsory notice
(the PC microphone's rules: mic_worker.Notice must be visible and uncovered, or the camera closes). Nothing is written to disk.

Run as `python -m jarvis_core.cam_worker <phone name> <camera name>`. Reads b"N" (one frame please) from stdin; writes
length-prefixed records to stdout (first the JSON config, then a JPEG per request). Exit codes: see cam_stream."""
import ctypes as C
from ctypes import wintypes as W
import io
import json
import os
import sys
import threading
import time

from . import cam_stream as stream
from .input_capture_win import bind
from . import mic_worker


def encode(frame, quality=60):
    """One decoded video frame -> JPEG bytes at the stream's size."""
    image = frame.to_image().convert("RGB")
    if image.size != (stream.WIDTH, stream.HEIGHT):
        image = image.resize((stream.WIDTH, stream.HEIGHT))
    out = io.BytesIO()
    image.save(out, "JPEG", quality=quality)
    return out.getvalue()


class Camera:
    """Keeps only the newest encoded frame (older ones are dropped, never queued)."""

    def __init__(self, name, opener=None):
        self.latest = None
        self.stamp = 0
        self.error = None
        self.closed = threading.Event()
        self._name = name
        self._opener = opener or self._open_dshow
        self.ready = threading.Event()

    @staticmethod
    def _open_dshow(name):
        import av

        return av.open(f"video={name}", format="dshow",
                       options={"video_size": f"{stream.WIDTH}x{stream.HEIGHT}", "framerate": "30",  # this PC's camera offers 640x480 at 30 only
                                "rtbufsize": "4M"})

    def run(self):
        container = None
        try:
            container = self._opener(self._name)
            last = 0.0
            for frame in container.decode(video=0):
                if self.closed.is_set():
                    break
                if time.monotonic() - last < 1 / (stream.FPS + 2):  # encode about FPS frames a second, drop the rest
                    continue
                last = time.monotonic()
                self.latest = encode(frame)
                self.stamp += 1
                self.ready.set()
        except Exception as error:  # noqa: BLE001
            self.error = error
        finally:
            self.closed.set()
            self.ready.set()
            if container is not None:
                try:
                    container.close()
                except Exception:  # noqa: BLE001
                    pass


def serve(camera, wanted, out, now=time.monotonic):
    """Answer each request with the newest frame not yet sent. No new frame within 2 s answers with an empty record."""
    sent = 0
    while True:
        wanted.wait()
        wanted.clear()
        deadline = now() + 2
        while camera.stamp == sent and not camera.closed.is_set() and now() < deadline:
            time.sleep(0.01)
        if camera.error is not None or (camera.closed.is_set() and camera.stamp == sent):
            raise OSError("Camera stopped")
        if camera.stamp == sent:
            stream.write_record(out, b"")
            continue
        sent = camera.stamp
        stream.write_record(out, camera.latest)


def main(phone, camera_name):
    import av  # noqa: F401 - load FFmpeg's native libraries before the stdin reader thread starts (as the microphone worker does)
    import numpy  # noqa: F401
    from PIL import Image  # noqa: F401

    kernel = C.WinDLL("kernel32", use_last_error=True)
    C.set_last_error(0)
    mutex = bind(kernel, "CreateMutexW", W.HANDLE, W.HANDLE, W.BOOL, W.LPCWSTR)(None, False, r"Global\OpenJarvisLocal.PcCamera")
    if not mutex or C.get_last_error() == 183:
        return stream.EXIT_BUSY
    wanted = threading.Event()

    def requests():
        try:
            while os.read(sys.stdin.fileno(), 1) == b"N":
                wanted.set()
        finally:
            os._exit(0)  # the server is gone, including during startup or a blocked write

    def capture():
        camera = Camera(camera_name)
        threading.Thread(target=camera.run, daemon=True).start()
        try:
            if not camera.ready.wait(stream.FIRST_FRAME_SECONDS) or camera.latest is None:
                os._exit(stream.EXIT_OPEN if camera.error is not None else stream.EXIT_NO_FRAME)
            out = sys.stdout.buffer
            stream.write_record(out, json.dumps({"type": "config", "width": stream.WIDTH, "height": stream.HEIGHT,
                                                 "fps": stream.FPS, "camera": camera_name[:60]}).encode())
            serve(camera, wanted, out)
        finally:
            camera.closed.set()
            os._exit(stream.EXIT_OPEN)

    threading.Thread(target=requests, daemon=True).start()
    if stream.CAM_LIMIT_SECONDS is not None:  # no limit by default
        deadline = threading.Timer(stream.CAM_LIMIT_SECONDS, lambda: os._exit(stream.EXIT_LIMIT))
        deadline.daemon = True
        deadline.start()
    try:
        # The notice sits top-centre (the microphone's is top-left, Talk through PC's top-right): all can run at once.
        notice = mic_worker.Notice(phone, message="Your phone ({name}) is watching this PC's camera", button="Stop camera",
                                   corner="center")
        mic_worker.listen(notice, threading.Thread(target=capture, daemon=True).start)
    finally:
        os._exit(stream.EXIT_NOTICE)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1], sys.argv[2]))
