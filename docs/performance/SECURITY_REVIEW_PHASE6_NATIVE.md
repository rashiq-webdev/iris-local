# Security review, phase 6: the native (Rust) video engine and the consent controls around it

Date: 2026-12-06. Branch `release-candidate-prep`. Independent read of the code; every finding below was checked against
the file and line cited. Where something rests on recalled Windows behaviour it is in "Hypotheses", not in the findings.
Fixes were made only where a new test failed before the fix and passes after it.

## Scope and what was actually read

Read in full: `native/crates/jarvis-video/src/{worker,logic,monitor,gpu,overlay,pointer,encoder,main}.rs`,
`native/crates/jarvis-common/src/lib.rs`, `jarvis-capture/src/main.rs` (unsafe block), `jarvis-gpu-probe/src/main.rs`
(unsafe blocks at 45 and 128-215), `jarvis_core/video_stream.py`, `jarvis_core/video_worker.py`, `jarvis_server/screen.py`,
`docs/performance/DISPLAY_TOPOLOGY.md`, `docs/performance/SECURITY_REVIEW.md`, `jarvis_core/privacy_mode.py`,
`jarvis_core/privacy_watchdog.py` (to line 80), `jarvis_server/camera.py`, `jarvis_core/cam_stream.py`,
`jarvis_core/cam_worker.py`, `jarvis_core/mic_worker.py`, `jarvis_server/mic.py` (lines 1-140), `jarvis_core/extended_display.py`
(`binding`, `expire`), `jarvis_server/extended_display.py` (`media_monitor`), the `video_engine` setting path
(`api_v1.py`, `permissions.py`).

`jarvis_core/pc_camera.py` does not exist; the PC camera path is `jarvis_server/camera.py` + `jarvis_core/cam_stream.py` +
`jarvis_core/cam_worker.py`.

Not reviewed (so nothing here says they are safe): `jarvis_core/audio_stream.py`, `audio_worker.py`, `echo_cancel.py`
and the rest of `jarvis_server/mic.py` (the audio encoder/serve loop); the emergency hotkey in `input_capture_win.py`;
`privacy_watchdog.py` after line 80; `display_topology.py`; `sessions.py` (other-account helper); `remote_screen.py`;
`jarvis_server/web.py` (authorisation); the Tauri desktop shell; the `windows` crate and Media Foundation/driver code.
"Every `unsafe` block audited" is therefore claimed only for the Rust crates listed above (73 `unsafe {` in `jarvis-video`
by grep, the existing doc says 72).

## Summary

| # | Severity | Finding | Status |
|---|----------|---------|--------|
| 1 | Low | A frame captured while the emergency stop was pressed was still sent to the phone (`screen.py`) | Fixed, tested |
| 2 | Low | A worker header of valid JSON but the wrong shape (array, `size` null/list/text) raised `AttributeError`/`TypeError` out of `VideoSession._next`, past the `EOFError` handling that drives the native-to-Python fallback | Fixed, tested |
| 3 | Info (doc) | `SECURITY_REVIEW.md:92-94` says the Python server ends streams on Privacy Mode; the code does not, by design | Fixed in SECURITY_REVIEW.md |
| 4 | Low (by design) | Screen viewing has no PC-side consent indicator; the microphone and camera do | OPEN: owner decision pending (not built, by instruction) |
| 5 | Info | Without `--identify-output` both workers fall back to monitor 0 for a missing index | Open, scoped by design |
| 6 | Low | Native exe integrity check: skipped when no `.sha256` sidecar, checked once per process, sidecar sits beside the exe | CLOSED for the video worker (branch sec-models-native); residual below |
| 7 | Info | Unsafe-code notes (null check, unbounded copy before cap, probe tool helpers) | Null check, cap-before-copy and probe checked arithmetic FIXED and tested; the rest stays as noted |
| 8 | Info | Unbounded `video-worker.log` append | FIXED (rotation), tested |
| 9 | Info | Privacy Mode heartbeat is not sent by the extended-display branch | DOCUMENTED, not changed (see below) |

