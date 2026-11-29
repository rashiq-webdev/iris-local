"""Soak the remote-desktop video worker on this PC's real screen (Jarvis Connect C3), outside the voice server:
- open and close a viewer 20 times (encoder sessions must not run out),
- two viewers at once,
- 20 seconds of a still screen at "high": bitrate and the worker's CPU.

    python scripts/soak_video.py
"""
from pathlib import Path
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import psutil  # noqa: E402

from jarvis_core import video_stream  # noqa: E402


def main():
    encoders = []
    started = time.monotonic()
    for _ in range(20):
        session = video_stream.VideoSession(0, "balanced")
        header, _ = session.next(key=True)
        encoders.append(header.get("encoder") if header.get("type") == "frame" else header.get("message", "?"))
        session.close()
    print(f"20 open/close: {time.monotonic() - started:.1f}s, encoders: {sorted(set(encoders))}, "
          f"all frames: {all(e in video_stream.ENCODERS for e in encoders)}")

    a, b = video_stream.VideoSession(0, "balanced"), video_stream.VideoSession(0, "low")
    ha, hb = a.next(key=True)[0], b.next(key=True)[0]
    print(f"two viewers: {ha.get('encoder')} {ha.get('w')}x{ha.get('h')} + {hb.get('encoder')} {hb.get('w')}x{hb.get('h')}")
    a.close()
    b.close()

    session = video_stream.VideoSession(0, "high")
    session.next(key=True)
    launcher = psutil.Process(session.process.pid)
    workers = [launcher] + launcher.children(recursive=True)  # the venv's python.exe starts the real interpreter
    for proc in workers:
        proc.cpu_percent(None)
    size, frames, idle = 0, 0, 0
    end = time.monotonic() + 20
    while time.monotonic() < end:
        header, payload = session.next()
        size += len(payload)
        frames += header.get("type") == "frame"
        idle += header.get("type") == "idle"
    cpu = sum(proc.cpu_percent(None) for proc in workers) / psutil.cpu_count()
    session.close()
    print(f"20 s at high (whatever the screen did): {frames} frames encoded, {idle} unchanged, "
          f"{size * 8 / 20 / 1000:.0f} kbps, worker CPU {cpu:.1f}% of the PC")


if __name__ == "__main__":
    main()
