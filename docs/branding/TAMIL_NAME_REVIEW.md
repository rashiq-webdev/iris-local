# Tamil spelling of the assistant name: review list

Status: **UNREVIEWED by a native Tamil speaker.** Written 2026-12-07 on branch `iris-prompts-migrate`. Nothing here is
final until a reviewer signs it off (owner decision 7 in `P0_REPORT.md`).

## Why the spelling matters

The Tamil voice (Facebook MMS) reads only Tamil script: it silently drops Latin letters. Checked with its own tokenizer
on 2026-12-07: `Iris` produces **0** input ids (silence), `ஐரிஸ்` produces 11 (every character is in its vocabulary).
So a Tamil reply or a Tamil sample phrase must carry the name in Tamil script, and `jarvis_core/speech.py`
(`TAMIL_LOANWORDS`) maps the Latin word to it. A wrong spelling is read aloud wrongly, not just shown wrongly.

## The spelling chosen

| Name | Tamil | Notes |
|---|---|---|
| Iris (current) | `ஐரிஸ்` | `ஐ` = "ai" as in "eye", then `ரிஸ்`. Constant `ASSISTANT_NAME_TAMIL` in `jarvis_core/branding.py` and `assistantTamil` in `desktop/src/branding.ts` (a test keeps the two equal) |
| Jarvis (legacy, wake phrase) | `ஜார்விஸ்` | Kept: the wake word model and the Tamil wake regexes (`jarvis_core/wakeword.py`, which also accepts `ஜார்வீஸ்`) still listen for it. Constant `LEGACY_NAME_TAMIL` |

Alternatives the reviewer may prefer: `ஐரிஸ்` (chosen), `ஐரீஸ்` (long vowel), `அயரிஸ்`. If the spelling changes, change the
two constants and `TAMIL_LOANWORDS["iris"]`; nothing else holds it.

## Every Tamil string that contains the name (all unreviewed)

| Where | Exact text |
|---|---|
| `jarvis_live/agent.py` `greeting("ta")` and `jarvis_server/live_voice.py` `TAMIL_GREETING` (the ready audio must equal it; `tests/test_live_greeting_ack.py`, `tests/test_branding_prompts.py`) | `வணக்கம், நான் ஐரிஸ். என்ன செய்யட்டும்?` |
| `voice_call.html` `ENROL_PHRASES[2]` (served with `@@ASSISTANT_TA@@` filled in) and `desktop/src/views/VoiceLock.tsx` `PHRASES[2]` | `ஐரிஸ், இன்றைக்கு எனக்கு என்ன நினைவூட்டல்கள் இருக்கின்றன?` |
| `jarvis_core/speech.py` `TAMIL_LOANWORDS["iris"]` | `ஐரிஸ்` |
| `desktop/src/help.ts` (Help panel, not part of this change) | `Iris-இடம் கேளுங்கள்` (Latin name inside a Tamil word: will be silent in speech) |

Unchanged legacy strings that still carry the old name, on purpose: `jarvis_core/wakeword.py` (`ஜார்விஸ்|ஜார்வீஸ்` in two
regexes), `jarvis_core/speech.py` `TAMIL_LOANWORDS["jarvis"]`, `scripts/train_wakeword.py` (`ஜார்`), and test fixtures.

## What the reviewer should answer

1. Is `ஐரிஸ்` the natural way to write and say the name, or should it be `ஐரீஸ்`?
2. Do the greeting and the sample phrase read naturally (vocative `ஐரிஸ், ...`)?
3. Spoken: listen to the greeting from the Tamil voice and mark it acceptable or not.

Sign-off: ______ (name, date). Until then the checklist item "Tamil spelling reviewed" stays open.
