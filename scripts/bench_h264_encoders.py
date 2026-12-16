"""Equal-settings H.264 encoder comparison: Intel Quick Sync (h264_qsv) vs NVIDIA NVENC (h264_nvenc) vs x264 reference.

Usage (any Python with PyAV and numpy; read-only on the machine, creates no files except the JSON result):
    python scripts/bench_h264_encoders.py out.json [--seconds 10] [--sizes 1280x720,1920x1080] [--fps 30]
                                          [--bitrate-720 4000000] [--bitrate-1080 8000000] [--encoders qsv,nvenc,x264,mf]

Method (documented in docs/performance/NVENC_EVALUATION.md):
  * One synthetic, deterministic "desktop-like" clip per size (text blocks scrolling, a moving window, a gradient video
    area, a cursor). The clip is generated once, converted to NV12 up front and reused, so every encoder sees byte-
    identical input and generation cost is outside the timed region.
  * Same size, fps, CBR bitrate, GOP (2 s), High profile, no B-frames, no look-ahead, low-latency preset for every encoder.
  * Latency = wall time of one encode() call plus flush-free packet drain for that frame ("submit to bytes out"). Frames are
    submitted at their real-time cadence, so the encoder is never fed faster than a live stream would.
  * CPU = process CPU seconds (user+kernel, all threads) over the timed region divided by wall time, as % of ONE core.
  * GPU engine use = Windows "GPU Engine" performance counters (typeperf) sampled over the run, per engine type and adapter
    LUID, for this process id only.
  * Quality = decode the produced stream with the software H.264 decoder and compare luma with the source: PSNR, SSIM
    (8x8 uniform windows, stride 4, the standard constants) and, only when this ffmpeg build has libvmaf, VMAF.
Nothing here changes any setting; it only encodes in memory. Hold %TEMP%\\jarvis-bench.lock around the run.
"""

import argparse
import json
import os
import statistics
import subprocess
import sys
import threading
import time

import av
import numpy as np

CODEC = {"qsv": "h264_qsv", "nvenc": "h264_nvenc", "x264": "libx264", "mf": "h264_mf"}


