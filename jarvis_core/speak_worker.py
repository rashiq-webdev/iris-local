"""Talk through this PC: play a paired phone's voice on the PC's speakers, in a disposable Windows process.

The server writes length-prefixed Opus packets (48 kHz mono, 20 ms) to stdin; this worker decodes them with PyAV and
plays them on the default output with sounddevice. While it plays, an always-on-top notice on the PC says which phone
is talking, with a Stop button; nothing plays until that notice is verified on screen (jarvis_core.mic_worker.Notice).

Exit codes, mirrored by jarvis_server/speak.py: 0 the server closed stdin, 20 stopped at the PC, 21 notice
unavailable, 22 time limit, 23 audio output unavailable, 24 another phone is talking.
"""
import ctypes as C
from ctypes import wintypes as W
import os
import queue
import sys
import threading

from .audio_stream import MIC_LIMIT_SECONDS, read_record
from .input_capture_win import bind

RATE = 48000
FRAME = 960          # 20 ms at 48 kHz
MAX_BUFFER = 0.35    # seconds queued for the speakers before late audio is dropped (no growing delay)


def to_float(samples, sample_format):
    """Decoded samples as mono float32 in -1..1 for the speakers. libopus decodes to 16-bit integers; passing those on
    as floats boosted the voice ~30,000x into hard clipping (owner: "not clear", 2026-12-01)."""
    import numpy as np

    pcm = np.asarray(samples).reshape(-1).astype("float32")
    if sample_format.startswith("s16"):
        pcm /= 32768.0
    elif sample_format.startswith("s32"):
        pcm /= 2147483648.0
    return np.clip(pcm, -1.0, 1.0)


def main(device):
    # Native libraries first, before any thread blocks on the stdin pipe (on Windows that combination hung for ever
    # loading numpy, 2026-12-01).
    import av
    import numpy as np
    import sounddevice as sd

    from .mic_worker import Notice, listen

    kernel = C.WinDLL("kernel32", use_last_error=True)
    C.set_last_error(0)
    mutex = bind(kernel, "CreateMutexW", W.HANDLE, W.HANDLE, W.BOOL, W.LPCWSTR)(
        None, False, r"Global\OpenJarvisLocal.PcSpeak")
    if not mutex or C.get_last_error() == 183:
        return 24

    decoder = av.CodecContext.create("libopus" if "libopus" in av.codecs_available else "opus", "r")
    decoder.sample_rate = RATE
    decoder.layout = "mono"
    audio = queue.Queue(maxsize=int(MAX_BUFFER * RATE / FRAME))
    pending = {"block": np.zeros(0, dtype="float32")}

    def callback(out, frames, _time, _status):
        # After an underrun, wait for ~60 ms of audio before playing again: packets through the Tailscale relay
        # arrive unevenly, and playing every fragment as it came made speech crackle.
        if not pending.get("primed"):
            if audio.qsize() < 4:  # ~80 ms
                out.fill(0)
                return
            pending["primed"] = True
        block = pending["block"]
        while len(block) < frames:
            try:
                block = np.concatenate([block, audio.get_nowait()])
            except queue.Empty:
                break
        if len(block) >= frames:
            out[:, 0] = block[:frames]
            pending["block"] = block[frames:]
        else:  # not enough yet: play what there is, then silence, and build up a cushion again
            out[:len(block), 0] = block
            out[len(block):, 0] = 0
            pending["block"] = np.zeros(0, dtype="float32")
            pending["primed"] = False

    def receive():
        try:
            while True:
                packet = read_record(sys.stdin.buffer)
                for frame in decoder.decode(av.Packet(packet)):
                    pcm = to_float(frame.to_ndarray(), frame.format.name)
                    try:
                        audio.put_nowait(pcm)
                    except queue.Full:  # running behind: drop the oldest rather than build delay
                        try:
                            audio.get_nowait()
                        except queue.Empty:
                            pass
                        audio.put_nowait(pcm)
        except (EOFError, OSError, ValueError):
            pass
        finally:
            os._exit(0)  # the server closed the stream (or the phone stopped)

    def start():
        try:
            stream = sd.OutputStream(samplerate=RATE, channels=1, dtype="float32", blocksize=FRAME,
                                     latency="low", callback=callback)
            stream.start()
        except Exception:  # noqa: BLE001 - no usable output device
            os._exit(23)
        threading.Thread(target=receive, daemon=True).start()

    if MIC_LIMIT_SECONDS is not None:  # no limit by default
        deadline = threading.Timer(MIC_LIMIT_SECONDS, lambda: os._exit(22))
        deadline.daemon = True
        deadline.start()
    try:
        notice = Notice(device, message="Your phone ({name}) is talking through this PC's speakers", button="Stop",
                        corner="right")  # the PC microphone's notice is top-left: both can be on at once
    except Exception:  # noqa: BLE001 - the notice is required
        return 21
    listen(notice, start)
    return 0


if __name__ == "__main__":
    os._exit(main(sys.argv[1] if len(sys.argv) > 1 else "Paired phone") or 0)
