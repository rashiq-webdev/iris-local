"""Rolling summary of older conversation turns (Intelligence 2.0, M5).

Default: a deterministic EXTRACTIVE summary, no model. It keeps the sentences that carry decisions, names, paths, URLs,
numbers and unresolved questions, quoted from the conversation (never rewritten, so nothing can be invented), in
conversation order, inside a token budget. It always marks itself as a summary in its first line.

`summarize_fn(transcript, max_tokens) -> str` is an optional hook for a local model. Its text is accepted only when it
fits the budget and is grounded: every number and path it mentions must occur in the source turns. Otherwise (or when
the hook fails) the extractive summary is used. The hook is never given anything the caller did not pass in.

`Summary.to_dict()/from_dict()` and `roll(previous, new_turns)` make it rolling: the kept lines of an earlier summary
compete with the lines of newer turns for the same budget, so a long conversation never needs its old turns again. An
earlier summary that has no lines of its own (model-written, or plain text the caller supplied) is carried forward whole
as one line ("earlier summary"), never dropped.

A model-written summary is never trusted to keep what matters: the strongest extractive lines (decisions, paths, numbers,
open questions) that its text does not already contain are appended verbatim after it.
"""
from dataclasses import dataclass, field
import re

from .context import estimate_tokens

MAX_LINE = 220
MAX_CARRY = 800            # an earlier model-written / given summary is carried forward up to this many characters
KEEP_SCORE = 4.0           # extractive lines at least this salient are appended to a model-written summary
PATH = re.compile(r"(?:[A-Za-z]:[\\/]|~[\\/]|\.{1,2}[\\/]|/(?=[\w.-]+/))[^\s\"'<>|?*,;]+|"
                  r"\b[\w-]+\.(?:py|js|ts|tsx|json|md|txt|exe|csv|xlsx|docx|pdf|bat|ps1|yaml|yml|sql|html|css|log|zip)\b")
URL = re.compile(r"https?://[^\s\"'<>]+|\b[\w.+-]+@[\w-]+\.[\w.-]+\b")
NUMBER = re.compile(r"\d[\d.,:/-]*")
DECISION = re.compile(
    r"\b(?:decided|decision|let'?s (?:use|go|do|keep|stick)|we(?:'ll| will| should| are going to) |i(?:'ll| will) use|"
    r"going with|go with|chose|chosen|agreed|settled on|instead of|must|always|never|don'?t|do not|prefer|"
    r"remember that|from now on|the plan is|use \S+ for)\b|முடிவு|முடிவெடுத்|வேண்டாம்|எப்போதும்|ஒருபோதும்", re.I)
OPEN = re.compile(
    r"\b(?:todo|to-do|still need|not yet|later|remind me|unsure|not sure|don'?t know|do not know|couldn'?t|could not|"
    r"unable|failed|blocked|waiting for|pending|unresolved|ran out of steps|open question)\b|தெரியவில்லை|பிறகு", re.I)
QUESTION = re.compile(r"\?\s*$|(?:\bஎன்ன|எங்கே|எப்போது|எப்படி|ஏன்|யார்)[^.!]*$")
IDENTIFIER = re.compile(r"\b[A-Za-z]+[A-Z][A-Za-z]+\b|\b[a-z]+(?:_[a-z0-9]+)+\b|[\"“][^\"”]{2,40}[\"”]")
CAPITAL = re.compile(r"(?<![.!?]\s)(?<!^)\b[A-Z][a-z]{2,}\b")
SPLIT = re.compile(r"(?<=[.!?।])\s+|\n+")


@dataclass
class Summary:
    text: str                                   # ready to put in a prompt (first line says it is a summary)
    method: str = "extractive"                  # "extractive", "model" or "given" (text supplied by the caller)
    turns: int = 0                              # how many turns it covers
    items: list = field(default_factory=list)   # [{"turn", "who", "text", "score"}] (extractive only; for roll())
    tokens: int = 0
    body: str = ""                              # model / given summaries: the text without its header line

    def to_dict(self):
        return {"text": self.text, "method": self.method, "turns": self.turns, "items": list(self.items),
                "tokens": self.tokens, "body": self.body}

    @classmethod
    def from_dict(cls, data):
        return cls(text=str(data.get("text", "")), method=str(data.get("method", "extractive")),
                   turns=int(data.get("turns", 0)), items=list(data.get("items") or []), tokens=int(data.get("tokens", 0)),
                   body=str(data.get("body", "")))


def given(text):
    """A Summary wrapping text the caller already has (no lines of its own: roll() carries it forward whole)."""
    text = str(text or "").strip()
    body = text.split("\n", 1)[1].strip() if text.startswith("[SUMMARY") and "\n" in text else text
    return Summary(text, "given", 0, [], 0, body)


def _flatten(turns, start=1):
    """[(turn number, who, text)] from conversation-store turns ({"user", "reply"}) or {"role", "text"} messages."""
    rows, number = [], start
    for item in turns:
        if not isinstance(item, dict):
            continue
        if "role" in item or "text" in item:
            who = "assistant" if str(item.get("role", "")).lower() in ("assistant", "iris", "jarvis", "ai") else "user"
            if item.get("text"):
                rows.append((number, who, str(item["text"])))
        else:
            if item.get("user"):
                rows.append((number, "user", str(item["user"])))
            if item.get("reply"):
                rows.append((number, "assistant", str(item["reply"])))
            if item.get("unfinished"):
                rows.append((number, "assistant", "[UNFINISHED: ran out of steps]"))
        number += 1
    return rows