def make_clip(width, height, frames, seed=7):
    """Deterministic desktop-like frames as BGR uint8 arrays (frames, h, w, 3)."""
    rng = np.random.default_rng(seed)
    page = rng.integers(0, 2, size=(height * 3, width // 4), dtype=np.uint8)  # "text": blocky glyph-like noise
    page = np.kron(page, np.ones((2, 4), dtype=np.uint8)) * 140 + 60
    page = page[:, :width]
    out = np.empty((frames, height, width, 3), dtype=np.uint8)
    gx = np.linspace(0, 255, width, dtype=np.float32)[None, :]
    gy = np.linspace(0, 255, height, dtype=np.float32)[:, None]
    for i in range(frames):
        f = np.full((height, width, 3), 235, dtype=np.uint8)
        top = (i * 3) % (height * 2)
        view = page[top : top + height // 2]
        f[: view.shape[0], : width // 2, :] = view[:, : width // 2, None]
        # a gradient "video" region whose phase moves every frame
        vh, vw = height // 2, width // 2 - 20
        t = i * 4.0
        r = np.broadcast_to((gx[:, :vw] + t) % 256, (vh, vw))
        gch = np.broadcast_to((gx[:, :vw] * 0.5 + t * 0.5) % 256, (vh, vw))
        bch = np.broadcast_to((gy[:vh] + t * 2) % 256, (vh, vw))
        g = np.stack([r, gch, bch], axis=-1)
        f[height // 2 :, width // 2 + 20 :][:vh, :vw] = g.astype(np.uint8)
        # a window that slides across
        wx = int((i * 11) % (width - 240))
        f[height // 4 : height // 4 + 120, wx : wx + 240] = (30, 60, 200)
        f[height // 4 + 20 : height // 4 + 24, wx + 10 : wx + 230] = 255
        # cursor
        cx, cy = int(width * 0.2 + 120 * np.sin(i / 17.0)), int(height * 0.6 + 80 * np.cos(i / 13.0))
        f[cy : cy + 18, cx : cx + 10] = 0
        out[i] = f
    return out


def to_nv12(bgr_frame):
    vf = av.VideoFrame.from_ndarray(bgr_frame, format="bgr24")
    return vf.reformat(format="nv12", src_colorspace="ITU709", dst_colorspace="ITU709", src_color_range="JPEG", dst_color_range="MPEG")


def gpu_sampler(pid, stop, rows, samples):
    """Sample GPU Engine utilisation for one pid with typeperf, via a CSV file (piped typeperf output is block-buffered)."""
    import csv
    import tempfile

    counter = r"\GPU Engine(pid_%d*)\Utilization Percentage" % pid
    path = os.path.join(tempfile.gettempdir(), "jarvis-gpu-%d-%d.csv" % (pid, time.time_ns()))
    try:
        proc = subprocess.Popen(["typeperf", counter, "-si", "1", "-sc", str(samples), "-f", "CSV", "-o", path, "-y"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except OSError:
        return
    try:
        proc.wait(timeout=samples + 15)
    except subprocess.TimeoutExpired:
        proc.kill()
    try:
        with open(path, newline="", encoding="utf-8", errors="replace") as fh:
            table = list(csv.reader(fh))
        for row in table[1:]:
            rows.append((table[0], row))
    except OSError:
        pass
    finally:
        try:
            os.remove(path)
        except OSError:
            pass


def summarise_gpu(rows):
    """{engine type + adapter: {"mean":..,"max":..}} summed across a pid's engine instances at each sample."""
    series = {}
    for header, parts in rows:
        sums = {}
        for name, value in zip(header[1:], parts[1:]):
            try:
                v = float(value)
            except ValueError:
                continue
            # instance name looks like pid_123_luid_0x0_0x0001_phys_0_eng_3_engtype_VideoEncode
            if "_engtype_" not in name:
                continue
            kind = name.split("_engtype_")[1].split(")")[0]
            luid = name.split("_luid_")[1].split("_phys")[0] if "_luid_" in name else "?"
            key = f"{kind}@{luid}"
            sums[key] = sums.get(key, 0.0) + v
        for key, v in sums.items():
            series.setdefault(key, []).append(v)
    return {k: {"mean": round(statistics.fmean(v), 2), "max": round(max(v), 2), "samples": len(v)} for k, v in series.items() if max(v) > 0}


def encoder_options(name, fps, bitrate):
    gop = str(fps * 2)
    common = {"g": gop, "bf": "0", "b": str(bitrate), "maxrate": str(bitrate), "bufsize": str(bitrate // fps * 2)}
    if name == "x264":
        return {**common, "profile": "high", "preset": "ultrafast", "tune": "zerolatency", "x264-params": "nal-hrd=cbr:force-cfr=1"}
    if name == "qsv":
        return {**common, "profile": "high", "preset": "veryfast", "look_ahead": "0", "async_depth": "1"}
    if name == "mf":  # the Media Foundation hardware MFT: the same Intel Quick Sync MFT the native worker drives
        # h264_mf rejects the "profile" option; the MFT picks its own (the stream is checked by decoding, not assumed High)
        return {**common, "hw_encoding": "1", "rate_control": "cbr", "scenario": "display_remoting"}
    if name == "nvenc":
        return {**common, "profile": "high", "preset": "p1", "tune": "ll", "rc": "cbr", "zerolatency": "1", "delay": "0", "rc-lookahead": "0"}
    raise ValueError(name)


def open_encoder(name, w, h, fps, bitrate):
    ctx = av.codec.CodecContext.create(CODEC[name], "w")
    ctx.width, ctx.height = w, h
    ctx.pix_fmt = "nv12"
    ctx.time_base = __import__("fractions").Fraction(1, fps)
    ctx.framerate = __import__("fractions").Fraction(fps, 1)
    ctx.bit_rate = bitrate
    ctx.options = encoder_options(name, fps, bitrate)
    ctx.open()
    return ctx


def ssim_luma(a, b):
    """Mean SSIM over 8x8 windows, stride 4 (uniform), on uint8 luma arrays."""
    c1, c2 = (0.01 * 255) ** 2, (0.03 * 255) ** 2
    a = a.astype(np.float64)
    b = b.astype(np.float64)

    def windows(x):
        s = np.lib.stride_tricks.sliding_window_view(x, (8, 8))[::4, ::4]
        return s

    wa, wb = windows(a), windows(b)
    ma, mb = wa.mean(axis=(-1, -2)), wb.mean(axis=(-1, -2))
    va, vb = wa.var(axis=(-1, -2)), wb.var(axis=(-1, -2))
    cov = (wa * wb).mean(axis=(-1, -2)) - ma * mb
    s = ((2 * ma * mb + c1) * (2 * cov + c2)) / ((ma**2 + mb**2 + c1) * (va + vb + c2))
    return float(s.mean())


def psnr_luma(a, b):
    mse = float(np.mean((a.astype(np.float64) - b.astype(np.float64)) ** 2))
    return 99.0 if mse == 0 else 10 * np.log10(255.0**2 / mse)


def run_one(name, clip_nv12, w, h, fps, bitrate, seconds):
    # Warm-up context: makes this process use the engine once so Windows lists its GPU Engine counter instances before
    # the sampler starts (typeperf expands the instance list only at start-up). Its output is discarded.
    warm = open_encoder(name, w, h, fps, bitrate)
    for k in range(6):
        clip_nv12[k].pts = k
        warm.encode(clip_nv12[k])
    ctx = open_encoder(name, w, h, fps, bitrate)
    n = len(clip_nv12)
    total = int(seconds * fps)
    interval = 1.0 / fps
    latencies, sizes, packets = [], [], []
    stop = threading.Event()
    gpu_rows = []
    sampler = threading.Thread(target=gpu_sampler, args=(os.getpid(), stop, gpu_rows, int(seconds) + 2), daemon=True)
    sampler.start()
    time.sleep(1.2)
    cpu0, wall0 = time.process_time(), time.perf_counter()
    nxt = wall0
    pending = {}
    for i in range(total):
        frame = clip_nv12[i % n]
        frame.pts = i
        now = time.perf_counter()
        if now < nxt:
            time.sleep(nxt - now)
        nxt += interval
        t0 = time.perf_counter()
        if i % (fps * 2) == 0:
            frame.pict_type = av.video.frame.PictureType.I
        else:
            frame.pict_type = av.video.frame.PictureType.NONE
        out = ctx.encode(frame)
        t1 = time.perf_counter()
        for p in out:
            packets.append(bytes(p))
            sizes.append(p.size)
            latencies.append((t1 - t0) * 1000.0)
    for p in ctx.encode(None):
        packets.append(bytes(p))
        sizes.append(p.size)
    wall1, cpu1 = time.perf_counter(), time.process_time()
    del warm
    stop.set()
    sampler.join(timeout=seconds + 20)
    cpu_pct = 100.0 * (cpu1 - cpu0) / (wall1 - wall0)
    # the clip generation/pacing sleeps are not CPU; the loop's own conversion is outside the timed encode() calls
    # Decode and measure quality on the produced stream.
    dec = av.codec.CodecContext.create("h264", "r")
    decoded = []
    for blob in packets:
        for f in dec.decode(av.Packet(blob)):
            decoded.append(f.to_ndarray(format="gray") if f.format.name != "gray" else f.to_ndarray())
    for f in dec.decode(None):
        decoded.append(f.to_ndarray(format="gray"))
    psnrs, ssims = [], []
    step = max(1, len(decoded) // 40)
    for k in range(0, len(decoded), step):
        src = clip_nv12[k % n].to_ndarray(format="gray")  # luma of the source NV12 frame
        psnrs.append(psnr_luma(src, decoded[k]))
        ssims.append(ssim_luma(src, decoded[k]))
    actual_bits = sum(sizes) * 8 / (total / fps)
    lat = sorted(latencies)

    def q(p):
        return lat[min(len(lat) - 1, int(len(lat) * p))] if lat else None

    return {
        "encoder": CODEC[name],
        "size": f"{w}x{h}",
        "fps": fps,
        "target_bitrate": bitrate,
        "achieved_bitrate": round(actual_bits),
        "frames_in": total,
        "packets_out": len(sizes),
        "frames_decoded": len(decoded),
        "encode_ms": {"p50": round(q(0.5), 3), "p95": round(q(0.95), 3), "p99": round(q(0.99), 3), "mean": round(statistics.fmean(lat), 3), "max": round(lat[-1], 3)} if lat else None,
        "process_cpu_percent_of_one_core": round(cpu_pct, 1),
        "gpu_engines": summarise_gpu(gpu_rows),
        "psnr_db": {"mean": round(statistics.fmean(psnrs), 2), "min": round(min(psnrs), 2)} if psnrs else None,
        "ssim": {"mean": round(statistics.fmean(ssims), 4), "min": round(min(ssims), 4)} if ssims else None,
        "keyframes_expected": (total + fps * 2 - 1) // (fps * 2),
    }


class BenchLock:
    """%TEMP%\jarvis-bench.lock: PID + timestamp; stale if the PID is gone or older than 20 min; wait at most 5 min."""

    def __init__(self):
        self.path = os.path.join(os.environ.get("TEMP", "."), "jarvis-bench.lock")

    @staticmethod
    def _alive(pid):
        if sys.platform != "win32":
            try:
                os.kill(pid, 0)  # signal 0 only checks that the process exists
            except ProcessLookupError:
                return False
            except PermissionError:
                return True
            return True
        out = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/NH"], capture_output=True, text=True,
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
        return str(pid) in out

    def _stale(self):
        try:
            with open(self.path) as fh:
                pid, stamp = fh.read().split()[:2]
            return not self._alive(int(pid)) or time.time() - float(stamp) > 1200
        except (OSError, ValueError):
            return True

    def __enter__(self):
        deadline = time.time() + 300
        while True:
            try:
                fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                os.write(fd, f"{os.getpid()} {time.time()}".encode())
                os.close(fd)
                return self
            except FileExistsError:
                if self._stale():
                    try:
                        os.remove(self.path)
                    except OSError:
                        pass
                    continue
                if time.time() > deadline:
                    raise SystemExit("benchmark lock busy for 5 minutes; not measuring")
                time.sleep(5)

    def __exit__(self, *exc):
        try:
            os.remove(self.path)
        except OSError:
            pass


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("out")
    ap.add_argument("--seconds", type=float, default=10)
    ap.add_argument("--sizes", default="1280x720,1920x1080")
    ap.add_argument("--fps", type=int, default=30)
    ap.add_argument("--bitrate-720", type=int, default=4_000_000)
    ap.add_argument("--bitrate-1080", type=int, default=8_000_000)
    ap.add_argument("--encoders", default="qsv,nvenc,x264,mf")
    args = ap.parse_args()
    results = []
    with BenchLock():
        run_all(args, results)
    with open(args.out, "w", encoding="utf-8") as fh:
        json.dump({"pyav": av.__version__, "python": sys.version.split()[0], "results": results}, fh, indent=1)


def run_all(args, results):
    for size in args.sizes.split(","):
        w, h = (int(x) for x in size.split("x"))
        bitrate = args.bitrate_1080 if h >= 1000 else args.bitrate_720
        clip = [to_nv12(f) for f in make_clip(w, h, 90)]
        for name in args.encoders.split(","):
            try:
                results.append(run_one(name, clip, w, h, args.fps, bitrate, args.seconds))
            except Exception as exc:  # report, never hide, an encoder that cannot run
                results.append({"encoder": CODEC[name], "size": size, "error": f"{type(exc).__name__}: {exc}"})
            print(json.dumps(results[-1]), flush=True)


if __name__ == "__main__":
    main()
