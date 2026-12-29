"""Request classification and the task plan (Intelligence 2.0, Phase 2).

classify() is deterministic and offline: it decides whether a request needs a plan at all. The plan itself can come
from a model (plan_prompt / parse_plan, strictly validated) or from outline(), a rule-based split that always works.
A Plan is plain data: it is saved as a task checkpoint, shown to the user as a short summary, and edited by replan.
"""
import json
import re
from dataclasses import dataclass, field

CHAT, INSTANT, SIMPLE, COMPLEX = "chat", "instant", "simple", "complex"
STATUSES = ("pending", "running", "done", "failed", "blocked", "skipped")

# Verbs that ask for an action (English, transliterated Tamil, Tamil script). Not exhaustive: a miss only means the
# request is treated as chat or simple, never that an action is skipped.
ACTION = re.compile(
    r"\b(open|launch|start|close|find|search|move|copy|rename|delete|remove|create|make|write|edit|fix|build|run|test|"
    r"deploy|commit|push|install|send|text|call|play|pause|download|upload|compress|zip|organi[sz]e|sort|back ?up|"
    r"summari[sz]e|read|check|show|list|set|turn|mute|remind|schedule|click|type|scroll|take|save|export|import|"
    r"configure|update|upgrade|clean|scan|compare|rewrite|translate|generate|refactor|debug|investigate)\b"
    r"|திற|மூடு|தேடு|அனுப்பு|போடு|குறை|கூட்டு|எழுது|நீக்கு|சேமி|இயக்கு|நிறுத்து"
    r"|\b(?:pannunga|pannu|podu|thira|anuppu|thedu|kodu|maathu)\b", re.I)
INSTANT_RE = re.compile(
    r"^\s*(?:what(?:'s| is) the (?:time|date|day)|what time is it|time please|(?:turn|set) (?:the )?volume (?:up|down)|"
    r"volume (?:up|down)|mute|unmute|pause|play|next (?:song|track)|previous (?:song|track)|lock (?:the )?(?:pc|screen))"
    r"[\s.?!]*$", re.I)
CONNECT = re.compile(r"\b(?:and then|then|after that|afterwards|and also|also|before|once (?:that|it)'?s done|"
                     r"next|finally)\b|[;]|,\s*(?:and\s+)?(?:then\s+)?(?=\w+\s)", re.I)
SCOPE = re.compile(r"\b(all|every|each|everything|whole|entire|report|summary|duplicates?|multiple|both)\b", re.I)


def classify(prompt):
    """chat | instant | simple | complex."""
    text = (prompt or "").strip()
    if not text:
        return CHAT
    if INSTANT_RE.match(text):
        return INSTANT
    # "...and tell me what it says" only says how to report back: it is not a second action to plan.
    counted = re.sub(r"(?:\band\b|,|\bthen\b)\s+(?:then\s+)?(?:tell|show|give|let|report|say)\b(?=\s+me\b).*$", "", text,
                     flags=re.I | re.S).strip() or text
    verbs = len(ACTION.findall(counted))
    if verbs == 0:
        return CHAT
    words = len(text.split())
    steps = len(re.split(r"\b(?:and then|then|after that|afterwards|finally)\b|;|\band\b|,", text, flags=re.I))
    connected = bool(re.search(r"\b(?:and then|then|after that|afterwards|finally)\b|;", text, re.I))
    if verbs >= 3 or (verbs >= 2 and (connected or words > 14)) or (verbs >= 2 and SCOPE.search(text)) \
            or (words > 28 and verbs >= 1) or (steps >= 4 and verbs >= 2):
        return COMPLEX
    if verbs >= 2 and (words > 8 or re.search(r"\band\b", text, re.I)):
        return COMPLEX   # two chained actions: the second depends on the first, so it gets a plan
    return SIMPLE


@dataclass
class Step:
    id: str
    title: str
    depends_on: list = field(default_factory=list)
    tools: list = field(default_factory=list)
    criteria: list = field(default_factory=list)   # [{"kind": "tool_ok", "tool": "write_file"}, ...] see verifier.py
    priority: int = 0
    status: str = "pending"
    attempts: int = 0
    note: str = ""
    hint: str = ""     # for the chooser only: why its last reply did not finish the step (the user is shown `note`)


