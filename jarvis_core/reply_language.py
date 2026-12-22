"""Which language to answer in, decided from the user's own words (no model, no I/O, standard library only).

A small local model reads a long English system prompt and then answers a Tamil or Tanglish question in English. The fix is
one explicit sentence next to the request, naming the form the user writes in. Every reply path uses this one module.

  detect(text)              "ta" Tamil script | "mixed" Tamil script with English words | "tanglish" Tamil in Latin letters |
                            "other" another non-Latin script | "en" | "" (too little to tell: "ok", "10", "Chrome")
  instruction(text, turns)  the sentence for this request, or "" when English is right anyway. A message that is too short to
                            tell follows the conversation's last clear user turn. When the user names a language ("in Tamil",
                            "English la sollu", "translate"), now or in the turns given, nothing is added: their words decide.
  annotate(text, turns)     the request with that sentence as its last line (unchanged when there is none)

Limits: it is a word list, not a language model. It prefers English when unsure, because an English user getting a Tanglish
reply is worse than the reverse. Other languages in Latin letters (Hinglish, French) are not recognised and add nothing.
"""
import re

TAMIL = re.compile(r"[\u0B80-\u0BFF]")
_LATIN = re.compile(r"[A-Za-z\u00C0-\u024F]")
_WORD = re.compile(r"[A-Za-z']+|[\u0B80-\u0BFF]+")
# Not the user's own voice: code, quoted text, links and paths do not decide the reply language.
_QUOTED = re.compile(r"```.*?(?:```|\Z)|`[^`\n]*`|\"[^\"\n]*\"|“[^”\n]*”|https?://\S+|\b[\w-]+\.(?:com|in|org|net|io)\b|\b[A-Za-z]:[\\/]\S+", re.S)

# Tanglish words that are not English words. One of them can be enough; see detect().
_STRONG = re.compile(
    r"(?:pann(?:u|unga|ungo|uda|udu|uven|uvom|uvanga|uraan|uranga|uren|uveenga|ala|alam|alama|anum|anuma|atha|adha|itu|ittu|iten|"
    r"itten|itaen|ittiya|itiya|en|iya|iyacha|ina|inen|iruken|irukken)|"
    r"iru(?:k|kk)(?:u|um|a|en|enga|inga|anga|aanga|aan|aar|ar|umaa?|adhu|athu|kaa|uthu?|udhu?|ura|uradhu)|"
    r"irun(?:dh?|th)(?:a|aa|en|uchu|udhu?|uthu?|aa?nga|aal)|"
    r"soll(?:u|unga|uda|ura|uren|uven|anum|ala|alam|iten|itten|iruken)|sonn(?:a|en|aan|anga|adhu)|solren|solra|"
    r"kud(?:unga|ukka|uthen|uthaan)|kod(?:unga|ukka)|"
    r"ill(?:ai|aiya|iya|ama|aama|aye)|ennoda|unnoda|enakk?u|unakk?u|ungalukk?u|namakk?u|avanukk?u|avalukk?u|"
    r"enn(?:a|achu|aachu|anga)|en[td]ha|yen(?:da|ga)|epp?a?di|eppo(?:dhu|thu)?|ippo(?:dhu|thu)?|appuram|appo(?:dhu|thu)|"
    r"evv?a?lo|evv?alavu|eth?t?hanai?|ethana|ethuku|edhukku|yaaru|yaarukku|enga(?:yum|iruk\w*)|"
    r"venum|vendum|venuma|vend[ao]m|vendaam|mudiyu(?:m|maa?)|mudiya(?:la|adhu|thu|dhu)|mudin(?:j|dh?)\w+|"
    r"theriyu(?:m|maa?)|theriya(?:la|adhu|dhu)|puriyu(?:dhu|thu|dha|tha)|puriya(?:la|dhu)|"
    r"romba|konjam|nall?a+iruk\w*|ellaa?m|ellarum|mattum|kooda|maa?dh?iri|mathiri|adhukk?u|idhukk?u|athukk?u|ithukk?u|"
    r"naal(?:ai|a|aiku|aikku|aaiku)|innai?kk?u|nethu|nethikk?u|inn?aikk?i|kaalai?la|"
    r"vaang(?:a|u|anum|alama)|vaanga|vandh?(?:en|aan|uten|utten|udhu|uchu|a)|varu(?:m|ven|vaan|vaanga|dhu)|var(?:ala|anum)|"
    r"po(?:num|galam|lama|ven|nga|yitu|yittu|iten|itten)|poi?tu|"
    r"paa?r(?:unga|kalam|kkalam|kanum|kkanum|then|thiya)|paathen|paathiya|"
    r"ezhudh?u|eludhu|ezhuthu|anupp?(?:u|unga|iten|itten|ala)|neenga(?:l|lum)?|naanga|avanga|ivanga|"
    r"vanakkam|nandri|saapp?i(?:du|ta|tta|tiya|ttiya|dalam)|saapp?aa?du|veetu?kk?u|veett?(?:la|ukku|uku))\Z")
