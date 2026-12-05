# Rust research notes

- Toolchain on the development PC: rustc 1.100.0 and cargo 1.100.0 (stable); the desktop app already builds with Tauri in
  `desktop/src-tauri`.
- Windows API: the `windows` crate 0.101 (Microsoft's official bindings): DXGI duplication and Direct3D 11 now, WASAPI
  and Media Foundation later. Every call is `unsafe` FFI; the capture proof of concept keeps all of it in one function
  with the invariants written next to each block.
- Existing native code already does the heavy work: FFmpeg (ddagrab, swscale, NVENC), NumPy, Whisper, Ollama and
  LiveKit. Rewriting a Python wrapper does not speed those up. The measured gain so far comes from skipping FFmpeg's
  capture graph (pacing and a full-frame download) and from not running capture in an interpreter loop.
- Not yet evaluated: Windows Graphics Capture, Media Foundation hardware encoding, NVENC SDK access from Rust, PyO3
  and Maturin for small computations, Tokio and tracing, Criterion. A dependency audit (licences, advisories) is due
  before any dependency beyond `windows` is added.