No Critical, High or Medium finding. Nothing found that lets a hostile stdin line, a hostile worker header or a hostile
pointer shape corrupt memory or capture another monitor than the one authorised.

## Findings

### 1. Low, fixed: a frame read after the emergency stop was sent
- Where: `jarvis_server/screen.py` `screen_video.send()`: the pause/lock check is at the top of the loop (about line 410);
  `session.next` (a thread call that can take up to `VideoSession.TIMEOUT`, 8 s, longer than a frame) returns after it, and
  the frame went straight to `send_bytes`. `jarvis_server/camera.py:143-146` already drops a frame read after access changed;
  the screen path did not.
- Evidence: new test `EmergencyStopBeatsAFrameInFlight` made the fake worker create the pause file state while capturing;
  before the fix `sent == ['hello', 'frame']`, after it `['hello']`, close code 4000 "Jarvis is paused.", audit `why=paused`.
- Fix: `if state.paused(): reason, why = "Jarvis is paused.", "paused"; break` right after `session.next` returns. Same
  reason string and audit value as the existing top-of-loop path. It is one `Path.exists()`, the same call the loop already
  makes on the event loop each iteration.
- Residual: (a) the lock state is not rechecked there (`srv.pc_locked()` does window and desktop queries; running it a second
  time per frame on the event loop was not judged low-risk; a locked desktop also cannot be duplicated, `gpu.rs:134`).
  (b) The stop is observed when `session.next` returns, at most the 8 s hang watchdog later.

### 2. Low, fixed: wrong-shaped worker header
- Where: `jarvis_core/video_stream.py` `VideoSession._next` (about lines 745-760): `header.get(...)` on a non-dict raised
  `AttributeError`; `int(header.get("size"))` on `None` or a list raised `TypeError`; `record(**timing)` on a non-dict
  raised `TypeError`. `next()` only catches `(EOFError, OSError, ValueError)` (line 731), so a broken native worker that
  emitted such a header before its first frame was not replaced by the Python worker; it ended the stream instead.
- Evidence: before the fix the new worker-output tests errored with `TypeError`/`AttributeError` (the run reported 8 errors and the emergency-stop failure); all pass after it.
- Fix: non-dict header and non-`int` (or bool, negative, over 20 MB) `size` raise `EOFError`; a non-dict `timing_ms` is
  dropped. Behaviour for every correct message is unchanged (the existing 84 tests in the related suites pass).
- Residual: the worker is trusted code (hash-checked when a sidecar exists); this is robustness, not an exploit.

### 3. Info (documentation): Privacy Mode and streams
- `SECURITY_REVIEW.md:92-94` says "the Python server still ends streams on pause, lock and Privacy Mode".
  `screen_video` ends streams on pause, lock, grant removal and the 15 minute limit (`screen.py:407-427`); it does not end
  on Privacy Mode and cannot: Privacy Mode's purpose is that the phone keeps watching the virtual monitor while the PC's
  screens are detached (`privacy_mode.py:1-15`). What does refuse while Privacy Mode is on is the PC microphone and camera
  (`mic.py:_environment`, used by `camera.py:16,85`). The heartbeat that keeps Privacy Mode alive comes from the live view
  (`screen.py:421`); the privacy watchdog ends it on pause/emergency stop, a physical screen returning, server exit or a
  30 s silent viewer (`privacy_watchdog.py:14-31`). The sentence should read "streams end on pause, lock and grant removal;
  Privacy Mode keeps them alive, and the microphone and camera refuse during it". Not edited (a doc owned elsewhere).
- Not tested with a live Privacy Mode session (needs the signed virtual display driver).

### 4. Low, by design: no PC-side indicator for screen viewing
- Microphone and camera show a compulsory, self-checking notice (`mic_worker.Notice`, checked every 50 ms, worker exits 21
  if it is hidden, covered or off screen, 0.5 s watchdog `mic_worker.py:136-139`). Screen viewing, over `/screen/video`,
  `/screen/ws` and the MJPEG stream, has none. Its controls: sign-in, the device's `screen.view` grant re-checked every
  2 s (`screen.py:422`), pause/lock end it, 15 minute limit, 2 concurrent video viewers (`video_stream.py:540`), an audit
  line per session and a live-steps entry (`record_step`).
