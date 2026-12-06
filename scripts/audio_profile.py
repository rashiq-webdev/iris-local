"""Repeatable profile of Jarvis's audio workers (PC sound, PC microphone, Talk through PC), Python or native.

    python scripts/audio_profile.py loopback [--seconds 15] [--engine python|rust] [--json out.json]
    python scripts/audio_profile.py mic      [--seconds 12] [--engine python|rust]
    python scripts/audio_profile.py speak    [--seconds 15]

What it measures, with the same pull protocol the server uses (hello record, then one "N" byte per packet):
  - worker CPU (percent of ONE core, whole process tree) and working set / private bytes while serving 50 packets/s;
  - delivered packets per second, empty (silence) records, packet size distribution, per-request response time (p50/p95/max);
  - loopback: onset latency (play call -> first packet with energy) over several trials, tone fidelity after decoding (level, SNR),
    mid-stream dropouts;
  - mic: packets and RMS only (nothing is kept: audio is encoded, measured and discarded; the worker's own on-screen notice shows);
  - speak: CPU of the speak worker while it plays a very quiet tone, and what its output looks like in a render loopback capture
    (start-up latency, dropouts = underruns).

Safety: the only sound ever played is a -40 dBFS sine (about 1% of full scale), a few seconds at a time. Run under the benchmark
lock (%TEMP%\\jarvis-bench.lock) because other jobs measure on this PC. Throwaway buffers only; nothing is written to disk but the
optional JSON result.
"""
import argparse
import contextlib
import json
import math
import os
import statistics
import struct
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import numpy as np  # noqa: E402
import psutil  # noqa: E402

from jarvis_core import audio_stream  # noqa: E402

RATE = 48000
AMPLITUDE = 0.01  # -40 dBFS
TONE_HZ = 440.0
LOCK = Path(tempfile.gettempdir()) / "jarvis-bench.lock"
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


