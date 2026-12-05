# Tamil speech recognition: offline evaluation (2026-12-04)

Reproduce: `venv\Scripts\python.exe scripts\tamil_stt_eval.py [--warm] [--langs en,auto,ta] [--variants native,harness,slow,fast,noisy] [--voiceprint] [--out file.json]`.
It needs no server and touches no owner data: LOCALAPPDATA is pointed at a temp folder holding junctions to the
installed models. Audio is generated in memory and never saved; only text and numbers are reported. It calls the same
function as the `/live/stt` route (`jarvis_server.live_voice._recognize`: voice gate, voice lock, large-v3-turbo English
decode, Tamil model `whisper-tamil-medium`). `--wav file.wav --expected "..."` evaluates a real recording.

Test set: 10 Tamil phrases (time, day, volume up/down, open Chrome, weather, capital, joke, battery, reminder) made by
Jarvis's Meta MMS Tamil voice (16 kHz native) and 4 English controls made by Kokoro. Variants: `native` (as generated),
`harness` (the old call-test chain: linear 16->24 kHz, sample repetition to 48 kHz, every 3rd sample to 16 kHz),
`slow`/`fast` (0.9x / 1.1x by resampling, pitch moves too), `noisy` (white noise at 20 dB SNR). "page" is the call
page's language sent to `/live/stt` (`en` is what every call starts with). CER = character edit distance / expected
length after removing spaces and punctuation (1.0 = nothing right). The Tamil model ran on the CPU in all runs
(about 5 s per phrase; the GPU was shared), English on the GPU (about 0.25 s).

## Cause of the empty results: found and reproduced

Every Jarvis Live call starts in English (`jarvis_live/agent.py: lang = "en"`) and the agent sends that as `?lang=en`.
In `_recognize`, the Tamil model is used only "when the call is in Tamil or the Tamil model is already loaded" (so a
call never stalls loading it). Nothing ever loaded it at call start (`warm_up` loads English STT, English TTS, brain),
and it is released after 10 idle minutes. So the first Tamil question of a call, spoken to an English-start call, gets
only the English decode, which is unsure on Tamil speech, and the route returns `""`.

Cold Tamil model, page `en`, native audio (before any change; voice lock off, and again with the owner's voiceprint
copied in: the lock made no difference):

| Run | Tamil phrases empty | English controls empty |
|---|---|---|
| cold, lock off | 7 of 10 (the other 3 returned English-letter junk, CER 1.7-2.1) | 0 of 4 |
| cold, lock on | 7 of 10 (different phrases; junk on the rest) | 0 of 4 |

The owner's live observation was 5 of 6 empty; the same mechanism. Not the cause: the test harness audio (the
`harness` chain scores the same as `native`, below), the voice gate (loudness and speech seconds pass for the synthetic
voice), thresholds in `_believable` (the Tamil decode of the same clips is accepted when the model is loaded).

## After the fix (Tamil model warmed at call start, `--warm`)

Mean CER and empties for the 10 Tamil phrases / 4 English controls:

| Variant | Tamil, page `ta` | Tamil, page `en` | Tamil, page `auto` | English (page en) |
|---|---|---|---|---|
| native | 0 empty, CER 0.140 | 0 empty, 0.140 | 0 empty, 0.140 | 0 empty, 0.000 |
| harness (old call-test chain) | 0 empty, 0.136 | 0 empty, 0.306 | 0 empty, 0.136 | 0 empty, 0.000 |
| fast 1.1x | 0 empty, 0.123 | 0 empty, 0.123 | 0 empty, 0.123 | 0 empty, 0.000 |
| slow 0.9x | 0 empty, 0.140 | 0 empty, 0.467 | 0 empty, 0.310 | 0 empty, 0.000 |
| noisy 20 dB | 0 empty, 0.120 | 0 empty, 0.290 | 0 empty, 0.120 | 0 empty, 0.000 |

(Before: cold page `en`, native, 7/10 empty and CER 1.24; page `ta` with the model already loaded, first run:
native CER 0.122, harness 0.106, 0 empty.) English output was identical for the 4 controls in every run, 0.2-0.6 s.

What this means:

- Empty results are gone only if the Tamil model is loaded when the question arrives. The fix loads it in the
  background when a call starts (and when an unsure English turn finds it missing). A call within the first
  ~10-20 s after connecting (CPU load) can still be answered without Tamil; the next turn works.
- Remaining weakness, not changed: when the page says `en` and the Tamil model is loaded, a Tamil utterance is
  sometimes accepted by the English decode as Latin-letter transliteration ("Ippoddu, Neeram, Ennark") because
  large-v3-turbo is confident about it (score above the -0.9 bar). Examples: time/reminder phrases; slow and noisy
  variants raise the page-`en` CER to 0.29-0.47 against 0.12-0.14 on page `ta`. Page `auto` (bar -0.75) removes most
  of it except slow speech (0.31). Making the call start as `auto` or raising the `en` bar would change English
  behaviour and was not done; it needs a test with the owner's real voice.
- Synthetic Tamil is cleaner than a person (and the CER is measured against Jarvis's own TTS text). These numbers
  show the pipeline and the harness are not the problem; they do not predict accuracy for a human voice.
- Model size/other models: not measured (nothing else on disk; only recommendation: if real Tamil speech scores badly,
  try a Tamil large model converted to CTranslate2 and compare with this script and `--wav`).
