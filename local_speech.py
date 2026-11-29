"""Offline recognition and synthesis for terminal voice mode (English and Tamil).

Uses the shared engines in jarvis_core/speech.py: Whisper large-v3-turbo, Kokoro (English), Meta MMS (Tamil).
"""


def listen(root, language="ta"):
    """Record one command (up to 7 seconds) from the default microphone and transcribe it."""
    import numpy
    import sounddevice

    from jarvis_core import speech

    frames = []
    with sounddevice.InputStream(samplerate=16_000, channels=1, dtype="float32") as microphone:
        for _ in range(70):
            if (root / "microphone-muted").exists() or (root / "paused").exists():
                raise RuntimeError("Microphone is unavailable while muted or paused.")
            chunk, _ = microphone.read(1600)
            frames.append(chunk[:, 0])
    text, _ = speech.transcribe(numpy.concatenate(frames), language)
    return text


def synthesize(message, audio, language="ta"):
    """Write a spoken WAV file (kept for older callers)."""
    from pathlib import Path

    from jarvis_core import speech

    Path(audio).write_bytes(speech.synthesize(message, language))


def speak(message, language="ta"):
    from jarvis_core import speech

    speech.play(message, language)
