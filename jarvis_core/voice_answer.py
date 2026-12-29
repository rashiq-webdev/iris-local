"""A spoken answer to an approval ("Iris wants to ... Say yes or no"): yes, no, or not clear.

The whole utterance must be one of a short list of answers, so a sentence that merely contains "yes" ("yes, but
first tell me ...") or a recogniser's guess from noise doesn't approve anything. "OK"/"okay" are left out on
purpose: recognisers produce them from short sounds. Anything unclear stays pending; the click path always works.
"""
import re

YES = {
    "yes", "yeah", "yep", "yes please", "yes allow", "yes allow it", "allow", "allow it", "approve", "approve it",
    "approved", "go ahead", "yes go ahead", "do it", "yes do it", "confirm", "confirmed", "sure", "yes sure",
    # Tamil: aamaa / aam / sari / seyyi (as written by the recogniser, in Tamil script)
    "ஆமா", "ஆமாம்", "ஆம்", "சரி", "சரி செய்", "செய்", "ஓகே செய்",
}
NO = {
    "no", "nope", "no thanks", "no thank you", "deny", "deny it", "denied", "dont", "do not", "dont do it",
    "do not do it", "cancel", "cancel it", "stop", "no stop", "no cancel", "no dont",
    # Tamil: vendaam / illa / venaam
    "வேண்டாம்", "வேணாம்", "இல்ல", "இல்லை", "நிறுத்து",
}


def normalise(text):
    text = (text or "").strip().lower()
    text = re.sub(r"['’`]", "", text)          # "don't" -> "dont"
    text = re.sub(r"[.,!?;:\"]+", " ", text)
    words = text.split()
    while words and words[-1] in {"iris", "jarvis", "please"} and len(words) > 1:  # "yes iris" (or the old name), "allow please"
        words.pop()
    while words and words[0] in {"iris", "jarvis", "hey"} and len(words) > 1:
        words.pop(0)
    return " ".join(words)


def classify(text):
    """'yes', 'no', or None (not a clear answer)."""
    said = normalise(text)
    if said in YES:
        return "yes"
    if said in NO:
        return "no"
    return None
