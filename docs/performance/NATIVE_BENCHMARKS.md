# Native (Rust) benchmarks

Same PC and conditions as BASELINE_BENCHMARKS.md. The test picture is `scripts/motion_window.py`, a full-screen
animation, so every frame of the screen changes. Source: `native/crates/jarvis-capture` (release build, 204 KB exe).

## P1 proof of concept: DXGI Desktop Duplication capture to CPU memory (capture only; no conversion, no encoding)

One reusable staging texture, one reusable CPU buffer; per frame: AcquireNextFrame, CopyResource, Map (and with
`--copy`, a copy of the rows into the buffer an encoder would read).

| Measurement | Rust (Map only) | Rust (with buffer copy) | Python capture-only |
|---|---|---|---|
| Frames per second | 72.3 | 74.1 | 54.2 |
| Capture work per frame p50 / p95 / p99 | 3.3 / 4.3 / 5.1 ms | 4.2 / 5.4 / 6.4 ms | 14.4 / 30.0 / 32.6 ms (includes pacing and swscale to NV12, 1.6 ms) |
| CPU, % of one core | not measured | 10.5% | 103.7% |
| Peak memory | | 48.7 MB | 128.6 MB |

Of the Rust time, the GPU-to-CPU transfer (Map) is 3.1-3.2 ms p50: it is the cost of moving a 1080p BGRA frame (8 MB)
across the bus, and any design that reads frames back to the CPU pays it. CopyResource is 0.006 ms and AcquireNextFrame
0.001 ms.

## How to read this honestly

