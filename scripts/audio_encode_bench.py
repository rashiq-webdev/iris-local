"""Convert + Opus-encode cost of the Python worker's Encoder (PyAV / FFmpeg libopus) on the same synthetic signal that
`jarvis-audio bench-encode` generates (a 440 Hz-ish tone plus noise, deterministic), so the two are comparable without any device.

    python scripts/audio_encode_bench.py [SECONDS] [--json out.json] [--no-lock]

Per 20 ms packet: float32 -> int16 conversion (numpy, as Loopback.read does) + Encoder.packets (PyAV, libopus 96 kbps, FEC).
Runs under the benchmark lock like scripts/audio_profile.py.
"""
import argparse
import json
import statistics
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import numpy as np  # noqa: E402

from audio_profile import bench_lock  # noqa: E402
from jarvis_core import audio_worker  # noqa: E402

FRAME = 960


def block(n, state):
    """The same generator as native/crates/jarvis-audio/src/main.rs bench_encode (float32 arithmetic, LCG noise)."""
    out = np.empty(FRAME * 2, dtype=np.float32)
    for i in range(FRAME * 2):
        state = (state * 1664525 + 1013904223) & 0xFFFFFFFF
        noise = np.float32(((state >> 16) / 32768.0 - 1.0) * 0.02)
        out[i] = np.float32(0.2 * np.sin(np.float32((n * FRAME + i // 2) * 0.0575))) + noise
    return out, state


def run(seconds):
    blocks = int(seconds * 50)
    state, data = 0x12345678, []
    for n in range(blocks):  # generate first: signal synthesis is not part of the measurement
        floats, state = block(n, state)
        data.append(floats)
    encoder = audio_worker.Encoder()
    times, sizes = [], 0
    started = time.perf_counter()
    cpu0 = time.process_time()
    for floats in data:
        t = time.perf_counter()
        pcm = np.clip(floats * 32768, -32768, 32767).astype(np.int16).reshape(-1, 2)
        for packet in encoder.packets(pcm):
            sizes += len(packet)
        times.append((time.perf_counter() - t) * 1000)
    cpu = time.process_time() - cpu0
    ordered = sorted(times)
    pick = lambda q: ordered[min(len(ordered) - 1, int(q * len(ordered)))]  # noqa: E731
    return {"audio_seconds": seconds, "packets": blocks, "mean_packet_bytes": round(sizes / blocks, 1),
            "convert_encode_ms": {"n": blocks, "p50": round(pick(0.5), 3), "p95": round(pick(0.95), 3), "p99": round(pick(0.99), 3),
                                  "mean": round(statistics.fmean(times), 3), "max": round(max(times), 3)},
            "realtime_cpu_percent_of_one_core": round(sum(times) / 1000 / seconds * 100, 3),
            "process_cpu_seconds": round(cpu, 3), "wall_seconds": round(time.perf_counter() - started, 3)}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("seconds", nargs="?", type=float, default=10)
    parser.add_argument("--json")
    parser.add_argument("--no-lock", action="store_true")
    parser.add_argument("--rust", action="store_true", help="run native/target/release/jarvis-audio.exe bench-encode instead")
    args = parser.parse_args()
    import contextlib

    with (contextlib.nullcontext() if args.no_lock else bench_lock()):
        if args.rust:
            import subprocess

            exe = ROOT / "native" / "target" / "release" / "jarvis-audio.exe"
            done = subprocess.run([str(exe), "bench-encode", str(args.seconds)], capture_output=True, text=True, check=True,
                                  creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            result = {"engine": "rust", "time": time.strftime("%Y-%m-%d %H:%M:%S"), **json.loads(done.stdout)}
        else:
            result = {"engine": "python", "time": time.strftime("%Y-%m-%d %H:%M:%S"), **run(args.seconds)}
    text = json.dumps(result, indent=2)
    print(text)
    if args.json:
        Path(args.json).write_text(text, encoding="utf-8")


if __name__ == "__main__":
    main()
