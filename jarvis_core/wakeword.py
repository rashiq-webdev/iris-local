"""'Hey Jarvis' wake word, on this PC.

openWakeWord's pre-trained "hey_jarvis" model (files in %LOCALAPPDATA%\\OpenJarvisLocal\\wakeword) scores the start of
each spoken clip. Licence: openWakeWord's code is Apache-2.0, but its pre-trained models are CC BY-NC-SA 4.0
(non-commercial; see NOTICE and THIRD_PARTY_NOTICES.md), so they are never shipped in the repository or in public
builds and are only an optional download for the owner's own use. The transcript then confirms "Jarvis" is really there (the model alone also fired on
"Hey Travis" for one voice in testing). With wake mode on, only clips that start with the wake word reach the brain,
which also keeps TV and other people's talk out. Saying just "Hey Jarvis" opens a short window in which the next
sentence doesn't need it.
"""
import os
from pathlib import Path
import re
import threading
import time

from . import state

FOLDER = state.ROOT / "wakeword"
MODEL_FILE = "hey_jarvis_v0.1.onnx"
# The user's real "Hey Jarvis" from the phone scored 0.30-0.98 (synthetic voices 1.00); their other phrases 0.00-0.02.
# The transcript must also say "Jarvis", so a low bar here only lets slightly more audio reach speech recognition.
THRESHOLD = 0.25
SCAN_SECONDS = 3.0  # the wake word is at the start: scanning only this much keeps the check fast
FRAME = 1280  # 80 ms at 16 kHz, what the model expects
FOLLOW_UP_SECONDS = 10.0  # after a bare "Hey Jarvis", the next sentence is accepted without it
# How Whisper writes the name (it has written "Javis" for the user before); Tamil script too.
NAME = re.compile(r"\b(?:hey|hi|ok(?:ay)?|hello)?[\s,]*(?:jarvis|javis|jarvas|jervis|jarvus|jarves|jawas|javas|jarbis|"
                  r"jarvish|jaavis)\b|ஜார்விஸ்|ஜார்வீஸ்",
                  re.I)
# Whisper sometimes writes "Hey" as "A." or "Hay": short fillers before the name are part of the wake phrase.
LEADING_WAKE = re.compile(r"^\W*(?:(?:hey|hay|hej|hi|ok(?:ay)?|hello|ah|eh|uh|he|hai|[a-z])\W*)?(?:jarvis|javis|jarvas|jervis|"
                          r"jarvus|jarves|jawas|javas|jarbis|jarvish|jaavis|"
                          r"ஜார்விஸ்|ஜார்வீஸ்)(?=[\s,.!?:;-]|$)[\s,.!?:;-]*", re.I)  # \b fails after Tamil letters

# Short-clip spellings of the name that are too loose on their own ("Hey Jarb", 2026-11-25): "Hey" + a near miss.
# Only counted when the wake-word model also scores the same audio (near_miss_wake), so ordinary talk can't wake.
NEAR_MISS = re.compile(r"^\W*(?:hey|hay|hej|hi|ok(?:ay)?|que|k)\W+(?:jarb\w*|jarv\w*|jerv\w*|jarw\w*|garvis|harvis|"
                       r"charvis|jabis|jaabis|jaa?vi\b|jar(?=\W|$))", re.I)
NEAR_MISS_SCORE = 0.25
# A soft "Hey Jarvis" (phone on the table, 2026-11-25): the phone's model scored 0.32-0.48 and Whisper wrote
# "Hey Dad" / "Thank you.". Both models half-hearing it in the same clip counts; the user's other speech scored at
# most ~0.15 on the phone and 0.11 here.
PHONE_HINT = 0.3


def near_miss_wake(words, audio, phone_hint=0.0):
    """ "Hey Jarb" etc. counts as the wake word when this PC's model hears "Hey Jarvis" in the same clip; so does
    any transcript when the phone's model also half-heard it (phone_hint >= PHONE_HINT)."""
    if not available():
        return False
    near = bool(words) and bool(NEAR_MISS.search(words))
    if not near and phone_hint < PHONE_HINT:
        return False
    return score(audio) >= NEAR_MISS_SCORE


_cache, _lock = {}, threading.Lock()
_armed = {"until": 0.0}


def available():
    return (FOLDER / MODEL_FILE).is_file()


def _model():
    if "model" not in _cache:
        from openwakeword.model import Model

        _cache["model"] = Model(wakeword_models=[str(FOLDER / MODEL_FILE)], inference_framework="onnx",
                                melspec_model_path=str(FOLDER / "melspectrogram.onnx"),
                                embedding_model_path=str(FOLDER / "embedding_model.onnx"))
    return _cache["model"]


def score(audio):
    """Highest wake-word score in the first SCAN_SECONDS of a float32 16 kHz clip (0..1)."""
    import numpy

    pcm = (numpy.clip(audio[:int(16000 * SCAN_SECONDS)], -1, 1) * 32767).astype(numpy.int16)
    with _lock:  # the model keeps state between frames: one clip at a time
        model = _model()
        model.reset()
        best = 0.0
        for start in range(0, max(len(pcm) - FRAME, 0) + 1, FRAME):
            frame = pcm[start:start + FRAME]
            if len(frame) < FRAME:
                break
            best = max(best, max(model.predict(frame).values()))
            if best >= 0.98:
                break  # sure enough: stop early
        model.reset()
    return round(float(best), 3)


def armed():
    return time.monotonic() < _armed["until"]


def arm():
    _armed["until"] = time.monotonic() + FOLLOW_UP_SECONDS


def disarm():
    _armed["until"] = 0.0


def strip(text):
    """The command without the leading wake phrase: "Hey Jarvis, play music" -> "play music"."""
    text = (text or "").strip()
    for _ in range(3):  # "Hey Jarvis, Hey Jarvis" said twice
        shorter = LEADING_WAKE.sub("", text, count=1).strip()
        if shorter == text:
            break
        text = shorter
    return text


def heard_name(text):
    """The transcript's first few words contain the name (confirms the model, rules out "Hey Travis")."""
    return bool(NAME.search(" ".join((text or "").split()[:5])))
