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

## Update 2026-12-06 (evening): phone run attempted, phone not reachable; 1080p Balanced Rust re-run

**Phone-side measurements: NOT MEASURED.** At the start of the session `adb devices` (server on 127.0.0.1:5038) listed no device, the
Windows PnP list showed the Realme GT 6T entries as not present (USB unplugged or USB debugging off), 192.168.1.6 did not answer
ping (the PC was on a different network), a single ping to the WireGuard address 10.77.0.3 answered early on but not later, and
Tailscale listed the phone as offline (last seen 3 days). Without ADB the debug build could not be installed and the WebView could
not be driven, so every phone-side item below is NOT MEASURED: fps drawn, decode, round trip, input-to-pixel latency, kbit/s per
route (LAN / WireGuard / Tailscale), phone CPU / temperature / dropped frames, the 5-minute stability runs, and the worker-kill
recovery test. Nothing on the phone or in the live install was changed.

**PC-only re-runs** (60 s each, `scripts/measure_native_worker.py`, shared benchmark lock held, nothing else heavy running,
release build from main b876d42; raw files `docs/performance/data/android-2026-12-06-pc_*.json`):

| Profile | Engine | Run | fps at parent | Pacing p50/p95 ms | Worker CPU (one core) |
|---|---|---|---|---|---|
| balanced 1920/30 | Rust | 1 / 2 / 3 | 29.55 / 29.53 / 29.56 | 33.3 / 36.4 | 6.7% / 6.7% / 6.4% |
| balanced 1920/30 | Python | 1 / 2 | 30.09 / 30.08 | 31 / 47 | 44.8% / 43.9% |
| high 1920/60 | Rust | 1 | 58.05 | 16.7 / 19.2 | 12.6% |
| low 1280/30 | Rust | 1 | 29.52 | 33.3 / 36.6 | 6.6% |

**Investigation of the earlier 23 fps (Rust, 1080p/30):** it does NOT reproduce. Three runs gave 29.5 fps (about 1.5% under target, the
same shortfall as Rust 720p/30 at 29.5). The earlier run was taken just before another benchmark took the shared lock, so
contention is the most likely explanation, but that is inferred, not shown. Reading `native/crates/jarvis-video/src/logic.rs`
(`Schedule::delay`) and `worker.rs`: the next frame is scheduled from `acquired_at` of the previous frame, then the worker waits for a
new desktop frame, so the period is slightly longer than the interval; this accounts for the steady 29.5 (not for 23). Proposal
only, no code changed: schedule from the due time (previous due + interval) instead of the acquire time to reach 30.0.
The worker CPU is not comparable across engines (NVENC vs Quick Sync; GPU load not recorded).

**Not tested:** multi-monitor, DPI scaling, Privacy Mode (not toggled, per instructions). Fallback to Python with the exe absent
is the state of the live install (no `bin\jarvis-video.exe`); it was not exercised with a phone viewer.

Note: the owner's settings were `video_engine=auto` and `video_engine_native_accepted=true` at the start (not `python`); they were
not changed. With no exe installed the Python worker serves every session.

## Update 2026-12-07: first real-phone attempt (Android 16 phone, USB debugging): smoke partly done, NO streaming numbers

**Result: no on-phone fps, decode, latency, bandwidth or Rust-versus-Python numbers were obtained.** Two things stopped the run; neither is
a Jarvis defect that was proven, and nothing on the phone or the PC was left changed.

What was checked (installed build 2.0.0, fast build of main ba71510, compiled for speed):

| Check | Result |
|---|---|
| App opens, tabs Home / AI / Devices / Activity / Settings render | PASS (Home, AI, Devices, Settings seen; Activity not seen) |
| Still paired | PASS: Settings shows "Paired"; the PC audit log shows the phone's own device status and calls requests being answered |
| Home shows "PC online" | **FAIL at the time of the run: "PC unreachable"; Devices "Could not load PC status"** |
| Companion Settings entry and its explanation | NOT CHECKED (screen locked before reaching it; Companion was not touched) |
| FATAL / ANR from the app in this session | none in the crash buffer or the app's logcat; the phone's dropbox holds one older app crash (2026-12-05, `java.net.SocketException: Socket is closed` at `LanProxy.handle`, line 129) that predates this run and is worth a look |

