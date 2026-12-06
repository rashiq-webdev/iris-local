# Security review (native workers)

Status: only the capture proof of concept exists, and it is a standalone benchmark that is not connected to Jarvis.

- Unsafe code is confined to COM calls in `jarvis-capture/src/main.rs` (one `unsafe` block, invariants commented). The
  only raw-pointer arithmetic is the row copy, bounded by `RowPitch` and the buffer size.
- It does not duplicate secure desktops: when Windows refuses (lock screen, UAC), it reports the error and stops.
- It sends nothing anywhere and keeps no frames.
- `jarvis-common` message framing refuses oversized or truncated messages (unit tests).
- Not reviewed yet because they do not exist: a worker's authorisation and parent-exit handling, IPC endpoint
  protection, monitor identity validation, and the input and file workers. An independent review is planned before any
  worker is enabled.

## `jarvis-video` (GPU-resident capture to hardware H.264, proof of concept)

- New unsafe boundary: 39 small `unsafe` blocks (encoder.rs 22, gpu.rs 14, main.rs 3), each one Windows COM, Media
  Foundation or Win32 call (or a tiny group), with its invariant in a `SAFETY` comment. The raw-pointer spots:
  `MFTEnumEx` returns an array of activation objects that is moved out element by element and freed once; the
  encoder's output buffer is copied out between `Lock` and `Unlock`; `VideoProcessorBlt` takes a stream whose input
  view is wrapped in `ManuallyDrop` and taken back afterwards; the `IMFDXGIDeviceManager` is passed to the MFT as an
  integer and kept alive in the encoder struct. `CoInitializeEx`/`MFStartup` run once; `timeBeginPeriod(1)` only with
  `--timer-1ms`. The Annex B scan, sizing and pacing are safe Rust with unit tests; there is no other unsafe.
- Secure desktops are never captured: a refused `DuplicateOutput` or `AcquireNextFrame` stops the program with a clear
  message; there is no fallback to another capture method.
- It loads the hardware encoder MFTs the system registers (vendor driver code, in-process). That is a trust boundary
  for a future worker, which should run as its own supervised process, as already planned. The NVIDIA MFT fails on
  activation with E_UNEXPECTED here (reported as an error, not a crash).
- It writes a file only when `--out` is given and sends nothing over any network. A watchdog thread exits the process
  if the pipeline stops making progress.
- Still not reviewed (no worker exists yet): authorisation, parent-exit handling, IPC protection, monitor identity.

## `jarvis-video worker` (the supervised video worker, selectable behind `video_engine`)

Status: built and tested on this PC; not independently reviewed; off by default (`video_engine = "python"`, and `auto`
stays on Python until `video_engine_native_accepted` is set). The Python parent remains the permission authority: it
decides who may watch which screen, starts the worker, and replaces it with the Python worker when it fails.

- **Monitor identity.** The monitor index is resolved exactly like Python (`EnumDisplayMonitors` order, primary first,
  then x, then y; the process is per-monitor DPI aware so rectangles are physical pixels), then to the GDI device name,
  then to the one attached DXGI output with that name across all adapters (zero or several matches are refused), whose
  desktop rectangle must equal the monitor rectangle and whose duplication mode size must equal it. With
  `--identify-output` the worker reports `capture_target` as `extended_display.capture_path` does:
  `QueryDisplayConfig(QDC_ONLY_ACTIVE_PATHS)`, exactly one path whose source GDI name matches, source mode position and
  size equal to the monitor, the target `monitorDevicePath` lower-cased. If identity cannot be established (no unique
  path, an out-of-range monitor index, no display generation counter) it sends an error and exits; it never captures
  without it. Without the flag it never reports a target. Verified here: on this PC the laptop panel and the virtual
  display share source `\.\DISPLAY1`, so neither the Python code nor the Rust worker can identify it; the Rust worker
  refuses and the session falls back to Python with identify on (test
  `test_identity_is_what_the_python_capture_reports_or_both_refuse`). What is verified about the reading itself: `jarvis-video display-info` prints the
  monitor list, the generation counter and every active CCD path (source name, source rectangle, lower-cased target
  path), and a test compares it with `video_stream.monitors`, `_display_generation` and `display_topology.query`: on this
  PC both show the same two paths on `\.\DISPLAY1` (CSO1626 and MTT1337 targets). Not verified: a machine where identity
  succeeds (so `capture_target` equality with the Python string is asserted by a test that took its "both refuse"
  branch here), several monitors, rotated displays (refused as a size mismatch).
- **Display change.** The display-settings generation (`GdiEntry13`, the value `video_stream._display_generation` reads)
  is read before enumerating, after identifying, after opening and at the start and end of every request. A change drops
  the capture and answers `idle` with `reopen:true` after the Python worker's backoff; the capture re-resolves everything
  on reopen and the next frame carries the new `capture_target` (the server re-binds or ends the stream). Not exercised
  on hardware (no display was changed during the tests).