@contextlib.contextmanager
def bench_lock(wait_seconds=300, stale_seconds=1200):
    """Lock file holds 'pid timestamp'. Stale (deletable) if the pid is not running or it is older than 20 minutes."""
    deadline = time.time() + wait_seconds
    while True:
        try:
            fd = os.open(LOCK, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            os.write(fd, f"{os.getpid()} {int(time.time())}".encode())
            os.close(fd)
            break
        except FileExistsError:
            try:
                parts = LOCK.read_text().split()
                owner, stamp = int(parts[0]), float(parts[1]) if len(parts) > 1 else LOCK.stat().st_mtime
                if not psutil.pid_exists(owner) or time.time() - stamp > stale_seconds:
                    LOCK.unlink(missing_ok=True)
                    continue
            except FileNotFoundError:
                continue
            except (OSError, ValueError, IndexError):
                pass
            if time.time() > deadline:
                raise SystemExit("could not get the benchmark lock within 5 minutes")
            time.sleep(3)
    try:
        yield
    finally:
        LOCK.unlink(missing_ok=True)


def tone_wav(seconds=1.0):
    import io
    import wave

    t = np.arange(int(RATE * seconds)) / RATE
    mono = (np.sin(2 * math.pi * TONE_HZ * t) * AMPLITUDE * 32767).astype("<i2")
    stereo = np.repeat(mono[:, None], 2, axis=1)
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as out:
        out.setnchannels(2)
        out.setsampwidth(2)
        out.setframerate(RATE)
        out.writeframes(stereo.tobytes())
    return buffer.getvalue()


class Tone:
    """A looping very quiet tone on the default output (winsound plays a throwaway temp file, deleted on stop/exit)."""

    def __init__(self):
        import winsound

        self.winsound = winsound
        handle, name = tempfile.mkstemp(suffix=".wav", prefix="jarvis-tone-")
        with os.fdopen(handle, "wb") as out:
            out.write(tone_wav())
        self.path = name

    def start(self):
        self.winsound.PlaySound(self.path, self.winsound.SND_FILENAME | self.winsound.SND_ASYNC | self.winsound.SND_LOOP)

    def stop(self):
        self.winsound.PlaySound(None, self.winsound.SND_PURGE)

    def cleanup(self):
        self.stop()
        with contextlib.suppress(OSError):
            os.unlink(self.path)


class Sampler(threading.Thread):
    """CPU of a process tree: cumulative CPU seconds recorded twice a second (cheap `cpu_times` only, so the sampler does not
    stall the pull loop it observes). Memory, thread and handle counts are taken by `snap()`, which the profile calls outside
    the timed window. `result(t0, t1)` reports CPU over exactly the window the profile cares about (the steady phase)."""

    def __init__(self, pid):
        super().__init__(daemon=True)
        self.pid, self.stop_flag = pid, threading.Event()
        self.timeline = []  # (perf_counter, cumulative cpu seconds of the tree)
        self.rss = self.private = 0
        self.threads = self.handles = 0

    def tree(self):
        try:
            root = psutil.Process(self.pid)
            return [root, *root.children(recursive=True)]
        except psutil.NoSuchProcess:
            return []

    @staticmethod
    def times(procs):
        total = 0.0
        for proc in procs:
            try:
                cpu = proc.cpu_times()
                total += cpu.user + cpu.system
            except psutil.Error:
                pass
        return total

    def run(self):
        procs = self.tree()  # the tree is fixed after start-up: the interpreter shim and its child, or the exe
        while True:
            self.timeline.append((time.perf_counter(), self.times(procs)))
            if self.stop_flag.wait(0.5):
                return

    def snap(self):
        """Memory (peak so far), threads and handles of the tree right now."""
        rss = private = threads = handles = 0
        for proc in self.tree():
            try:
                info = proc.memory_full_info()
                rss += info.rss
                private += getattr(info, "private", getattr(info, "uss", 0))
                threads += proc.num_threads()
                handles += proc.num_handles()
            except psutil.Error:
                pass
        self.rss, self.private = max(self.rss, rss), max(self.private, private)
        self.threads, self.handles = threads, handles

    def result(self, t0=None, t1=None):
        self.stop_flag.set()
        self.join(timeout=2)
        points = [(t, c) for t, c in self.timeline if (t0 is None or t >= t0) and (t1 is None or t <= t1)]
        samples = [100.0 * (c1 - c0) / (t1_ - t0_) for (t0_, c0), (t1_, c1) in zip(points, points[1:]) if t1_ > t0_ and c1 >= c0]
        samples = samples or [0.0]
        whole = 100.0 * (points[-1][1] - points[0][1]) / (points[-1][0] - points[0][0]) if len(points) > 1 else 0.0
        ordered = sorted(samples)
        return {"cpu_percent_of_one_core": {"mean": round(whole, 2), "p95": round(ordered[min(len(ordered) - 1, int(len(ordered) * 0.95))], 2),
                                              "max": round(max(samples), 2), "samples": len(samples), "window_seconds": round(points[-1][0] - points[0][0], 1) if len(points) > 1 else 0},
                "working_set_mb_peak": round(self.rss / 1e6, 1), "private_mb_peak": round(self.private / 1e6, 1),
                "threads": self.threads, "handles": self.handles}


class Worker:
    """A worker speaking the pull protocol, python (module) or native (exe)."""

    def __init__(self, argv, stdin=subprocess.PIPE):
        self.proc = subprocess.Popen(argv, cwd=ROOT, stdin=stdin, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                     creationflags=NO_WINDOW)

    def hello(self):
        return json.loads(audio_stream.read_record(self.proc.stdout))

    def next(self):
        self.proc.stdin.write(b"N")
        self.proc.stdin.flush()
        return audio_stream.read_record(self.proc.stdout)

    def close(self):
        try:
            self.proc.stdin.close()
        except OSError:
            pass
        try:
            self.proc.wait(timeout=1.0)
        except subprocess.TimeoutExpired:
            for child in reversed(psutil.Process(self.proc.pid).children(recursive=True)):
                with contextlib.suppress(psutil.Error):
                    child.kill()
            self.proc.kill()
        with contextlib.suppress(OSError):
            self.proc.stdout.close()


def argv_for(kind, engine, exe):
    if engine == "rust":
        # The profiler plays the supervisor: the worker ends with this process (and the microphone needs a parent at all).
        return [str(exe), "worker", "loopback" if kind == "loopback" else "mic", "--parent-pid", str(os.getpid())]
    python = audio_stream.console_python()
    if kind == "mic" and os.environ.get("JARVIS_PROFILE_NO_AEC"):
        # Attribution run only: the real mic worker with echo cancellation switched off in this process (not a product mode).
        code = ("import sys;from jarvis_core import echo_cancel, mic_worker;echo_cancel.available=lambda:False;"
                "sys.exit(mic_worker.main('Profiler'))")
        return [python, "-c", code]
    return [python, "-m", "jarvis_core.audio_worker"] if kind == "loopback" else [python, "-m", "jarvis_core.mic_worker", "Profiler"]


def decoder():
    import av

    ctx = av.CodecContext.create("libopus", "r")
    ctx.sample_rate, ctx.layout = RATE, "stereo"
    return av, ctx


def decode_packet(av, ctx, packet):
    pcm = []
    for frame in ctx.decode(av.Packet(packet)):
        samples = frame.to_ndarray()
        planar = frame.format.is_planar
        arr = samples.astype("float32") / 32768.0
        mono = arr.mean(axis=0) if planar else arr.reshape(-1, 2).mean(axis=1)
        pcm.append(mono)
    return np.concatenate(pcm) if pcm else np.zeros(0, dtype="float32")


def percentile(values, q):
    values = sorted(values)
    return values[min(len(values) - 1, int(len(values) * q))] if values else 0.0


def pull(worker, seconds, on_packet=None):
    """The server's loop (jarvis_server/audio.py): ask for one packet, wait, hand it over, ask again. The worker discards
    packets produced while nobody is waiting, so the consumer must stay cheap: packets are only stored (and decoded afterwards)."""
    responses, stamps, sizes, empty, seqs, packets = [], [], [], 0, [], []
    end = time.perf_counter() + seconds
    while time.perf_counter() < end:
        t0 = time.perf_counter()
        packet = worker.next()
        t1 = time.perf_counter()
        if not packet:
            empty += 1
            continue
        responses.append((t1 - t0) * 1000)
        seq, = audio_stream.SEQ.unpack_from(packet)
        seqs.append(seq)
        stamps.append(t1)
        sizes.append(len(packet) - audio_stream.SEQ.size)
        packets.append((t1, packet[audio_stream.SEQ.size:]))
        if on_packet:
            on_packet(packets[-1][1], t1)
    gaps = [b - a for a, b in zip(seqs, seqs[1:])]
    intervals = [(b - a) * 1000 for a, b in zip(stamps, stamps[1:])]
    stats = {"packets": len(seqs), "empty_records": empty, "packets_per_second": round(len(seqs) / seconds, 2),
             "worker_discarded_packets": sum(g - 1 for g in gaps if g > 1),
             "packet_bytes": {"mean": round(statistics.fmean(sizes), 1) if sizes else 0, "max": max(sizes or [0])},
             "response_ms": {"p50": round(percentile(responses, 0.5), 2), "p95": round(percentile(responses, 0.95), 2), "max": round(max(responses or [0]), 2)},
             "interval_ms": {"p50": round(percentile(intervals, 0.5), 2), "p95": round(percentile(intervals, 0.95), 2), "max": round(max(intervals or [0]), 2)}}
    return stats, packets


def tone_quality(signal):
    """Level, frequency and SNR of the decoded tone (first 0.3 s skipped), plus mid-stream dropouts (20 ms blocks with no energy)."""
    if len(signal) < RATE:
        return {"error": "too little audio"}
    body = signal[int(RATE * 0.3):]
    window = np.hanning(len(body))
    spectrum = np.abs(np.fft.rfft(body * window)) ** 2
    freqs = np.fft.rfftfreq(len(body), 1 / RATE)
    peak = int(np.argmax(spectrum))
    band = (freqs > TONE_HZ - 30) & (freqs < TONE_HZ + 30)
    tone_power = spectrum[band].sum()
    noise_power = max(spectrum[(freqs > 50) & ~band].sum(), 1e-20)
    blocks = body[: len(body) // 960 * 960].reshape(-1, 960)
    rms = np.sqrt((blocks ** 2).mean(axis=1))
    return {"peak_hz": round(float(freqs[peak]), 1), "rms_dbfs": round(20 * math.log10(max(float(np.sqrt((body ** 2).mean())), 1e-9)), 1),
            "snr_db": round(10 * math.log10(tone_power / noise_power), 1),
            "dropout_blocks_20ms": int((rms < AMPLITUDE / math.sqrt(2) * 0.1).sum()), "blocks": int(len(rms))}


def profile_loopback(args, exe):
    tone, av_ctx = Tone(), decoder()
    av, ctx = av_ctx
    worker = Worker(argv_for("loopback", args.engine, exe))
    sampler = None
    try:
        hello = worker.hello()
        if "error" in hello:
            return {"error": hello["error"]}
        sampler = Sampler(worker.proc.pid)
        sampler.start()
        # Idle: nothing playing (the worker answers "silence" records)
        idle, _ = pull(worker, 3.0)
        # Onset latency, 6 trials
        latencies = []
        for _ in range(6):
            tone.stop()
            time.sleep(0.8)
            ctx_trial = decoder()[1]
            t0 = time.perf_counter()
            tone.start()
            _, trial = pull(worker, 1.5)
            for t, packet in trial:  # decoded after the pull so the consumer stays as cheap as the server's
                pcm = decode_packet(av, ctx_trial, packet)
                if len(pcm) and float(np.sqrt((pcm ** 2).mean())) > AMPLITUDE / math.sqrt(2) * 0.5:
                    latencies.append((t - t0) * 1000)
                    break
        tone.stop()
        time.sleep(0.5)
        # Steady state with tone
        tone.start()
        time.sleep(0.4)
        ctx_steady = decoder()[1]
        sampler.snap()
        t_start = time.perf_counter()
        steady, steady_packets = pull(worker, args.seconds)
        t_end = time.perf_counter()
        sampler.snap()
        tone.stop()
        decoded = [decode_packet(av, ctx_steady, packet) for _, packet in steady_packets]
        result = {"hello": {k: hello[k] for k in ("codec", "sampleRate", "numberOfChannels", "samples") if k in hello},
                  "idle_packets_per_second": idle["packets_per_second"], "idle_empty_records": idle["empty_records"],
                  "onset_latency_ms": {"trials": [round(x, 1) for x in latencies], "median": round(statistics.median(latencies), 1) if latencies else None},
                  "steady": steady, "quality": tone_quality(np.concatenate(decoded)) if decoded else {"error": "no audio"}}
        result.update(sampler.result(t_start, t_end))
        return result
    finally:
        tone.cleanup()
        if sampler:
            sampler.stop_flag.set()
        worker.close()


def profile_mic(args, exe):
    av, ctx = decoder()
    worker = Worker(argv_for("mic", args.engine, exe))
    try:
        hello = worker.hello()  # the Python mic worker shows its own notice before it answers
        if "error" in hello:
            return {"error": hello["error"]}
        sampler = Sampler(worker.proc.pid)
        sampler.start()
        sampler.snap()
        t_start = time.perf_counter()
        stats, mic_packets = pull(worker, args.seconds)
        t_end = time.perf_counter()
        sampler.snap()
        levels = []
        for _, packet in mic_packets:
            pcm = decode_packet(av, ctx, packet)
            if len(pcm):
                levels.append(float(np.sqrt((pcm ** 2).mean())))  # measured and discarded
        result = {"hello": {k: hello[k] for k in ("codec", "sampleRate", "numberOfChannels", "samples") if k in hello}, "steady": stats,
                  "room_rms_dbfs_median": round(20 * math.log10(max(statistics.median(levels), 1e-9)), 1) if levels else None}
        result.update(sampler.result(t_start, t_end))
        return result
    except (EOFError, OSError, ValueError) as error:
        return {"error": f"mic worker ended: {type(error).__name__}"}
    finally:
        worker.close()


def profile_speak(args, exe):
    """Feed the speak worker real-time quiet-tone Opus packets; observe what it plays through a render loopback capture."""
    import av

    encoder = av.CodecContext.create("libopus", "w")
    encoder.sample_rate, encoder.layout, encoder.format = RATE, "mono", "s16"
    encoder.time_base = __import__("fractions").Fraction(1, RATE)
    encoder.bit_rate = 32000
    encoder.options = {"frame_duration": "20", "application": "voip"}
    encoder.open()
    speak = Worker([audio_stream.console_python(), "-m", "jarvis_core.speak_worker", "Profiler"])
    loop = Worker(argv_for("loopback", "python", exe))
    stop = threading.Event()
    sampler = Sampler(speak.proc.pid)
    result = {}
    try:
        hello = loop.hello()
        if "error" in hello:
            return {"error": hello["error"]}
        loop_ctx = decoder()[1]
        captured, first_energy, wrote_first = [], {}, {}
        # let the speak worker's notice appear and verify itself (it needs about a second)
        time.sleep(3.0)
        if speak.proc.poll() is not None:
            return {"error": f"speak worker exited with {speak.proc.returncode} (notice or audio output unavailable)"}
        sampler.start()

        def feed():
            seq, pts, next_at = 0, 0, time.perf_counter()
            t = np.arange(10 ** 7) / RATE
            while not stop.is_set():
                block = (np.sin(2 * math.pi * TONE_HZ * (t[pts:pts + 960])) * AMPLITUDE * 32767).astype("<i2")
                import av as _av
                frame = _av.AudioFrame.from_ndarray(block.reshape(1, -1), format="s16", layout="mono")
                frame.sample_rate, frame.pts = RATE, pts
                for packet in encoder.encode(frame):
                    wrote_first.setdefault("t", time.perf_counter())
                    try:
                        audio_stream.write_record(speak.proc.stdin, bytes(packet))
                    except (OSError, ValueError):
                        return
                pts += 960
                next_at += 0.02
                time.sleep(max(0, next_at - time.perf_counter()))
                if pts > 5 * 10 ** 6:
                    return

        feeder = threading.Thread(target=feed, daemon=True)
        feeder.start()

        sampler.snap()
        t_start = time.perf_counter()
        stats, loop_packets = pull(loop, args.seconds)
        t_end = time.perf_counter()
        sampler.snap()
        stop.set()
        for t, packet in loop_packets:
            pcm = decode_packet(av, loop_ctx, packet)
            captured.append(pcm)
            if "t" not in first_energy and len(pcm) and float(np.sqrt((pcm ** 2).mean())) > AMPLITUDE / math.sqrt(2) * 0.5:
                first_energy["t"] = t
        signal = np.concatenate(captured) if captured else np.zeros(0, dtype="float32")
        result = {"loopback_view": stats, "quality": tone_quality(signal) if len(signal) > RATE else {"error": "too little audio"},
                  "startup_latency_ms": round((first_energy["t"] - wrote_first["t"]) * 1000, 1) if "t" in first_energy and "t" in wrote_first else None}
        result.update(sampler.result(t_start, t_end))
        return result
    finally:
        stop.set()
        speak.close()
        loop.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("kind", choices=("loopback", "mic", "speak"))
    parser.add_argument("--seconds", type=float, default=15)
    parser.add_argument("--engine", choices=("python", "rust"), default="python")
    parser.add_argument("--exe", default=str(ROOT / "native" / "target" / "release" / "jarvis-audio.exe"))
    parser.add_argument("--json")
    parser.add_argument("--no-lock", action="store_true")
    args = parser.parse_args()
    run = {"loopback": profile_loopback, "mic": profile_mic, "speak": profile_speak}[args.kind]
    with (contextlib.nullcontext() if args.no_lock else bench_lock()):
        result = run(args, Path(args.exe))
    result = {"kind": args.kind, "engine": args.engine, "seconds": args.seconds, "time": time.strftime("%Y-%m-%d %H:%M:%S"), **result}
    text = json.dumps(result, indent=2)
    print(text)
    if args.json:
        Path(args.json).parent.mkdir(parents=True, exist_ok=True)
        Path(args.json).write_text(text, encoding="utf-8")


if __name__ == "__main__":
    main()
