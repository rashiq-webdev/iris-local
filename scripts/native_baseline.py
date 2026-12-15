"""Reproducible baseline for Jarvis's remote-desktop video worker (the Python worker the Rust work is measured against).

    python scripts/native_baseline.py video --mode synthetic --seconds 10
    python scripts/native_baseline.py video --mode screen   --seconds 10 [--monitor 0]
    python scripts/native_baseline.py show

What is measured (per frame, wall clock, milliseconds): capture, convert_scale, change_check, encode and the whole
frame call, as p50/p95/p99 and mean; frames per second actually produced; payload bytes per frame; the process's CPU
use (CPU seconds / wall seconds, in percent of ONE core) and peak memory; the whole GPU's utilisation and memory (the
GPU is shared with Jarvis's own models, so these are context, not the worker's own figures).

Modes: `synthetic` is a moving test picture through the production reformat + encoder (no screen capture, so it
isolates conversion and encoding); `screen` is the real DXGI duplication through FFmpeg ddagrab. A still screen
measures change suppression, not throughput; move something on the monitor to measure throughput. Frames are encoded
and discarded in memory: nothing is saved or sent anywhere. Results are written to native/benchmarks/ as JSON.
"""
import argparse
import json
import math
import os
import subprocess
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT))
OUT = PROJECT / "native" / "benchmarks"


def percentiles(values):
    if not values:
        return {"n": 0, "p50": None, "p95": None, "p99": None, "mean": None, "max": None}
    ordered = sorted(values)

    def pick(q):
        return round(ordered[min(len(ordered) - 1, max(0, math.ceil(q * len(ordered)) - 1))], 3)

    return {"n": len(ordered), "p50": pick(.50), "p95": pick(.95), "p99": pick(.99),
            "mean": round(sum(ordered) / len(ordered), 3), "max": round(ordered[-1], 3)}


class GpuSampler(threading.Thread):
    """Once a second: GPU utilisation, encoder utilisation (nvidia-smi dmon is not used: it needs a long-running child)
    and memory used, for the whole GPU."""

    def __init__(self):
        super().__init__(daemon=True)
        self.stop = threading.Event()
        self.util, self.mem = [], []

    def run(self):
        while not self.stop.is_set():
            try:
                out = subprocess.run(["nvidia-smi", "--query-gpu=utilization.gpu,memory.used", "--format=csv,noheader,nounits"],
                                     capture_output=True, text=True, timeout=5, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
                util, mem = [int(part) for part in out.stdout.strip().splitlines()[0].split(",")]
                self.util.append(util)
                self.mem.append(mem)
            except (OSError, ValueError, IndexError, subprocess.SubprocessError):
                pass
            self.stop.wait(1.0)


def run_video(mode, seconds, monitor, profile):
    import psutil

    from jarvis_core.video_worker import Worker

    worker = Worker(monitor, profile, synthetic=(mode == "synthetic"))
    process = psutil.Process()
    stages = {name: [] for name in ("capture", "convert_scale", "change_check", "encode")}
    whole, sizes = [], []
    frames = idle = 0
    gpu = GpuSampler()
    try:
        worker.open()
        width, height = worker.capture.width, worker.capture.height
        encoder, capture = worker.encoder.name, worker.capture.kind
        for _ in range(5):  # warm-up, not counted
            worker.frame(key=False)
        gpu.start()
        cpu0, wall0 = sum(process.cpu_times()[:2]), time.perf_counter()
        peak = process.memory_info().rss
        end = wall0 + seconds
        while time.perf_counter() < end:
            began = time.perf_counter()
            header, payload = worker.frame(key=False)
            took = (time.perf_counter() - began) * 1000
            if header["type"] == "error" or header.get("reopen"):
                raise SystemExit(header.get("message", "Capture was interrupted during the benchmark."))
            timing = header.get("timing_ms") or {}
            for name in stages:
                if isinstance(timing.get(name), (int, float)):
                    stages[name].append(timing[name])
            if header["type"] == "frame":
                frames += 1
                whole.append(took)
                sizes.append(len(payload))
            else:
                idle += 1
            peak = max(peak, process.memory_info().rss)
        wall = time.perf_counter() - wall0
        cpu = sum(process.cpu_times()[:2]) - cpu0
    finally:
        gpu.stop.set()
        worker.close()
    return {
        "worker": "python", "mode": mode, "profile": profile, "encoder": encoder, "capture": capture,
        "width": width, "height": height, "seconds": round(wall, 2), "frames_encoded": frames, "idle_polls": idle,
        "fps_encoded": round(frames / wall, 2), "bytes_per_frame": percentiles(sizes),
        "bitrate_mbps": round(sum(sizes) * 8 / wall / 1e6, 3),
        "ms": {"frame_call": percentiles(whole), **{name: percentiles(values) for name, values in stages.items()}},
        "process": {"cpu_percent_of_one_core": round(cpu / wall * 100, 1), "peak_rss_mb": round(peak / 2**20, 1)},
        "gpu_whole_card": {"utilisation_percent": percentiles(gpu.util), "memory_used_mb": percentiles(gpu.mem)},
    }


def environment():
    import platform

    import av
    import psutil

    gpu = subprocess.run(["nvidia-smi", "--query-gpu=name,driver_version", "--format=csv,noheader"], capture_output=True,
                         text=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout.strip()
    return {"when": datetime.now(timezone.utc).isoformat(timespec="seconds"), "os": platform.platform(),
            "cpu_logical_cores": psutil.cpu_count(), "ram_gb": round(psutil.virtual_memory().total / 2**30, 1),
            "gpu": gpu, "pyav": av.__version__, "python": sys.version.split()[0]}


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    video = sub.add_parser("video")
    video.add_argument("--mode", choices=("synthetic", "screen"), default="synthetic")
    video.add_argument("--seconds", type=float, default=10)
    video.add_argument("--monitor", type=int, default=0)
    video.add_argument("--profile", default="high")
    sub.add_parser("show")
    args = parser.parse_args()
    if args.command == "show":
        for path in sorted(OUT.glob("baseline_*.json")):
            print(path.name, "\n", json.dumps(json.loads(path.read_text(encoding="utf-8")), indent=1)[:2500])
        return
    if not math.isfinite(args.seconds) or args.seconds <= 0:
        parser.error("seconds must be finite and positive")
    result = {"environment": environment(), **run_video(args.mode, args.seconds, args.monitor, args.profile)}
    OUT.mkdir(parents=True, exist_ok=True)
    path = OUT / f"baseline_video_python_{args.mode}_{args.profile}.json"
    path.write_text(json.dumps(result, indent=1), encoding="utf-8")
    print(json.dumps(result, indent=1))
    print("saved", path)


if __name__ == "__main__":
    main()
