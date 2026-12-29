"""Sums a question needs, worked out by the computer. A small model picks the right numbers and then multiplies them wrongly
in its head (a 9B: "62 guests x 450" = 24,300), so it is asked for the sum itself and Iris does the arithmetic.

Nothing here runs code: only numbers, + - * / and brackets are read."""
import ast
import operator
import re

MAX_SUMS = 4
HELPED = ("qwen3.5:9b", "qwen3.5:4b")   # models the step was measured to help; the 2B gains nothing (EVAL_LAB.md)
MAX_LENGTH = 160
_OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv}
_CUE = re.compile(
    r"how (?:much|many)|\b(?:total|altogether|in all|sum of|add up|cost|costs|spend|spent|owe|save|difference|average|percent|per (?:year|month|week|"
    r"day|person|head)|(?:a|whole|each|every) (?:year|month|week)|split|divide|times|left over|cheaper|dearer)\b|%|"
    r"\b(?:evlo|evvalavu|evlavu|mottham|motham|mothama)\b|எவ்வளவு|மொத்த|சராசரி|சதவீத", re.I)
_NUMBER = re.compile(r"\d")
_BULLET = re.compile(r"^\s*(?:[-*•]\s+|\d+[.)]\s+)")

# "NONE" is not offered: given that way out, a 9B took it for most real sums. A bare number is no sum and is ignored.
SYSTEM = """Write the calculation that answers the user's last question, as one line of arithmetic with the numbers from the \
conversation. Do not work it out.
Use only numbers, + - * / and brackets. A percentage is * 15 / 100. Where a number was changed later, take the latest one. \
Where a price is for one, multiply it by how many there are.
If the answer already stands in the conversation, write just that number."""
# Added for Tamil in English letters only. The meanings of the words alone were not enough: a 9B went from 26 to 39 of 46 right sums
# with these beside them (EVAL_LAB.md), at no extra time.
TANGLISH = """
Examples, for Tamil written with English letters:
"Oru pen 20 rubaa. 6 pen vaangaren. Mothama evlo?" -> 20 * 6
"200 rubaa irundhuchu, 45 rubaa kuduthen, 30 rubaa selavu. Micham evlo?" -> 200 - 45 - 30
"Selavu 900 rubaa, naanga 3 per. Aalukku evlo?" -> 900 / 3
"4 per ponom, bill 600 rubaa. Thalaiku evlo?" -> 600 / 4
"Oru naal 40 rubaa. 25 naal ponen. Maasathuku evlo?" -> 40 * 25
"Oru naal 3 muttai, oru muttai 7 rubaa. Oru vaarathuku evlo?" -> 3 * 7 * 7
"Shirt 800 rubaa, 20 percent discount. Evlo kudukkanum?" -> 800 * 80 / 100"""
# Numbers nobody said are allowed only when something in the conversation calls for them. Without this a small model that did not
# understand the question wrote "600 a day * 12" or "* 5 / 100", and Iris called the result exact.
_YEAR = r"year|annual|yearly|varusha?m?|varudam|வருட|வருஷ|ஆண்டு"
_MONTH = r"month|maasa?|masam|மாத|மாச"
_WEEK = r"week|vaara?m?|vaarath\w*|வார"
_DAY = r"\bday|daily|\bnaal|dhinam|dinam|thinam|நாள|தின"
_HOUR = r"hour|\bhrs?\b|\bmani|minute|\bmins?\b|nimis\w*|மணி|நிமிட"
_CALLED_FOR = [({0, 1, 2}, ""), ({7}, _WEEK), ({12}, _YEAR + r"|dozen|டஜன்"), ({365}, _YEAR), ({52}, _YEAR), ({30, 31}, _MONTH), ({24}, _DAY + "|" + _HOUR),
               ({60}, _HOUR + r"|second"), ({100}, r"%|per ?cent|சதவீத|விழுக்காடு|paisa|பைசா|\bcm\b|centimet"),
               ({1000}, r"\b(?:kg|km|ml|kilo\w*|grams?|gm|litres?|liters?|met(?:re|er)s?)\b|\d(?:kg|g|km|m|ml|l)\b|கிலோ|கிராம்|லிட்டர்")]
_DAYS = re.compile(r"\b(\d{1,2})\s*(?:working\s+)?(?:days?\b|naal|நாள்|நாட்கள்)", re.I)
_NAMES = {name: n for n, name in enumerate("three four five six seven eight nine ten eleven".split(), 3)}


def needed(prompt, context=""):
    """Is this a question whose answer may have to be calculated? Cheap, and wrong only in cost: the model may still say NONE."""
    return bool(_CUE.search(prompt or "")) and len(_NUMBER.findall(f"{prompt}\n{context}")) >= 2


def value(text):
    """The value of a written sum, or None. "62 × ₹450", "1,200 + 5%"... : what isn't plain arithmetic is refused, not guessed."""
    text = str(text or "").strip().rstrip(".;")
    if not text or len(text) > MAX_LENGTH:
        return None
    if re.search(r"(?<![\d.])0x", text, re.I):       # a hex number, not "0 times"
        return None
    text = re.sub(r"(?<=\d),(?=\d)", "", re.sub(r"₹|\$|€|£|\bRs\.?|\bINR\b", "", text, flags=re.I))
    text = re.sub(r"(?<=[\d)\s])[x×](?=[\d(\s])", "*", text).replace("÷", "/").replace("−", "-").replace("–", "-")
    if not re.fullmatch(r"[\d.\s+\-*/()]+", text) or "**" in text or "//" in text:
        return None
    try:
        return _walk(ast.parse(text.strip(), mode="eval").body)
    except (SyntaxError, ValueError, ZeroDivisionError, OverflowError, RecursionError, MemoryError):
        return None


