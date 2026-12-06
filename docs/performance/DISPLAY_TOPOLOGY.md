# Display topology, monitor identity, DPI (native video engine)

Status: implemented and unit-tested; **not** verified on a multi-monitor machine (this PC has one monitor and cannot
identify it, see below). Rust stays optional; Python stays the default engine.

## What "monitor N" means (both engines)
`EnumDisplayMonitors` with the process per-monitor DPI aware (physical pixels), sorted primary first, then x, then y
(stable), then numbered. Python: `video_stream.monitors()`; Rust: `monitor::order_monitors`. A test
(`test_the_display_diagnostic_matches_what_python_reads`) compares `jarvis-video display-info` with the Python list
(index, rectangle, primary, GDI device, effective DPI) and with the CCD paths.

## Identity chain
index -> GDI device name -> exactly one attached DXGI output with that name (all adapters) -> exactly one active CCD
path with that source name and the monitor's rectangle -> its target `monitorDevicePath` (lower-case). Zero or several
matches are refused. A clone (two active paths with one source) cannot be identified and is refused.

## New in this change
- **Identity pin.** In identify mode each worker remembers the first CCD target it proved and every reopen must prove the
  same one. A swapped, re-pointed or unplugged-and-replaced display ends the session with
  "the selected monitor is now a different display than the one authorised" instead of reopening on whatever now has that
  index (Rust: `Engine.pinned`, `monitor::check_pin`; Python: `Worker.pinned`, `IdentityChanged`).
- **No silent substitution.** The Python `Capture` used to fall back to monitor 0 when the index did not exist, also in
  identify mode; it now raises (the Rust worker already refused).
- **Why a capture was lost.** `monitor::classify` compares monitor snapshots (none / reconfigured: size, position, scale,
  primary / count changed / a different display has the number) and the reason is logged with every "capture lost".
  Reconfigured displays reopen with back-off (existing `MAX_FAILURES`), the pin still applies.
- **DPI and rotation.** `display-info` reports per-monitor effective DPI and each path's rotation. Capture is always in
  physical pixels (per-monitor-v2 awareness set before any query); DPI is information for the parent, not used to scale.

## Tests
Rust unit tests: ordering, exactly-one match, topology classification with fake snapshots, pin. Python:
`tests/test_display_identity.py` (pin across reopen, error reply not retry, missing monitor refused) and the display
diagnostic parity test. Real hardware here: one monitor; the pointer test uses the lock-guarded desktop window.

## Not verified (no hardware / by design)
- Two or more physical monitors, mixed DPI, rotated monitors, hot-plug mid-stream: only fake-topology unit tests.
- Identity success: this PC's DISPLAY1 has two active paths (panel CSO1626 and the virtual MTT1337 clone), so
  identification is refused here; `extended_display.status()` reports unsupported.
- Friendly name / EDID are not read (the CCD target path is the identity; names add nothing to the proof).
- Lock screen and UAC: the secure desktop cannot be duplicated by a normal process; capture fails, `lost()` backs off
  and reports `idle/reopen`, then errors after repeated failures. Nothing tries to bypass it.
- Pointer test is timing/desktop sensitive: it failed twice and passed twice while other agents were using the same
  desktop; `pointer.rs` is untouched by this change.