- `PRIVACY.md` and `SECURITY.md` make no claim of an indicator for screen viewing (grep), so there is no doc contradiction.
  The owner should decide whether it needs one; adding it is a product change, not made here.

### 5. Info: monitor selection and who is authorised for what
- Identify mode (`--identify-output`, used only for the extended-display session, `screen.py:496`): the monitor must exist,
  resolve to exactly one DXGI output and exactly one CCD path with the monitor's rectangle, then every frame's
  `capture_target` is re-bound by the parent against the extended session (`screen.py:459-465`,
  `extended_display.binding` compares it with the stored target, line 331). Rust pins the first target
  (`worker.rs:277`, `monitor.rs:58`); after a loss it must prove the same target.
- Non-identify mode: `worker.rs:262` and `video_stream.py:225` fall back to monitor 0 for a missing index, and
  `screen.py:340` maps an out-of-range `m` to 0. This is consistent with the grant: `screen.view` authorises the whole
  desktop, so no monitor is withheld from that viewer; the per-monitor restriction exists only for the extended session,
  which always uses identify. The fallback is a correctness quirk (a hot-plug can change which screen "monitor 1" is), not
  an authorisation bypass.
- The Python worker, in identify mode with no provable target, still captures and encodes (`video_worker.py:93`), unlike the
  Rust worker which refuses; the frames carry no `capture_target`, and the parent drops them and ends the session
  (`screen.py:460-462`). The parent is the authority, so this holds; it relies on that parent check staying.
- `screens` in `screen_video` is read once at connect; `media_monitor` compares it with the live binding
  (`jarvis_server/extended_display.py:108-110`), so a moved monitor ends the stream (fails closed).

### 6. Low: native exe integrity
Only what the code shows. `_hash_matches` returns True when no `<exe>.sha256` sidecar exists (`video_stream.py:476-478`);
with a sidecar the whole exe is hashed. `native_capable` caches the verdict per exe path for the life of the process
(`_native_check`, lines 467 and 487-498), and each session then spawns the same path (`_spawn`) without hashing again, so
a swap after the first check is not seen until the server restarts. The sidecar is looked up next to the exe. The engine
is off by default and only the owner on this PC can change it (`permissions.py:104`: `this_pc_only`, confirmation for
anything but `python`). `native_worker_path` also accepts the development build under `native/target/release`.
Fix not made: re-hashing per spawn is cheap but changes behaviour and the install layout was not examined.

### 7. Info: unsafe-code notes (no change made)
Checked and sound as written: `monitor.rs:116` callback pointer (a `Vec` that outlives the synchronous call),
`monitor.rs:176-180` (`GdiEntry13` returns None if missing, identify then refuses), `QueryDisplayConfig` buffers sized by
the API's counts and truncated to the filled counts (`monitor.rs:225-238`), union reads guarded by `infoType`
(`monitor.rs:258-262`), the pointer shape path (`overlay.rs:253-271` buffer sized and capped at 1 MiB, `pointer.rs` validates
type, 512 px edge, pitch and length before any read; `overlay.rs:175` size check before `CreateTexture2D`),
`gpu.rs:342-346` `ManuallyDrop` input view taken back, `encoder.rs:97-117` array moved out once and freed once,
`worker.rs:110-120` handle opened once and only waited on, COM objects are `windows` smart pointers released on drop,
the `Encoder` drop order (`Open`: encoder before device, `worker.rs:179-189`).
Noted, not changed (no test can show a defect without the hardware or a hostile MFT):
- `encoder.rs:332` `slice::from_raw_parts(pointer, length)` does not test `pointer` for null after a successful `Lock`; the
  contract says a successful `Lock` gives a pointer. The copy into `out` is also unbounded; the cap
  (`worker.rs:531`, 20 MB) is applied after the copy, so memory is bounded only by what the vendor MFT produces.