- **Secure desktops.** `DuplicateOutput` or `AcquireNextFrame` being refused is never worked around: `idle`+`reopen` with
  backoff (0.5 s, 1, 2, 2, ...), and an error and exit after more than six consecutive failures, mirroring
  `Worker.frame`. There is no other capture method inside the worker. Not exercised on a real lock screen or UAC prompt.
- **Parent exit.** Exit on stdin EOF (verified under 2 s in a test), on `stop`, when the process given by `--parent-pid`
  ends (a handle wait; tested with a throw-away parent), and after 30 s without a request. A request that makes no
  progress for 20 s (a hung encoder call) ends the process (the parent kills it after 8 s anyway). Helper threads end
  the process with `TerminateProcess` so a blocked Media Foundation call cannot delay the exit. A pid that cannot be
  opened makes the worker refuse to run.
- **Input validation.** Request lines are read with a 4096-byte cap (stopped as soon as the cap is passed, so memory is
  bounded), parsed by a strict flat-object JSON reader (no nesting, no duplicate keys, no trailing text, 16 fields and 256
  characters per string at most) and checked against the three ops. Any failure is an `error` message and exit code 2
  (tests with seven hostile inputs). Messages carry the `jarvis-common` header cap (64 KB) and the parent payload cap
  (20 MB); an encoded frame over that is an error. The request queue is 8 deep. Command-line arguments are strict (an
  unknown profile or option exits 2).
- **Stream integrity.** One `write_message` per reply under the stdout lock, flushed; `panic = "abort"`. A crash leaves
  at worst a truncated final message that the parent treats as the end of the worker (`EOFError`).
- **Unsafe.** 64 `unsafe {` blocks plus one `unsafe extern "system" fn` (the monitor enumeration callback) across the crate (the proof of concept had 39 blocks): Windows COM, Media Foundation and
  Win32 calls only, each with its invariant in a `SAFETY` comment. New in this step: the `EnumDisplayMonitors` callback
  (the Vec pointer passed through `LPARAM`), the display-config structures (a union member read according to the
  `infoType` discriminant), the `GdiEntry13` function pointer (`transmute` of an exported no-argument function),
  `OpenProcess`/`WaitForSingleObject` on the parent, `TerminateProcess`, `CopyResource`, `IMFShutdown`. Logic, parsing and
  the protocol loop are safe Rust. Mouse pointer step: `overlay.rs` adds 7 `unsafe` blocks (D3DCompile and reading its
  blob bytes, creating shaders and states, uploading the cursor texture from a validated buffer, `GetFramePointerShape`
  into a bounded Vec, and the draw sequence under the device's multithread lock) and `gpu.rs` a few more (render-target
  view of the kept copy). The driver's shape bytes are untrusted: `pointer.rs` (safe Rust) validates type, size, pitch and
  buffer length before any pixel is read (unit tested, including pitch overflow), buffers are capped at 1 MiB, edges at
  512 px. A recount of `unsafe {` after this step gives 72 in the crate. New dependency on the system d3dcompiler_47.dll
  (a Windows component, loaded by name from System32 by the loader's usual search).
- **Fallback.** Native worker error, death or failed start before the first frame: replaced once by the Python worker
  with the same monitor, profile and identify flag, audited as `video_engine / native_fallback` (kind, reason, monitor,
  identify; no content). The `reason` key is deliberate: `message` is a redacted content key in the audit.
- **Not covered.** The hardware encoder MFT is vendor driver code running inside the worker process (the same
  trust boundary as before). The mouse pointer is drawn from Desktop Duplication's own pointer data (no extra capture path). Pause and lock
  interplay is unchanged because the Python server still ends streams on pause, lock, grant removal and the 15-minute
  limit (`jarvis_server/screen.py`); the worker adds no path around them. Privacy Mode does not end a stream: it exists so
  the phone keeps watching the virtual monitor while the PC's screens are detached, and the live view is its heartbeat.
  What refuses while Privacy Mode is on is the PC microphone and camera (`jarvis_server/mic.py` `_environment`, also used
  by `camera.py`). None of this was tested with a live Privacy Mode session.

## `jarvis-audio worker loopback` (PC sound, behind `audio_engine`)

Self-review only, see docs/performance/AUDIO_ENGINE.md ("Security review" and "Consent, authorisation, limits"): the supervisor's
authorisation, grants, opt-in, pause/lock guard and 15-minute limit run before and around any engine; the microphone mode is not
compiled into the default build; the microphone and Talk through PC never use the native worker. Not independently reviewed.
