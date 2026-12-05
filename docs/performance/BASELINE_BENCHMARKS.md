# Baseline benchmarks (Python video worker)

Measured 2026-12-04 on the development PC: Intel Core i9-14900HX, NVIDIA RTX 4070 Laptop (8 GB, driver 616.56),
32 GB RAM, Windows 11, one 1920x1080 monitor, PyAV 18.1.1, Python 3.11. Reproduce with
`python scripts/native_baseline.py video --mode synthetic|screen` (results in `native/benchmarks/`). Frames are
encoded in memory and discarded; nothing is saved or sent. The GPU is shared with Jarvis's own models, so GPU figures
are context, not the worker's own.

## Production worker, "high" profile (1080p, 60 fps target, 12 Mbit/s, h264_nvenc, DXGI capture via ddagrab)

| Measurement | Moving full-screen picture | Still screen |
|---|---|---|
| Frames encoded per second | 53.9 | 3.6 (change suppression: not a throughput figure) |
| Whole frame call p50 / p95 / p99 | 16.9 / 30.1 / 36.7 ms | |
| capture p50 / p95 / p99 | 6.2 / 22.9 / 28.8 ms | |
| convert_scale p50 / p95 | 2.3 / 3.9 ms | |
| change_check p50 / p95 | 2.5 / 4.1 ms | |
| encode (NVENC) p50 / p95 / p99 | 3.3 / 10.6 / 13.0 ms | |
| Worker CPU | 100% of one core | 65% |
| Peak memory | 300 MB | 300 MB |
| Whole GPU utilisation p50 / p95 | 6% / 24% | 0% |

## Synthetic picture (no screen capture; isolates conversion and encoding), libx264 fallback path

8300 frames in 10 s, 1.18 ms mean per frame call (convert 0.5 ms, change check 0.06 ms, encode 0.31 ms), 57 MB.
This is a small test picture, not 1080p, so it shows the wrapper cost is small, not what a real 1080p stream costs.

## Capture alone, Python (ddagrab + hwdownload + swscale to NV12; no change check, no encode)

54.2 fps, capture p50 / p95 / p99 14.4 / 30.0 / 32.6 ms, convert 1.6 ms p50, **104% of one core**, 129 MB.

## What this shows

- Capture, not encoding, is the dominant and most variable stage (p95 23-30 ms against NVENC's 3-11 ms).
- The Python worker saturates one core even when only capturing, and cannot reach 60 fps (54 fps) on this PC.
- The `capture` figure includes FFmpeg's pacing to the requested frame rate, so it is not pure work; the like-for-like
  comparison is in NATIVE_BENCHMARKS.md.
- Not measured yet: Android-rendered frame rate, end-to-end input latency, battery, network jitter, concurrent voice and
  remote desktop, long-duration reliability, and the audio, input and file-transfer workers.
