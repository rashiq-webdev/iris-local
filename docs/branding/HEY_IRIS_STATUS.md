# "Hey Iris" wake word: status (2026-12-08)

**Decision (owner, 2026-12-08): "Hey Iris" is the only wake phrase; "Hey Jarvis" was removed.** The owner chose
"Hey Iris only, remove Jarvis now" knowing the measured results below, including the weak and unfinished ones. This is a
product decision, not a finding that the model is good enough: nothing here may be described as "supported" beyond the
numbers in this file. A better model (v5) is being trained; the phone app takes whatever model file the build is given.

## Decision and measured numbers (phone, owner's voice, small sample)

| Check | Result |
|---|---|
| Normal room, guided round of 20 attempts | 18 of 20 caught |
| Latency after the end of the phrase, 95th percentile | 300 ms (resolution about 180 ms; target was at most 400 ms) |
| With TV or music on, 20 attempts | 8 of 20 caught |
| Listen-only false-trigger run | **inconclusive** (not finished; no rate can be quoted) |

Open risk, plainly: **recall with TV or music is poor (8 of 20)**, and the false-trigger rate in a real home is **not known**
(the listen-only run did not finish; the offline bound below is on speech corpora, not on the owner's rooms). Expect missed
wakes next to a TV, and possibly stray wakes. The phone's Talk button always works. Tamil-English, other speakers,
distance and 24-hour battery were never measured.

## What changed in the app (branch feat/hey-iris-only)

- The live wake path (`JarvisService` -> `WakeDetector` -> `LiveKitWake`, decided by `WakeDecision`) loads
  `assets/wakeword/hey_iris.onnx` instead of the Hey Jarvis model, threshold 0.5 and cooldown 2 s (`HeyIrisModel`). Battery
  Saver, mute, the screen-off pause and the WakeDecision rules are unchanged.
- Removed: `livekit_hey_jarvis.onnx`, the openWakeWord pipeline, the personal "Hey Jarvis" model and its teaching and
  retraining screens, and the `wake_hey_iris` setting (it only existed to gate this decision; nothing read it).
- The model is a **build-time input**: `-PirisWakeModel=<path>` (size must be 7,406,175 bytes; no hash is pinned, so a new model needs
  no code edit). Its SHA-256 goes into `BuildConfig.IRIS_WAKE_MODEL_SHA256` and is shown in Settings > Wake word check.
  The weights are derived from the owner's voice: never in git or the public repository (`*.onnx` stays ignored).
- A build WITHOUT the model (public or CI builds) compiles and runs with **no voice wake**: Settings and the notification say
  "Hey Iris voice wake needs the Iris wake model; tap Talk instead.", no microphone loop runs, and Talk still works.
- Settings > Wake word check (was "Wake word test"): the same guided rounds as a self-check, no "supported" claims.
- Procedure to swap the model: `docs/release/HEY_IRIS_WAKE_MODEL_SWAP.md`.
- The PC side no longer wakes on "Jarvis". The PC has no Hey Iris audio model (see the PC note in that document): its wake mode is
  the transcript gate for "Hey Iris" only, without the old openWakeWord score.

## Models

- Offline numbers below belong to the earlier model `hey_iris.onnx` (SHA-256
  `2592FCB2C16136B26E9ABCB64F8DB92A6A4B854AA2C334B94DA64FDAD34CC9B0`), not necessarily the file bundled now.
- The owner build bundles `hey_iris_v4.onnx` (SHA-256 `7E5F894171EF6BC0B684BB8704E6633F75C9273221C2EBA04884DFDCDF7AFE07`,
  7,406,175 bytes). Which model file the phone numbers above were measured with is recorded in the copied wake-check results
  (they print the first 12 characters of the model SHA-256); check that before quoting them for v4 or v5.

## Offline evaluation of the earlier model

- File: `out/v2/hey_iris.onnx` (not in git), 7,406,175 bytes, SHA-256
  `2592FCB2C16136B26E9ABCB64F8DB92A6A4B854AA2C334B94DA64FDAD34CC9B0`.
- Pipeline: livekit-wakeword 2.1.4 (Apache-2.0), training clips from Kokoro-82M (Apache-2.0), licence-clean inputs only
  (simulated OpenSLR RIRs; no MIT / DNS / Common Voice data). See `HEY_IRIS_DATA_NOTICES.md`.
- Threshold 0.5, cooldown 2 s. Thresholds checked against `WAKE_WORD_TEST_REPORT.md`.

## Measured (offline, `scripts/iris_wake/eval_model.py`, merged with `merge_eval.py`)

| Check | Result | Target |
|---|---|---|
| False triggers on real speech | 0 events in 13.13 h; 95% upper bound 0.228 per hour | at most 0.5 per hour |
| Look-alike phrases (600 synthetic) | 1 of 600 (0.17%, 95% CI 0.03% to 0.94%) | at most 2% |
| Detection of "Hey Iris" (300 synthetic clips) | 300 of 300 across 7 voices, 3 speeds, with and without speech before or after | see open items |

Real-speech sources: LibriSpeech test and validation (clean and other), FLEURS English, Hindi and Tamil test sets.
The highest peak score was 0.4873 (LibriSpeech test-clean), close to the 0.5 threshold, so the margin is thin.

## What the offline numbers do not show

- Detection was measured on synthetic speech only: no real voices, accents, Tamil-English mixing, distance, or quiet
  versus noisy rooms. The target of at most 10% false rejects in a quiet room is **not measured**.
- Latency (target at most 400 ms) and battery on the phone are **not measured**.
- 13 hours of audio bounds the false-trigger rate only loosely at the 95% level (upper bound 0.23 per hour); a
  24-hour in-home run is still needed.

## Open items before any "supported" wording

1. Finish a listen-only false-trigger run on the phone (and ideally 24 hours at home); improve recall with TV or music.
2. Battery over 24 h and a Tamil-English pass.
3. Re-run Wake word check for every new model (v5) and record the model SHA-256 with the counts.
4. Owner review of the licence notes (`HEY_IRIS_DATA_NOTICES.md`) before any public release; voice-derived weights stay private.

## Wake word check on the phone

A build made with `-PirisWakeModel` shows Settings > Wake word check, which runs the bundled model with the same
`LiveKitWake` and onnxruntime-android, only while it is open and in front, with no recording and no network. Two guided
rounds of 20 prompts (normal room, TV or music) and a 5 minute listen-only pass give counts, latency and an indicative
pass or fail, small sample. The header shows the bundled model's SHA-256. It is a self-check, not a claim.