# Common in Tanglish, but also English words, names or other languages: they only add weight next to a strong one.
_WEAK = frozenset("""la le ah ku da di dei nu um oru en un ena naan nee nalla seri sari vera inga anga enga adhu idhu athu ithu
    andha indha antha intha panna podu poda vai pa ma anna akka thambi machan machi dhaan thaan than illa kitta mela keezha
    kudu kodu veedu veetu varen poren poi vandhu thirumba aprom apram""".split())
_ENGLISH = frozenset("""a about after all am an and any are as at be because been before but by can could did do does
    for from get give had has have he her his how i i'm if in into is it it's its just know like make me my need no not of on
    or our please she should so some tell that the their them then there these they this those to us was we were what what's
    when where which who why will with would you your don't can't""".split())

# A request for a Tamil song, film, site or product by name is written in English around one Tamil word.
_ABOUT_A_NAME = frozenset("""play show open find search call download watch listen stream buy order install launch start stop close
    song songs lyrics movie film video videos album playlist trailer photo photos picture pictures image images app game
    website spotify youtube netflix google table schema design""".split())

_NAMES = (r"(?:tamil(?!\s*nadu)|tanglish|english|hindi|telugu|malayalam|kannada|marathi|bengali|gujarati|punjabi|urdu|french|"
          r"german|spanish|italian|portuguese|japanese|chinese|korean|arabic|russian)")
_TRANSLATE = re.compile(r"\btranslat|மொழிபெயர்", re.I)      # decides for its own message only, not for the ones after it
_NAMED = re.compile(
    rf"\b(?:in|into|to|using|speak|write|use|only)\s+(?:plain\s+|simple\s+|proper\s+|only\s+)?{_NAMES}\b|"
    rf"\b{_NAMES}[\s-]*(?:la|le|laye|laiye|il|ல|ல்|லயே|லேயே|only|please)(?![A-Za-z\u0B80-\u0BFF])|"
    r"தமிழில்|தமிழ்ல|ஆங்கிலத்தில்|ஆங்கிலத்துல|இங்கிலீஷ்ல|இங்கிலீஷில்|இந்தியில்", re.I)

SENTENCES = {
    "ta": "Reply in Tamil, in Tamil script.",
    "mixed": "Reply the way the user writes: Tamil in Tamil script, keeping common English words in English. Do not reply in "
             "English only.",
    "tanglish": "Reply in Tanglish, the way the user writes: spoken Tamil in English letters, with common English words. Do not "
                "reply in English only and do not use Tamil script.",
    "other": "Reply in the same language and script the user wrote in.",
    "en": "Reply in English.",
}


def _classify(text):
    words = [word.lower() for word in _WORD.findall(text)]
    tamil_words = [word for word in words if TAMIL.search(word)]
    latin_words = [word for word in words if not TAMIL.search(word)]
    english = sum(1 for word in latin_words if word in _ENGLISH)
    foreign = sum(1 for char in text if char.isalpha() and not TAMIL.match(char) and not _LATIN.match(char))
    if foreign > len(TAMIL.findall(text)) + len(_LATIN.findall(text)):
        return "other"
    if tamil_words:
        if english >= 2 and len(tamil_words) * 3 <= len(latin_words):
            return "en"   # an English sentence with a Tamil name or word in it
        return "ta" if len(latin_words) * 4 <= len(tamil_words) else "mixed"
    strong = len({word for word in latin_words if _STRONG.match(word)})
    score = 2 * strong + len({word for word in latin_words if word in _WEAK})
    if strong == 1 and score == 2 and (_ABOUT_A_NAME & set(latin_words)
                                       or any(_STRONG.match(w.lower()) and w[0].isupper() for w in _WORD.findall(text)[1:])):
        strong = 0        # "play Enna Sona", "open the Vanakkam app": one Tamil name does not make the message Tanglish
    if strong and (score > english or (strong >= 2 and score == english)):
        return "tanglish"
    return "en" if len(latin_words) >= 3 and english else ""


def detect(text):
    """The form the user writes in (see the module docstring). The first line decides when it is clear on its own: what
    follows is often pasted material."""
    text = _QUOTED.sub(" ", str(text or "")).strip()
    if not text:
        return ""
    return _classify(text.split("\n", 1)[0]) or _classify(text)


def instruction(text, turns=()):
    """The reply-language sentence for `text`, or "". `turns`: the user's earlier messages, oldest first."""
    turns = [str(turn or "") for turn in turns]
    if _TRANSLATE.search(str(text or "")) or any(_NAMED.search(item) for item in (*turns, str(text or ""))):
        return ""
    earlier = next((found for found in map(detect, reversed(turns)) if found), "en")
    found = detect(text) or earlier
    return "" if found == "en" and earlier == "en" else SENTENCES[found]


def annotate(text, turns=()):
    sentence = instruction(text, turns)
    return f"{text}\n\n[{sentence}]" if sentence else text


def user_turns(context):
    """The user's messages in a rendered conversation (conversation.context and agent.context.build_context)."""
    recent = str(context or "").rpartition("Conversation so far (most recent last):\n")[2]
    return re.findall(r"^- User: (.+)$", recent, re.M)


def mostly_tamil(text):
    """True when a reply needs the Tamil voice: at least half of its letters are Tamil script."""
    tamil = len(TAMIL.findall(text or ""))
    return tamil > 0 and tamil >= len(_LATIN.findall(text or ""))
