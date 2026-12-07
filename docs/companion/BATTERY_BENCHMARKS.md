# Jarvis Companion: battery and performance benchmarks (method only)

Status: method, 2026-12-06 (companion-docs lane). **No measurement was taken.** Every result is "NOT MEASURED". The `adb` commands are standard tools from my own knowledge and were **not run or checked against the Android docs in this lane** (the batterystats/perfetto pages were not fetched); the integrator must confirm each command works on the test device before trusting a number. Android facts used here are in ANDROID_PERMISSIONS.md.

## 1. Rules

1. **Release build only.** A debuggable app is never fully compiled; the repository measured exactly this on 2026-12-03 (the `fast` build type comment in `android/app/build.gradle.kts`: the listening process used 56% of a CPU core while half-compiled). Use `assembleFast` or the signed release, then `adb shell cmd package compile -m speed -f com.jarvis.local` and let it finish before any run. Record the build id (`VERSION`, git SHA) and the compile state (`dumpsys package com.jarvis.local | grep -i status`).
2. **Same device, same state, A/B.** Run each metric with the companion OFF (baseline) and ON, same battery level band, same network, same apps installed, brightness fixed, Bluetooth/Wi-Fi unchanged, no charging, no other background installs. Three runs each; report median and the range.
3. **No numbers from memory.** Existing numbers in `docs/performance/ANDROID_MEASUREMENTS.md` may be cited with their file name only, not copied.
4. Do not touch the owner's data; use a test pairing. The owner's phone is used only when the owner is present.
5. Keep raw files under `docs/companion/evidence/battery/<run-id>/`.

## 2. Setup (per run)

```
adb devices
adb shell getprop ro.build.version.sdk
adb shell dumpsys battery unplug          # emulate on-battery; reset later: adb shell dumpsys battery reset
adb shell dumpsys batterystats --reset
adb shell dumpsys gfxinfo com.jarvis.local reset
adb shell cmd package compile -m speed -f com.jarvis.local
```

`dumpsys battery unplug` only fakes the state for the framework; for real drain use an unplugged phone and read the battery counters before and after. Real-world drain on a physical phone is the ground truth for A10; the fake unplug is for repeatable scheduler behaviour.

## 3. Metrics and method

| # | Metric | Method | Tool | Pass condition (proposal; set before the run, not after) |
|---|---|---|---|---|
| B1 | Idle CPU, orb shown, nothing happening | screen on, orb collapsed, 10 min; sample the `:listener` process and the main process | `adb shell top -H -b -n 1 -d 60 -p <pid>` (or `dumpsys cpuinfo`); `dumpsys batterystats --checkin` for CPU time per uid | ON within measurement noise of OFF; no thread of ours above idle |
| B2 | Idle CPU, screen off | screen off 30 min, not charging, `ListenPolicy` paused or not (record which) | `dumpsys batterystats com.jarvis.local` CPU + wake-lock sections | no new wake-lock tag; no new wakeups attributable to the companion |
| B3 | Memory | after 10 min with orb ON vs OFF, and after expanding all panels once | `adb shell dumpsys meminfo com.jarvis.local` (PSS, per process), `procstats` for the long run | state the increase; no growth over 1 h (no leak) |
| B4 | Screen-off drain | 2 h and 8 h unplugged, screen off, companion ON (all switches) vs OFF; same Wi-Fi/Tailscale state | battery percentage and `dumpsys batterystats` estimated power per uid; `dumpsys deviceidle` to confirm Doze was entered | companion delta stated in %/h with the range; no wake lock held |
| B5 | Overlay startup latency | time from the "turn on" tap (or boot/restore) to first drawn orb frame | `adb logcat` with our own trace tags + `perfetto` trace slice (`atrace` custom section added by the overlay lane); cold (process dead) and warm | report cold and warm medians; cold includes process start |
| B6 | Shortcut latency | tap launcher shortcut / tile / widget to first drawn frame of the target | `adb shell am start -W` for activity shortcuts; screen recording at 60 fps counted frame by frame for tile and widget | report medians |
| B7 | Notification latency | PC event creation timestamp to the notification or orb update on the phone, in four conditions: screen on, screen off, Doze (`dumpsys deviceidle force-idle`), standby bucket `rare` (`adb shell am set-standby-bucket com.jarvis.local rare`) | clock-synchronised: record PC time and phone time (`adb shell date +%s%3N` offset) with the event id in both logs | per-condition median and max; loss rate must be 0 |
| B8 | Animation smoothness | open/close each panel, drag the orb, 20 repetitions | `adb shell dumpsys gfxinfo com.jarvis.local framestats` (janky-frame %, 90th/95th/99th percentile frame time) and a perfetto frame timeline | janky % stated; compare orb ON vs OFF for the host app only if the host app is a fixed test app |
| B9 | Service reliability | 24 h with the companion ON: count unexpected service stops, orb disappearances, missed events, ANRs | `adb shell dumpsys activity exit-info com.jarvis.local` (ApplicationExitInfo), logcat for `ForegroundServiceStartNotAllowedException`, `am get-standby-bucket`, event-id gap check from the feed | 0 lost events; restarts explained; run on at least one aggressive-OEM device (M8) |
| B10 | Wake locks | companion ON vs OFF | `adb shell dumpsys power` and batterystats "Wake lock" lines | companion adds none (the existing `Jarvis::listening` lock is pre-existing and governed by `ListenPolicy`) |
| B11 | Network | bytes per hour of the event long-poll and sync | `adb shell dumpsys netstats detail` for the uid, or OkHttp logging in a test build | stated per hour; no polling faster than designed |
| B12 | APK size and method count | CI build | size of `app-release.apk`, `apkanalyzer dex references` | state the delta vs the previous release |

