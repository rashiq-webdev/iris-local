"""Where does the Jarvis server spend CPU when idle, and when a desktop or a phone is connected?

    <venv python> scripts/perf_idle_sampler.py [--seconds 45] [--port 18765] [--out FILE]

Runs the server's own background loops and web app in THIS process on a spare port, with a temporary data folder
(LOCALAPPDATA is pointed at it before anything is imported, so the owner's settings, tokens and history are never read or
written; nothing is attached to the owner's running server). The emergency hotkey, LiveKit and displays are not touched.

Three phases, each sampled the same way:
  idle            nothing connected (the server's loops only)
  desktop         one desktop client on the real /api/v1/events WebSocket, as Jarvis Desktop holds it open
  desktop+phone   the same, plus a phone's polling: GET /api/v1/status every 3 s and /api/v1/tasks every 10 s

Sampling: every 50 ms it reads each thread's CPU time (psutil) and, for every thread that used CPU in that tick, records
the functions on its stack. The output is, per phase: process CPU as a share of one core, CPU seconds by thread name, and
the functions most often on the stack of a thread that was actually running (inclusive, so a loop and the call inside it
both show). A thread that is waiting uses no CPU and is not counted. The sampler's own cost is excluded from the
attribution but is part of the process CPU figure (shown separately as "sampler_cpu_s").
Results are written to --out (default: native/benchmarks/idle_sampler_clients.json).
"""
import argparse
import asyncio
import collections
import json
import os
import sys
import tempfile
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TEMP = tempfile.mkdtemp(prefix="jarvis-idle-")
os.makedirs(os.path.join(TEMP, "OpenJarvisLocal"), exist_ok=True)
os.environ["LOCALAPPDATA"] = TEMP  # before any jarvis import: state.ROOT is read at import time
sys.path.insert(0, str(ROOT))

import psutil  # noqa: E402

TICK = 0.05


def start_server(port):
    import uvicorn

    import jarvis_push
    import voice_call_server as srv

    srv.settings()
    srv.ensure_local_token()
    jarvis_push.public_key()
    for target, name in ((srv.metrics_loop, "jarvis-metrics"), (srv.codex_loop, "jarvis-codex"),
                         (srv.claude_retry_loop, "jarvis-claude-retry"), (srv.gpu_loop, "jarvis-gpu"),
                         (jarvis_push.Watcher().run_forever, "jarvis-push-watch")):
        threading.Thread(target=target, daemon=True, name=name).start()
    server = uvicorn.Server(uvicorn.Config(srv.build_app(manage_displays=False), host="127.0.0.1", port=port,
                                           log_level="error", log_config=None, proxy_headers=False, server_header=False))
    threading.Thread(target=server.run, daemon=True, name="uvicorn-main").start()
    return srv


def http(port, path, body=None, bearer=None):
    import urllib.request

    headers = {"Content-Type": "application/json", **({"Authorization": "Bearer " + bearer} if bearer else {})}
    request = urllib.request.Request(f"http://127.0.0.1:{port}/api/v1{path}", method="POST" if body is not None else "GET",
                                     data=json.dumps(body).encode() if body is not None else None, headers=headers)
    with urllib.request.urlopen(request, timeout=30) as reply:
        return json.loads(reply.read() or b"{}")


def sign_in(port):
    token = Path(TEMP, "OpenJarvisLocal", "local-hud-token").read_text(encoding="utf-8").strip()
    return http(port, "/session", {"token": token})["session"]


class Clients:
    """A desktop's events socket and a phone's polling, running on their own threads until stopped."""

    def __init__(self, port, session):
        self.port, self.session, self.stop = port, session, threading.Event()
        self.threads, self.messages, self.errors = [], 0, []

    def desktop(self):
        import websockets

        async def run():
            async with websockets.connect(f"ws://127.0.0.1:{self.port}/api/v1/events") as socket:
                await socket.send(json.dumps({"session": self.session}))
                while not self.stop.is_set():
                    try:
                        await asyncio.wait_for(socket.recv(), timeout=0.5)
                        self.messages += 1
                    except asyncio.TimeoutError:
                        pass

        try:
            asyncio.run(run())
        except Exception as error:  # noqa: BLE001 - reported, the phase is then not a desktop phase
            self.errors.append(f"desktop: {error!r}"[:200])

    def phone(self):
        last_tasks = 0.0
        while not self.stop.is_set():
            try:
                http(self.port, "/status", None, self.session)
                if time.monotonic() - last_tasks >= 10:
                    http(self.port, "/tasks", None, self.session)
                    last_tasks = time.monotonic()
            except Exception as error:  # noqa: BLE001
                self.errors.append(f"phone: {error!r}"[:200])
            self.stop.wait(3)

    def start(self, which):
        for name in which:
            thread = threading.Thread(target=getattr(self, name), daemon=True, name=f"client-{name}")
            thread.start()
            self.threads.append(thread)


