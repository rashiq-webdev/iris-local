# Native video engine: robustness (package A, 2026-12-06)

Branch `native-robustness`, from `082974c`. Measured on the owner's PC (Intel Quick Sync encoder, one Windows session).
Rust stays opt-in (`video_engine` default `python`); nothing here changes that.

## 1. Resource growth on repeated profile changes: found and fixed

**Harness:** `scripts/soak_profiles.py` drives the real server-side `VideoSession` (spawn, `set_profile`, forced keyframe)
through every profile in turn and samples, for the worker process tree and for the server side, private bytes, handles,
threads, GDI and USER objects; it fits a line and prints the slope per 1000 profile changes. It uses a temporary data
folder (settings, audit log and worker log of the owner are untouched) and the shared benchmark lock
(`%TEMP%\jarvis-bench.lock`: "pid unixtime", stale when the pid is gone or after 20 minutes, waits at most 5 minutes, holds it
only while measuring). `scripts/handle_types.py` counts a process's handles by object type; `jarvis-video open-soak N
pipeline|encoder|both` opens and releases the scaler or the encoder N times and prints handle growth (a diagnostic).

**Before (Rust worker, 150 profile changes, 30 s):** worker handles 522 -> 949 (about 2.85 per change, slope +2991 per 1000
changes), worker private bytes 183 -> 227 MB. Server side flat.

**Cause**, bisected with `open-soak` and the handle-type diff: three kernel handles (one Event, one registry Key, one
WaitCompletionPacket) per profile change, from `IMFActivate::ActivateObject` on the hardware encoder MFT. The scaler pipeline
alone leaked nothing (+4 handles over 60 cycles); enumeration alone is flat; `ActivateObject` followed by `ShutdownObject`
(tried first) still leaked; creating the same MFT with `CoCreateInstance` from the CLSID in the activation object's
`MFT_TRANSFORM_CLSID_Attribute` leaked nothing.

**Fix** (`native/crates/jarvis-video/src/encoder.rs`): create the MFT from its CLSID; `ActivateObject` (and its
`ShutdownObject` in `Drop`) remain only as the fallback for an MFT with no creatable CLSID.

**After:**

| Run | Cycles | Worker handles | Worker private bytes | Server handles / private |
|---|---|---|---|---|
| `open-soak 100 encoder` | 100 | +105 once while the driver loads, then flat (0 growth from cycle 40 to 100) | n/a | n/a |
| `soak_profiles.py --engine rust --cycles 300` | 300 | 519 -> 520 | 184 -> 229 MB | 193 -> 194 / 13.2 -> 13.1 MB |
| `soak_profiles.py --engine rust --cycles 1200` (220 s) | 1200 | 519 -> 516 (slope -2.1 per 1000) | 183 -> 223 MB, see below | 188 -> 188 / 13.0 -> 13.0 MB |

Private bytes: the first profile change costs about +32 MB (a second encoder session and its pool; 183 -> 215 MB by change
79). From there the series is a plateau with noise (215-239 MB across changes 79-1149, last sample 223 MB); the least-squares
slope over the whole run (+23 MB per 1000 changes) is dominated by that first step and the noise, not by a steady climb.
GDI and USER objects: 0 and 4 throughout. Threads: 17 -> 12 (not growing). The 15-minute run below (2056 changes) shows the same plateau.

## 2. Native worker crash recovery

Before: a native worker that died, hung or sent garbage after its first frame ended the viewer's video (`EOFError` -> the
tiles stream); the fallback to Python existed only before the first frame.

Now (`jarvis_core/video_stream.py`): a native failure (death, pipe EOF, a hang killed by the 8 s watchdog, an impossible length,
non-JSON, an impossible payload size, a truncated payload) at any point is replaced **once per session** by the Python
worker, which starts with a keyframe on the viewer's current profile. The failed process is killed and reaped (no zombie), the
viewer slot is kept, the audit gets `native_fallback` with kind `exit` or `exit_midstream` and a short reason (no content),
and the viewer's stats message and the end-of-stream audit carry `fallback: "<kind>: <reason>"` next to `backend`. A second
failure in the same session is not hidden: it ends the stream as before. An `error` answer after a delivered frame is still
passed on as an error (not replaced).

Circuit breaker: three native failures within ten minutes make `choose_engine` return Python, with the reason
("the native video worker failed 3 times in 10 minutes; using the Python worker for a while") in Settings and the worker
log, so a broken native worker is not restarted in a loop. It clears after the window.

## 3. Reconnects, interruptions and slow consumers (`tests/test_screen_video_storm.py`)

- A viewer that never acknowledges receives exactly one ack window of frames; capture waits and stays stopped (no queue
  growth); a lost ack is reset after `_LOST_ACK_SECONDS` and counted.
- 5000 `ack` messages with nothing in flight are ignored.
- A stalled socket write ends the session within the write timeout; a failing send, a dropped connection and a worker that dies
  all stop the worker (`close` called once) and write the end-of-stream audit.
- A storm of 8 connect/drop cycles on real (synthetic) workers leaves no running worker, no zombie child and both viewer slots
  free; a third viewer is refused and a slot is reusable after one leaves.

## 4. Privacy Mode

Privacy Mode detaches the physical screens and keeps the virtual monitor; the stream uses the viewer's connection as its
heartbeat every 2 s. Found and fixed: an `OSError` from the heartbeat file write (locked or full disk) ended the stream task;
it is now counted (`heartbeat_errors` in the end audit) and the stream continues (Privacy Mode ends itself when the beat
lapses, which is the safe direction). Test: `PrivacyMode` in the storm tests. **Not verified live:** toggling Privacy Mode
detaches the owner's real screens, so no live check was made unattended; the stream-on-the-virtual-monitor behaviour with the
native worker (monitor re-resolution after a topology change) is covered by package B, not here.

## 5. Python fallback matrix

`tests/test_native_video_engine.py`: engine selection (python / auto / rust x exe present x accepted, capability failure,
breaker), failure kinds (cannot start, dies, error answer, idle then error, died after a frame, garbage x4, hang, second
failure, error after a frame), identify flag and current profile carried to the fallback, viewer slot kept and released,
audit content limited to kind, reason, monitor and identify.

## 6. Long runs

15 minutes, Rust worker, 2056 profile changes (`--minutes 15 --pause 0.3`), 0 errors, every change answered with a keyframe:
worker private bytes 184 -> 217 MB (one-time +38 MB step in the first minute, then 217-234 MB with no trend; slope +5.4 MB per
1000 changes over the whole run), handles 519 -> 520 (range 513-522), threads 17 -> 12, GDI 0, USER 4 -> 5; server side private
bytes 12.3 -> 13.2 MB, handles 189 -> 188. The handle count is flat and the memory plateaus; the 2-hour run (below) is the test
for slow growth.

2 hours:

    python scripts/soak_profiles.py --engine rust --minutes 120 --sample 30 --json soak-rust-2h.json

(the owner's PC must be idle; the script takes the benchmark lock and writes nothing outside a temporary folder and the JSON).

**2-hour result (2026-12-06, Rust worker on Intel Quick Sync, no viewer attached, 11:40 to 13:40 wall clock):** 37,647 profile changes in
7200 s, 37,647 frames, 0 errors, 240 samples (raw: `data/soak-rust-2h.json`). Worker: handles 517 -> 520 (slope -0.01 per 1000
changes), threads 17 -> 13, GDI 0 -> 0, USER 4 -> 5. Server: private 13.0 -> 13.1 MB, handles 192 -> 191, GDI 0, USER 1. Worker private
bytes 181.7 -> 259.7 MB: a step of about 70 MB in the first ten minutes (the 15-minute run saw +32 to +38 MB; the larger step is not
explained), then a band of roughly 256-282 MB for the rest of the run with no visible upward trend (fitted slope +0.31 MB per 1000
changes, driven by that early step; the step and any slow growth were not separated statistically). No handle, thread, GDI or USER
growth over 2 hours. Not covered: the Python worker was not soaked for comparison, no real phone or viewer was attached, Privacy Mode
was not exercised, only the Intel Quick Sync path ran.

## Limitations

- Private bytes after the first change are a noisy plateau (about +-10 MB); steady growth under about 1 MB per 100 changes cannot
  be excluded from a 15-minute run.
- Intel Quick Sync only: the CLSID creation path was not tried on NVENC or AMD MFTs (the fallback to `ActivateObject` covers an
  MFT without a CLSID, but a driver that leaks in both paths is not excluded).
- If the CLSID-created MFT is refused by a driver that needs activation, the fallback leaks as before (three handles per change);
  the worker is per viewer session and a session is limited to 15 minutes, which bounds it.
- No live Privacy Mode check; no Android-side reconnect measurement (package E).
- Python worker soak was not measured here.
