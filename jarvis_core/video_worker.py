"""The remote-desktop video worker (Jarvis Connect C3): a child process per viewer that owns screen capture and the
H.264 encoder on one thread. A native crash or hang here can't take the voice server down; the server just ends
that viewer's stream.

Protocol (the server is the parent; jarvis_core/video_stream.VideoSession):
- stdin, one JSON object per line: {"op": "next", "key": bool} asks for one frame; {"op": "profile", "name": p};
  {"op": "stop"}.
- stdout, one message per request: 4-byte big-endian header length, the JSON header (with "size", the payload's
  length), then the payload.
  {"type": "frame", "key", "codec", "w", "h", "encoder", "capture", "ms", "timing_ms"} + Annex B H.264;
  identified frames also carry the internal CCD monitor path in "capture_target";
  {"type": "idle", "timing_ms": {...}} when nothing was encoded, or an idle/reopen notice without timings;
  {"type": "error", "message"} when capture or encoding can't continue.

Started as: python -m jarvis_core.video_worker <monitor> <profile> [--synthetic]
"""
import json
import struct
import sys
import time


def _send(out, header, payload=b""):
    header = {**header, "size": len(payload)}
    data = json.dumps(header).encode("utf-8")
    out.write(struct.pack(">I", len(data)) + data + payload)
    out.flush()


class Synthetic:
    """A moving test picture instead of the screen (tests only)."""

    kind = "synthetic"

    def __init__(self, width, height, pix_fmt):
        self.width, self.height, self.pix_fmt, self.n = width, height, pix_fmt, 0

    def read(self):
        import av
        import numpy

        started = time.perf_counter()
        self.n += 1
        picture = numpy.zeros((self.height, self.width, 3), numpy.uint8)
        x = (self.n * 8) % self.width
        picture[:, x:x + 32] = (200, 80, 40)
        captured = time.perf_counter()
        frame = av.VideoFrame.from_ndarray(picture, format="rgb24").reformat(format=self.pix_fmt)
        self.timing_ms = {
            "capture": (captured - started) * 1000,
            "convert_scale": (time.perf_counter() - captured) * 1000,
        }
        return frame

    def close(self):
        pass


class IdentityChanged(RuntimeError):
    """The monitor now proven is not the one first authorised: end the session, never reopen on it."""


class Worker:
    def __init__(self, monitor, profile, synthetic=False, *, identify=False):
        from . import video_stream

        self.identify = identify
        self.vs, self.monitor, self.synthetic = video_stream, monitor, synthetic
        self.profile = profile if profile in video_stream.PROFILES else "balanced"
        self.capture = self.encoder = None
        self.previous = None
        self.failures = 0
        self.need_key = True
        self.pinned = None  # the first capture_target proven (identify mode)

    def open(self):
        """(Re)open capture and encoder for the current profile, stepping down the encoder ladder if one won't open."""
        self.close()
        longest, fps, bitrate = self.vs.PROFILES[self.profile]
        names = list(self.vs.ENCODERS) if self.synthetic is False else ["libx264"]
        last = None
        for name in names:
            pix_fmt = "yuv420p" if name == "libx264" else "nv12"
            capture = None
            try:
                if self.synthetic:
                    w, h = self.vs.scaled_size(640, 360, longest)
                    capture = Synthetic(w, h, pix_fmt)
                else:
                    capture = self.vs.Capture(self.monitor, fps, longest, pix_fmt,
                                              force_gdi=self.failures >= 3, identify=self.identify)
                target = getattr(capture, "capture_target", None)
                if self.identify and target:
                    if self.pinned and target != self.pinned:
                        raise IdentityChanged("the selected monitor is now a different display than the one "
                                              "authorised; the session was ended")
                    self.pinned = target
                encoder = self.vs.Encoder(name, capture.width, capture.height, fps, bitrate)
            except IdentityChanged:
                if capture is not None:
                    capture.close()
                raise
            except Exception as error:  # noqa: BLE001 - try the next encoder
                last = error
                if capture is not None:
                    capture.close()
                continue
            self.capture, self.encoder, self.previous, self.need_key = capture, encoder, None, True
            return
        raise RuntimeError(f"No encoder opened: {last}")

    def close(self):
        for item in (self.encoder, self.capture):
            try:
                if item is not None:
                    item.close()
            except Exception:  # noqa: BLE001
                pass
        self.capture = self.encoder = None

    def unchanged(self, frame):
        """Whether this frame looks like the last one (its luma plane): then nothing is encoded."""
        import numpy

        plane = numpy.frombuffer(frame.planes[0], numpy.uint8)
        sample = plane.copy()  # the whole luma plane (~2 MB at 1080p, well under a millisecond): even a caret counts
        same = self.previous is not None and self.previous.shape == sample.shape and numpy.array_equal(sample, self.previous)
        self.previous = sample
        return same

    def frame(self, key):
        started = time.monotonic()
        try:
            if self.capture is None:
                self.open()
            picture = self.capture.read()
        except IdentityChanged as error:
            self.close()
            return {"type": "error", "message": str(error)}, b""
        except Exception as error:  # noqa: BLE001 - the screen went away (lock, mode change): reopen with backoff
            self.failures += 1
            self.close()
            if self.failures > 6:
                return {"type": "error", "message": f"The screen can't be captured: {error}"[:200]}, b""
            time.sleep(min(2.0, 0.25 * 2 ** self.failures))
            return {"type": "idle", "reopen": True}, b""
        key = key or self.need_key
        timing = dict(self.capture.timing_ms)
        checked = time.perf_counter()
        same = self.unchanged(picture)  # also remember a forced keyframe as the reference
        timing["change_check"] = (time.perf_counter() - checked) * 1000
        if not key and same:
            return {"type": "idle", "timing_ms": timing}, b""
        encoding = time.perf_counter()
        try:
            data = b"".join(bytes(packet) for packet in self.encoder.encode(picture, key=key))
        except Exception as error:  # noqa: BLE001
            self.close()
            return {"type": "error", "message": f"Encoding failed: {error}"[:200]}, b""
        timing["encode"] = (time.perf_counter() - encoding) * 1000
        if not data:
            return {"type": "idle", "timing_ms": timing}, b""
        self.need_key = False
        self.failures = 0
        header = {"type": "frame", "key": bool(key), "w": self.capture.width, "h": self.capture.height,
                  "encoder": self.encoder.name, "capture": self.capture.kind, "timing_ms": timing,
                  "ms": round((time.monotonic() - started) * 1000, 1)}
        target = getattr(self.capture, "capture_target", None)
        if target:
            header["capture_target"] = target
        if key:
            header["codec"] = self.vs.codec_string(data)
        return header, data


def main(argv):
    monitor = int(argv[1]) if len(argv) > 1 else 0
    profile = argv[2] if len(argv) > 2 else "balanced"
    worker = Worker(monitor, profile, synthetic="--synthetic" in argv, identify="--identify-output" in argv)
    stall = "--stall" in argv and "--synthetic" in argv  # tests only: hang on the second frame
    served = 0
    out = sys.stdout.buffer
    try:
        for line in sys.stdin:
            try:
                request = json.loads(line)
            except ValueError:
                continue
            op = request.get("op")
            if op == "stop":
                break
            if op == "profile":
                name = request.get("name")
                if name in worker.vs.PROFILES and name != worker.profile:
                    worker.profile = name
                    worker.close()  # reopened at the next frame, which is a keyframe
                continue
            if op == "next":
                served += 1
                if stall and served == 2:
                    time.sleep(3600)
                header, payload = worker.frame(bool(request.get("key")))
                _send(out, header, payload)
    finally:
        worker.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
