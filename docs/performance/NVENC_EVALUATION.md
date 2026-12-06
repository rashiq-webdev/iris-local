# NVENC evaluation and Quick Sync comparison

Branch `native-nvenc` (experimental, nothing here is wired into Jarvis). Measured 2026-12-06 on the owner's laptop
(Intel UHD Graphics drives the panel, NVIDIA GeForce RTX 4070 Laptop GPU, Windows 11 26200). Raw data:
`docs/performance/data/nvenc-eval-run*.json`. Tools: `native/crates/jarvis-gpu-probe` (adapters, copy cost) and
`scripts/bench_h264_encoders.py` (equal-settings encoder comparison).

## Recommendation

**Keep Quick Sync (the Media Foundation hardware encoder) as the only hardware encoder. Do not build a direct NVENC
encoder, and do not add an NVENC option.** Reasons, each measured below:

1. On this PC the NVIDIA GPU owns no display output, so Desktop Duplication can only run on the Intel adapter. Any NVENC
   path must move every frame across adapters through system memory: **+6.6 ms p50 / +11.6 ms p95 per 1080p NV12 frame**
   (4.6 ms GPU-to-CPU read-back plus 1.9 ms upload), 3.1 MB per frame, before encoding even starts. Quick Sync stays
   zero-copy.
2. The Media Foundation Quick Sync encoder, the one the worker really uses, already matches NVENC quality at the same
   bitrate (PSNR 35.05 vs 34.95 dB at 720p, 35.41 vs 35.21 dB at 1080p; SSIM 0.997/0.998 both) with lower encode latency
   (1.2 / 1.9 ms p50 against 5.6-7.8 / 7.7-10.9 ms for NVENC) and no wake-up of the discrete GPU.
3. NVENC kept the discrete GPU busy: its 3D engine averaged about 40% (from the CUDA upload in this path) in addition to
   the video-encode engine, which is the opposite of a battery-friendly choice on a hybrid laptop. (The ffmpeg path is not
   the Rust path; it shows what feeding NVENC from system memory costs, which is what a Rust path would also have to do.)
4. The NVIDIA Media Foundation encoder does not even activate on this machine (`list-encoders`: ActivateObject
   0x8000FFFF), so the cheap route to NVENC (the MFT) is closed, leaving a hand-written `nvEncodeAPI64.dll` binding
   (large `unsafe` FFI surface with versioned structs, an extra driver dependency) for no measured gain.

Revisit only if a machine appears where the NVIDIA GPU owns the output (a desktop with the monitor on the NVIDIA card, or
a mux switch set to discrete only) **and** Quick Sync is absent or measurably worse there. A cheap precondition test is
`jarvis-gpu-probe adapters`: if the adapter that has outputs is NVIDIA, NVENC through Media Foundation is the first thing to
try, before any direct API work. This PC cannot test that case.

## 1. Which adapter owns the display, and what a cross-adapter copy costs

`jarvis-gpu-probe adapters`:

| Adapter | Vendor | Dedicated memory | Outputs |
|---|---|---|---|
| Intel(R) UHD Graphics | Intel | 128 MB | `\\.\DISPLAY1` 1920x1080, attached |
| NVIDIA GeForce RTX 4070 Laptop GPU (two entries) | NVIDIA | 7948 MB | none |
| Microsoft Basic Render Driver | software | 0 | none |

`jarvis-gpu-probe copycost` (6 s each, about 480-600 frames, paced like a 60 fps stream; empty textures, because copy
cost does not depend on content; one run, so treat as indicative). Read-back is on the Intel adapter (CopyResource to a
staging texture, Map, row copy out); upload is on the NVIDIA adapter (Map, row copy in, CopyResource, wait on an event
query):

| Frame | Bytes | Read-back p50 / p95 | Upload p50 / p95 | Read-back + upload p50 / p95 / p99 |
|---|---|---|---|---|
| NV12 1280x720 | 1.38 MB | 2.32 / 2.65 ms | 2.23 / 8.93 ms | 4.57 / 11.38 / 11.76 ms |
| NV12 1920x1080 | 3.11 MB | 4.63 / 5.04 ms | 1.87 / 7.01 ms | 6.57 / 11.61 / 12.08 ms |
| BGRA 1920x1080 | 8.29 MB | 4.34 / 5.39 ms | 1.92 / 21.56 ms | 6.79 / 26.34 / 27.09 ms (one 0.8 s read-back stall in 419 frames) |

