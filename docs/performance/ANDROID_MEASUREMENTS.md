# Android / end-to-end measurements (Phase 1 package D)

Status 2026-12-06. **No on-phone number exists yet.** Wireless ADB was refused (the port changes whenever wireless debugging is
toggled) and the phone was offline on Tailscale, so nothing could be run on the device. What this change delivers is the
tooling to take those numbers in minutes, plus PC-side numbers for the worker. Nothing below is estimated.

## What was measured (PC only, this PC, 20 s per run, 2026-12-06)

Method: `scripts/run_pc_matrix.py` -> `scripts/measure_native_worker.py`: the real `VideoSession` loop on the real screen with a
full-screen moving picture, immediate acknowledgement, **no network and no phone**. CPU is psutil deltas as a share of one core.
Raw files: `native/benchmarks/android/pc_*.json`. One run per cell, so treat differences under about 10% as noise.

| Profile | Engine (encoder) | fps at parent | Frame pacing p50/p95 ms | Worker CPU | Parent loop CPU | Bytes/frame |
|---|---|---|---|---|---|---|
| smooth 1280/60 | Python (NVENC) | 55.4 | 16 / 32 | 61.1% | 4.5% | 1846 |
| smooth 1280/60 | Rust (Quick Sync) | 58.1 | 16.5 / 18.8 | 13.5% | 4.4% | 2875 |
| low 1280/30 | Python (NVENC) | 30.2 | 31 / 47 | 34.1% | 1.6% | 2071 |
| low 1280/30 | Rust (Quick Sync) | 29.6 | 33.2 / 34.9 | 6.0% | 2.1% | 2730 |
| high 1920/60 | Python (NVENC) | 48.6 | 16 / 32 | 85.3% | 3.0% | 2081 |
| high 1920/60 | Rust (Quick Sync) | 58.0 | 16.6 / 19.1 | 12.3% | 3.4% | 4591 |
| balanced 1920/30 | Python (NVENC) | 30.3 | 31 / 47 | 55.4% | 2.4% | 2379 |
| balanced 1920/30 | Rust (Quick Sync) | **23.0** | 33.2 / 35.5 | 4.8% | 1.8% | 4270 |

Read with care:

- The two engines use **different encoders** (Python path: NVENC on the RTX; Rust path: Quick Sync on the Intel GPU) and different
  capture paths. The worker-CPU column is therefore *not* a like-for-like encoder comparison and must not be quoted as an
  "equivalent CPU reduction"; GPU load is not in it either. The frame-pacing and fps columns are comparable.
- Rust at 1080p/30 delivered 23 fps in this run, below the 30 target; the other Rust cells met their target. Not investigated
  further here (one run; another benchmark was holding the shared lock right after this one finished, so it may have been
  contention, but that is a guess). Re-run before drawing a conclusion.
- Rust bytes/frame is higher (the Quick Sync rate control spends more bits per frame on this moving test picture).
- The `video_engine` setting was never touched (still `python`); the engine was chosen inside the measuring process only.

## What could not be measured, and why

| Item | State |
|---|---|
| Android-rendered fps, decode time, end-to-end input latency on the phone | not measured: phone unreachable by ADB and Tailscale |
| Direct Wi-Fi vs Tailscale vs WireGuard video quality | not measured (see `docs/connect/NETWORK_ROUTES.md`) |
| 1080p vs 720p quality *as seen on the phone* | not measured |
| Long-duration streaming, interruption recovery on the phone | not measured |

Rust stays non-default until these pass on the real device (owner's rule).

## How to measure on the phone (five minutes)

1. Install nothing new: open the phone's live view page in the Jarvis app with `?stats=1&probe=1` appended to the page address
   (the page ignores the flags unless present).
2. On the PC run `python scripts/latency_probe_window.py` (full-screen black/white window that flips on pointer *moves*); leave the
   live view open on that monitor for 2 minutes.
3. `python scripts/read_client_stats.py --json android.json` prints, per route/engine/profile: fps the phone really drew,
   decode p50/p95, round trip to the PC (own ping), frames lost, queue depth, resolution, kbit/s and **input-to-pixel
   latency** (pointer nudge -> change visible in a decoded frame).
4. Repeat per profile (`high`, `smooth`, `balanced`, `low`) and per engine by switching `video_engine` in Settings yourself, then
   set it back to `python`.

## What was built

- `jarvis_core/client_stats.py`, the `cstats`/`cping` handling in `screen_video`, and `GET /api/v1/diag/client-stats` (this PC only).
- Page-side reporter and probe in `voice_call.html` (opt-in, numbers only, pointer moves only).
- `scripts/latency_probe_window.py`, `read_client_stats.py`, `measure_routes.py`, `run_pc_matrix.py` (benchmark lock: PID + time,
  stale after 20 min or dead PID, 5-minute wait, always released).
- `tests/test_client_stats.py` (24 tests: sanitising, rate limit, bounds, route labels, opt-in socket behaviour, page opt-in and
  moves-only checks).

## Security findings

- Reports are only read from a socket opened with `stats=1`, after sign-in and `screen.view`; allow-list of numeric fields,
  2 KB cap, 1/s, 300 in memory, nothing on disk, no pixels or text.
- The read-back route is this-PC-only and in the route-inventory allow list.
- The probe sends `screen/input` `move` only, so it needs the phone's existing `screen.input` grant; it cannot click or type.
- Remaining: the page-side flag is URL-controlled (anyone able to open the page can turn on reporting of their own numbers; no
  other party's data is involved).