Why the status failed: the route the app uses is the WireGuard tunnel address behind the PC's DNS name. Over that route most HTTPS
requests stalled (curl from the phone shell: 9 of 12 requests hit the 10 s cap; the app's own 5 s read timeout therefore ends in
"unreachable"). The same PC answered the home-network listener in under 100 ms, 6 of 6. The phone's Wi-Fi to the router showed 5-25%
packet loss and the tunnel round trip was 70-340 ms against about 6 ms on the LAN, so the tunnel, not the PC or the app, was the weak
part. The app only uses the home-network route after a service probe marks it verified, which did not happen on this app start.
Tailscale showed the phone offline. USB `adb reverse` is not usable with this app: it connects to the stored PC address, and
changing that address would sign the phone out. Not investigated further (ICMP is dropped by the PC, so ping loss figures are not
meaningful on their own).

Why the measurement was not possible even with a working route:

1. The installed app is not debuggable and loads the live view at a fixed address, and the page only reports its own stats when opened
   with `?stats=1`. The app has no deep link or extra that adds it (the only link it accepts is the pairing link), so the page cannot be
   opened with stats from the installed build. Decode time, round trip and input-to-pixel latency stay NOT MEASURED until a
   debug build (or a setting that turns stats on) exists. PC-side per-session fps, acknowledgement p50/p95 and engine are still
   written to the audit log on every session and could be used.
2. The phone locked itself (secure lock screen) during the first minutes because "stay awake while charging" was off; I started
   `svc power stayon usb` only after that. The lock could not be, and was not, bypassed, so the app could not be brought forward.
   For a next run: unlock the phone, set stay-awake yourself, and keep the screen unlocked.

Restore: the stay-awake setting was returned to its original value (0); the device temporary files were removed; no adb forwards were
added; the PC's `video_engine` / `video_engine_native_accepted` settings, the live `bin` folder and the benchmark lock were never touched.


## Update 2026-12-07 (second run): real phone, USB-powered, home Wi-Fi LAN route

Phone: Android 16, USB-powered at 98-100% battery, 38-40 C throughout. Route: the PC's LAN address, port 8766 (about 90 ms).
The WireGuard route and Tailscale were unreachable during the run, so nothing here says anything about them.
Each cell is 60 s of the PC's synthetic full-screen moving picture, first 8 s skipped, measured in the debug WebView with `?stats=1`.
The engine of every row was confirmed by both the server's `backend` and the phone's own report. These are single runs.

| Cell (profile, engine) | Phone fps median (p5) | Decode p50/p95 ms | Round trip p50/p95 ms | kbit/s | PC CPU, % of one core (server + worker) |
|---|---|---|---|---|---|
| 1080p High, Python | 31.7 (29.3) | 17.6 / 28.7 | 42.6 / 69.4 | ~640 | 13 + 27 |
| 1080p High, Rust | 55.3 (49.3) | 19.7 / 33.0 | 26.3 / 79.4 | ~2100 | 26 + 25 |
| 1080p Balanced, Python | 29.3 (28.3) | 17.5 / 29.7 | 44.9 / 66.6 | ~590 | 13 + 25 |
| 1080p Balanced, Rust | 29.0 (23.7) | 17.7 / 32.8 | 27.9 / 69.9 | ~1010 | 15 + 13 |
| 720p Smooth, Python | 44.0 (40.0) | 15.8 / 30.4 | 33.9 / 63.1 | ~720 | 17 + 18 |
| 720p Smooth, Rust | 54.7 (52.0) | 17.0 / 31.9 | 28.1 / 46.1 | ~1380 | 20 + 27 |
| 720p Low, Python | 30.0 (29.7) | 15.6 / 30.3 | 43.7 / 78.3 | ~530 | 15 + 14 |
| 720p Low, Rust | 28.7 (27.7) | 15.5 / 30.0 | 36.4 / 134 | ~740 | 15 + 16 |

