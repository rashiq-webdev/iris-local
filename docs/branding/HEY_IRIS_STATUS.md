# "Hey Iris" wake word: status (2026-12-07)

**Verdict: not cleared to ship.** The model passes the offline checks below, but there is no real-voice, noisy-room,
latency or battery evidence yet, and it is not in the phone app. `wake_hey_iris` stays off by default; "Hey Jarvis"
keeps working. Nothing here may be described as "supported" or "tested on phones" until the open items are closed.

## Model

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

## What this does not show

- Detection was measured on synthetic speech only: no real voices, accents, Tamil-English mixing, distance, or quiet
  versus noisy rooms. The target of at most 10% false rejects in a quiet room is **not measured**.
- Latency (target at most 400 ms) and battery on the phone are **not measured**.
- The model is not integrated in the Android app (second-model integration is outstanding).
- 13 hours of audio bounds the false-trigger rate only loosely at the 95% level (upper bound 0.23 per hour); a
  24-hour in-home run is still needed.

## Open items before any "supported" wording

1. About 20 spoken attempts by the owner in a normal room and 20 with TV or music, counted (a small test mode would
   avoid log reading).
2. Android integration behind `wake_hey_iris`, default off, with Hey Jarvis unchanged.
3. Latency on the phone, battery over 24 h, and a Tamil-English pass.
4. Owner review of the licence notes, then the decision to ship.

## Test mode on the phone (branch feat/wake-test, not merged, not installed)

A TEST build (`gradlew assembleFast -PwakeTestModel=<path to hey_iris.onnx>`) bundles the model after checking the
SHA-256 above and adds Settings > Wake word test, labelled "Test only, not active". A normal build has neither the model
nor the screen. The screen runs the model with the existing `LiveKitWake` and onnxruntime-android (no new dependency),
only while it is open and in front, with no recording, no service and no network. Two guided rounds of 20 prompts (normal
room, TV or music) and a 5 minute listen-only pass give counts, latency and pass or fail against the thresholds above,
labelled indicative, small sample. The live wake path (`JarvisService`, `WakeDetector`, `WakeDecision`) does not refer to
it; `wake_hey_iris` stays off and nothing reads it in the app. **This does not make "Hey Iris" supported.** Open items 2 to 4
above still stand.