Perfetto outline (to verify): record `sched`, `freq`, `idle`, `power/battery`, `gfx`, `view`, `am`, `wm` categories for the package for 60 s with `adb shell perfetto -c - --txt -o /data/misc/perfetto-traces/companion.pftrace` and a config naming those data sources; pull and open in the Perfetto UI. A config file belongs in `docs/companion/evidence/` once written; none exists yet.

## 4. Scenarios per metric

Each metric runs in these states, recorded in the results table: (a) companion off; (b) master on, orb hidden, notifications only; (c) orb shown collapsed; (d) orb + tile + widget added; (e) with an event stream (one event per minute) for 1 h.

## 5. Results

| Metric | Condition (a-e) | Build id | Device/API | Run 1 | Run 2 | Run 3 | Median | Verdict |
|---|---|---|---|---|---|---|---|---|
| B1 idle CPU | a | | | NOT MEASURED | NOT MEASURED | NOT MEASURED | NOT MEASURED | NOT MEASURED |
| B1 idle CPU | c | | | NOT MEASURED | NOT MEASURED | NOT MEASURED | NOT MEASURED | NOT MEASURED |
| B2 screen-off CPU / wakeups | a / c | | | NOT MEASURED | NOT MEASURED | NOT MEASURED | NOT MEASURED | NOT MEASURED |
| B3 memory (PSS) | a / c / expanded | | | NOT MEASURED | NOT MEASURED | NOT MEASURED | NOT MEASURED | NOT MEASURED |
| B4 screen-off drain 2 h | a / c / e | | | NOT MEASURED | NOT MEASURED | NOT MEASURED | NOT MEASURED | NOT MEASURED |
| B4 screen-off drain 8 h | a / e | | | NOT MEASURED | NOT MEASURED | NOT MEASURED | NOT MEASURED | NOT MEASURED |
| B5 overlay start, cold | c | | | NOT MEASURED | NOT MEASURED | NOT MEASURED | NOT MEASURED | NOT MEASURED |
| B5 overlay start, warm | c | | | NOT MEASURED | NOT MEASURED | NOT MEASURED | NOT MEASURED | NOT MEASURED |
| B6 shortcut / tile / widget latency | d | | | NOT MEASURED | NOT MEASURED | NOT MEASURED | NOT MEASURED | NOT MEASURED |
| B7 notification latency: screen on | e | | | NOT MEASURED | NOT MEASURED | NOT MEASURED | NOT MEASURED | NOT MEASURED |
| B7 notification latency: screen off | e | | | NOT MEASURED | NOT MEASURED | NOT MEASURED | NOT MEASURED | NOT MEASURED |
| B7 notification latency: Doze | e | | | NOT MEASURED | NOT MEASURED | NOT MEASURED | NOT MEASURED | NOT MEASURED |
| B7 notification latency: standby bucket rare | e | | | NOT MEASURED | NOT MEASURED | NOT MEASURED | NOT MEASURED | NOT MEASURED |
| B8 janky frames % | c / d | | | NOT MEASURED | NOT MEASURED | NOT MEASURED | NOT MEASURED | NOT MEASURED |
| B9 24 h reliability | e | | | NOT MEASURED | NOT MEASURED | NOT MEASURED | NOT MEASURED | NOT MEASURED |
| B10 wake locks | a / c / e | | | NOT MEASURED | NOT MEASURED | NOT MEASURED | NOT MEASURED | NOT MEASURED |
| B11 network bytes/hour | e | | | NOT MEASURED | NOT MEASURED | NOT MEASURED | NOT MEASURED | NOT MEASURED |
| B12 APK size / dex references delta | n/a | | | NOT MEASURED | NOT MEASURED | NOT MEASURED | NOT MEASURED | NOT MEASURED |

