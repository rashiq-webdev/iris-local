# Wake word audit and evaluation protocol: "Hey Iris"

Status: **audit of the code as it is, plus a test protocol. No test was run, no model was built.** Base commit
`4864226`, 2026-12-07.

> **There is no "Hey Iris" model. Nothing in the product, the website, a store listing, a release note or a support
> answer may say or imply that "Hey Iris" works until a model has been built and has passed section 6.**
> "Hey Jarvis" is the only wake phrase the product recognises today.

Not to be confused: `scripts/wake-probe.ps1` (an untracked file in the owner's working copy, mentioned in
`docs/connect/LOCK_SCREEN_CONTROL.md:65`) is a **Wake-on-LAN** probe for waking a sleeping PC. It has nothing to do
with the voice wake word and is out of scope here.

## 1. The pipeline as implemented

There are **two separate detectors**, one per device, with different mechanisms.

### 1.1 Android (the phone listens continuously)

Files: `android/app/src/main/java/com/jarvis/local/`.

| Stage | File | What it does |
|---|---|---|
| Microphone loop | `JarvisService.kt:888-1040` (foreground service) | Records 16 kHz mono audio in 100 ms chunks (`ShortArray(1600)`, line 904) and calls `detector.accept(frame)` per chunk; inside the detector the audio is re-cut into 80 ms model steps (1,280 samples) |
| Detector | `WakeDetector.kt` | Runs two checks per step. **Check 1** is openWakeWord's streaming pipeline (melspectrogram, speech embedding, a "hey_jarvis" classifier) ported from the open-source library; it exists **only if** the three openWakeWord model files are in the app's assets (`WakeDetector.kt:25-28`). **Check 2** is `LiveKitWake.kt`, a port of LiveKit's streaming wake-word model |
| Decision | `WakeDecision.kt` | Combines scores every 100 ms. With only LiveKit (the public build): wake when its score is at least `CONFIRM_ALONE = 0.5`. With a personal model: the personal score must reach its trained threshold for two 100 ms moments in a row and LiveKit must agree at 0.35 or more within 600 ms (or LiveKit at 0.5 or more with the personal model at 0.8 or more). A cooldown follows each conversation |
| Personal model | `PersonalWake.kt`, `WakeTraining.kt`, `scripts/train_wakeword.py`, `jarvis_server/phone_app.py:406-470` | The user records 25 "Hey Jarvis", 10 other phrases and 20 s of room sound on the phone (`WakeTraining.teach()`); the PC trains a small network over openWakeWord features and the phone downloads `wake-personal.json` |
| Listen policy | `ListenPolicy.kt` | Pauses listening when muted, in Battery Saver, or when the screen is off and the phone is not charging (decision recorded in the file header, measured 2026-12-01: the two models used 27.6 minutes of CPU in 2 h 21 min on battery) |
| After the wake | `JarvisService.kt:1050-1070`, `jarvis_server/voice.py:215-237` | When the phone's detector fires it opens the card at once (`onWake`) and calls `checkWake`, which sends the first moments of audio to the PC. The PC (the preview route at `voice.py:215-237`) transcribes it in English, checks the speaker if the voice lock is on and checks for the name in the words (`heard_name`, `near_miss_wake`); a reply of "not your voice, or no Jarvis in the words" closes the card again (`pcWake == -1`). A clear detection (`WAKE_SURE`) is trusted for the name and only a different voice closes it |

Consequences:
- **Public builds** have only the LiveKit model (`assets/wakeword/livekit_hey_jarvis.onnx`, Apache-2.0, notice in
  `LIVEKIT_NOTICE`). The openWakeWord models, and therefore the **personal model, are used only where those assets are
  present: the owner's debug builds** (`WakeDetector.kt:15-21`; the debug assets directory is not in the repository).
  The Teach and Record-room entry points (`MainActivity.kt:437-455`, `JarvisService.kt:669-670`) check only the microphone
  permission, not the build type, so whether a public build shows those buttons in its web UI was not traced; even if it
  does, the recorded samples would train a model that a public build cannot load
- The phone's wake phrase is fixed by the model files. Changing the product name does not change what the phone
  listens for.

