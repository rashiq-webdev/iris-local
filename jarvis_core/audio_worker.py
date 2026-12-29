"""WASAPI render loopback and encoding, confined to a disposable Windows process."""
from contextlib import ExitStack
import ctypes as C
from collections import deque
from fractions import Fraction
import json
import os
import sys
import threading
import time
import uuid

from .audio_stream import RATE, SEQ, write_record

U32 = C.c_uint32
U64 = C.c_uint64
PTR = C.c_void_p
REF = C.byref


def guid(value):
    return (C.c_ubyte * 16).from_buffer_copy(uuid.UUID(value).bytes_le)


class WaveFormat(C.Structure):
    _pack_ = 1
    _fields_ = [("tag", C.c_uint16), ("channels", C.c_uint16), ("rate", U32),
                ("bytes_per_second", U32), ("align", C.c_uint16), ("bits", C.c_uint16),
                ("extra", C.c_uint16), ("valid_bits", C.c_uint16), ("mask", U32),
                ("subtype", C.c_ubyte * 16)]


def checked(hr):
    if hr < 0:
        raise OSError(f"WASAPI HRESULT 0x{hr & 0xffffffff:08x}")
    return hr


def method(ptr, index, *types):
    table = C.cast(ptr, C.POINTER(C.POINTER(PTR))).contents
    return C.WINFUNCTYPE(C.c_long, PTR, *types)(table[index])


class Loopback:
    """Open and release each COM interface on the worker's main thread."""

    def __init__(self, stack):
        ole = C.WinDLL("ole32")
        checked(ole.CoInitializeEx(None, 2))  # STA
        stack.callback(ole.CoUninitialize)

        def own(ptr):
            stack.callback(method(ptr, 2), ptr)  # IUnknown::Release
            return ptr

        enum, endpoint, client, capture = PTR(), PTR(), PTR(), PTR()
        clsid = guid("bcde0395-e52f-467c-8e3d-c4579291692e")
        iid = guid("a95664d2-9614-4f35-a746-de8db63617e6")
        checked(ole.CoCreateInstance(REF(clsid), None, 1, REF(iid), REF(enum)))
        own(enum)
        # IMMDeviceEnumerator::GetDefaultAudioEndpoint(eRender, eMultimedia)
        checked(method(enum, 4, U32, U32, PTR)(enum, 0, 1, REF(endpoint)))
        own(endpoint)
        iid = guid("1cb9ad4c-dbfa-4c32-b178-c2f568a703b2")
        checked(method(endpoint, 3, PTR, U32, PTR, PTR)(endpoint, REF(iid), 1, None, REF(client)))
        own(client)
        fmt = WaveFormat(0xfffe, 2, RATE, RATE * 8, 8, 32, 22, 32, 3,
                         guid("00000003-0000-0010-8000-00aa00389b71"))
        # Shared loopback, with the Windows audio engine converting to stereo float.
        flags = 0x00020000 | 0x80000000 | 0x08000000
        initialize = method(client, 3, U32, U32, C.c_int64, C.c_int64, PTR, PTR)
        checked(initialize(client, 0, flags, 300000, 0, REF(fmt), None))
        capacity = U32()
        checked(method(client, 4, PTR)(client, REF(capacity)))
        if not 0 < capacity.value <= RATE // 5:
            raise RuntimeError("Unsupported endpoint buffer size")
        self.capacity = capacity.value
        iid = guid("c8adbd64-e71e-48a0-a4de-185c395cd317")
        checked(method(client, 14, PTR, PTR)(client, REF(iid), REF(capture)))
        self.capture = own(capture)
        self.packet_size = method(capture, 5, PTR)
        self.get_buffer = method(capture, 3, PTR, PTR, PTR, PTR, PTR)
        self.release = method(capture, 4, U32)
        self.counter = C.windll.kernel32.QueryPerformanceCounter
        frequency = C.c_int64()
        if not C.windll.kernel32.QueryPerformanceFrequency(REF(frequency)):
            raise RuntimeError("Performance counter unavailable")
        self.frequency = frequency.value
        checked(method(client, 10)(client))  # Start
        stack.callback(method(client, 11), client)  # Stop before releasing interfaces

    def read(self):
        import numpy as np

        count, flags = U32(), U32()
        checked(self.packet_size(self.capture, REF(count)))
        if not count.value:
            return None
        data, stamp = PTR(), U64()
        result = checked(self.get_buffer(self.capture, REF(data), REF(count), REF(flags), None, REF(stamp)))
        if result == 0x08890001:  # AUDCLNT_S_BUFFER_EMPTY
            return None
        try:
            n = count.value
            if not 0 < n <= self.capacity:
                raise RuntimeError("Invalid endpoint packet")
            if not flags.value & 4:  # Timestamp is the first sample's QPC in 100 ns units.
                now = C.c_int64()
                if self.counter(REF(now)) and now.value * 10000000 // self.frequency - stamp.value > 800000:
                    return None
            if flags.value & 2:  # AUDCLNT_BUFFERFLAGS_SILENT permits a null data pointer.
                pcm = np.zeros((n, 2), dtype=np.int16)
            else:
                if not data.value:
                    raise RuntimeError("Missing endpoint samples")
                raw = np.frombuffer(C.string_at(data, n * 8), dtype="<f4")
                pcm = np.clip(raw * 32768, -32768, 32767).astype(np.int16).reshape(n, 2)
            return pcm, bool(flags.value & 1)
        finally:
            checked(self.release(self.capture, count))


