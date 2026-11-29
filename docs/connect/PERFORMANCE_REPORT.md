# Jarvis Connect: performance report

All numbers were measured on this PC, the reference machine: Intel Core i9 laptop, NVIDIA RTX 4070 Laptop 8 GB plus Intel UHD, 32 GB RAM, Windows 11 Home 26200, internal display 1920×1080. This report covers measurements only. Targets are in PRODUCT_REQUIREMENTS.

## Baseline: the existing remote screen (before Connect), 2026-11-27

20 GDI captures through `remote_screen.shot()`, and 10 full JPEG frames per setting through `remote_screen.frame()`. The capture was taken while idle, with no game or video playing.

| Measurement | Result |
|---|---|
| GDI screen capture, 1920×1080 | median **25.9 ms**, 90th percentile 39.7 ms, so capture alone allows at most about 39 fps |
| Full JPEG frame, 1920 px, quality 78 (capture plus encode) | median 43.3 ms, about **213 KB** per frame |
| Full JPEG frame, 1280 px, quality 40 (capture plus encode) | median 58.8 ms, about 65 KB per frame |
| Phone live view over the Tailscale relay ("bom" DERP), measured earlier [v2 docs] | 7–9 fps, about 125 ms per update |

**What this means:**
- JPEG frames are too large and too slow for 1080p60.
- GDI capture alone caps out below 40 fps.
- Getting toward 1080p60 needs Desktop Duplication (DXGI) capture plus hardware H.264/HEVC encoding.
- A direct LAN path is needed instead of the relay.

## Encoder availability, 2026-11-27

PyAV 18.1.1 with its bundled FFmpeg opened each of these encoders and encoded 30 frames at 1920×1080:

| Encoder | Result |
|---|---|
| `av1_nvenc` | 0.03 s |
| `h264_nvenc` | 0.05 s |
| `hevc_nvenc` | 0.05 s |
| `h264_qsv` | 0.07 s |
| `libx264` | 0.07 s |
| `h264_mf` | 0.13 s |

These frames were black. **This shows only that the encoders work, not real throughput.** Real-content throughput and latency are measured in the remote desktop milestone (C3).

## C3: remote desktop v2 (H.264 video), 2026-11-28

Measured on this PC: RTX 4070, Intel UHD, one 1920×1080 monitor. Sources: `scripts/bench_video.py`, `scripts/soak_video.py`
and the timings below.

| Measurement | Result |
|---|---|
| DXGI capture (ddagrab) + NVENC H.264, 1920×1080, 60 fps requested | **50 fps** achieved. "Capture" median 13.6 ms, which **includes ddagrab's frame pacing**, so it is not pure copy time. Encode median **3.2 ms**, p95 4.3 ms |
| Same with Quick Sync / x264 | 40 / 37 fps; encode median 7.0 / 7.8 ms (p95 14.3 / 13.2 ms) |
| Whole stream at "balanced" (1080p 30) | about 31 frames per second asked; an unchanged screen is not encoded (idle ticks); about 470 kbps with ordinary desktop activity |
| 20 s at "high" (1080p 60), mostly still desktop | 229 frames encoded, 807 unchanged, **614 kbps**, worker process **2.8 % of the PC's CPU** |
| First keyframe, 1080p | about 108 KB; opening capture + encoder about 0.8 s |
| NVENC session churn | 20 viewer open/close cycles: every one opened NVENC (no session leak); two viewers at once (1080p + 720p) both on NVENC |
| Speech (Kokoro on the RTX) while streaming "high" with a forced keyframe every 10 frames | 900 ms against 846 ms alone (median of 5): about 6 % slower |
| Real Chromium (Edge headless) decoding with WebCodecs | 1920×1080 canvas drawn, "H.264 · NVENC · BALANCED 30" |

**Not measured yet:** end-to-end latency (glass to glass), the phone's own decode on the realme, and fps/bitrate over
the Tailscale relay and the local network.

## To measure (per milestone)

- End-to-end latency, from an input event to a visible change.
- fps and bitrate, on LAN and through Tailscale.
- CPU, GPU and VRAM during streaming, alone and while the local model is answering.
- File transfer throughput, for 1 MB, 100 MB and 2 GB files.
- Android battery drain per hour while mirroring or streaming.
- Reconnect time after the network drops.