Findings:
- Python does not reach 60 fps (32 at High, 44 at Smooth). Rust reaches about 55 at both, with a p5 of 49-52, so it does not hold 60 either.
- At the 30 fps profiles the two engines are equal; Rust is about 0.3 fps lower.
- Rust uses about twice the bandwidth for the same picture, and has the lower round trip at the 60 fps profiles.
- Input-to-pixel latency (probe window, Balanced, 27-28 samples per engine): Python p50 277 / p95 345 ms, Rust p50 271 / p95 311 ms. Indistinguishable.
- 10-minute stability, Rust: completed. Median 29.0 fps (p5 28.0), decode p50 17.5 ms, decode queue maximum 3. The server moved between balanced 1080p and low 720p during the run, so it is a mixed-profile run.
- 10-minute stability, Python: no clean run. Two attempts lost the route after about 100 s and 20 s. A third ran about 9.4 minutes per the PC audit (24.1 fps average, ack p50/p95 16/62 ms) but its client file was lost.
- Crash recovery (kill the Rust worker mid-stream): not run on the phone.

Caveats:
- The app fell from the LAN page to its offline page several times (3 in the matrix, about 4 in the stability runs, 20 s to 9.4 min after opening). Its LAN proxy gives up on a single failed connection. The cause was not found. Affected cells were redone.
- The synthetic picture is moving blocks, so bandwidth is not representative of real use.
- The probe moved the PC pointer every 2 s during the probe cells.
- Phone CPU from `top` covered the app's main process only (120-155%); `dumpsys cpuinfo` values were mostly 0 and are discarded.
- USB power means no battery or thermal conclusions.

## Update 2026-12-07 (third run, same-network LAN)

Phone: Android 16, USB-powered at 100% battery, 31-32 C throughout. Same Wi-Fi as the PC, route = the PC's home-network port (reports say `lan`
in every row). The PC's Wi-Fi had been set to the Private network profile by its owner (it was Public in the earlier attempt, which is why
that attempt was blocked: the home-network listener answers only on Private networks, so the phone never got a home endpoint). The profile
was not touched by the run. Debug build of the app, live view with `?stats=1`, 60 s of the PC's synthetic moving picture per cell with the
first 8 s skipped; engine confirmed by the server `backend` and the phone's own report in every cell. Single runs. The `lanproxy-fix` branch
is NOT installed, so any drop would have been on the unfixed build. Route drops seen in this run: none (0 of 13 runs: 8 matrix cells, 2 stability, 1 crash, 2 probe).
The earlier blocked-run notes are folded in here: the 2026-12-05 `Socket is closed` crash at `LanProxy.handle` is the proxy's return-pipe
thread asking an already closed socket for its output stream outside any try (failing test and a three-line fix on branch `lanproxy-fix`, not
merged); "falls to the offline page after one failed connection" is by design (`onUnreachable` disables the home route for ten minutes).

Run 1 is the second-run table above (commit 96268b5), run 3 is this run.

| Cell | Phone fps median (p5), run 1 | run 3 | Decode p50/p95 ms, run 1 | run 3 | Round trip p50/p95 ms, run 1 | run 3 | kbit/s, run 1 | run 3 |
|---|---|---|---|---|---|---|---|---|
| 1080p High, Python | 31.7 (29.3) | 32.0 (29.0) | 17.6 / 28.7 | 17.8 / 32.1 | 42.6 / 69.4 | 39.0 / 70.5 | ~640 | ~640 |
| 1080p High, Rust | 55.3 (49.3) | 54.0 (50.7) | 19.7 / 33.0 | 19.4 / 32.9 | 26.3 / 79.4 | 24.8 / 41.4 | ~2100 | ~2080 |
| 1080p Balanced, Python | 29.3 (28.3) | 29.3 (28.0) | 17.5 / 29.7 | 17.8 / 29.9 | 44.9 / 66.6 | 50.1 / 88.0 | ~590 | ~590 |
| 1080p Balanced, Rust | 29.0 (23.7) | 29.0 (28.7) | 17.7 / 32.8 | 17.7 / 29.4 | 27.9 / 69.9 | 37.3 / 105.9 | ~1010 | ~1045 |
| 720p Smooth, Python | 44.0 (40.0) | 42.7 (36.3) | 15.8 / 30.4 | 16.1 / 31.0 | 33.9 / 63.1 | 41.8 / 66.2 | ~720 | ~700 |
| 720p Smooth, Rust | 54.7 (52.0) | 54.7 (52.0) | 17.0 / 31.9 | 16.9 / 36.6 | 28.1 / 46.1 | 30.5 / 75.5 | ~1380 | ~1380 |
| 720p Low, Python | 30.0 (29.7) | 30.0 (29.0) | 15.6 / 30.3 | 16.0 / 33.3 | 43.7 / 78.3 | 51.9 / 103.2 | ~530 | ~525 |
| 720p Low, Rust | 28.7 (27.7) | 28.7 (25.7) | 15.5 / 30.0 | 16.0 / 36.2 | 36.4 / 134 | 41.1 / 127.0 | ~740 | ~735 |

