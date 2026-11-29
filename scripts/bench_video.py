"""Benchmark the local video worker at 1080p using the production high profile and encoder fallback.

    python scripts/bench_video.py [seconds] [--monitor INDEX]

Keep the screen moving to measure throughput. A still screen measures change suppression.
The send and ACK fields are empty because this benchmark runs without a viewer.
"""
import argparse
import json
import math
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from jarvis_core import video_stream  # noqa: E402
from jarvis_core.video_worker import Worker  # noqa: E402


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("seconds", type=float, nargs="?", default=5)
    parser.add_argument("--monitor", type=int, default=0)
    args = parser.parse_args()
    if not math.isfinite(args.seconds) or args.seconds <= 0:
        parser.error("seconds must be finite and positive")

    worker = Worker(args.monitor, "high")
    try:
        worker.open()
        width, height = worker.capture.width, worker.capture.height
        if (width, height) != (1920, 1080):
            parser.error(f"selected monitor produces {width}x{height}; select a monitor that produces 1920x1080")
        encoder, capture = worker.encoder.name, worker.capture.kind
        timing = video_stream.VideoTimings()
        frames = total = 0
        started = time.monotonic()
        end = started + args.seconds
        while time.monotonic() < end:
            header, payload = worker.frame(key=False)
            if header["type"] == "error" or header.get("reopen"):
                raise SystemExit(header.get("message", "Capture interrupted during the benchmark."))
            timing.record(**header["timing_ms"])
            if header["type"] == "frame":
                timing.sent()
                frames += 1
                total += len(payload)
        elapsed = time.monotonic() - started
        print(json.dumps({"encoder": encoder, "capture": capture, "w": width, "h": height,
                          "frames": frames, "elapsed_seconds": round(elapsed, 2),
                          "bitrate_mbps": round(total * 8 / elapsed / 1e6, 3),
                          **timing.snapshot()}, indent=2))
    finally:
        worker.close()


if __name__ == "__main__":
    main()