### 1.2 Windows PC (the PC does not listen continuously)

File: `jarvis_core/wakeword.py`, used by `jarvis_server/voice.py:63-143` and `:215-237`.

- The PC wake word applies only to **clips that arrive** (the call page, the phone's speech, the voice call), when the
  setting `wake_word` is on (`jarvis_core/state.py:75`, default off; toggle `desktop/src/views/Settings.tsx:246-252`;
  route `jarvis_server/control.py:80`).
- An optional openWakeWord model `hey_jarvis_v0.1.onnx` (looked up in the data folder, `wakeword.py:19-21`) scores the
  first 3 seconds of a clip at a threshold of 0.25 (`THRESHOLD`, `SCAN_SECONDS`).
- **The transcript decides.** The comment at `voice.py:99-101` records that the model alone missed most of the owner's
  real "Hey Jarvis" (scores 0.04 to 0.4 on 2026-11-24) while the transcript contained the name every time. A clip is accepted
  only if the first five words match the regex `NAME` (many spellings of Jarvis, including Tamil script,
  `wakeword.py:27-31`). The model score only rescues near misses (`near_miss_wake`, `NEAR_MISS_SCORE = 0.25`).
- If the model file is absent (the normal case in a public install: **no installer script fetches it**; `grep wakeword`
  over `scripts/install.ps1`, `setup.ps1`, `voice.ps1` returns nothing), `available()` is false, the score is `None`
  and the wake word is **transcript-only**.
- After a bare "Hey Jarvis" the next sentence is accepted without it for 10 seconds (`FOLLOW_UP_SECONDS`).
- Speech recognition is Whisper (English, with Tamil fallback): the wake word on the PC therefore depends on how Whisper
  spells the name. Related hints are in `jarvis_core/speech.py:420` (Tamil pronunciation map).

## 2. Models and licences

| Model | Where | Licence | Public build? |
|---|---|---|---|
| LiveKit "hey_jarvis" (`livekit_hey_jarvis.onnx`, livekit-wakeword v2.0.0) | `android/app/src/main/assets/wakeword/` | Apache-2.0 for code and weights (`LIVEKIT_NOTICE`, `LIVEKIT_LICENSE`); LiveKit adds that the models were trained partly on synthetic speech and makes no fitness claim | **Yes** (shipped) |
| openWakeWord feature pipeline (code port) | `WakeDetector.kt` | Apache-2.0 (code) | Yes (code only) |
| openWakeWord pre-trained models (`melspectrogram`, `embedding_model`, `hey_jarvis_v0.1`) | owner's debug build assets, optional PC folder | **CC BY-NC-SA 4.0, non-commercial** (`NOTICE:13-18`, `THIRD_PARTY_NOTICES.md:716`; confirmed on the project's README: code Apache-2.0, pre-trained models CC BY-NC-SA 4.0 because of training-data licences) | **No** (never in the repository) |
| Personal model `wake-personal.json` | the phone's private folder | The user's own recordings; generated per user | Only where openWakeWord assets exist |

**A documentation conflict to fix:** the module docstring at `jarvis_core/wakeword.py:3` says the pre-trained model is
"(Apache-2.0, ...)". That contradicts `NOTICE`, `THIRD_PARTY_NOTICES.md:716`, `README.md:79` and the upstream project,
which license the pre-trained models CC BY-NC-SA 4.0. The docstring is the stale one. The PC-side model must stay
optional and out of public builds.

## 3. Could "Hey Iris" work today?

**No.** Reasons, in order of importance:

1. **No model exists.** Neither LiveKit's published models nor openWakeWord's list (alexa, hey mycroft, hey jarvis,
   hey rhasspy, current weather, timers) include "Hey Iris". The phone's wake models are phrase-specific classifiers;
   they cannot be re-pointed at a new phrase by changing text.
2. **The PC path is regex-bound.** Changing the product name leaves `NAME`, `LEADING_WAKE` and `NEAR_MISS`
   (`wakeword.py:27-42`) matching only Jarvis spellings. A transcript-only "Hey Iris" could be added in a day, but it
   would be untested and the Whisper behaviour is the unknown (below).