@dataclass
class Plan:
    goal: str
    steps: list = field(default_factory=list)
    complexity: str = COMPLEX
    revision: int = 0

    def step(self, step_id):
        return next((s for s in self.steps if s.id == step_id), None)

    def ready(self):
        """Pending steps whose dependencies are all done, highest priority first (then plan order)."""
        done = {s.id for s in self.steps if s.status in ("done", "skipped")}
        found = [s for s in self.steps if s.status == "pending" and all(d in done for d in s.depends_on)]
        return sorted(found, key=lambda s: -s.priority)

    def mark(self, step_id, status, note=""):
        if status not in STATUSES:
            raise ValueError(f"unknown status {status}")
        step = self.step(step_id)
        if step is None:
            raise KeyError(step_id)
        step.status = status
        if note:
            step.note = note[:300]
        if status == "running":
            step.attempts += 1
        return step

    def finished(self):
        return all(s.status in ("done", "skipped") for s in self.steps)

    def stuck(self):
        """True when nothing can run any more: unfinished steps remain but none is ready or running."""
        return not self.finished() and not self.ready() and not any(s.status == "running" for s in self.steps)

    def progress(self):
        total = len(self.steps) or 1
        return round(sum(s.status in ("done", "skipped") for s in self.steps) / total, 3)

    def revise(self, add=(), skip=(), reason=""):
        """Dynamic plan change. Validates ids, dependencies and cycles; the old plan is kept when the new one is bad."""
        steps = [Step(**vars(s)) for s in self.steps]
        for step in steps:
            if step.id in skip:
                step.status = "skipped"
                step.note = (reason or "replaced")[:300]
        for new in add:
            if any(s.id == new.id for s in steps):
                raise ValueError(f"duplicate step id {new.id}")
            steps.append(new)
        _validate(steps)
        self.steps, self.revision = steps, self.revision + 1
        return self

    def summary(self, limit=12):
        """The short, user-visible plan: one line per step, no reasoning."""
        marks = {"pending": "[ ]", "running": "[>]", "done": "[x]", "failed": "[!]", "blocked": "[-]", "skipped": "[~]"}
        lines = [f"{marks[s.status]} {s.title}" for s in self.steps[:limit]]
        if len(self.steps) > limit:
            lines.append(f"... and {len(self.steps) - limit} more")
        return "\n".join(lines)

    def to_dict(self):
        return {"goal": self.goal, "complexity": self.complexity, "revision": self.revision,
                "steps": [{k: v for k, v in vars(s).items() if k != "hint" or v} for s in self.steps]}

    @classmethod
    def from_dict(cls, data):
        plan = cls(goal=str(data.get("goal", "")), complexity=data.get("complexity", COMPLEX),
                   revision=int(data.get("revision", 0)), steps=[Step(**row) for row in data.get("steps", [])])
        _validate(plan.steps)
        return plan


def _validate(steps):
    ids = [s.id for s in steps]
    if len(set(ids)) != len(ids):
        raise ValueError("duplicate step ids")
    known = set(ids)
    for step in steps:
        if step.status not in STATUSES:
            raise ValueError(f"unknown status {step.status}")
        bad = [d for d in step.depends_on if d not in known]
        if bad:
            raise ValueError(f"{step.id} depends on unknown {bad}")
    state = {}

    def visit(node, by_id):
        if state.get(node) == 1:
            raise ValueError("dependency cycle")
        if state.get(node) == 2:
            return
        state[node] = 1
        for dep in by_id[node].depends_on:
            visit(dep, by_id)
        state[node] = 2

    by_id = {s.id: s for s in steps}
    for node in ids:
        visit(node, by_id)


MAX_STEPS = 25


LITERAL = re.compile(r"""(?:"[^"\n]*"|\u201c[^\u201d\n]*\u201d|'[^'\n]*'|:\s.*)""", re.S)


def _split_outside_literals(prompt):
    """Split at the connectors, but never inside quoted text or the literal text after a colon ("Create a file that
    contains exactly: Buy milk and eggs" is one step: the content must reach the tool whole)."""
    kept = []

    def hide(match):
        kept.append(match.group(0))
        return f"\x00{len(kept) - 1}\x00"

    masked = LITERAL.sub(hide, prompt or "")
    parts = re.split(r"\b(?:and then|then|after that|afterwards|finally)\b|;|,\s*and\b|\band\b", masked, flags=re.I)
    return [re.sub(r"\x00(\d+)\x00", lambda m: kept[int(m.group(1))], part) for part in parts]


def outline(prompt):
    """A rule-based plan: the request split at "then"/"and"/commas. Always works offline; a model plan replaces it."""
    parts = [p.strip(" .") for p in _split_outside_literals(prompt) if p and p.strip(" .")]
    parts = [p for p in parts if ACTION.search(p)] or [(prompt or "").strip()]
    steps = [Step(id=f"s{i + 1}", title=p[:120], depends_on=[f"s{i}"] if i else []) for i, p in enumerate(parts[:MAX_STEPS])]
    return Plan(goal=(prompt or "").strip()[:300], steps=steps, complexity=classify(prompt))


def plan_prompt(prompt, tool_names):
    """The instruction for a model that writes the plan. The answer must be JSON only (parse_plan checks it)."""
    return ("Break the request into at most %d short steps. Answer with JSON only: "
            '{"steps":[{"id":"s1","title":"...","depends_on":[],"tools":["tool_name"],'
            '"criteria":[{"kind":"tool_ok","tool":"tool_name"}]}]}. '
            "Use only these tools: %s. Titles are short action phrases, not explanations.\n\nRequest: %s"
            % (MAX_STEPS, ", ".join(sorted(tool_names)), prompt))


def parse_plan(text, prompt, tool_names):
    """Validate a model's plan. Unknown tools are dropped from a step; anything malformed returns None (use outline)."""
    match = re.search(r"\{.*\}", text or "", re.S)
    if not match:
        return None
    try:
        data = json.loads(match.group(0))
        rows = data["steps"]
        if not isinstance(rows, list) or not rows or len(rows) > MAX_STEPS:
            return None
        known = set(tool_names)
        steps = []
        for row in rows:
            steps.append(Step(id=str(row["id"]), title=str(row["title"])[:120],
                              depends_on=[str(d) for d in row.get("depends_on", [])],
                              tools=[t for t in row.get("tools", []) if t in known],
                              criteria=[c for c in row.get("criteria", []) if isinstance(c, dict) and c.get("kind")]))
        _validate(steps)
    except (ValueError, KeyError, TypeError):
        return None
    return Plan(goal=(prompt or "").strip()[:300], steps=steps, complexity=classify(prompt))
