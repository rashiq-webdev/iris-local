"""Run jarvis-video from outside and measure its CPU and memory with psutil (cpu_times polled every 0.25 s).

    <venv python> scripts/measure_native_video.py <abs exe> <out.json> [jarvis-video bench args...]

Writes the exe's JSON plus an "external" block (wall seconds, cpu seconds, percent of one core, peak working set).
Start `python scripts/motion_window.py 14` first so the screen is moving.
"""
import json
import subprocess
import sys
import time

import psutil

exe, out_path, args = sys.argv[1], sys.argv[2], sys.argv[3:]
p = psutil.Popen([exe, "bench", *args], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
started = time.perf_counter()
last_cpu, peak = 0.0, 0
while p.poll() is None:
    try:
        t = p.cpu_times()
        last_cpu = t.user + t.system
        peak = max(peak, p.memory_info().peak_wset)
    except psutil.Error:
        break
    time.sleep(0.25)
wall = time.perf_counter() - started
stdout, stderr = p.communicate()
if p.returncode != 0:
    sys.exit(f"exit {p.returncode}: {stderr.strip()}")
data = json.loads(stdout)
data["external"] = {
    "method": "psutil.Popen, cpu_times() polled every 0.25 s until exit; whole process lifetime including start-up",
    "args": args,
    "wall_seconds": round(wall, 2),
    "cpu_seconds": round(last_cpu, 3),
    "cpu_percent_of_one_core": round(last_cpu / wall * 100, 1),
    "peak_working_set_mb": round(peak / 1048576, 1),
}
with open(out_path, "w", encoding="utf-8") as f:
    json.dump(data, f, indent=1)
m = data["ms"]
print(out_path, "fps", data["fps"], "bytes/frame", data["bytes_per_frame"], "bitrate", data["bitrate_bps"],
      "p50 wait/convert/submit/output/total", [m[k]["p50"] for k in ("wait_for_new_frame", "convert", "encode_submit", "encode_output", "pipeline_work")],
      "external", data["external"]["cpu_percent_of_one_core"], "% core", data["external"]["peak_working_set_mb"], "MB")
