"""Which thread of the running Jarvis server burns CPU? Reads /api/v1/diag/threads twice and subtracts.

    <venv python> scripts/thread_cpu_watch.py [seconds=15] [--port 8765]

Run on the PC that runs the server (the route is this-PC only). It signs in with this PC's own local token, takes one
reading, waits, takes another, and prints each thread's CPU as a share of one core over that time, busiest first, with the
name the code gave the thread and the function it was in at the second reading. Threads started by native code show as
native-<id>. Nothing is changed and nothing is stored.
"""
import json
import os
import sys
import time
import urllib.request
from pathlib import Path

args = [a for a in sys.argv[1:] if not a.startswith("--")]
seconds = float(args[0]) if args else 15.0
port = int(sys.argv[sys.argv.index("--port") + 1]) if "--port" in sys.argv else 8765
base = f"http://127.0.0.1:{port}/api/v1"


def call(path, body=None, bearer=None):
    headers = {"Content-Type": "application/json", **({"Authorization": "Bearer " + bearer} if bearer else {})}
    request = urllib.request.Request(base + path, method="POST" if body is not None else "GET",
                                     data=json.dumps(body).encode() if body is not None else None, headers=headers)
    with urllib.request.urlopen(request, timeout=30) as reply:
        return json.loads(reply.read() or b"{}")


token = Path(os.environ["LOCALAPPDATA"], "OpenJarvisLocal", "local-hud-token").read_text(encoding="utf-8").strip()
session = call("/session", {"token": token})["session"]
first = call("/diag/threads", None, session)
time.sleep(seconds)
second = call("/diag/threads", None, session)
wall = second["time"] - first["time"]
before = {row["id"]: row["cpu_s"] for row in first["threads"]}
rows = []
for row in second["threads"]:
    used = row["cpu_s"] - before.get(row["id"], row["cpu_s"])
    rows.append((used / wall * 100, row["name"], row["where"]))
rows.sort(reverse=True)
total = (second["process_cpu_s"] - first["process_cpu_s"]) / wall * 100
print(f"process: {total:.1f}% of one core over {wall:.1f} s ({len(rows)} threads)")
for percent, name, where in rows[:12]:
    if percent >= 0.05:
        print(f"  {percent:5.1f}%  {name:28} {where}")
