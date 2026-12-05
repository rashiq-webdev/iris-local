# Native engine: implementation status

Branch `native-rust` (experimental; nothing here is wired into Jarvis, the installer or the live PC). Last updated
2026-12-04 (supervised video worker added).

| Item | State | Evidence |
|---|---|---|
| P0 profiling and baseline | Video worker done; audio, input, file transfer and idle CPU not yet | BASELINE_BENCHMARKS.md, `scripts/native_baseline.py` |
| Cargo workspace `native/` | Created: `jarvis-common` (framing, statistics) and `jarvis-capture` | `cargo test -p jarvis-common`: 4 passed |
| P1 native capture proof of concept | Capture-only measured | NATIVE_BENCHMARKS.md: 72-74 fps, 3.3 ms p50 capture work, about 10% of a core, against Python 54 fps and one full core |
| P1 GPU-resident path (no read-back) and encoder | Proof of concept measured, on Intel Quick Sync (not NVENC) | NATIVE_BENCHMARKS.md second section: 60 fps, about 7 ms p50 pipeline work (about 15 ms at the default Windows timer), 14-19% of a core, 152 MB; stream decodes in PyAV with 0 errors; forced keyframes verified. The NVIDIA MFT does not activate here; NVENC not measured |
| Supervised video worker (P1 step A) | Built: `jarvis-video worker` speaks the Python worker's protocol; selectable by `video_engine` (default `python`), Python fallback on a first-frame failure | NATIVE_ARCHITECTURE.md, SECURITY_REVIEW.md; Rust: 21 unit + 6 protocol tests; Python: `tests/test_native_video_engine.py` (17); measured through VideoSession in NATIVE_BENCHMARKS.md (57.9 fps at High, worker about 10% of a core). Versioned IPC beyond the existing protocol is not done |
| P2 audio, P3 input and monitoring, P4 file transfer | Not started: nothing measured yet that justifies them | |
| Installer packaging, engine selection UI, security review | Not started | |

Not done or not verified for the video worker: the mouse pointer is drawn on the GPU (arrow, monochrome I-beam and the animated working cursor verified in decoded frames on this PC, see NATIVE_ARCHITECTURE.md), but masked-colour shapes, other cursors, several monitors, DPI scaling and a live hidden pointer are not verified; identity success on a machine where the monitor is identifiable (this PC cannot be identified: the panel and the virtual display share a source), several monitors, a display change mid-stream, the lock screen and UAC, Privacy Mode interplay, Android decoding of this stream, long static-screen runs, NVENC, installer packaging of the exe, a settings UI for `video_engine`.

Recommendation: the GPU-resident path works (hardware H.264 from a D3D11 texture, no CPU read-back). **Continue** with an
NVENC attempt (cross-adapter, MFTEnum2 by adapter LUID, or the NVENC API) and a full-pipeline comparison that includes
the 1 ms timer requirement; do not merge anything yet.