def _score(sentence, who, replied_badly):
    score = 0.0
    if PATH.search(sentence):
        score += 3
    if URL.search(sentence):
        score += 2
    if DECISION.search(sentence):
        score += 3
    if NUMBER.search(sentence):
        score += 2
    score += min(2, len(IDENTIFIER.findall(sentence)) + len(CAPITAL.findall(sentence))) * 0.75
    if OPEN.search(sentence):
        score += 2.5
    if who == "user":
        score += 0.75  # the user states the facts; the assistant mostly narrates
        if QUESTION.search(sentence.strip()) and replied_badly:
            score += 3.5  # an unresolved question (with the user bonus it clears KEEP_SCORE)
    return score


def _sentences(rows):
    """[(turn, who, sentence, score)] with the open-question judgement made per turn."""
    unanswered = {}
    last_turn = rows[-1][0] if rows else 0
    for number, who, text in rows:
        if who == "assistant" and (OPEN.search(text) or text.rstrip().endswith("?")):
            unanswered[number] = True
    out, seen = [], set()
    for number, who, text in rows:
        for sentence in SPLIT.split(text):
            sentence = " ".join(sentence.split())
            if len(sentence) < 8 or sentence.casefold() in seen:
                continue
            seen.add(sentence.casefold())
            out.append((number, who, sentence, _score(sentence, who, unanswered.get(number) or number == last_turn)))
    return out


def _clip(sentence):
    return sentence if len(sentence) <= MAX_LINE else sentence[:MAX_LINE - 1].rstrip() + "…"


def _header(count, method):
    if method == "model":
        return (f"[SUMMARY of {count} earlier turns, written by the local model, then key lines quoted from the "
                "conversation; it may omit details]")
    return (f"[SUMMARY of {count} earlier turns, auto-extracted: each line is quoted from the conversation or an earlier "
            "summary; other details were left out]")


def line_of(item):
    """How one kept item is written: "- t3 user: text", or "- earlier summary: text" for a carried-forward summary."""
    if item["turn"] == 0 and item["who"] == "earlier":
        return f"- earlier summary: {item['text']}"
    return f"- t{item['turn']} {item['who']}: {item['text']}"


def _select(candidates, count, max_tokens, estimator):
    """Greedy by score inside the budget, then back in conversation order. candidates: dicts with turn/who/text/score."""
    header = _header(count, "extractive")
    used = estimator(header)
    chosen = []
    for item in sorted(candidates, key=lambda i: (-i["score"], i["turn"])):
        if item["score"] < 1.0:
            break
        cost = estimator(line_of(item)) + 1
        if used + cost > max_tokens:
            continue
        chosen.append(item)
        used += cost
    chosen.sort(key=lambda i: (i["turn"], 0 if i["who"] == "user" else 1))
    lines = [header] + [line_of(i) for i in chosen]
    return chosen, "\n".join(lines)


def _grounded(summary, source):
    """No number or path in a model-written summary may be missing from the source it summarises."""
    for pattern in (NUMBER, PATH):
        for found in pattern.findall(summary):
            found = found.strip(".,:;/-")
            if found and found not in source:
                return False
    return True


def summarize_turns(turns, *, max_tokens=300, estimator=estimate_tokens, summarize_fn=None, start=1, previous=None):
    """A Summary of `turns` within `max_tokens`. `previous`: an earlier Summary whose kept lines are carried forward
    (rolling). Empty input and a budget too small for even the header give an empty Summary (text == "")."""
    rows = _flatten(turns, start)
    count = (previous.turns if previous else 0) + len({number for number, _, _ in rows})
    carried = []
    if previous is not None:
        carried = list(previous.items)
        if not carried and previous.body.strip():    # a model-written or given summary: carried whole, as one line
            carried = [{"turn": 0, "who": "earlier", "text": previous.body.strip()[:MAX_CARRY], "score": 50.0}]
    if not rows and not carried:
        return Summary("", turns=0)
    fresh = [{"turn": number, "who": who, "text": _clip(sentence), "score": score}
             for number, who, sentence, score in _sentences(rows)]
    known = {item["text"].casefold() for item in carried}
    candidates = carried + [item for item in fresh if item["text"].casefold() not in known]
    if summarize_fn is not None and rows:
        earlier = f"earlier summary: {carried[0]['text']}\n" if carried and carried[0]["who"] == "earlier" else ""
        transcript = earlier + "\n".join(f"t{number} {who}: {text}" for number, who, text in rows)
        try:
            written = str(summarize_fn(transcript, max_tokens) or "").strip()
        except Exception:  # noqa: BLE001 - a broken model hook costs the nicer summary, nothing else
            written = ""
        if written and _grounded(written, transcript):
            header = _header(count, "model")
            lines = [item for item in sorted(candidates, key=lambda i: (-i["score"], i["turn"]))
                     if item["score"] >= KEEP_SCORE and item["text"] not in written]
            used = estimator(header) + estimator(written) + 2
            if used <= max_tokens:
                kept = []
                for item in lines:                   # what the model may have left out comes back, quoted
                    cost = estimator(f"- t{item['turn']} {item['who']}: {item['text']}") + 1
                    if used + cost <= max_tokens:
                        kept.append(item)
                        used += cost
                kept.sort(key=lambda i: (i["turn"], i["who"] != "user"))
                body = written + "".join(f"\n- t{i['turn']} {i['who']}: {i['text']}" for i in kept)
                text = header + "\n" + body
                return Summary(text, "model", count, [], estimator(text), body)
    if estimator(_header(count, "extractive")) > max_tokens:
        return Summary("", turns=count)
    chosen, text = _select(candidates, count, max_tokens, estimator)
    return Summary(text if chosen else "", "extractive", count, chosen, estimator(text) if chosen else 0)


def roll(previous, new_turns, **options):
    """Fold newer turns into an earlier summary (the same budget applies to the result)."""
    options.setdefault("start", (previous.turns if previous else 0) + 1)
    return summarize_turns(new_turns, previous=previous, **options)
