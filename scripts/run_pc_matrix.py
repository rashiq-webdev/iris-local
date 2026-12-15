"""PC-side Python-vs-Rust worker runs at 720p and 1080p profiles, one after the other, under the shared benchmark lock.

    <venv python> scripts/run_pc_matrix.py <seconds> <out_dir>

Lock rule: %TEMP%\\jarvis-bench.lock holds "<name> <pid> <unix time>"; it is stale (and removed) when that process is gone or it
is over 20 minutes old; we wait at most 5 minutes; it is held only around the timing runs and always released.
Uses scripts/measure_native_worker.py, which picks the engine in-process: the owner's video_engine setting is never read or changed.
"""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

import psutil

LOCK = Path(tempfile.gettempdir()) / "jarvis-bench.lock"
HERE = Path(__file__).resolve().parent
MATRIX = [("smooth", "720p/60"), ("low", "720p/30"), ("high", "1080p/60"), ("balanced", "1080p/30")]


def stale():
    try:
        name, pid, stamp = LOCK.read_text(encoding="utf-8").split()[:3]
        return not psutil.pid_exists(int(pid)) or time.time() - float(stamp) > 1200
    except (OSError, ValueError):
        return True


def take():
    deadline = time.time() + 300
    while time.time() < deadline:
        try:
            with open(LOCK, "x", encoding="utf-8") as handle:
                handle.write(f"android-measure {os.getpid()} {time.time():.0f}")
            return True
        except FileExistsError:
            if stale():
                LOCK.unlink(missing_ok=True)
            else:
                time.sleep(5)
    return False


def main():
    seconds, out = sys.argv[1], Path(sys.argv[2])
    out.mkdir(parents=True, exist_ok=True)
    if not take():
        print("lock busy for 5 minutes; nothing run")
        return 2
    try:
        for profile, label in MATRIX:
            for engine in ("python", "rust"):
                target = out / f"pc_{engine}_{profile}.json"
                done = subprocess.run([sys.executable, str(HERE / "measure_native_worker.py"), engine, profile, seconds, str(target)],
                                      capture_output=True, text=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
                try:  # a run that asked for rust but was served by python (no worker exe found) is not a rust run
                    import json
                    got = json.loads(target.read_text(encoding="utf-8")).get("backend")
                except (OSError, ValueError):
                    got = None
                note = "" if got == engine else f"  INVALID: asked {engine}, served by {got}"
                print(engine, profile, label, "exit", done.returncode, "backend", got, note, flush=True)
    finally:
        LOCK.unlink(missing_ok=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
