r'''Soak the video worker while the viewer keeps changing profile (resolution / fps / bitrate), and report resource slopes.

Cycles every profile through VideoSession (the real server-side supervisor) for N cycles or M minutes, taking a keyframe
after each change. Every SAMPLE seconds it records, for the worker process tree and for this (server-side) process:
private bytes, handle count, thread count, GDI objects and USER objects. At the end it fits a straight line to each
series and prints the slope per 1000 profile changes, so a leak shows as a slope that does not stay near zero.

    python scripts/soak_profiles.py --engine rust   --minutes 15
    python scripts/soak_profiles.py --engine python --cycles 300
    python scripts/soak_profiles.py --engine rust   --minutes 120      # the 2 hour run

Uses a temporary data folder (the owner's settings, audit log and video-worker.log are not touched) and takes the shared
benchmark lock (%TEMP%\jarvis-bench.lock) so it never measures while another agent measures. --json PATH keeps the numbers.
'''
from __future__ import annotations

import argparse
import ctypes
import json
import os
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import psutil  # noqa: E402

LOCK = Path(tempfile.gettempdir()) / "jarvis-bench.lock"
METRICS = ("private_mb", "handles", "threads", "gdi", "user")


def _lock_stale():
    """Stale (may be deleted): its PID is not running, or it is older than 20 minutes. Content: "<pid> <unix time>"."""
    try:
        text = LOCK.read_text().split()
        age = time.time() - LOCK.stat().st_mtime
        try:
            pid, stamp = int(text[0]), float(text[1])
            age = time.time() - stamp
        except (IndexError, ValueError):
            return age > 20 * 60 or not text  # an old-style lock without a PID: age only
        return age > 20 * 60 or not psutil.pid_exists(pid)
    except OSError:
        return False