3. **Personal training is not a shortcut.** `train_wakeword.py` trains a small network that *sits on top of* the
   openWakeWord features for "Hey Jarvis" (positives are 25 recordings plus synthetic Kokoro voices); it needs the
   non-public openWakeWord models on the phone and could in principle be retargeted to another phrase, but only
   in owner debug builds, and the result would be a personal model only.

**Phonetic similarity.** "Jarvis" is /ˈdʒɑːrvɪs/ and "Iris" is /ˈaɪrɪs/. They share the unstressed ending "-is" and the
rhotic vowel but differ in the first syllable and in the consonant cluster, so an acoustic model for one will not
reliably fire for the other (the opposite is also true: a trained "Hey Iris" model will not treat "Hey Jarvis" as a
match, which is why both phrases need separate models). "Iris" is also a **short** two-syllable word, which is the
hard case for wake words: fewer phonemes mean a higher false-accept rate. It is acoustically near common words and
names ("Hey, is...", "I Riz", "Arris", "Ayris", "Hey Alice" in some accents, "Hey Eris"), and Whisper may transcribe
it as "Hey, Iris" (flower), "Hi Iris", "Hairis", "Ayrish" or drop the leading "Hey". For Tamil speakers the Tamil
spelling of the name would also need to be defined (`jarvis_core/speech.py:420` shows the existing pattern for Jarvis).
These are expectations from the phonology, not measurements: measuring them is the point of the protocol below.

A competing assistant already uses "hey iris" as its offline wake phrase (see NAME_AVAILABILITY.md), which is a
reason to consider a different phrase (for example "Hey IRIS Local" or a coined name) regardless of the audio results.

## 4. Custom-verifier and training support

| Route | Support | Notes |
|---|---|---|
| openWakeWord training notebooks | Open-source: synthetic speech from open TTS, several thousand clips, negative audio of roughly 30,000 hours, small classifier on a frozen feature extractor; stated target under 0.5 false accepts per hour and under 5 percent false rejects | Pre-trained *models* are non-commercial; a self-trained model's licence depends on the training data and TTS licences chosen (use only permissively licensed data) |
| openWakeWord "custom verifier" | A second-stage filter trained on specific speakers' voices; cuts false accepts, makes the system less responsive to other voices | Fits a personal-device assistant; no openWakeWord verifier exists in this repository; the separate speaker check `jarvis_core/voiceprint.py` (the optional voice lock, applied in `voice.py:218-225`) is the nearest existing piece |
| livekit-wakeword (Apache-2.0) | A command line tool that trains a custom phrase from a text phrase using generated speech (about 1,000 clips for the standard model), adapting a pretrained encoder; any language through a language option; requires a CUDA GPU or Apple silicon and a LiveKit Cloud project for the speech generation; runs on ONNX Runtime; publishes recall of about 87 to 90 percent at 0.1 to 1 false alarm per hour on its own benchmark (the authors note the benchmark uses their own TTS and may favour their models); its README says the project's earlier openWakeWord-based implementation is deprecated and incompatible with the new runtimes | This is the most compatible route because `LiveKitWake.kt` already ports the runtime. Its model-weights licence is not separately stated on the page read, only the repository's Apache-2.0: confirm in the release before depending on it |
| This repo's own `train_wakeword.py` | Personal, per-user, owner debug builds | Not a route for a public model |

## 5. What a new model needs

1. **Data licence review.** Every TTS voice and every noise or speech corpus used to train must permit commercial and
   redistributed use (record the licence per source in `docs/branding/ASSET_PROVENANCE.md` style, adapted for models).