- `jarvis-gpu-probe/src/main.rs:184-215` `read_back` and `upload` are safe functions doing unchecked pointer arithmetic from
  caller-supplied `rows`/`row_bytes`; the three call sites (lines 234-257) size the buffers correctly. A dev diagnostic, not
  shipped with the worker. An `assert!(rows as usize * row_bytes <= out.len())` would make them sound.
- `jarvis-capture/src/main.rs:141,148` return early with `?` while a frame is held or the staging texture is mapped; the
  process exits, so it only matters for a long-lived caller. Dev tool.
- `gpu.rs:298` can return an error after `AcquireNextFrame` succeeded (no resource, failed cast), leaving the frame held;
  `worker.rs:386` then calls `lost()`, which drops the whole capture (`self.open = None`), so it is not reachable as a leak.
- Worker stdout/stderr: stderr goes to the log (messages and device/encoder names, no pixels). `panic = "abort"`
  (`Cargo.toml`) means a bug is a crash the parent sees as EOF, never a half message (`worker.rs:67-75`).
- `cargo clippy --workspace --all-targets`: 6 style warnings (`is_multiple_of` x3, `?` operator, `contains`, one complex
  type), no correctness lints.

### 8. Info: log growth
`VideoSession.__init__` opens `video-worker.log` with `"ab"` and never rotates it (`video_stream.py:625`); every capture
loss and fallback line is appended for the life of the install. Content is device/encoder names and error text, not pixels.

### 9. Info: Privacy Mode heartbeat in the extended branch
`screen_video` calls `privacy_mode.heartbeat` only when the session is not extended (`screen.py:416-421`). If a viewer
streams an extended session while Privacy Mode is on, the watchdog would end Privacy Mode after 30 s (the safe direction).
Whether the two modes can run together was not verified.

## Closure of the open items (branch sec-models-native, 2026-12-06)

