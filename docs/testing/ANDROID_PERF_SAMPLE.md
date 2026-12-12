# Android performance sample (2026-12-12)

Evidence label: **physical-device, owner's phone, one 3-minute read-only sample over adb**. Not a battery test and not a benchmark.

Build: fast build with the Hey Iris model, compiled (`status=speed`), commit 3125203 plus the dependency pins.

| Measure | Value |
|---|---|
| Battery at the start | 92 %, not charging, 34.3 C |
| Resident memory (RSS) | 140-215 MB (about 1.2-1.9 % of RAM); proportional set (PSS) 48 MB at the end |
| Java heap / native heap (PSS) | 4.7 MB / 5.1 MB |
| CPU over 9 samples, 20 s apart | 0 % in 8 samples, one 23 % sample; the process used 1.14 s of CPU time in total |

What this does **not** show: the process id differed from the one seen earlier the same day (it had been restarted), and 1.14 s of CPU time in the whole life of the process means the sample was taken while the app was idle. Most likely the wake listener was paused (the policy pauses it when the screen is off and the phone is not charging), so this says nothing about the cost of active "Hey Iris" listening. The earlier measurement behind the listening policy (27.6 min of CPU in 2 h 21 m with two wake models, 2026-12-01) is the last real figure for that.

To measure listening properly: screen on, app idle with the orb showing "Ready", unplugged, for at least 30 minutes, reading `dumpsys cpuinfo` and `dumpsys batterystats` before and after. The owner's 24-hour unplugged runs remain on `REMAINING_HUMAN_VALIDATION.md`.

## 33-minute sample with the screen on, unplugged (10:52-11:25)

Evidence label: **physical-device, owner's phone, read once a minute over adb**. Raw data: `docs/testing/evidence/android-listen-sample-2026-12-12.csv`. The owner asked for this run; the orb was reported open and "Hey Iris" worked a few minutes earlier.

| Measure | Result |
|---|---|
| Phone state | unplugged the whole time, screen awake in 32 of 33 readings (one "Dozing" at 10:59) |
| Battery | 91 % to 87 % (charge counter 4,298 mAh to 4,106 mAh: 192 mAh in 33 min, about 350 mA average, screen on) |
| App CPU, 10:52-10:59 (pid 9759) | 123 to 125 ticks (1/100 s): about 0.02 s of CPU in 7 minutes |
| App restart | the process was replaced at about 11:01 (new pid 21822), cause not identified in this data |
| App CPU, 11:01-11:25 (pid 21822) | 424 to 530 ticks: 1.06 s in 24 minutes, about 0.07 % of one core; nearly all of it in the first 3 minutes after the restart |
| Resident memory | 186-219 MB, stable |

**What this means, and does not mean.** Screen-on battery drain is dominated by the display, so the 350 mA figure says nothing about listening. The app's own CPU use was almost zero. That is lower than a running wake-word detector should use (the 2026-12-01 measurement was about 20 % of a core with two wake models). Either the detector is far cheaper in this build or it was not running during the sample. This data cannot tell which: it did not read the microphone state, and the owner did not say "Hey Iris" at the end. **Do not quote 0.07 % as the cost of listening.**

To settle it: repeat with a check that the microphone is in use by the app (`dumpsys audio` recording clients) and a spoken "Hey Iris" at the start and end; also find out what restarted the process at about 11:01.

## Correction: the listener runs in its own process (11:25-11:32 follow-up)

The two samples above watched `com.jarvis.local` (the UI process). The wake word, the orb and the listening service run in a **second process, `com.jarvis.local:listener`** (AndroidManifest `android:process=":listener"`), so those numbers say nothing about listening. Measured on the same phone, same build, screen on, unplugged:

| Measure (listener process) | Result |
|---|---|
| CPU, 1-minute and 45-second windows | 91 %, 30 %, 34 %, 33 %, 87 % of one core (bursty); 701 s of CPU in about 31 minutes since its start = about 38 % of a core on average |
| Busy threads | Kotlin default-dispatcher workers (up to about 70 % each in bursts) and the render thread (about 6 % average: the orb is drawn in this process) |
| Memory | 1.8 GB resident, of which 1.4 GB is native heap (private dirty). Flat over 2 minutes (1,422-1,423 MB), so not growing at that moment. The model files total about 10 MB |
| System kills | `dumpsys activity exit-info` shows the system killing both processes at 10:42:50 and 11:00:32 (reason 13, "other kills by system"), with the listener at 2.4 GB and 1.9 GB resident at the time. The 11:00 kill is the app restart seen in the 33-minute sample |

Why it matters: the system's memory killer removing the listener is a likely cause of the orb eye closing and "Not listening", and 30-90 % CPU is far above the 25 % measured on 2026-12-03 and the 20 % on 2026-12-01 for the earlier models. Not established: what holds the 1.4 GB (an ONNX Runtime memory arena, a buffer, or something else), whether Beta 1 or the build before today's changes behaved the same (the dependency bumps do not touch ONNX Runtime, but this was not tested), and what the 10:42 kill was (it coincides with my own reinstall).

Next steps, all needing the phone and the owner: (1) install the previous build and repeat the same two measurements for a regression check, (2) take a native heap profile of the listener process (Perfetto heapprofd) while it listens, (3) add a memory/CPU line to the Wake word check screen so the owner can see it.