## 6. Reading the numbers honestly

- A number without build id, device, API level, date and condition is not a result.
- Android may defer or restrict work by standby bucket and Doze, so test the bucket the real user will be in; record `am get-standby-bucket` with every run [bucket behaviour: ANDROID_PERMISSIONS.md 3.9].
- Because the orb window raises process importance (ANDROID_PERMISSIONS.md 3.4), expect memory to stay resident; that is a trade-off to report, not hide.
- If the companion fails a pass condition, the feature stays off (PRODUCT_REQUIREMENTS.md section 8).

## 7. Results so far and the owner's 24 h unplugged run (2026-12-07)

Phase 1 real-phone A/B (2026-12-07, branch fast build 0a8f365, Android 15, phone on USB power, screen mostly awake, one
15 minute run per condition, sampled about every minute from /proc ticks, dumpsys meminfo, dumpsys power and dumpsys audio).
These are single runs, not a statistical result, and a phone on USB cannot show real drain.

| Metric | Companion ON | Companion OFF | Note |
|---|---|---|---|
| Listener process CPU, screen awake | 30.3% of one core | about 27-28% | difference is within run-to-run noise; the listener is the pre-existing wake-word and microphone process |
| Listener CPU, screen off (ON only) | 26.7% | not run | |
| Main app process CPU | 0.12% | 0.35% | no companion cost visible |
| Main PSS | about 58 MB | about 58 MB | |
| Listener PSS | 1.39 to 1.61 GB | similar | pre-existing native heap |
| Microphone recording clients | 1 | 1 | no second listener: the orb reuses `JarvisService` |
| Jarvis partial wake locks | only the pre-existing listening lock | same | no new wake lock |
| Orb cold start | about 0.74 s | n/a | |
| Janky frames while dragging | 1 rendered frame over 6 drags (gfxinfo) | n/a | drag is mostly idle between frames |

Not measured: real battery drain (USB), notification latency per standby bucket, network bytes per hour, APK size delta, 24 h
reliability. All remain NOT MEASURED in section 5 until the owner's run below.

Verified from the code (not measured): the listener is reused (`JarvisService` hosts the orb; no second AudioRecord is created
by the companion), the orb is event-driven (a FileObserver on the events file, no polling timer), there is no boot receiver,
and no new wake lock is taken by the companion code.

Owner's run, wireless adb: pair and connect the phone over Wi-Fi debugging, unplug, run
`scripts/companion_battery_run.ps1 -Label companion-on -Hours 24` (a read-only sampler writing a CSV of battery percent,
charging flag, CPU of the main and listener processes, PSS, wake-lock lines, job count and standby bucket every 30 minutes), then repeat
with `-Label companion-off` another day with the Companion switched off, same Wi-Fi, same apps, similar usage. Compare the
battery_pct slope between the two CSV files; ignore rows with charging=1. Keep the end-of-run batterystats and exit-info files next to the CSV.