NV12 is the cheaper handover (the existing GPU colour conversion already produces it), so the numbers above are the
best case for NVENC. Capturing on the NVIDIA adapter instead is not possible here: Desktop Duplication needs the adapter
that owns the output (`DuplicateOutput` on the Intel output only).

## 2. Equal-settings comparison

Method (`scripts/bench_h264_encoders.py`, PyAV 18.1.1 bundled ffmpeg, Python 3.11):

* One deterministic synthetic "desktop-like" clip per size (scrolling text blocks, a moving window, a gradient video
  region, a cursor), generated once and converted to NV12 up front; every encoder gets identical input. No real desktop
  content is used or stored.
* Same size, 30 fps, CBR (720p: 4 Mbit/s, 1080p: 8 Mbit/s), GOP 60 (2 s), High profile where the encoder accepts the option
  (`h264_mf` does not; the stream decodes cleanly), no B-frames, no look-ahead, low-latency preset, forced first keyframe.
* Frames are submitted at their real 30 fps cadence for 12 s (360 frames), after a warm-up encoder context.
* Latency is the wall time of one `encode()` call until its packet comes back (submit to bytes out).
* CPU is process CPU time over the timed region as % of one core (all threads in this Python process, which includes the
  codec's threads).
* GPU engine use is Windows "GPU Engine" counters for this process (mean of 1 s samples, summed over engine instances), per
  engine type and adapter LUID `...2DCC` = Intel, `...31CC` = NVIDIA.
* Quality: the produced stream is decoded with software H.264, and luma is compared with the source on about 40 frames
  spread over the clip: PSNR and SSIM (8x8 uniform windows, stride 4, standard constants). **VMAF was not measured**
  (the harness does not call libvmaf); PSNR/SSIM on a synthetic clip rank encoders but are not a perceptual score.
* The benchmark lock `%TEMP%\jarvis-bench.lock` (PID + timestamp, 20 minute staleness, 5 minute wait) is taken by the
  script itself around the timed runs. A `cargo test` was run by mistake while run 1 was in progress (the build was started
  while another run was timing), so run 1 is the least reliable; runs 2-4 were hands-off.

Important caveat about which Quick Sync is which: `h264_qsv` is ffmpeg's own Quick Sync encoder fed from system memory;
`h264_mf` is the Media Foundation hardware MFT, the same one `jarvis-video` drives. They share silicon but not tuning or
data path, and they differ visibly in quality at the same bitrate. Both are listed; the worker corresponds to `h264_mf`
(without the worker's zero-copy GPU input, which would only make it cheaper).

### 720p (4 Mbit/s)

| Encoder (run) | Encode p50 / p95 ms | Process CPU % of one core | Achieved Mbit/s | PSNR dB | SSIM | GPU engines (mean %) |
|---|---|---|---|---|---|---|
| NVENC `h264_nvenc` (run 1 / 2 / 3) | 7.78 / 9.90, 5.60 / 9.26, 7.43 / 9.08 | 2.7, 2.2, 0.7 | 4.00 | 34.95 | 0.9972 | NVIDIA 3D 41-46, VideoEncode 4.9-5.4 |
| Quick Sync `h264_mf` (run 4) | **1.18 / 1.48** | 4.2 | 3.95 | **35.05** | **0.9974** | Intel 3D 1.8, VideoDecode (Intel's encode engine, see below) 4.8 |
| Quick Sync `h264_qsv` (runs 1 / 2 / 3 / 4) | 5.96 / 8.71, 5.01 / 5.73, 4.89 / 5.56, 4.64 / 5.50 | 4.4, 3.9, 3.8, 5.4 | 4.00 | 30.93 | 0.9822 | Intel 3D 4.0-4.3, VideoDecode 5.1-5.5 |
| x264 ultrafast (software reference) | 1.35 / 1.90 (run 2) | 16.8-21.7 | 4.00 | 33.9-34.3 | 0.995-0.996 | none |

### 1080p (8 Mbit/s)

| Encoder (run) | Encode p50 / p95 ms | Process CPU % of one core | Achieved Mbit/s | PSNR dB | SSIM | GPU engines (mean %) |
|---|---|---|---|---|---|---|
| NVENC `h264_nvenc` (run 1 / 2 / 3) | 10.88 / 16.19, 7.70 / 16.52, 10.76 / 16.93 | 1.4, 2.0, 2.7 | 8.00 | 35.21 | 0.9978 | NVIDIA 3D 39-42, VideoEncode 8.0-9.0 |
| Quick Sync `h264_mf` (run 4) | **1.86 / 3.43** | 6.9 | 7.84 | **35.41** | **0.9980** | Intel 3D 2.9, VideoDecode 9.3 |
| Quick Sync `h264_qsv` (runs 1 / 2 / 3 / 4) | 8.21 / 8.97, 8.34 / 9.02, 8.29 / 9.34, 8.38 / 10.50 | 4.8, 6.3, 4.7, 6.0 | 8.00 | 31.25 | 0.9874 | Intel 3D 5.6-5.7, VideoDecode 11.3-11.6 |
| x264 ultrafast (software reference) | 2.08 / 3.71 (run 2) | 38.2-41.3 | 8.00 | 33.2-34.2 | 0.991-0.996 | none |

Reading the tables:

* The Intel "VideoDecode" engine rises with the Quick Sync encoders although nothing is decoded on the GPU in these runs
  (decoding is software). Windows appears to account Intel's media engine under that name; this is an inference, not
  something verified here.
* NVENC latency is inconsistent across runs (5.6-7.8 ms p50 at 720p, 7.7-10.9 ms at 1080p, p95 9-17 ms). Two short earlier
  smoke runs (3-4 s, not retained as data) gave about 1.8-1.9 ms p50 at 720p, so the NVENC number depends on GPU
  power state and load; it is not a stable property of NVENC itself. Either way, none of the NVENC figures include the
  6.6 ms p50 cross-adapter copy that Rust would additionally need, because ffmpeg's path uploads internally and that
  upload is part of what is timed here only in the sense of a CUDA copy, not the DXGI cross-adapter read-back.
* Process CPU: NVENC 0.7-2.7%, Quick Sync (MF) 4-7%, x264 17-41% of one core. These are all one process measured the
  same way, but they are not equivalent total-system costs: the Python harness runs the same loop around all of them, and
  NVENC loads the discrete GPU's 3D engine at about 40%. Do not read this as a CPU saving of NVENC over Quick Sync.
* Quality at equal bitrate: Quick Sync via MF and NVENC are within 0.2 dB PSNR and 0.0002-0.0008 SSIM of each other,
  and both beat x264 ultrafast; ffmpeg's `h264_qsv` is clearly worse (about 4 dB lower) and is not the encoder Jarvis uses.
* 1080p (8 Mbit/s) against 720p (4 Mbit/s) cannot be ranked by these numbers because the bitrates differ, as intended (the
  worker profiles use more bits for the larger picture). At equal encoder, PSNR is about 0.2-0.4 dB higher at 1080p, with
  roughly 1.5x the encode time (`h264_mf` p50 1.18 -> 1.86 ms; NVENC 5.6-7.8 -> 7.7-10.9 ms). This says nothing
  about how it looks on the phone; real-device rendered quality is a separate Android measurement that was not done here.

## 3. What was built

* `native/crates/jarvis-gpu-probe` (workspace member, not part of the product; read-only): `adapters`, `copycost`. 3 unit
  tests (JSON escaping, frame sizes, vendor names).
* `scripts/bench_h264_encoders.py`: the harness above. `tests/test_bench_h264_encoders.py` (7 tests: PSNR/SSIM maths, clip
  determinism, equal-settings across encoders, GPU-counter grouping, lock staleness and release).
* No NVENC encoder was written. Per the evaluation brief, a direct NVENC prototype was only to be built if the adapter
  data justified it; it does not (section 1 and the recommendation).

## 4. Limitations

* One machine, one hybrid-graphics configuration, one synthetic clip, 12 s runs, 3-4 runs per cell (not statistically
  powered; latency spread is shown, not hidden). `copycost` was a single run.
* The ffmpeg comparison feeds every encoder from system memory; the worker's Quick Sync input is a GPU texture, so the
  worker's own cost is lower than `h264_mf` as measured here and the comparison is slightly unfavourable to Quick Sync.
* NVENC through ffmpeg is not a Rust NVENC encoder; a hand-written path could differ, though it could not avoid the
  cross-adapter copy.
* VMAF not measured; no real desktop content; no Android device in the loop (decode, rendered fps, end-to-end latency).
* The 1080p/720p numbers use different bitrates; the DXGI cross-adapter copy and ffmpeg's NVENC upload were measured
  separately and are not additive in any verified way.
* Battery and thermals were not measured (only engine utilisation).
