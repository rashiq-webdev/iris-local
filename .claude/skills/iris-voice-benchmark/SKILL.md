---
name: iris-voice-benchmark
description: Measure IRIS speech recognition (English, Tamil, mixed) on a public benchmark set with word and character error rates and latency, and record the result honestly as benchmark evidence, not as real-user validation.
---

# IRIS voice benchmark

## Activate when
A change touches speech recognition, language detection, the speech gate or model choice, or a report needs ASR numbers.

## Rules
- Use public, licensed benchmark audio (FLEURS and similar) or recordings the owner consented to. Never upload private voice recordings. Never commit raw recordings, datasets or unapproved weights.
- Serialize GPU work: one GPU task at a time.
- Label results "benchmark corpus (read speech)". They do not show how real people, in a real room, soft-spoken or far-field, are recognised; that stays in `docs/testing/REMAINING_HUMAN_VALIDATION.md`.

## Tools
`testing/lab/asr_benchmark.py` (run with the project venv Python), `asr_diagnose.py`, `asr_noise_check.py`, `asr_probe_tamil.py`, wrappers `run_asr.sh` and `run_asr_norm.sh`. Results and method: `docs/testing/VOICE_BENCHMARK_REPORT.md` and `TAMIL_LOCALIZATION_REPORT.md`.

## Workflow
1. Read the last report for the baseline numbers. 2. Run the benchmark on the same clips. 3. Compare WER, CER, language tagging and latency. 4. Append the new run to the report with the commit, model and date; state what it cannot show.
