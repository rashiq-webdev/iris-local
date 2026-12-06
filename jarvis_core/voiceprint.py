"""Voice lock: Jarvis answers voice commands only when the speaker sounds like the enrolled user.

The user records a few phrases once from the signed-in call page (the same microphone path as calls). Each phrase
becomes a speaker embedding (3D-Speaker CAM++ via sherpa-onnx, on this PC). Their average is the voiceprint, kept in
%LOCALAPPDATA%\\OpenJarvisLocal\\voiceprint.json and never sent anywhere. On a call, each spoken command is
compared with it before anything else runs; a different voice (TV, people nearby) is ignored.

This is a noise filter, not authentication: a recording of the user could pass it. Approvals stay tap-only.
"""
from datetime import datetime
import json
import threading

from . import state

MODEL = state.ROOT / "speaker-model" / "3dspeaker_speech_campplus_sv_zh_en_16k-common_advanced.onnx"
PRINT_FILE = state.ROOT / "voiceprint.json"
RATE = 16000
MIN_ENROLL_SPEECH = 1.5  # seconds of speech per enrolment phrase
MIN_ENROLL_CLIPS = 3
SHORT_SPEECH = 1.0  # below this, embeddings are less reliable: allow a slightly lower score
SHORT_MARGIN = 0.08
THRESHOLD_RANGE = (0.3, 0.45)
# The threshold comes from the user's own enrolment phrases (their weakest self-match minus a margin), clamped to
# this range. First real calls (2026-11-23): enrolment self-matches 0.76-0.82, but the user's hands-free call turns
# scored 0.37-0.67 (distance, echo cancelling), while TV/background scored 0.0-0.34. A 0.2 margin (cut-off 0.56)
# rejected many of the user's own commands; 0.35 gives about 0.41.
SELF_MARGIN = 0.35


def threshold_for(record):
    low, high = THRESHOLD_RANGE
    scores = record.get("self_scores") or []
    return round(min(high, max(low, min(scores) - SELF_MARGIN)), 3) if scores else low

_cache, _lock = {}, threading.Lock()


def _extractor():
    with _lock:
        if "extractor" not in _cache:
            import sherpa_onnx

            config = sherpa_onnx.SpeakerEmbeddingExtractorConfig(model=str(MODEL), num_threads=2)
            _cache["extractor"] = sherpa_onnx.SpeakerEmbeddingExtractor(config)
        return _cache["extractor"]


def speech_only(audio):
    """Keep only the parts with speech (silero VAD), so silence and room noise don't dilute the voice."""
    import numpy
    from faster_whisper.vad import VadOptions, collect_chunks, get_speech_timestamps

    stamps = get_speech_timestamps(audio, VadOptions(min_silence_duration_ms=300, speech_pad_ms=100))
    if not stamps:
        return numpy.zeros(0, dtype="float32")
    chunks, _ = collect_chunks(audio, stamps)
    return numpy.concatenate(chunks).astype("float32") if chunks else numpy.zeros(0, dtype="float32")


def embed(speech):
    import numpy

    extractor = _extractor()
    with _lock:
        stream = extractor.create_stream()
        stream.accept_waveform(RATE, speech)
        stream.input_finished()
        vector = numpy.asarray(extractor.compute(stream), dtype="float32")
    return vector / (numpy.linalg.norm(vector) or 1.0)


