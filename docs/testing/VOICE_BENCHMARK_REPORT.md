# Voice benchmark report (speech recognition)

Date: 2026-12-10. Code under test: `jarvis_core.speech.transcribe` (Whisper large-v3-turbo for English,
Tamil Whisper medium for Tamil, IRIS's own language selection and quiet-audio gate). Harness:
`testing/lab/asr_benchmark.py`.

## Evidence label

**Human-recorded corpus, direct audio injection.** Clips are real human speech from Google FLEURS
(`google/fleurs`, test split, CC-BY-4.0), fed straight to the transcriber. This does **not** exercise a
phone or PC microphone, Bluetooth glasses, the wake word, noise in a room, or live-human use. It measures
the recognition stack only. First 100 clips per language (1007.6 s English, 1324.7 s Tamil). Nothing in this
report is a result from a person using IRIS.

## Results

| Run | Clips returning text | WER | CER | Language chosen correctly | Latency p50 / p95 | Real-time factor |
|---|---|---|---|---|---|---|
| English, as shipped | 25 / 100 | 0.750 | 0.736 | 100% (of the clips that returned text) | 0.31 s / 0.42 s | 0.032 |
| English, loudness-normalised (RMS 0.1) | 100 / 100 | **0.050** | **0.021** | 100% | 0.36 s / 0.61 s | 0.039 |
| Tamil, as shipped | 53 / 100 | 0.781 | 0.655 | 30% | 2.7 s / 20.2 s | 0.458 |
| Tamil, loudness-normalised (RMS 0.1) | 76 / 100 | 0.678 | 0.497 | 39% | 2.4 s / 18.4 s | 0.439 |

WER = word error rate, CER = character error rate, both after lowercasing, NFC and punctuation removal.
Empty output counts as a full miss, which is why the as-shipped rows look so bad.

## Finding 1: the as-shipped English number is a level artefact, not model quality

75 of 100 English clips returned nothing. Normalising each clip to RMS 0.1 before transcription removes
every empty result and gives 5.0% WER. On the 25 clips that did return text without normalisation, WER was
5.3%, so the model is equally accurate on both sets; the difference is only whether text came back.

Cause: `speech.py` discards a result when the clip RMS is below `VERY_QUIET_RMS = 0.03` (and one-word results
below `QUIET_RMS = 0.06`). FLEURS clips have a median RMS of 0.0017, about 40 times quieter than the call
speech the thresholds were tuned on (0.065 to 0.19). So the gate behaves as designed on this data.

What this does and does not tell us:

- It is **not** shown to be a bug. A real microphone at normal volume sits well above the threshold.
- It is **not** cleared either. A soft-spoken user, a far-field microphone or heavy AGC could land under
  0.03 and get silence with no explanation. That needs recorded speech from real devices at several
  distances and volumes; this corpus cannot answer it.
- Suggested follow-up for the owner to decide: surface "I couldn't hear that, please speak up" when the
  gate drops a clip, instead of dropping it silently.

## Finding 2: Tamil is weak even after normalising, so this one is not a level artefact

Normalising raises Tamil from 53 to 76 clips returning text and cuts WER from 0.78 to 0.68, but it is still far
behind English (0.05). Three separate problems show up in the normalised run:

1. **24 clips still return nothing.** They average 17.3 s, so they are the longest clips. Likely a length or
   hallucination-filter limit rather than loudness; not yet diagnosed.
2. **Wrong language tag on correct text.** 61 of 100 clips are tagged `en`. In 37 of those the transcript is
   Tamil script and mostly right (for example "பதுவாக பேசும் போது மேலாளர்கள்..." for "பொதுவாக பேசும்போது
   மேலாளர்கள்..."). So the 39% language-detection figure understates the text, but a wrong tag could
   send a Tamil request down the English path in the app. Needs a check in the live call flow.
3. **Spelling and script errors in the text itself.** Word-level errors are mostly small (spelling variants,
   split or joined words), some output is romanised ("hydrogen ioni lnbth elektroongal...") and some has
   invented trailing words. WER is a harsh measure for Tamil because of agglutination; CER (0.50) is
   the fairer figure, and it is still high.

Plain reading: Tamil recognition is usable for gist on clear speech, not reliable for commands. This
matches the pre-existing Tamil caveat in `TAMIL_LOCALIZATION_REPORT.md`. Whether to improve it (a larger
Tamil model, language-tag handling, long-clip chunking) is an owner decision; I have not changed any code.

## Finding 3: the 24 empty Tamil clips were a threshold bug, now fixed

Evidence label: human-recorded corpus (FLEURS), direct injection, normalised to RMS 0.1, 100 clips, same sample as Finding 2.

Diagnosis (`testing/lab/asr_diagnose.py`, `asr_probe_tamil.py`): on all 24 clips that came back empty the Tamil model
produced a single segment with average log-probability -0.05 or better and no-speech probability 0.0, i.e. a confident
transcript. `_believable()` in `jarvis_core/speech.py` threw every one away because Whisper's repetition test (gzip
compression ratio of the text, limit 2.4) was tuned on English. Real Tamil sentences measured 2.43 to 3.91. The general
model's English-forced pass on these clips returned Devanagari/Telugu-looking text, which the wrong-alphabet check rightly rejects,
so nothing was left.

Fix: a per-language limit (English 2.4, Tamil 5.0); the short-loop check still runs. Re-run of the same 100 clips:

| | before | after |
|---|---|---|
| Empty results | 24 | 0 |
| WER | 0.678 | 0.384 |
| CER | 0.497 | 0.149 |
| Language reported `ta` | 39% | 68% |

Caveats. The 5.0 limit rests on 24 clips: the highest legitimate ratio seen was 3.91, and true loops compress far above 5,
but no noise-only Tamil set was run, so the false-accept side is untested. The latency in the second run is not comparable (p50 10.8 s,
p95 117 s versus 2.4 s and 18.4 s): the Tamil model ran on the CPU in the second run, with the GPU not used. Whether the app
picks the GPU in real use was not checked here. The Tamil result is still not good enough to call finished (WER 0.384), and
IndicConformer, code-mixed speech and noise are still unmeasured.

Noise check (`testing/lab/asr_noise_check.py`, synthetic audio, direct injection): 13 non-speech signals (white and pink noise at two
levels, a 50 Hz hum, clicks, silence; 10 s and 20 s) on the "auto" and Tamil page settings, 26 runs. Nothing was accepted (0 of 26).
Weak evidence: the median time was 0.1 s, so the voice-activity filter removed these signals before any model decoded them, and the
new limit was never exercised. A real test needs non-speech that voice detection lets through (a TV, music, other people's
speech in another language), which this lab does not have recorded.

Why Tamil ran on the CPU (read from the PC's audit log, 2026-12-11): `jarvis_core/gpu.py` puts the Tamil Whisper (850 MB) on the GPU
only when free video memory minus 850 MB minus the memory kept for the local language model still leaves headroom. The log shows
`device: cpu` at every Tamil load today (free 4.5 GB with 3.6 GB reserved for the model; later 861 MB free with nothing
reserved). At the time 5.9 of 8 GB were in use by the local model server, the Iris server and an Android emulator. On the CPU a long
Tamil clip took 10 to 117 s in the benchmark, so long Tamil turns are slow whenever the GPU is that full. That is the placement rule
working as designed; whether to change the trade-off (Tamil speed against room for the local model) is an owner decision.

## Not measured

- IndicConformer or other Indic ASR comparison: the models are gated on Hugging Face and no access was
  available, so no comparison was made.
- Code-mixed Tamil-English speech, accents beyond the FLEURS speakers, noise, reverberation, and
  telephone-band or Bluetooth audio.
- Per-speaker breakdown, and any statistical interval. 100 clips per language is a screening sample.
- Text-to-speech quality (separate slice; licence review notes are in `AUTOMATED_TESTING_LAB.md`).

## Reproduce

```
cd testing/lab
python asr_benchmark.py --lang en --n 100 --out asr_en.json
python asr_benchmark.py --lang en --n 100 --normalize-rms 0.1 --out asr_en_norm.json
python asr_benchmark.py --lang ta --n 100 --out asr_ta.json
python asr_benchmark.py --lang ta --n 100 --normalize-rms 0.1 --out asr_ta_norm.json
```

Run with the IRIS venv Python on the GPU, one job at a time. Raw outputs are kept outside the repo in
`%LOCALAPPDATA%\OpenJarvisLocal\lab-runs`; the audio is not committed.
