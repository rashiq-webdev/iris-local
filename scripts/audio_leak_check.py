"""Does a PC-sound worker grow while it serves? Pulls packets for a while (with the quiet profiling tone playing) and compares
handles, threads and working set early and late.

    python scripts/audio_leak_check.py [--engine python|rust] [--seconds 60]

Not a timing run (no benchmark lock needed), but it plays the -40 dBFS tone like scripts/audio_profile.py does.
"""
import argparse
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import psutil  # noqa: E402

import audio_profile as ap  # noqa: E402


def snapshot(pid):
    try:
        procs = [psutil.Process(pid), *psutil.Process(pid).children(recursive=True)]
    except psutil.NoSuchProcess:
        return None
    return {"handles": sum(p.num_handles() for p in procs), "threads": sum(p.num_threads() for p in procs),
            "working_set_mb": round(sum(p.memory_info().rss for p in procs) / 1e6, 1)}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--engine", choices=("python", "rust"), default="python")
    parser.add_argument("--seconds", type=float, default=60)
    parser.add_argument("--exe", default=str(ap.ROOT / "native" / "target" / "release" / "jarvis-audio.exe"))
    args = parser.parse_args()
    tone = ap.Tone()
    worker = ap.Worker(ap.argv_for("loopback", args.engine, Path(args.exe)))
    try:
        worker.hello()
        tone.start()
        ap.pull(worker, 8.0)  # warm up
        early = snapshot(worker.proc.pid)
        stats, _ = ap.pull(worker, args.seconds)
        late = snapshot(worker.proc.pid)
        print(json.dumps({"engine": args.engine, "seconds": args.seconds, "early": early, "late": late,
                          "grew": {k: late[k] - early[k] for k in early}, "packets": stats["packets"]}, indent=2))
    finally:
        tone.cleanup()
        worker.close()


if __name__ == "__main__":
    main()