PC CPU in run 3, % of one core (server + worker): High Python 18 + 26, Rust 28 + 24; Balanced Python 16 + 25, Rust 18 + 14; Smooth Python 20 + 19,
Rust 27 + 29; Low Python 18 + 14, Rust 15 + 17. Phone app main-process CPU from `top` 110-157% (Rust at the 60 fps profiles highest).
The decode queue maximum was 0 in every run-3 cell. Run 1's PC CPU is in the run 1 table above; the two runs agree within a few points.

Difference run 3 vs run 1: frame rates within 1.3 fps in every cell (largest: Smooth Python -1.3, High Rust -1.3), bandwidth within 3%,
the conclusions of run 1 hold unchanged (Python 32/43 fps at the 60 fps profiles, Rust about 54-55, equal at the 30 fps profiles). Round-trip
medians are 5-10 ms worse for most run-3 cells; the p95s move both ways, so that is noise-level, not an engine effect. Rust's 1080p High
round trip p95 was lower this time (41 vs 79 ms).

Stability (10 minutes each, 1080p Balanced start; the server may move to 720p Low on its own):
- Python: completed with no route drop. Median 29.7 fps (p5 27.7), decode p50/p95 17.7 / 32.5 ms, round trip 44 / 81 ms, queue maximum 0,
  PC CPU 16 + 26. The server moved between balanced 1080p and low 720p (mixed-profile). This is the clean Python run that run 1 could not get.
- Rust: completed with no route drop, and stayed on 1080p Balanced the whole time. Median 29.0 fps (p5 28.0), decode 17.8 / 30.8 ms,
  round trip 38 / 78 ms, ~1020 kbit/s, queue maximum 0, PC CPU 17 + 14. (Run 1's Rust run: 29.0 fps, p5 28.0, mixed profile.)
- The notification shade was in front of the app at 4 samples of the Rust run (79, 85, 91 and 359 s); no effect on the numbers is visible.

Crash recovery (Rust streaming, 1080p Balanced; the `jarvis-video` worker killed 26 s into the cell):
- The feed continued on Python without any user action. The server reported `backend: python` with `fallback: exit_midstream: the video worker stopped`
  at the first sample 1.1 s after the kill; the phone's own report switched its engine to python in the next second.
- The audit logged `video_engine / native_fallback` (kind `exit_midstream`, reason "the video worker stopped") once, at kill time.
- Phone fps (3 s rolling window): 29.0 before, 27.7 at the kill, 21.0, 11.3, 12.7, 19.0 over the next four seconds, back to 29.0 five seconds
  after the kill and 29-30 for the remaining 25 s. A minimum of 11.3 fps over a 3 s window means a gap in frames of roughly 1.8 s
  (estimated from the window; the dedicated frame-gap sampler failed to read the page's frame list, so there is no direct measurement).
  Time to a steady picture: about 5 s. The stream stayed on Python (no automatic return to Rust) for the rest of the cell, valid.

Probe window (Balanced, input-to-pixel, 27-28 samples per engine, same script on both runs; the PC full-screen flash was approved):
Python run 1 p50/p95 277 / 347 ms, run 3 302 / 345 ms; Rust run 1 271 / 321 ms, run 3 293 / 391 ms. Still indistinguishable between engines
(run 3 differences are inside the sample-to-sample spread; p95 here is the 95th of ~28 samples, i.e. the worst few).
(Run 1 figures here are recomputed with the same script as run 3: 347 / 321 and 277 / 271 p50; the run 1 section above quotes 345 / 311 for p95, a slightly different percentile rule.)

Caveats: no cell was redone and no attempt discarded; the synthetic picture is moving blocks, not real use; USB power means no battery or
thermal conclusions; the owner may have used the phone between cells (the harness only touched the screen after checking the lock and call state);
data in `data/phone-2026-12-07-run3-*.json` (scrubbed summaries, not the raw per-second records).