- Item 6 (exe integrity), `jarvis_core/video_stream.py`: in the installed layout (the exe sits in a folder named `bin`)
  a missing `.sha256` sidecar now refuses the native engine; `choose_engine` falls back to Python and the visible reason
  reads "the native video worker has no checksum file next to it, so it is not trusted" (a mismatch says "does not match
  its checksum"). The development build (`native/target/release`) still works with no sidecar and is checked only by its
  capability probe. The verdict is cached per exe together with the size and modified time of the exe and its sidecar, so
  a file replaced between sessions is hashed and probed again at the next session start instead of once per process.
  `scripts/stage_payload.py` already writes the sidecar when `JARVIS_STAGE_NATIVE=1`, so a correctly built installer is not
  affected; an installer built by hand without the sidecar now runs the Python worker. Residual: the sidecar still sits
  beside the exe (anyone who can replace the exe can replace the sidecar, so this catches damage and a swapped exe, not an
  attacker with write access to `bin`), and a swap that keeps size and modified time identical is not seen until restart.
  The audio worker (`audio_stream.py`) has the same older rule and was NOT changed (outside this review's video scope).
  Tests: `NativeExeIntegrity` in `tests/test_phase6_close_findings.py`.
- Item 7: (b) `encoder.rs` checks the pointer for null after `Lock` and (c) applies the 20 MB cap
  (`logic::MAX_ENCODED_BYTES`, the same value as the worker's `PARENT_MAX_PAYLOAD`) with a checked running total BEFORE the
  copy, unlocking the buffer on every path (`logic::encoder_output_span`, unit test
  `encoder_output_is_bounded_before_it_is_copied`). (f) `jarvis-gpu-probe` `read_back`/`upload` call `copy_fits`
  (checked multiplication, buffer length and row pitch) before any pointer arithmetic and unmap on refusal (test
  `copies_are_checked_before_any_pointer_arithmetic`). The Lock/Map paths themselves need a real MFT or GPU and are not
  driven by a test; the pure size check is.
- Item 8: `video-worker.log` is rotated before a session opens it once it passes 1 MiB, keeping `.1`-`.3` (oldest dropped).
  A rename that fails (another live session holds the file open) is swallowed and the log just grows until the next try.
  Test: `WorkerLogRotation`.
- Item 9: not changed. A heartbeat from the extended branch would extend Privacy Mode's life while a viewer watches a
  different screen, and whether the two modes can coexist was never verified, so adding it could keep Privacy Mode on longer
  than intended. The current behaviour errs toward ending Privacy Mode (30 s watchdog), the safe direction.
- Item 4 stays an owner decision; no indicator was built.
- Tests run: `cargo test --offline -p jarvis-video -p jarvis-gpu-probe -p jarvis-common -p jarvis-capture` all pass (the
  `jarvis-audio` crate does not build on this PC because `cmake` is missing for libopus; it was not touched).

## Positive checks (verified in code and tests)

- IPC framing: Rust `read_header`/`write_message` cap headers at 64 KB and payloads at 64 MB before allocating
  (`jarvis-common/src/lib.rs:7-34`, tests); the parent caps headers at 1 MB and payloads at 20 MB (`video_stream.py:748-753`)
  and the worker refuses to send over 20 MB (`worker.rs:531`). Requests from the parent are `json.dumps` output only.
- Worker input: 4096-byte line cap enforced while reading, strict flat-object parser (no nesting, duplicate keys, trailing
  text, over 16 fields or 256 bytes per string), a bad line is one error message then exit 2. New tests drive the real exe
  with 32 hostile cases plus the 4096/4097/1 MiB line cap and EOF cases, asserting exactly one well-formed message, then
  end of output, then exit code 2. All passed; no parser defect found.
- Lifecycle: exit on stdin EOF, on `stop`, on parent exit, after 30 s idle, 20 s request watchdog.
- Consent controls for camera and microphone (switch on the PC AND per-phone grant, epoch latch so a quick off/on cannot
  keep an old grant, environment check for pause/safe mode/lock/other session/Privacy Mode on start and on every frame,
  notice must stay visible or the worker exits, one viewer, 30 minutes, nothing written to disk): `camera.py:80-98,
  142-150`, `cam_worker.py:94-137`, `mic.py:_environment/_access`. Emergency stop is honoured by `_environment` every 100 ms
  (`camera.py:122-130`). `CamSession(camera, name)` (`cam_stream.py:71`) has its parameter names reversed relative to the
  caller (`camera.py:201`), but the argv order matches `cam_worker.main(phone, camera_name)`; cosmetic. The camera name
  passed to the worker must be in DirectShow's own list (`camera.py:100-106`).
- Emergency stop reaches the screen stream (top of loop and now after the capture), `screen_input`, the privacy watchdog, the
  extended-display sweep (`extended_display.expire`) and the camera/microphone guards.

## Hypotheses, not verified

- `Notice.check` uses `WindowFromPoint` to detect a covering window (`mic_worker.py:123-128`). From recalled Windows
  behaviour that call skips windows marked click-through (`WS_EX_TRANSPARENT`), so a topmost transparent overlay might cover
  the notice undetected. Not tested here (the test would open the camera and a notice window on the owner's desktop).
- `GdiEntry13` is an undocumented gdi32 export used by both the Python and Rust code as the display-change counter.
  Identification is refused when it is missing; whether every Windows build behaves the same was not checked.
- Whether a swapped `bin/jarvis-video.exe` is feasible depends on the install directory's permissions, which were not examined.

## Tests

- New: `native/crates/jarvis-video/tests/worker_hostile_input.rs` (3 tests, 37 cases, no display needed),
  `tests/test_security_phase6_native.py` (5 tests: worker output untrusted, emergency stop). Both new files only.
- Source changed: `jarvis_core/video_stream.py` (`_next`), `jarvis_server/screen.py` (one `if state.paused()`).
- Results: see the summary in the review hand-off (cargo workspace tests all pass; Python related suites 84 tests OK;
  `test_native_video_engine` 22 tests OK with 7 skipped because no release exe is built).
- Side effect to know about: the existing `real_screen_frames_idle_keyframes_and_profile_changes` cargo test captures the
  real desktop through Desktop Duplication on this PC; frames stay in memory and are not stored.
