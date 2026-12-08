"""'Hey Iris' wake phrase, on this PC (transcript only).

The PC has no wake-word model for "Hey Iris": the only wake models are the phone's (a build-time input, see
docs/release/IRIS_RENAME_UPGRADE.md) and none can run here, so nothing is invented. With wake mode on, the transcript
decides: only clips whose first words say "Iris" reach the brain, which also keeps TV and other people's talk out.
Saying just "Hey Iris" opens a short window in which the next sentence doesn't need it. The old phone phrase no longer wakes
anything (owner decision, 2026-12-08). `available()` is therefore always False, `score()` is 0 and the near-miss path
is off, so the voice server never runs a model here.
"""
import re
import threading
import time

from . import state

FOLDER = state.ROOT / "wakeword"
SCAN_SECONDS = 3.0
FRAME = 1280  # 80 ms at 16 kHz
FOLLOW_UP_SECONDS = 10.0  # after a bare "Hey Iris", the next sentence is accepted without it
# How Whisper writes the name (Tamil script too). "Iris" is a real English word, so it only counts after a greeting or
# at the very start of the sentence.
_VARIANTS = r"iris|irish|iriss|iris's|eyris|airis|ayris|ires|eyeris|irus|iras|iriz|irys|iyris"
_TAMIL = "ஐரிஸ்|இரிஸ்|ஐரீஸ்|அய்ரிஸ்"
NAME = re.compile(r"\b(?:hey|hay|hi|ok(?:ay)?|hello)\W+(?:" + _VARIANTS + r")\b|" + _TAMIL, re.I)
# Whisper sometimes writes "Hey" as "A." or "Hay": short fillers before the name are part of the wake phrase.
LEADING_WAKE = re.compile(r"^\W*(?:(?:hey|hay|hej|hi|ok(?:ay)?|hello|ah|eh|uh|he|hai|[a-z])\W*)?(?:" + _VARIANTS + "|" + _TAMIL +
                          r")(?=[\s,.!?:;-]|$)[\s,.!?:;-]*", re.I)  # \b fails after Tamil letters

_armed = {"until": 0.0}
_lock = threading.Lock()


def available():
    """No model for "Hey Iris" runs on the PC."""
    return False


def near_miss_wake(words, audio, phone_hint=0.0):
    """Off: there is no PC model to confirm a near miss."""
    return False


def _model():
    """No PC model (kept so the voice server's warm-up list still works)."""
    return None


def score(audio):
    return 0.0


def armed():
    return time.monotonic() < _armed["until"]


def arm():
    _armed["until"] = time.monotonic() + FOLLOW_UP_SECONDS


def disarm():
    _armed["until"] = 0.0


def strip(text):
    """The command without the leading wake phrase: "Hey Iris, play music" -> "play music"."""
    text = (text or "").strip()
    for _ in range(3):  # "Hey Iris, Hey Iris" said twice
        shorter = LEADING_WAKE.sub("", text, count=1).strip()
        if shorter == text:
            break
        text = shorter
    return text


def heard_name(text):
    """The transcript's first few words contain the name (confirms it was meant for us)."""
    text = " ".join((text or "").split())
    # "Hey Iris ..." anywhere in the first words, or the name leading the sentence ("Iris, open notepad"). "Iris" alone
    # later in a sentence ("the iris flower") is just a word.
    return bool(LEADING_WAKE.match(text)) or bool(NAME.search(" ".join(text.split()[:5])))