- The comparison is not perfectly equal. The Rust loop is paced by how fast the desktop changes (the animation runs
  at about 72 Hz); the Python path is paced by FFmpeg to 60 Hz. The Rust figure does not include the BGRA-to-NV12
  conversion (Python's swscale, 1.6 ms p50); a GPU-side conversion would add little but is not built yet.
- Neither includes the encoder. NVENC itself is 3.3 ms p50 in the Python worker, and its cost does not change.
- What the numbers do support: the Python capture path costs a full core and misses 60 fps, while a native capture
  holds above 70 fps at about a tenth of a core. Whether the same gain survives the full pipeline (convert, encode,
  send, Android decode) is not yet measured.
- The larger prize needs no CPU read-back at all: keep frames on the GPU and give NVENC the Direct3D texture. That
  removes the 3.2 ms transfer and the copy. It is the next proof of concept and is not done.


## P1 second proof of concept: GPU-resident capture to hardware H.264

Crate `native/crates/jarvis-video`, binary `jarvis-video bench`. Pipeline: DXGI Desktop Duplication (BGRA texture) ->
`ID3D11VideoProcessor` colour conversion on the GPU into an NV12 texture (BT.709, limited range) -> Media Foundation
hardware H.264 MFT fed that texture through an `IMFDXGIDeviceManager` (`MFCreateDXGISurfaceBuffer`) -> Annex B bytes in
CPU memory. Only the compressed bitstream crosses to the CPU. Encoder settings: no B-frames, low latency, requested
bitrate, keyframe on demand via `CODECAPI_AVEncVideoForceKeyFrame`, one frame in flight (like the Python worker), frames
paced to `--fps` (60). Run on the real 1920x1080 screen with `scripts/motion_window.py` moving, 8 s per run, measured
from outside with `scripts/measure_native_video.py` (psutil, `cpu_times()` every 0.25 s). Raw results are in
`native/benchmarks/rust_video_gpu_*.json`.

**The encoder is Intel Quick Sync ("Intel(R) Quick Sync Video H.264 Encoder MFT", hardware, asynchronous MFT) on the
Intel UHD adapter, not NVENC.** The desktop output (the virtual display) belongs to the Intel adapter, and Desktop
Duplication only delivers textures on that adapter's device. The NVIDIA "NVIDIA H.264 Encoder MFT" is registered, but
`ActivateObject` fails on it with E_UNEXPECTED (0x8000FFFF) even with no Direct3D device bound (`jarvis-video
list-encoders`), so it was not usable via Media Foundation here. I did not try `MFTEnum2` with an adapter LUID, a
cross-adapter copy to the NVIDIA GPU, or the NVENC SDK API. So there is no NVENC-from-texture number in this section.

| Run (60 fps target) | fps | bytes/frame | bitrate | wait p50 | convert p50 | submit p50 | output p50 / p95 / p99 | pipeline work p50 / p95 / p99 | CPU, one core (external) | peak mem |
|---|---|---|---|---|---|---|---|---|---|---|
| CBR 12 Mbit/s, default timer | 59.9 | 21,873 | 10.5 Mbit/s | 0.17 | 0.56 | 0.67 | 13.8 | 15.1 | 15.4% | 152 MB |
| capped VBR, default timer | 59.9 | 4,351 | 2.1 Mbit/s | 0.13 | 0.47 | 0.54 | 14.1 | 15.3 | 13.9% | 152 MB |
| CBR 12 Mbit/s, `--timer-1ms` | 60.0 | 21,880 | 10.5 Mbit/s | 8.68 | 0.41 | 0.48 | 6.23 / 8.21 / 9.31 | 7.26 / 9.08 / 10.39 | 14.5% | 152 MB |
| capped VBR, `--timer-1ms` | 60.0 | 4,186 | 2.0 Mbit/s | 6.38 | 0.53 | 0.63 | 5.47 | 6.74 | 18.7% | 152 MB |
| capped VBR, `--timer-1ms`, `--force-key-every 60` | 60.0 | 3,484 | 1.7 Mbit/s | 7.33 | 0.52 | 0.63 | 6.15 / 7.96 / 9.20 | 7.44 / 9.26 / 10.44 | 18.2% | 152 MB |

All times are milliseconds; p95/p99 for every run are in the JSON files. "wait" is the wait for the desktop to present a
new frame (not work). "pipeline work" is from the frame being acquired to its compressed bytes being in CPU memory
(convert + submit + output). The in-process numbers (GetProcessTimes / GetProcessMemoryInfo, in each JSON under
`process`) are the same method's cross-check of the external ones.

Findings and caveats, stated plainly:

- **The 14 ms output latency at the default timer is mostly the Windows timer tick, not encoding.** With the default
  15.6 ms timer, a run at `--fps 120` topped out at 64 fps (a 15.6 ms cycle); with `timeBeginPeriod(1)` (`--timer-1ms`)
  the same run reached 77.7 fps and output latency fell to about 5.5-6.2 ms p50. A real worker would have to request
  the 1 ms timer (14-19% of a core in these runs, so the 1 ms rows are not cheaper in CPU). What remains, about 6 ms p50
  for a 1080p Quick Sync frame, is the figure I measured; I did not separate how much of it is the encoder and how
  much the MFT's own pacing.
- **The CBR rows are not comparable to Python on bytes and bitrate.** CBR pads to the requested rate (every frame is
  capped at 25,000 bytes = 12 Mbit/s / 60). The Python worker uses capped VBR, so only the VBR rows are comparable on
  size; the test picture is mostly black blocks, so the bitrate is small.
- **Not like-for-like with the Python baseline.** Python's NVENC encode alone is 3.3 ms p50 and its full frame call is
  16.9 ms p50 at 53.9 fps with one full core and 300 MB (BASELINE_BENCHMARKS.md). Here the encoder is a different chip
  (Intel Quick Sync, not NVENC) and its quality/speed behaviour is not tuned to match the NVENC preset. What is
  supported: the whole capture-convert-encode pipeline sustains 60 fps with about 7 ms p50 of work per frame (9-10 ms
  p99) and 14-19% of one core at 152 MB, with no raw frame ever read back. What is not supported: any claim about
  NVENC, about the network and Android decode, or about static screens.
- `convert` is the time of the `VideoProcessorBlt` submit; the GPU runs it asynchronously, so its true duration is
  partly hidden in later stages. A run with `--sync-convert` (waits on a GPU event) measured 1.0 ms p50 for the
  conversion (default timer, not saved as a file).
- The NV12 textures rotate through a pool of 6 so the encoder can read one while the next is converted; one frame is in
  flight at a time.
- Frames are not sent anywhere; with `--out` the Annex B stream is written to a file only.

### Verification of the stream

Decoded with PyAV (`format='h264'`): 480 packets, 480 frames decoded, 0 errors, 1920x1080, yuv420p, profile High, in
the runs written to files (CBR, VBR, VBR with forced keys). The first packet is a keyframe with SPS and PPS in the same
unit (the MFT emits them itself; the tool checks this on every keyframe: `self_contained_keyframes == keyframes` in
the keyframe runs). One decoded frame was looked at: the six coloured blocks of the test picture have the right
colours on black (BT.709 limited range is right, not green or washed out). This MFT writes no colour metadata (VUI):
the decoder reports the matrix as unspecified, so a player gets BT.709 only by its own default.

### Keyframe on demand

`--force-key-every 60` (8 s runs): 7 requests after the first frame, 7 honoured, keyframes at frames 0, 60, 120, 180,
240, 300, 360, 420 as seen by both the tool and PyAV; every keyframe carries SPS and PPS. A request takes effect on the
next submitted frame.

### Open items

NVENC (the machine's NVIDIA GPU) is not exercised: the display is on the Intel GPU, so NVENC would need a cross-adapter
hop, and the NVIDIA MFT does not activate. Static-screen behaviour (nothing is encoded when the desktop does not
change), smaller profiles, a worker protocol around this, and a comparison on a machine whose display is on the same
GPU as the encoder are not done.


## P1 step A: the supervised worker measured through the real parent (`VideoSession`)

**Method.** `scripts/measure_native_worker.py <rust|python> <profile> 12 <out.json>` starts `scripts/motion_window.py`
(full-screen moving picture, 1920x1080), builds a `VideoSession` and calls `session.next()` in a tight loop with an
immediate acknowledgement, the way `jarvis_server/screen.py` drives it but with no WebSocket and no network. The first
frame (capture and encoder start, about 0.7 s) is excluded. Frames per second is what the parent received. Header `ms`
is the worker's own figure for one request, from receiving it to the frame being ready, so for the native worker it
**includes the pacing wait** (the period is max(interval, work)); the per-stage figures are in the JSONs. CPU is
psutil `cpu_times` deltas over the loop for the worker process and for this parent process (100 = one core). One
12 s run per row; no repeats, so treat differences of a few percent as noise. Raw results:
`native/benchmarks/worker_rust_high_via_videosession.json`, `worker_rust_balanced_via_videosession.json`,
`worker_python_high_via_videosession.json`.

| Worker, profile | fps at the parent | header ms p50 / p95 / p99 | worker CPU | parent loop CPU | bytes/frame | encode p50 |
|---|---|---|---|---|---|---|
| Rust, High (1080p, 60 fps) | 57.9 | 16.5 / 18.7 / 20.9 | 10.3% | 4.2% | 4,392 | 6.2 ms |
| Rust, Balanced (1080p, 30 fps) | 29.6 | 33.3 / 35.0 / 35.9 | 5.5% | 1.7% | 4,381 | 6.2 ms |
| Python, High (1080p, 60 fps) | 54.3 | 16.0 / 31.0 / 32.0 | 113.3% | 5.1% | 2,012 | 3.4 ms |

Caveats, stated plainly:

- **The Rust encoder is Intel Quick Sync (`mf-intel-qsv`), the Python worker used NVENC (`h264_nvenc`).** They are
  different chips with different rate control and quality; bytes per frame (and so quality) are not comparable, and
  the test picture is mostly flat blocks. This compares two pipelines on this PC, not two encoders.
- The first run of the Rust High row, before the pacing fix, measured 41.6 fps and 23 ms: the schedule was counted from
  the end of each frame instead of its start. The numbers above are after that fix (one line in `worker.rs`).
- "Header ms" for Python High has a 31 ms p95 because its capture waits on ddagrab's frame clock; the Rust figure's 16.5
  is mostly the intended wait for the next 16.7 ms slot, not work (stage work is about 7 ms: capture 0.1, convert 0.5, encode 6.2).
- The parent loop figure is only the Python side of the loop (JSON, pipe reads, timing bookkeeping), without the
  WebSocket, TLS or any sending.
- Not measured here: the phone's decoder, the network, a still screen over time, NVENC, other monitors. Memory of the
  worker is about 130 MB at start (about 200 MB after many profile switches, see below).

**Profile switching.** 80 profile switches in one worker (every one produced a keyframe of the new size): the working set
went 131 MB -> 215 MB and handles 430 -> 650, i.e. about 0.2 MB and 3 handles per switch after fixing a leak of about
22 MB and 23 handles per switch (a replaced Quick Sync session was not released until `IMFShutdown::Shutdown` was
called before dropping it). The residual is small and the worker lives for one viewing session, but it is not zero and
was not traced to its source.

**Still-desktop checks (real screen, no motion window).** First frame is a keyframe (about 0.7 s to open, 112 kB at
1080p); then `idle` replies about every 33 ms at Balanced with `capture` about 33 ms and `change_check` 0.0 ms (the
duplication reports no new present); `key:true` gives a 126 kB keyframe 8 ms later by re-encoding the kept picture; a
profile change to Low gives a 1280x720 keyframe in about 0.2 s (new scaler and encoder session).

**Mouse pointer drawing (added 2026-12-05; Balanced, motion window full screen, 15 s through VideoSession, 1080p Intel
Quick Sync, pointer parked).** Before (no pointer): 29.53 fps, header ms p50/p95/p99 33.2/35.0/36.1, worker CPU 7.0 % of
one core, convert_scale p50 0.49 ms. After, two runs: 29.60 and 29.56 fps, header ms 33.3/35.9/37.2 and 33.1/36.0/37.5,
worker CPU 7.2 % and 7.0 %, convert_scale (now copy + pointer draw + scale) p50 0.52 and 0.64 ms. So pointer drawing adds
roughly 0.03 to 0.15 ms of GPU submit time and about 1 ms to the header p95 and p99; fps and CPU are unchanged within noise
(two runs, not a statistical study). Pointer behaviour (`scripts/pointer_check.py`): a pointer moved in a circle on a
still desktop for 4 s gave 29.5 frames/s at a 30 fps profile (never faster); a still pointer on a still desktop gave 10 of
10 idle replies; one pointer-only move gave a non-key frame within 10 ms.
