# "Hey Iris" wake word: lab status (what is done, what is not)

Date: 2026-12-11. This page does not repeat the detail in `docs/branding/HEY_IRIS_STATUS.md`,
`HEY_IRIS_DATA_NOTICES.md` and `WAKE_WORD_TEST_REPORT.md`; it states where the wake-word work stands against the
testing-lab goals and which gates are still open. Nothing here is new measurement: it is a map of existing evidence.

## Verdict

**The wake word is not "supported" and no phase below is marked complete.** The owner chose "Hey Iris" as the only phrase
knowing the numbers; that is a product decision, not a pass.

## Evidence labels used below

- Offline, synthetic: generated speech played into the model on the PC.
- Offline, public corpus: real recorded speech from public datasets, run through the model on the PC.
- Device, owner's voice: the phone's built-in Wake word check, one speaker, small sample.
- Not measured.

## Where each gate stands

| Gate | Status | Evidence and label |
|---|---|---|
| Licence review of every training component | **Done, with open points** | `HEY_IRIS_DATA_NOTICES.md`: primary sources read 2026-12-07, exclusions with reasons (openWakeWord models CC BY-NC-SA, real RIRs, Common Voice mirror, etc.). Open: FLEURS rests on a dataset card; encoder training data not listed by its authors; attribution lines not yet in `THIRD_PARTY_NOTICES.md`; owner review before any public release. Not legal advice. |
| Training data free of voice-derived or unlicensed audio for any public weights | **Not satisfied for the current model** | The bundled v4 weights are derived from the owner's voice, so they stay out of git and out of public builds (decided). A public build runs with no voice wake and Talk still works. A model for public release would need to be retrained from licence-clean data only. |
| False triggers on real speech | **Met offline, not at home** | 0 events in 13.13 h of public-corpus speech (95% upper bound 0.228/h, target at most 0.5/h). Highest peak score 0.4873 against a 0.5 threshold: thin margin. Offline, public corpus. |
| Look-alike phrases | **Met offline** | 1 of 600 synthetic look-alikes (0.17%, target at most 2%). Offline, synthetic. |
| Detection in a quiet room | **Partly measured** | 300 of 300 synthetic clips (7 synthetic voices). Real: 18 of 20 on the phone, owner's voice only. Target of at most 10% false rejects is met by that single small sample (10%), which proves nothing about other speakers. |
| Detection with TV or music | **Not met** | 8 of 20 on the phone, owner's voice. Poor. |
| Latency | **Met on one device** | p95 300 ms (target at most 400 ms), resolution about 180 ms. Device, owner's voice. |
| Home false-trigger rate | **Not measured** | The phone's listen-only run did not finish. A 24-hour in-home run is needed. |
| Other speakers, accents, Tamil-English, distance | **Not measured** | Needs consenting human contributors (see `REMAINING_HUMAN_VALIDATION.md`). |
| Battery over 24 h | **Not measured** | Owner-side run. |
| Public weights | **None** | Never bundled; `*.onnx` is git-ignored. |

## Why nothing new was trained overnight

- The brief's plan (large synthetic positive set, hard negatives, augmentation, acceptance runs) overlaps work already
  done for v2 to v5, and a further model would be judged by the same gates that need people: other speakers, TV and music
  recall, and a real-home false-trigger run. Another synthetic-only model would raise the offline numbers without
  testing the thing that is weak.
- Training on the GPU for hours, and any use of the owner's recordings, were not authorised beyond what exists.
- A v5 model was already in progress before this sprint; its results are not recorded here and must be re-run through the
  phone's Wake word check with the model hash noted before being quoted.

## What would move the gates (needs you or people)

1. Consenting contributors recording the phrase (and look-alikes) on their own phones: removes the single-speaker limit and
   allows a model trained without the owner's voice.
2. A 24-hour unplugged in-home run on the phone for false triggers and battery.
3. A recall test next to a TV or music at realistic volume with several people.
4. Owner decision on attribution and release of any weights.

## Safe to automate later (not done)

An isolated test build that loads a candidate model, plays public-corpus and synthetic audio into the emulator's
microphone path, and records counts with the model hash, so each candidate is screened the same way before a person
tests it. Candidate weights must never be committed or published until the gates above are met.