def _walk(node):
    if isinstance(node, ast.Constant) and type(node.value) in (int, float):
        return node.value
    if isinstance(node, ast.BinOp) and type(node.op) in _OPS:
        return _OPS[type(node.op)](_walk(node.left), _walk(node.right))
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.USub, ast.UAdd)):
        return -_walk(node.operand) if isinstance(node.op, ast.USub) else _walk(node.operand)
    raise ValueError("not a sum")


def shown(number):
    number = round(float(number), 2)
    return f"{int(number)}" if number == int(number) else f"{number:.2f}".rstrip("0")


def read(reply):
    """[(what, sum, value)] from the model's lines. "cost = 62 * 450", "62 * 450 = 24300" (its own result is not used) and a bare
    "62 * 450" all count; a line without a sum is left out."""
    out = []
    for line in str(reply or "").replace("`", "").splitlines():
        what = "result"
        for part in _BULLET.sub("", line).split("="):
            part = " ".join(part.split())
            result = value(part) if re.search(r"[\d)]\s*[+\-*/x×÷−–]", part) else None
            if result is not None:
                if (what, part, result) not in out:
                    out.append((what, part, result))
                break
            what = part[:100] or what
    return out[-MAX_SUMS:]


def _numbers(text):
    return {float(n) for n in re.findall(r"\d+(?:\.\d+)?", re.sub(r"(?<=\d),(?=\d)", "", str(text)))}


def counted_days(conversation):
    """The numbers of days the user gave ("24 naal office poren"): a month is then not taken as 30 of them."""
    return [int(n) for n in _DAYS.findall(conversation) if int(n) not in (30, 31)]


def grounded(written, conversation):
    """Does every number of the sum come from the conversation? An invented one would give an exact and wrong answer."""
    constants = set().union(*(numbers for numbers, words in _CALLED_FOR if re.search(words, conversation, re.I)))
    if counted_days(conversation):
        constants -= {30, 31}
    known = _numbers(conversation) | constants | {n for name, n in _NAMES.items() if re.search(rf"\b{name}\b", conversation, re.I)}
    used = _numbers(written)
    if "+" in str(written):             # an average divides by how many were added: "(58 + 61 + 52 + 65) / 4"
        known.add(float(str(written).count("+") + 1))
    if 100 in used:                     # "15% off" may be written as * 85 / 100
        known |= {100 - n for n in known if 0 < n < 100}
    return used <= known


def note(ask, prompt, context=""):
    """What to put before the question: the sums it needs with their exact results, or "". `ask(messages)` asks the model.
    Never raises: without the note the question is answered as before."""
    if not needed(prompt, context):
        return ""
    from .agent import tanglish

    words = tanglish.gloss(f"{context} {prompt}")
    user = ((f"The conversation:\n{context}\n" if context else "") + (f"(What its Tamil words mean: {words})\n" if words else "")
            + f"\nThe last question: {prompt}\n\nThe calculation:")
    talk = f"{context}\n{prompt}"
    messages = [{"role": "system", "content": SYSTEM + (TANGLISH if words else "")}, {"role": "user", "content": user}]
    try:
        written = ask(messages)
        rows = [row for row in read(written) if grounded(row[1], talk)]
        days = counted_days(talk)
        if not rows and days and any(_numbers(row[1]) & {30, 31} for row in read(written)):   # said once what it missed
            rows = [row for row in read(ask(messages + [
                {"role": "assistant", "content": str(written)[:300]},
                {"role": "user", "content": f"Not the whole month: the user said {days[-1]} days. Write the calculation again."}]))
                if grounded(row[1], talk)]
    except Exception:  # noqa: BLE001 - an extra step must not cost the user the answer
        return ""
    if not rows:
        return ""
    return ("Worked out by a calculator (exact; use these results, don't recalculate):\n"
            + "\n".join(f"- {what}: {text} = {shown(result)}" for what, text, result in rows)
            # with only the sum there, a reply in Tamil with English letters often passed over it ("= 140", and it told the date)
            + (f'\nSo the answer to "{" ".join(prompt.split())[:200]}" is {shown(rows[-1][2])}. Reply with that number in one short sentence.'
               if words else ""))


def for_chat(engine, model, prompt, context=""):
    """`note` for a chat turn on the local engine that will answer it. The model's working is never streamed to the reader."""
    if model not in HELPED or not needed(prompt, context):
        return ""
    from openjarvis.core.types import Message, Role

    from . import state

    request = state.current_request()
    if getattr(request, "cancelled", False):
        return ""

    def ask(messages):
        return engine.generate([Message(role=Role(m["role"]), content=m["content"]) for m in messages], model=model,
                               temperature=0.0, max_tokens=160).get("content")

    sink = getattr(request, "on_text", None)   # Desktop's chat shows the reply as it is written
    if sink is not None:
        request.on_text = None
    try:
        return note(ask, prompt, context)
    finally:
        if sink is not None:
            request.on_text = sink
