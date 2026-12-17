# PC hold-to-talk (flag `ptt`, experimental, off by default)

Hold a chord, talk, let go: Iris transcribes and submits what was said. Replaces the wake word and open-mic VAD for
that one request, reliable in noise. Design note: `OFFLINE_VOICE_AUDIT.md`. Ideas from Freefall's `audio/early.py`
(MIT, github.com/walidboulanouar/freefall), rewritten for Iris.

## Status (honest)

| Part | State |
| --- | --- |
| `PttController` state machine (`jarvis_core/ptt.py`) | Done, unit-tested with fakes and a fake clock |
| Chord parsing and `ChordTracker` (exact-chord swallowing) | Done, unit-tested |
| Windows hook (`input_watch.Watcher(arbiter, chord)`) | Written; **not tested against real keyboard hardware** |
| `EarlyTranscriber` (250 ms pause rule) | Done, unit-tested on synthetic PCM; **no latency measured** |
| Microphone capture adapter, STT/submit wiring, HUD mic indicator | **Not wired**: needs a mic test by the owner |

Nothing in the development or the tests opened a microphone, recorded or saved audio.

## Settings

* `ptt` (false): master switch. `input_watch.start(ptt_sink=...)` only builds the chord when it is on.
* `ptt_hotkey` ("ctrl+space"): modifiers (`ctrl alt shift win`) plus one key (letter, digit, `F1`-`F24`, `space`, `tab`,
  `enter`, `backspace`, `capslock`). Needs a modifier unless it is a function key; an invalid value falls back to the default.
* `ptt_early_stt` (false): early endpointing; only counts with `ptt` on and speech-to-text that stays on this PC
  (`ptt.early_enabled`).

## Behaviour

* Key down starts capture (microphone opened only now; a 300 ms pre-roll belongs in the capture adapter), key up stops
  and transcribes, the text is submitted.
* Ignored: press while a request is running (`busy`), `paused`, `microphone-muted`, during the 0.4 s cooldown after a press.
* Discarded without transcribing: hold under 0.2 s (tap), clip under 0.3 s, hold over 30 s (stuck key; `tick()` closes
  the microphone at 30 s), paused or muted while holding, another key joining the chord.
* Stop / emergency stop (`PttController.stop()`): drops a press in progress and a transcript still being made.
* Pressing the chord while Iris speaks calls `interrupt_speech` first (barge-in).
* Injected keys (Iris's own typing, phone remote control) never count.
* Events (`on_event`) carry a name and reason only, never audio or text.

## The hook and the key conflict

The chord shares the existing low-level keyboard hook in `input_watch.py`. The hook callback only updates a small
tracker and queues work (`WorkerSink`); it never raises and never blocks. **Only the exact chord is swallowed**: the chord
key while exactly those modifiers are held, its auto-repeats, and its release. Ctrl+Space with Shift also held, or Space
alone, passes through. Modifiers are never swallowed. If Ctrl is released first the press ends and Space stays eaten
until it comes up, so no stray space is typed. The tracker double-checks modifiers with `GetAsyncKeyState` so a missed
key-up cannot leave Ctrl "held".

Default Ctrl+Space (chosen by the owner's brief; the audit note had suggested Ctrl+Alt+Space). Conflicts: it toggles
the Chinese/Japanese/Korean IME on and off, and is "trigger completion" in VS Code and many editors. Swallowing it
only happens while `ptt` is on; change `ptt_hotkey` (for example `ctrl+alt+space` or `f8`) if it clashes. Not used:
the emergency chord Ctrl+Alt+Shift+J, Esc twice.

## Early endpointing

`EarlyTranscriber.feed(chunk, audio)` per chunk: 30 ms windows, loudness against a running noise floor
(voice = 12 dB over it, at least -45 dBFS). After speech, 250 ms of quiet starts a transcription of a snapshot on a
worker thread. Any later sound (even soft, 6 dB over the floor and above -50 dBFS) invalidates it; a new pause makes a
new snapshot. `take()` at release returns the early text only if still valid, else None and the caller transcribes the
whole clip as usual. A failed or empty early run also returns None.

## Tests

`"%LOCALAPPDATA%/OpenJarvisLocal/venv/Scripts/python.exe" -m unittest tests.test_ptt tests.test_input_watch`

## Before enabling

Owner steps: wire the capture adapter (sounddevice, 16 kHz mono int16) to `PttController`, check the chord on the real
keyboard against the IME and editors, measure release-to-transcript latency with and without `ptt_early_stt`.
