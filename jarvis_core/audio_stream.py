"""Bounded IPC for one PC-sound listener. The worker returns only the next live packet."""
import json
from pathlib import Path
import struct
import subprocess

from .video_stream import console_python

RATE = 48000
SEQ = struct.Struct(">I")
LENGTH = struct.Struct(">I")
MAX_RECORD = 8192
WINDOW = 6  # Includes packets being decoded and scheduled for playback on the phone.


def write_record(pipe, data):
    if len(data) > MAX_RECORD:
        raise ValueError("Oversized audio record")
    pipe.write(LENGTH.pack(len(data)) + data)
    pipe.flush()


def read_record(pipe):
    def exact(size):
        parts = bytearray()
        while len(parts) < size:
            part = pipe.read(size - len(parts))
            if not part:
                raise EOFError("PC sound worker stopped")
            parts.extend(part)
        return bytes(parts)

    size, = LENGTH.unpack(exact(LENGTH.size))
    if size > MAX_RECORD:
        raise ValueError("Oversized audio record")
    return exact(size)


class AudioSession:
    def __init__(self):
        self.process = subprocess.Popen(
            [console_python(), "-m", "jarvis_core.audio_worker"],
            cwd=Path(__file__).resolve().parents[1], stdin=subprocess.PIPE,
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            creationflags=subprocess.CREATE_NO_WINDOW,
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
            proc.stdin.close()  # Also stops a worker waiting for the next request.
        except OSError:
            pass
        try:
            proc.wait(timeout=0.4)
        except subprocess.TimeoutExpired:
            # Windows venv executables can launch a second interpreter.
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