def take_lock(wait_minutes):
    """The shared benchmark lock: a file holding "<pid> <unix time>". Waits at most 5 minutes (the team rule)."""
    deadline = time.monotonic() + min(wait_minutes, 5) * 60
    while True:
        try:
            descriptor = os.open(LOCK, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            os.write(descriptor, f"{os.getpid()} {time.time():.0f}".encode())
            os.close(descriptor)
            return True
        except FileExistsError:
            if _lock_stale():
                try:
                    LOCK.unlink()
                except OSError:
                    pass
                continue
        if time.monotonic() > deadline:
            return False
        time.sleep(5)


def release_lock():
    try:
        if LOCK.read_text().split()[0] == str(os.getpid()):
            LOCK.unlink()
    except (OSError, IndexError):
        pass


def gui_counts(proc):
    """(GDI objects, USER objects) of a process; (0, 0) when it cannot be opened."""
    try:
        handle = ctypes.windll.kernel32.OpenProcess(0x1000, False, proc.pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    except Exception:  # noqa: BLE001
        return 0, 0
    if not handle:
        return 0, 0
    try:
        return (int(ctypes.windll.user32.GetGuiResources(handle, 0)), int(ctypes.windll.user32.GetGuiResources(handle, 1)))
    finally:
        ctypes.windll.kernel32.CloseHandle(handle)


def measure(procs):
    total = dict.fromkeys(METRICS, 0.0)
    for proc in procs:
        try:
            info = proc.memory_full_info()
            gdi, user = gui_counts(proc)
            total["private_mb"] += getattr(info, "private", info.uss) / 1048576
            total["handles"] += proc.num_handles()
            total["threads"] += proc.num_threads()
            total["gdi"] += gdi
            total["user"] += user
        except (psutil.Error, OSError):
            pass
    return total


def slope(xs, ys):
    """Least-squares slope of ys over xs (units per x)."""
    n = len(xs)
    if n < 3:
        return 0.0
    mx, my = sum(xs) / n, sum(ys) / n
    den = sum((x - mx) ** 2 for x in xs)
    return sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / den if den else 0.0


def worker_tree(session):
    launcher = psutil.Process(session.process.pid)
    return [launcher] + launcher.children(recursive=True)


def run(args):
    from jarvis_core import state, video_stream

    state.ROOT = Path(tempfile.mkdtemp(prefix="jarvis-soak-"))
    state.AUDIT = state.ROOT / "audit.jsonl"
    state.SETTINGS = state.ROOT / "settings.json"
    exe = video_stream.native_worker_path()
    if args.engine == "rust":
        if exe is None or not video_stream.native_capable(exe):
            sys.exit("the native worker is not built (cargo build --release -p jarvis-video in native/)")
        video_stream.choose_engine = lambda synthetic=False, extra=(): ("rust", exe, "")
    else:
        video_stream.choose_engine = lambda synthetic=False, extra=(): ("python", None, "")
    names = list(video_stream.PROFILES)
    me = psutil.Process()
    samples, cycles, frames, errors = [], 0, 0, 0
    session = video_stream.VideoSession(args.monitor, names[0])
    session.next(key=True)
    started = time.monotonic()
    last_sample = -1e9
    end = started + args.minutes * 60 if args.minutes else None
    try:
        while True:
            now = time.monotonic()
            if now - last_sample >= args.sample:
                last_sample = now
                samples.append({"t": round(now - started, 1), "cycles": cycles,
                                "worker": measure(worker_tree(session)), "server": measure([me])})
            if (end and now >= end) or (args.cycles and cycles >= args.cycles):
                break
            session.set_profile(names[cycles % len(names)])
            cycles += 1
            try:
                header, _ = session.next(key=True)
                frames += header.get("type") == "frame"
                errors += header.get("type") == "error"
            except (EOFError, OSError, ValueError):
                errors += 1
                session.close()
                session = video_stream.VideoSession(args.monitor, names[cycles % len(names)])
            time.sleep(args.pause)
    finally:
        session.close()
    return samples, cycles, frames, errors, time.monotonic() - started


def report(args, samples, cycles, frames, errors, seconds):
    out = {"engine": args.engine, "cycles": cycles, "frames": frames, "errors": errors, "seconds": round(seconds, 1),
           "first": samples[0], "last": samples[-1], "slope_per_1000_changes": {}}
    xs = [s["cycles"] for s in samples]
    for side in ("worker", "server"):
        out["slope_per_1000_changes"][side] = {
            m: round(slope(xs, [s[side][m] for s in samples]) * 1000, 3) for m in METRICS}
    print(f"{args.engine}: {cycles} profile changes in {seconds:.0f}s, {frames} frames, {errors} errors, {len(samples)} samples")
    for side in ("worker", "server"):
        first, last, per = samples[0][side], samples[-1][side], out["slope_per_1000_changes"][side]
        print(f"  {side}: " + ", ".join(f"{m} {first[m]:.1f}->{last[m]:.1f} ({per[m]:+.2f}/1000)" for m in METRICS))
    if args.json:
        Path(args.json).write_text(json.dumps({**out, "samples": samples}, indent=1))
    return out


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--engine", choices=("rust", "python"), default="rust")
    parser.add_argument("--minutes", type=float, default=0)
    parser.add_argument("--cycles", type=int, default=0)
    parser.add_argument("--sample", type=float, default=10, help="seconds between samples")
    parser.add_argument("--pause", type=float, default=0.05, help="seconds between profile changes")
    parser.add_argument("--monitor", type=int, default=0)
    parser.add_argument("--json", default="")
    parser.add_argument("--lock-wait", type=float, default=5, help="minutes to wait for the benchmark lock (5 at most)")
    args = parser.parse_args()
    if not (args.minutes or args.cycles):
        parser.error("give --minutes or --cycles")
    if not take_lock(args.lock_wait):
        sys.exit("the benchmark lock is held by another measurement; try again later")
    try:
        report(args, *run(args))
    finally:
        release_lock()


if __name__ == "__main__":
    main()
