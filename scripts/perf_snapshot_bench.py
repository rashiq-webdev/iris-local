"""What does one /api/v1/status poll (jarvis_server.live.snapshot) cost, and which part of it?

    <venv python> scripts/perf_snapshot_bench.py [--runs 40] [--out FILE]

Runs in THIS process with a temporary data folder (LOCALAPPDATA is pointed at it before anything is imported, so the owner's
settings and history are never touched). It only READS the owner's ~/.claude folder (read-only, like the server does): the
four newest Claude Code sessions found there stand in for the "claude_code" rows, and `claude agents --json` is stubbed out
(its own cost is cached for 15 s by tools_misc.live_claude_sessions and measured separately by the idle sampler).
Prints, per piece, the median and p95 wall time and the median CPU time of one call, and the same for the whole snapshot.
"""
import argparse
import json
import os
import statistics
import sys
import tempfile
import time
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
TEMP = tempfile.mkdtemp(prefix="jarvis-snap-")
os.makedirs(os.path.join(TEMP, "OpenJarvisLocal"), exist_ok=True)
os.environ["LOCALAPPDATA"] = TEMP
sys.path.insert(0, str(ROOT))

import voice_call_server as srv  # noqa: E402
from jarvis_core import tools_misc  # noqa: E402
from jarvis_server import live  # noqa: E402


def newest_sessions(count=4):
    found = sorted((Path.home() / ".claude" / "projects").glob("*/*.jsonl"), key=lambda p: p.stat().st_mtime, reverse=True)
    rows = []
    for path in found[:count]:
        rows.append({"session": path.stem[:8], "session_id": path.stem, "folder": str(Path.home() / "x"), "project": "p",
                     "state": "idle", "name": "", "needs": "", "prompt": "", "tool": "", "detail": "", "steps": 0,
                     "updated": "", "seconds_ago": 5})
    return rows


def timed(label, function, runs):
    walls, cpus = [], []
    for _ in range(runs):
        w, c = time.perf_counter(), time.process_time()
        function()
        walls.append((time.perf_counter() - w) * 1000)
        cpus.append((time.process_time() - c) * 1000)
    walls.sort()
    return {"piece": label, "wall_ms_median": round(statistics.median(walls), 3),
            "wall_ms_p95": round(walls[int(len(walls) * 0.95) - 1], 3), "cpu_ms_median": round(statistics.median(cpus), 3)}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--runs", type=int, default=40)
    parser.add_argument("--out", default="")
    args = parser.parse_args()
    rows = newest_sessions()
    results = []
    with mock.patch.object(tools_misc, "claude_code_sessions", return_value=rows), \
            mock.patch.object(tools_misc, "live_claude_sessions", return_value=None):
        results.append(timed("snapshot (whole)", live.snapshot, args.runs))
        results.append(timed("session_home x4", lambda: [tools_misc.session_home(r["session_id"], r["folder"]) for r in rows], args.runs))
        homes = [Path(tools_misc.session_home(r["session_id"], r["folder"]) or r["folder"]) for r in rows]
        results.append(timed("folder_trusted x4", lambda: [tools_misc.folder_trusted(h) for h in homes], args.runs))
        results.append(timed("claude_code_sessions", tools_misc.claude_code_sessions, args.runs))
        for name in ("pc_locked", "_unlock_ready", "claude_approvals", "screen_account", "_switch_info"):
            function = getattr(srv, name, None)
            if function:
                results.append(timed(f"srv.{name}", function, args.runs))
        results.append(timed("srv._cloud_status", lambda: srv._cloud_status(srv.state.load_settings()), args.runs))
        results.append(timed("srv.keep_awake().status", lambda: srv.keep_awake().status(), args.runs))
        results.append(timed("live._secure_screen_status", live._secure_screen_status, args.runs))
    report = {"when": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "runs": args.runs, "sessions_found": len(rows), "results": results}
    text = json.dumps(report, indent=1)
    if args.out:
        Path(args.out).write_text(text, encoding="utf-8")
    print(text)


if __name__ == "__main__":
    main()