def load():
    try:
        data = json.loads(PRINT_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if data.get("embedding") and data.get("model") == MODEL.name else None


def enrolled():
    return load() is not None


def lock_on():
    return bool(state.load_settings().get("voice_lock")) and enrolled()


def clip_embedding(audio):
    """One enrolment phrase -> (embedding as list, seconds of speech). Raises ValueError if it's too short."""
    speech = speech_only(audio)
    seconds = len(speech) / RATE
    if seconds < MIN_ENROLL_SPEECH:
        raise ValueError(f"Only {seconds:.1f} s of speech was heard. Read the whole sentence, a little louder.")
    return embed(speech).tolist(), round(seconds, 1)


def enroll(embeddings):
    """Save the voiceprint from enrolment phrase embeddings and turn the lock on. Returns the saved record."""
    import numpy

    if len(embeddings) < MIN_ENROLL_CLIPS:
        raise ValueError(f"Record at least {MIN_ENROLL_CLIPS} phrases.")
    vectors = numpy.asarray(embeddings, dtype="float32")
    mean = vectors.mean(axis=0)
    mean /= numpy.linalg.norm(mean) or 1.0
    # Leave-one-out: how well each phrase matches the voiceprint built from the others.
    self_scores = []
    for index in range(len(vectors)):
        others = numpy.delete(vectors, index, axis=0).mean(axis=0)
        self_scores.append(float(vectors[index] @ (others / (numpy.linalg.norm(others) or 1.0))))
    threshold = threshold_for({"self_scores": self_scores})
    record = {"model": MODEL.name, "embedding": mean.tolist(), "clips": len(vectors), "threshold": threshold,
              "self_scores": [round(score, 3) for score in self_scores],
              "created": datetime.now(state.IST).isoformat(timespec="seconds")}
    state.atomic_write(PRINT_FILE, json.dumps(record))
    state.save_settings({"voice_lock": True})
    state.audit("voice_lock", "enrolled", {"clips": len(vectors), "threshold": threshold})
    return record


def reset():
    PRINT_FILE.unlink(missing_ok=True)
    state.save_settings({"voice_lock": False})
    state.audit("voice_lock", "reset", {})


MIN_SPEECH_SECONDS = 0.4
# Loudness (RMS) of the speech parts only. Real calls, 2026-11-24: the user's commands 0.23-0.26; every clip that was
# background noise or distant voices 0.08 or less. Settable as "voice_min_loudness".
MIN_SPEECH_LOUDNESS = 0.085


# The Android app's call-style microphone is quieter than Chrome's: the user's "Good morning" measured 0.039 and
# "Hey Jarvis" 0.04-0.06 (2026-11-24). The app always needs "Jarvis" in the words, which keeps noise out instead.
APP_MIN_LOUDNESS = 0.03


# Jarvis Desktop (the PC's own microphone): real Live calls, 2026-11-28 15:47-16:00, the owner's requests measured
# 0.039-0.085 (0.6-1.9 s of speech), every one dropped by the 0.085 floor. The owner chose to have it work without
# the voice lock: the floor only drops room noise, so a TV or a nearby voice can reach Jarvis unless the voice lock
# is on (then the voiceprint keeps them out).
DESKTOP_MIN_LOUDNESS = 0.035


def desktop_locked():
    record = load()
    return bool(record and record.get("desktop")) and lock_on()


def gate(audio, source="web"):
    """Fast check (5-50 ms, before any recognition): is there close, clear speech in this clip?

    Returns {"ok", "reason", "speech_seconds", "loudness", "speech"}; "speech" is the voiced audio for later steps."""
    import numpy

    speech = speech_only(audio)
    seconds = len(speech) / RATE
    loudness = float(numpy.sqrt(numpy.mean(speech ** 2))) if len(speech) else 0.0
    if source == "app":
        minimum = APP_MIN_LOUDNESS
    elif source == "desktop":
        minimum = DESKTOP_MIN_LOUDNESS
    else:
        minimum = float(state.load_settings().get("voice_min_loudness") or MIN_SPEECH_LOUDNESS)
    if seconds < MIN_SPEECH_SECONDS:
        reason = "no speech"
    elif loudness < minimum:
        reason = "background voice or noise"
    else:
        reason = ""
    return {"ok": not reason, "reason": reason, "speech_seconds": round(seconds, 1), "loudness": round(loudness, 3),
            "minimum": minimum, "speech": speech}


# The phone app has its own voiceprint, built from the user's own phone requests (the call-style microphone sounds
# different from Chrome). Measured 2026-11-25, each clip against a print made from the others: the user's whole
# requests 0.67-0.89 (0.54-0.71 against the Chrome print), the first second of speech 0.51-0.68; another voice 0.30.
# With the print built from 14 of those requests, all saved clips: the user 0.50-0.90 (Tamil the lowest), another
# voice 0.32. The first second alone doesn't separate (the user 0.30-0.71, the other voice 0.39), so the early wake
# check only rejects a clear mismatch.
APP_THRESHOLD = 0.45        # whole requests (was 0.374 with the Chrome print, where another voice scored 0.367)
APP_SHORT_THRESHOLD = 0.40  # under SHORT_SPEECH of speech ("stop", "yes")
APP_EARLY_REJECT = 0.25     # the wake check on the first ~1 s: below this it clearly isn't the user


def enroll_app(embeddings):
    """Save the phone voiceprint (from the user's own phone speech) next to the main one."""
    import numpy

    record = load()
    if not record:
        raise ValueError("Teach the main voiceprint first.")
    vectors = numpy.asarray(embeddings, dtype="float32")
    if len(vectors) < MIN_ENROLL_CLIPS:
        raise ValueError(f"Need at least {MIN_ENROLL_CLIPS} phone requests.")
    mean = vectors.mean(axis=0)
    mean /= numpy.linalg.norm(mean) or 1.0
    self_scores = []
    for index in range(len(vectors)):
        others = numpy.delete(vectors, index, axis=0).mean(axis=0)
        self_scores.append(round(float(vectors[index] @ (others / (numpy.linalg.norm(others) or 1.0))), 3))
    record["app"] = {"embedding": mean.tolist(), "clips": len(vectors), "self_scores": self_scores,
                     "created": datetime.now(state.IST).isoformat(timespec="seconds")}
    state.atomic_write(PRINT_FILE, json.dumps(record))
    state.audit("voice_lock", "app_enrolled", {"clips": len(vectors), "lowest": min(self_scores)})
    return record["app"]


def enroll_desktop(embeddings):
    """Save the PC microphone's voiceprint (Jarvis Desktop) next to the main one; the main one and the phone's are
    untouched. With no main voiceprint yet, this one becomes the main one too."""
    import numpy

    vectors = numpy.asarray(embeddings, dtype="float32")
    if len(vectors) < MIN_ENROLL_CLIPS:
        raise ValueError(f"Record at least {MIN_ENROLL_CLIPS} phrases.")
    record = load()
    if not record:
        record = enroll(embeddings)  # also turns the lock on, as teaching the first voiceprint always does
    mean = vectors.mean(axis=0)
    mean /= numpy.linalg.norm(mean) or 1.0
    self_scores = []
    for index in range(len(vectors)):
        others = numpy.delete(vectors, index, axis=0).mean(axis=0)
        self_scores.append(round(float(vectors[index] @ (others / (numpy.linalg.norm(others) or 1.0))), 3))
    record["desktop"] = {"embedding": mean.tolist(), "clips": len(vectors), "self_scores": self_scores,
                         "created": datetime.now(state.IST).isoformat(timespec="seconds")}
    state.atomic_write(PRINT_FILE, json.dumps(record))
    state.audit("voice_lock", "desktop_enrolled", {"clips": len(vectors), "lowest": min(self_scores)})
    return record["desktop"]


def reset_desktop():
    """Forget only the PC microphone's voiceprint (Jarvis Desktop falls back to the main one)."""
    record = load()
    if record and record.pop("desktop", None) is not None:
        state.atomic_write(PRINT_FILE, json.dumps(record))
        state.audit("voice_lock", "desktop_reset", {})


def verify(audio, speech=None, source="web"):
    """Is this the enrolled user? Returns {"ok": bool, "score": float|None, "reason": str}.

    With the lock off or no voiceprint, everything passes (score None). source="app" uses the phone voiceprint and
    its stricter thresholds when there is one."""
    import numpy

    record = load()
    if not record or not state.load_settings().get("voice_lock"):
        return {"ok": True, "score": None, "reason": "lock off"}
    speech = speech_only(audio) if speech is None else speech
    seconds = len(speech) / RATE
    if seconds < 0.3:
        return {"ok": False, "score": None, "reason": "no speech"}
    phone = record.get("app") if source == "app" else None
    desktop = record.get("desktop") if source == "desktop" else None  # the PC microphone's own print (Jarvis Desktop)
    print_vector = numpy.asarray((phone or desktop or record)["embedding"], dtype="float32")
    score = float(embed(speech) @ print_vector)
    if phone:
        threshold = APP_SHORT_THRESHOLD if seconds < SHORT_SPEECH else APP_THRESHOLD
        return {"ok": score >= threshold, "score": round(score, 3), "seconds": round(seconds, 1),
                "reason": "your voice" if score >= threshold else "not your voice"}
    # Recomputed from the saved self-scores, so a tuning change applies without recording the voice again.
    threshold = threshold_for(desktop or record) - (SHORT_MARGIN if seconds < SHORT_SPEECH else 0.0)
    return {"ok": score >= threshold, "score": round(score, 3), "seconds": round(seconds, 1),
            "reason": "your voice" if score >= threshold else "not your voice"}


def status():
    record = load()
    return {"enrolled": record is not None, "lock": lock_on(),
            "clips": record["clips"] if record else 0, "threshold": threshold_for(record) if record else None,
            "created": record["created"] if record else None,
            "desktop": ({"clips": record["desktop"]["clips"], "created": record["desktop"]["created"],
                         "threshold": threshold_for(record["desktop"])} if record and record.get("desktop") else None)}
