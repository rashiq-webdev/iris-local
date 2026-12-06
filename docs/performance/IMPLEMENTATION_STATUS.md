# Native engine: implementation status

Merged on `main` (release-candidate-prep merge 6f2886f). The Rust engines are opt-in and **not the default**: `video_engine`
and `audio_engine` default to `python`, and Python is the fallback. Last updated 2026-12-06. No real-phone measurement of
any of this has been made; every number below is from this PC.

| Item | State | Evidence |
|---|---|---|
| P0 profiling and baseline | Video worker done; audio, input, file transfer and idle CPU not yet | BASELINE_BENCHMARKS.md, `scripts/native_baseline.py` |
| Cargo workspace `native/` | Created: `jarvis-common` (framing, statistics) and `jarvis-capture` | `cargo test -p jarvis-common`: 4 passed |
| P1 native capture proof of concept | Capture-only measured | NATIVE_BENCHMARKS.md: 72-74 fps, 3.3 ms p50 capture work, about 10% of a core, against Python 54 fps and one full core |
| P1 GPU-resident path (no read-back) and encoder | Proof of concept measured, on Intel Quick Sync (not NVENC) | NATIVE_BENCHMARKS.md second section: 60 fps, about 7 ms p50 pipeline work (about 15 ms at the default Windows timer), 14-19% of a core, 152 MB; stream decodes in PyAV with 0 errors; forced keyframes verified. The NVIDIA MFT does not activate here; NVENC not measured |
| Supervised video worker (P1 step A) | Built: `jarvis-video worker` speaks the Python worker's protocol; selectable by `video_engine` (default `python`), Python fallback on a first-frame failure | NATIVE_ARCHITECTURE.md, SECURITY_REVIEW.md; Rust: 21 unit + 6 protocol tests; Python: `tests/test_native_video_engine.py` (17); measured through VideoSession in NATIVE_BENCHMARKS.md (57.9 fps at High, worker about 10% of a core). Versioned IPC beyond the existing protocol is not done |
| Phase 4 system performance (Python) | Done on branch `system-performance`: status-poll caches (trust, session folder, key presence); server CPU with desktop+phone 3.75% to 1.48% of a core, snapshot 14.0 to 6.9 ms; idle loops, file transfer and reindex measured and left alone; wake-word silence gating analysed, not built | SYSTEM_PERFORMANCE.md, `tests/test_perf_caches.py` (9) |
| NVENC evaluation and Quick Sync comparison | Done: no NVENC encoder built, by measurement | NVENC_EVALUATION.md; `jarvis-gpu-probe` (3 tests), `scripts/bench_h264_encoders.py` (7 tests) |
| Robustness (package A, 2026-12-06) | Handle leak on profile changes found and fixed in the encoder (three kernel handles per change, from `ActivateObject`; now created from the CLSID): 519 -> 516 handles over 1200 changes, was 522 -> 949 over 150. Mid-stream native crash/hang/garbage now falls back to Python once with a visible reason; circuit breaker after 3 failures in 10 minutes; reconnect storm, slow consumer and heartbeat-failure tests | ROBUSTNESS.md; `scripts/soak_profiles.py`; Rust: 29 unit + 9 protocol tests; Python: `tests/test_screen_video_storm.py` (11), `tests/test_native_video_engine.py` (+8). Private bytes plateau after a one-time step. 2-hour soak done 2026-12-06 (37,647 profile changes, 0 errors, handles 517 -> 520, threads/GDI/USER flat, worker memory 182 -> 260 MB in a 256-282 MB band after an early ~70 MB step); live Privacy Mode check not done; Quick Sync only |
| P2 audio | Evaluated 2026-12-06; PoC `jarvis-audio worker loopback` (PC sound only) behind `audio_engine` (default `python`), Python fallback | AUDIO_ENGINE.md: Python loopback 3.7% of a core (p95 21%) / 59 MB / 33 threads against Rust 2.5% (p95 6%) / 18 MB / 8 threads, means within run-to-run spread; the libopus encoder is the same C code either way. Microphone, Talk through PC and echo cancellation stay Python (not built natively, not recommended). Not tested through the real phone |
| P3 input and monitoring, P4 file transfer | Not started: nothing measured yet that justifies them | |
| Installer packaging and engine selection (video) | `scripts/build-release.ps1` builds `jarvis-video` and stages `bin/jarvis-video.exe` plus a `.sha256` sidecar when `JARVIS_STAGE_NATIVE=1`; Settings > General has a "Screen video engine" card (`GET/POST /api/v1/settings/video-engine`). Audio engine: no packaging and no Settings UI (route only). No installer containing the exe has been built and run in this documentation pass; the installer is unsigned | NATIVE_ARCHITECTURE.md "Packaging, the owner's switch"; AUDIO_ENGINE.md |
| Security review (phase 6) | Self-review plus an independent read of the video worker and consent controls: no Critical, High or Medium finding; two Low issues fixed with tests, the rest open and listed. Not reviewed: audio stream code, `display_topology.py`, `remote_screen.py`, `web.py`, the Tauri shell, driver/Media Foundation code. Not an external audit | SECURITY_REVIEW.md; SECURITY_REVIEW_PHASE6_NATIVE.md |

Display topology/identity pin/DPI report: see DISPLAY_TOPOLOGY.md (fake-topology tests only; no multi-monitor hardware here).

Not done or not verified for the video worker (settings UI and installer staging exist, see the row above): the mouse pointer is drawn on the GPU (arrow, monochrome I-beam and the animated working cursor verified in decoded frames on this PC, see NATIVE_ARCHITECTURE.md), but masked-colour shapes, other cursors, several monitors, DPI scaling and a live hidden pointer are not verified; identity success on a machine where the monitor is identifiable (this PC cannot be identified: the panel and the virtual display share a source), several monitors, a display change mid-stream, the lock screen and UAC, a live Privacy Mode session (the code path is unit tested only; a stream is not ended by Privacy Mode, by design), Android decoding of this stream, long static-screen runs (the 2-hour profile-change soak is in ROBUSTNESS.md; a soak with an idle static screen or a real viewer attached was not run), a clean-install run of an installer that contains the exe.

NVENC (2026-12-06, branch `native-nvenc`): evaluated, **not built**. The NVIDIA GPU owns no output on this PC, so NVENC
would need a cross-adapter copy (6.6 ms p50 / 11.6 ms p95 per 1080p NV12 frame), and Quick Sync through Media Foundation
already matches NVENC quality at equal bitrate (PSNR 35.05 vs 34.95 dB at 720p, 35.41 vs 35.21 dB at 1080p) with lower
encode latency (1.2 / 1.9 ms p50 against 5.6-10.9 ms) and no discrete-GPU wake-up. Recommendation: keep Quick Sync as the
only hardware encoder; revisit only on a machine where the NVIDIA GPU owns the output. Details, method, raw data and limits:
NVENC_EVALUATION.md. VMAF, real-device quality and battery are not measured.

Recommendation for the rest: the GPU-resident path works (hardware H.264 from a D3D11 texture, no CPU read-back).
Keep Python as the default engine until the real-phone measurements (ANDROID_MEASUREMENTS.md) and the clean-install run
exist; the Rust engines stay an owner's opt-in.