class Encoder:
    def __init__(self, name=None):
        import av
        import numpy as np

        for candidate in ((name,) if name else ("libopus", "aac")):
            try:
                ctx = av.CodecContext.create(candidate, "w")
                ctx.sample_rate = RATE
                ctx.layout = "stereo"
                ctx.format = "s16" if candidate == "libopus" else "fltp"
                ctx.time_base = Fraction(1, RATE)
                ctx.bit_rate = 96000
                # "audio" (not "lowdelay"): SILK+CELT, better for a room microphone and music, and it allows
                # in-band FEC, which repairs single lost packets over the Tailscale relay (2026-12-01).
                ctx.options = ({"frame_duration": "20", "application": "audio", "fec": "1", "packet_loss": "10"}
                               if candidate == "libopus" else {"profile": "aac_low"})
                ctx.open()
                expected = 960 if candidate == "libopus" else 1024
                if ctx.frame_size != expected:
                    raise ValueError("Unexpected encoder frame size")
                if candidate == "aac" and (not ctx.extradata or ctx.extradata[0] >> 3 != 2):
                    raise ValueError("Missing AAC-LC configuration")
            except (ValueError, RuntimeError, av.error.FFmpegError):
                if candidate == "libopus" and name is None:
                    continue
                raise
            self.name, self.ctx, self.samples = candidate, ctx, expected
            break
        self.pending = np.empty((0, 2), dtype=np.int16)
        self.pts = 0

    def header(self):
        opus = self.name == "libopus"
        return {"type": "config", "codec": "opus" if opus else "mp4a.40.2",
                "sampleRate": RATE, "numberOfChannels": 2, "samples": self.samples,
                "description": "" if opus else self.ctx.extradata.hex()}

    def packets(self, pcm):
        import av
        import numpy as np

        data = np.concatenate((self.pending, pcm))
        while len(data) >= self.samples:
            block, data = data[:self.samples], data[self.samples:]
            if self.name == "libopus":
                planes = block.reshape(1, -1)
            else:
                planes = np.ascontiguousarray(block.T, dtype=np.float32) / 32768
            frame = av.AudioFrame.from_ndarray(planes, format=self.ctx.format.name, layout="stereo")
            frame.sample_rate, frame.pts, frame.time_base = RATE, self.pts, Fraction(1, RATE)
            self.pts += self.samples
            for packet in self.ctx.encode(frame):
                yield bytes(packet)
        self.pending = data.copy()


# Packets kept for a listener that is a moment late (0.2 s). There is a new packet every 20 ms, and the permission check before
# each one takes 3 ms but now and then 10 to 40: without this, every such moment cut a hole in the sound.
BACKLOG = 10


def serve(capture, encoder, wanted, stopped, out):
    write_record(out, json.dumps(encoder.header()).encode())
    waiting = deque(maxlen=BACKLOG)  # the oldest is dropped first, so the delay stays bounded
    seq = 0
    last_sample = last_reply = time.monotonic()
    while not stopped.is_set():
        item = capture.read()
        now = time.monotonic()
        if item is None:
            stopped.wait(0.004)
        else:
            pcm, discontinuity = item
            if discontinuity or now - last_sample > 0.1:
                encoder = Encoder(encoder.name)  # Drop partial PCM and codec lookahead across gaps.
            last_sample = now
            for packet in encoder.packets(pcm):
                waiting.append(SEQ.pack(seq) + packet)
                seq += 1
        if waiting and wanted.is_set():
            wanted.clear()
            write_record(out, waiting.popleft())
            last_reply = now
        if wanted.is_set() and now - last_reply > 0.1:
            wanted.clear()
            write_record(out, b"")  # Silence is distinguishable from a hung capture call.
            last_reply = now


def main():
    # Load numpy and PyAV (FFmpeg) before the stdin reader thread starts: on Windows, loading their native libraries
    # while another thread is blocked reading the stdin pipe hung for ever (stack dump, 2026-12-01: PC sound and the
    # PC microphone both timed out on the owner's phone).
    import av  # noqa: F401
    import numpy  # noqa: F401

    wanted, stopped = threading.Event(), threading.Event()

    def requests():
        try:
            while os.read(sys.stdin.fileno(), 1) == b"N":
                wanted.set()
        finally:
            stopped.set()

    threading.Thread(target=requests, daemon=True).start()
    with ExitStack() as stack:
        try:
            encoder = Encoder()
        except Exception:
            write_record(sys.stdout.buffer, b'{"error":"No Opus or AAC-LC encoder available."}')
            return
        try:
            capture = Loopback(stack)
        except Exception:
            write_record(sys.stdout.buffer, b'{"error":"Cannot open the default Windows audio output."}')
            return
        serve(capture, encoder, wanted, stopped, sys.stdout.buffer)


if __name__ == "__main__":
    main()