def short(code):
    path = code.co_filename.replace(str(ROOT), "").replace("\\", "/")
    return f"{path.split('site-packages/')[-1].split('/Lib/')[-1]}:{code.co_name}"


def sample(label, seconds):
    process = psutil.Process()
    me = threading.get_ident()
    last = {t.id: t.user_time + t.system_time for t in process.threads()}
    first = dict(last)
    cpu_start = sum(process.cpu_times()[:2])
    sampler_start = time.thread_time()
    active_ticks = collections.Counter()   # function -> ticks it was on the stack of a running thread
    top_ticks = collections.Counter()      # function -> ticks it was the innermost frame of a running thread
    running = 0
    started = time.perf_counter()
    while time.perf_counter() - started < seconds:
        time.sleep(TICK)
        now = {t.id: t.user_time + t.system_time for t in process.threads()}
        busy = {tid for tid, total in now.items() if total - last.get(tid, total) > 0.0004}
        last = now
        if not busy:
            continue
        by_native = {t.native_id: t.ident for t in threading.enumerate() if t.native_id}
        frames = sys._current_frames()
        for tid in busy:
            ident = by_native.get(tid)
            frame = frames.get(ident)
            if frame is None or ident == me:
                continue
            running += 1
            top_ticks[short(frame.f_code)] += 1
            seen = set()
            while frame is not None:
                name = short(frame.f_code)
                if name not in seen and "/Lib/threading.py" not in name and "asyncio/" not in name:
                    seen.add(name)
                frame = frame.f_back
            active_ticks.update(seen)
    wall = time.perf_counter() - started
    sampler_cpu = time.thread_time() - sampler_start
    final = {t.id: t.user_time + t.system_time for t in process.threads()}
    names = {t.native_id: t.name for t in threading.enumerate() if t.native_id}
    by_name = collections.Counter()
    for tid, total in final.items():
        by_name[names.get(tid, "worker/other")] += total - first.get(tid, total)
    cpu = sum(process.cpu_times()[:2]) - cpu_start
    share = lambda counter, n: [{"function": f, "share_of_running_samples": round(c / max(running, 1), 3)}  # noqa: E731
                                for f, c in counter.most_common(n)]
    return {"phase": label, "seconds": round(wall, 1), "process_cpu_percent_of_one_core": round(cpu / wall * 100, 2),
            "sampler_cpu_s": round(sampler_cpu, 2),
            "cpu_percent_without_sampler": round((cpu - sampler_cpu) / wall * 100, 2),
            "cpu_seconds_by_thread": {n: round(v, 3) for n, v in by_name.most_common(10) if v > 0.001},
            "running_samples": running, "on_stack_while_running": share(active_ticks, 14),
            "innermost_while_running": share(top_ticks, 8)}


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--seconds", type=float, default=45)
    parser.add_argument("--port", type=int, default=18765)
    parser.add_argument("--out", default=str(ROOT / "native" / "benchmarks" / "idle_sampler_clients.json"))
    args = parser.parse_args()
    start_server(args.port)
    time.sleep(8)  # start-up work (imports, first reads) is not idle
    session = sign_in(args.port)
    clients = Clients(args.port, session)
    phases = [sample("idle", args.seconds)]
    clients.start(["desktop"])
    time.sleep(6)  # the first snapshot and the metrics loop warming up are not steady state
    phases.append(sample("desktop", args.seconds))
    phases[-1]["events_received"] = clients.messages
    clients.start(["phone"])
    time.sleep(4)
    phases.append(sample("desktop+phone", args.seconds))
    clients.stop.set()
    result = {"when": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "phases": phases, "client_errors": clients.errors,
              "note": "isolated in-process copy of this checkout, temp data folder"}
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result, indent=1), encoding="utf-8")
    for phase in phases:
        print(f"{phase['phase']:14} {phase['process_cpu_percent_of_one_core']:6.2f}% of a core "
              f"({phase['cpu_percent_without_sampler']:.2f}% without the sampler)")
    print("client errors:", clients.errors or "none")


if __name__ == "__main__":
    main()