2. **Positives:** thousands of synthetic utterances of the phrase across voices, speeds and accents, including Indian
   English and Tamil-accented English (the owner's users), plus real recordings from volunteers with written consent.
3. **Negatives:** hours of speech (conversation, TV, music, news), near-miss phrases ("Hey Iris" vs "Hey Alice", "Hi, is
   it", "Hey Jarvis", "Hey Travis" style confusables), room noise, the owner's own environment.
4. **Output:** `.onnx` plus a model card (training date, data licences, thresholds, evaluation results, tool versions),
   plus a `NOTICE` entry. Models are not committed to the repository without a recorded licence.
5. **Runtime fit:** the model must run in the existing `LiveKitWake` pipeline (same 80 ms step) or a documented sibling,
   with no new resident process.
6. **Both phrases:** the PC and phone keep "Hey Jarvis" as a legacy phrase (MIGRATION_GUIDE.md section 8).

## 6. Evaluation protocol

All results go into a table with the commit, the model hash and the date. Thresholds are fixed **before** testing and
may not be changed after seeing the results of the run being judged.

**Test set.** Do not tune on the test set.

| Factor | Levels |
|---|---|
| Speakers | at least 20 (at least 8 female, at least 8 male, two children if the product targets families), accents: Indian English (several regions), Tamil-accented English, one neutral English; each says the phrase 20 times at normal, quiet and raised volume |
| Microphones | the phone's bottom mic, a headset (wired and Bluetooth), a laptop mic, the PC speakerphone / USB mic, a far-field distance of 3 m |
| Rooms and noise | quiet room, fan or air conditioner, kitchen, street, car (moving), 60 and 70 dBA babble |
| Distractors | TV news and drama (Tamil, Hindi, English), music with vocals, podcasts, other people saying near-miss phrases, a competing assistant saying its own wake phrase, the product's own spoken replies (self-trigger) |
| Duration for false accepts | at least 24 hours per distractor class on the phone in a normal home (screen on and off, charging and not), and 24 hours on the PC call page |

**Metrics and pass or fail thresholds** (proposed; owner may tighten):

| Metric | How measured | Pass |
|---|---|---|
| False accepts per hour (all distractors) | count wakes with no genuine phrase, divided by hours | at most 0.5 per hour overall and 0 in quiet-room hours; reported per class |
| False reject rate | genuine phrases missed, per speaker and overall | overall at most 10 percent in quiet, at most 20 percent at 70 dBA; no single speaker above 30 percent |
| Near-miss rejection | "Hey Jarvis" (against a new-phrase model), "Hey Alice", "Hey Eris" | at most 2 percent accepted |
| Latency | time from end of phrase to the wake signal, 95th percentile, on the test phone and on a mid-range PC | at most 400 ms from the phrase end (phone), the first-token card appears within 1 s |
| CPU | per-process CPU while idle listening over 1 hour (Android `dumpsys cpuinfo` or the existing `scripts/thread_cpu_watch.py` on PC) | not above the current LiveKit model's measured baseline; absolute target on the phone below 1 percent of one core average |
| Android battery | 8-hour screen-off run per `docs/companion/BATTERY_BENCHMARKS.md` method (existing `scripts/companion_battery_run.ps1`) | additional drain at most 1 percentage point per hour above the existing "Hey Jarvis" baseline; no wake lock held when the screen is off and the phone is not charging (the `ListenPolicy.kt` rule) |
| Self-trigger | the assistant speaks 100 replies containing the phrase "iris" | 0 wakes |
| Stability | 7-day soak on the owner's phone | no crash, no growth in memory |

**Procedure.** (1) Freeze the model and thresholds. (2) Record the evaluation audio with consent and store it outside
the repository; audio and speaker identities never go in a report. (3) Replay recorded audio through
`WakeReplay.kt` / the PC `wakeword.score` path for repeatable false-accept numbers, then repeat live on a phone for
latency and battery. (4) Report with confidence intervals; with 24 hours per class a rate of 0.5 per hour is measured to
within roughly plus or minus 0.3 at 95 percent, so two independent days are required for a pass. (5) A model that
passes is added **alongside** the legacy phrase, never replacing it, and the setting default stays off until the owner
signs off.

Any failure leaves the product on "Hey Jarvis" and the documentation unchanged.

## 7. Honest wording until then

Allowed: "IRIS" as the product and assistant name; "Say Hey Jarvis" for the phrase that works; "A new wake phrase is
planned". Not allowed: "Hey IRIS", "say Hey IRIS", or any screenshot or demo that implies it works.
