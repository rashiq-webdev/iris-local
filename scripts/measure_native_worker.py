"""Measure a video worker through the real parent loop (VideoSession) on the real screen.

    <venv python> scripts/measure_native_worker.py <rust|python> <profile> <seconds> <out.json>

Starts scripts/motion_window.py (a full-screen moving picture), asks for frames the way jarvis_server/screen.py does
(one frame in flight, acknowledged at once), and records: frames per second received by the parent, the worker's
header "ms" percentiles, the stage timings, and the CPU of the parent process and of the worker process (psutil).
"""
import json
import math
import subprocess
import sys
import time
from pathlib import Path

import psutil

PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT))

from jarvis_core import state, video_stream  # noqa: E402

engine, profile, seconds, out = sys.argv[1], sys.argv[2], float(sys.argv[3]), sys.argv[4]
exe = video_stream.native_worker_path()
if engine == "rust":
    video_stream.choose_engine = lambda synthetic=False, extra=(): ("rust", exe, "")
else:
    video_stream.choose_engine = lambda synthetic=False, extra=(): ("python", None, "")


def pct(values, q):
    values = sorted(values)
    return round(values[max(0, math.ceil(len(values) * q) - 1)], 2) if values else None


motion = subprocess.Popen([sys.executable, str(PROJECT / "scripts" / "motion_window.py"), str(seconds + 8)],
                          creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
time.sleep(2.5)
session = video_stream.VideoSession(0, profile)
me = psutil.Process()
try:
    first = session.next(key=True)  # opens capture and encoder (about 1 s): not part of the measurement
    worker = psutil.Process(session.process.pid)
    kids = worker.children(recursive=True)
    procs = [worker, *kids]
    cpu0 = [p.cpu_times() for p in procs]
    mine0 = me.cpu_times()
    began = time.perf_counter()
    frames, idles, header_ms, sizes, keys = 0, 0, [], [], 0
    while time.perf_counter() - began < seconds:
        header, payload = session.next()
        if header["type"] == "frame":
            frames += 1
            header_ms.append(header["ms"])
            sizes.append(len(payload))
            keys += bool(header["key"])
        elif header["type"] == "idle":
            idles += 1
        else:
            raise SystemExit(f"worker said {header}")
    wall = time.perf_counter() - began
    cpu1 = [p.cpu_times() for p in procs]
    mine1 = me.cpu_times()
    worker_cpu = sum((b.user + b.system) - (a.user + a.system) for a, b in zip(cpu0, cpu1))
    parent_cpu = (mine1.user + mine1.system) - (mine0.user + mine0.system)
    stages = session.timings.snapshot()["stages_ms"]
    result = {
        "engine": engine, "backend": session.backend, "profile": profile, "encoder": first[0].get("encoder"),
        "seconds": round(wall, 2), "frames": frames, "idle_replies": idles, "keyframes": keys,
        "fps_received_by_parent": round(frames / wall, 2),
        "header_ms": {"p50": pct(header_ms, .5), "p95": pct(header_ms, .95), "p99": pct(header_ms, .99), "n": len(header_ms)},
        "bytes_per_frame": round(sum(sizes) / max(1, len(sizes))),
        "stages_ms_last_10s": stages,
        "cpu_percent_of_one_core": {"worker_process": round(worker_cpu / wall * 100, 1), "parent_process_loop": round(parent_cpu / wall * 100, 1)},
        "method": "VideoSession.next() in a tight loop with immediate acknowledgement (no network, no WebSocket), motion_window.py full screen, psutil cpu_times deltas over the loop",
    }
finally:
    session.close()
    motion.terminate()
Path(out).write_text(json.dumps(result, indent=1), encoding="utf-8")
print(json.dumps(result))
