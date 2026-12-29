"""Hybrid tool selection (Intelligence 2.0, M3): rules first, then capability retrieval, then an optional model.

Layers
  1. Rules: the keyword groups in runtime.KEYWORDS, unchanged and still the fastest, most predictable layer.
  2. Retrieval: an offline BM25 index over every registered tool (name, group, description, typed arguments, risk tier),
     with a small tested synonym table so Tamil script, Tanglish and mixed requests find tools too.
  3. Model (optional): an injected callable, used only when the flag `tool_select_model` is on and neither layer is
     sure. Nothing here calls a model by itself.

Safety: retrieval only ever proposes tools; the permission filters (mode, cloud-safe list, read-only model, strict
local, advanced-only shell) are applied to the MERGED result, so retrieval can never add what a filter excludes, and
the broker still checks every call. `alternatives()` never offers a way around a denial. Pure Python, no new
dependencies, nothing is read from disk except the tools you pass in.
"""
from dataclasses import dataclass, field
import math
import re
import unicodedata

from . import tool_synonyms

MAX_TOOLS_DEFAULT = 18
STRONG_SCORE = 3.2         # a retrieved tool at or above this is pinned into the offer (tuned on routing_dev.json only)
MIN_SCORE = 2.0            # below this a hit is not reported at all
MAX_PINNED = 3             # most retrieved tools added on top of the rule layer
MAX_NEW_GROUPS = 2         # most extra groups retrieval may add
K1, B = 1.2, 0.75
FIELD_REPEAT = {"name": 3, "alias": 2, "desc": 1, "group": 1, "args": 1}
NEVER_RETRIEVED_GROUPS = {"claude", "claude_public", "pointer"}   # coding-agent and router-only tools: rules only
NEVER_RETRIEVED = {"claude_code_send", "claude_code_start", "open_claude_code_window"}  # strict_local.EXTERNAL_AI_TOOLS

# Verbs that say what to do but not with what. A retrieved tool is only "strong" when a more specific word (an
# object, or a verb like zip or lock) matched, so "write me a poem" or "tell me something" stay chat.
LIGHT_WORDS = ("write save create add new show list view see find search read send open play run start call stop "
               "delete remove move copy make get use give tell wrote")
LIGHT_CONCEPTS = {"write", "create", "show", "search", "read", "send", "run", "open", "call", "play", "stop", "copy",
                  "move", "delete"}

_TOKEN = re.compile(r"[0-9A-Za-z\u0B80-\u0BFF]+")
_TAMIL = re.compile(r"[\u0B80-\u0BFF]")


# ---------------------------------------------------------------- tokens and concepts
def _stem(word):
    if len(word) > 4 and word.endswith("ies"):
        return word[:-3] + "y"
    for suffix in ("ing", "ed", "es", "s"):
        if len(word) > len(suffix) + 2 and word.endswith(suffix):
            return word[: -len(suffix)]
    return word


def tokens(text):
    """Lower-cased word tokens (NFC), Tamil kept in script; stop words are removed later, by the caller."""
    text = unicodedata.normalize("NFC", str(text or "")).casefold()
    return _TOKEN.findall(text)


def _build_concepts():
    exact, tamil, tanglish = {}, [], []
    for concept, english, ta, tl, _probe, _tool in tool_synonyms.ROWS:
        for word in english:
            exact.setdefault(_stem(word.casefold()), set()).add(concept)
        for stem in ta:
            tamil.append((unicodedata.normalize("NFC", stem), concept))
        for word in tl:
            word = word.casefold()
            tanglish.append((word, concept))
            exact.setdefault(word, set()).add(concept)
    return exact, tamil, tanglish


_EXACT, _TAMIL_STEMS, _TANGLISH_STEMS = _build_concepts()
_LIGHT = {_stem(w) for w in LIGHT_WORDS.split()} | {w for w in LIGHT_WORDS.split()}


def _is_light(term):
    return (term[1:] in LIGHT_CONCEPTS) if term.startswith("@") else term in _LIGHT


def concepts_of(token):
    """The synonym concepts a single token stands for (possibly none)."""
    found = set(_EXACT.get(_stem(token), ()))
    if _TAMIL.search(token):
        for stem, concept in _TAMIL_STEMS:
            if token == stem or (len(stem) > 2 and token.startswith(stem)):
                found.add(concept)
    elif len(token) >= 5:
        for stem, concept in _TANGLISH_STEMS:
            if len(stem) >= 4 and token.startswith(stem):
                found.add(concept)
    return found


def analyse(text, *, drop_stop=True):
    """(terms, concepts): informative stemmed words and the concept ids they imply."""
    terms, concepts = [], []
    for token in tokens(text):
        if drop_stop and token in tool_synonyms.STOPWORDS:
            continue
        if _TAMIL.search(token):
            terms.append(token)
        else:
            terms.append(_stem(token))
        concepts.extend(sorted(concepts_of(token)))
    return terms, concepts


def _doc_terms(parts):
    out = []
    for kind, text in parts:
        words, concepts = analyse(text)
        out.extend((words + ["@" + c for c in concepts]) * FIELD_REPEAT[kind])
    return out


# ---------------------------------------------------------------- the index
def side_effect_of(tool):
    risk = getattr(tool, "risk", "read")
    return "dynamic" if callable(risk) else str(risk)


@dataclass
class Entry:
    name: str
    kind: str                     # tool | mcp | skill
    groups: tuple
    description: str
    risk: str                     # read | routine | consequential | advanced | dynamic
    args: dict                    # typed argument schema: {name: {"type", "required", "enum"?}}
    terms: list = field(default_factory=list)
    core: frozenset = frozenset()   # terms from the name, aliases and concepts: capability words, not prose
    tool: object = None


@dataclass
class Hit:
    name: str
    score: float
    reason: str
    kind: str = "tool"
    groups: tuple = ()
    strong: bool = False


class Index:
    """BM25 over capability entries. Build once per tool set; searching is a few hundred dictionary lookups."""

    def __init__(self, tools, skills=()):
        self.entries = {}
        for tool in tools:
            groups = tuple(getattr(tool, "groups", ()) or ())
            kind = "mcp" if any(str(g).startswith("mcp:") for g in groups) else "tool"
            required = set(getattr(tool, "required", ()) or ())
            args = {name: {"type": spec.get("type", "string"), "required": name in required,
                           **({"enum": list(spec["enum"])} if "enum" in spec else {})}
                    for name, spec in (getattr(tool, "properties", {}) or {}).items()}
            entry = Entry(tool.name, kind, groups, getattr(tool, "description", ""), side_effect_of(tool), args, tool=tool)
            entry.terms = _doc_terms([("name", tool.name.replace("_", " ")), ("desc", entry.description),
                                      ("alias", tool_synonyms.ALIASES.get(tool.name, "")),
                                      ("group", " ".join(str(g).replace(":", " ") for g in groups)),
                                      ("args", " ".join(args))])
            entry.core = frozenset(analyse(tool.name.replace("_", " "))[0] + analyse(
                tool_synonyms.ALIASES.get(tool.name, ""))[0] + ["@" + c for c in analyse(
                    entry.description + " " + tool.name.replace("_", " ") + " "
                    + tool_synonyms.ALIASES.get(tool.name, ""))[1]])
            self.entries[tool.name] = entry
        for skill in skills:  # skills are suggestions only: they never add a permission or a tool by themselves
            name = "skill:" + skill.name
            entry = Entry(name, "skill", ("skills",), getattr(skill, "description", ""), "read", {})
            entry.terms = _doc_terms([("name", skill.name.replace("-", " ")), ("desc", entry.description)])
            self.entries[name] = entry
        self.length = {n: len(e.terms) for n, e in self.entries.items()}
        self.avg = (sum(self.length.values()) / len(self.length)) if self.length else 1.0
        self.postings = {}
        for name, entry in self.entries.items():
            counts = {}
            for term in entry.terms:
                counts[term] = counts.get(term, 0) + 1
            for term, count in counts.items():
                self.postings.setdefault(term, {})[name] = count
        total = len(self.entries)
        self.idf = {term: math.log(1 + (total - len(docs) + 0.5) / (len(docs) + 0.5)) for term, docs in self.postings.items()}

    def search(self, prompt, *, k=8, allowed=None, min_score=MIN_SCORE):
        """Ranked Hit list for `prompt`. `allowed(entry) -> bool` filters entries before ranking."""
        words, concepts = analyse(prompt)
        query = {}
        for word in words:
            query[word] = query.get(word, 0) + 1
        for concept in concepts:
            query["@" + concept] = query.get("@" + concept, 0) + 1
        scored = {}
        for term, qcount in query.items():
            docs = self.postings.get(term)
            if not docs:
                continue
            for name, tf in docs.items():
                entry = self.entries[name]
                if allowed is not None and not allowed(entry):
                    continue
                norm = tf * (K1 + 1) / (tf + K1 * (1 - B + B * self.length[name] / self.avg))
                part = self.idf[term] * norm * (1 + math.log(qcount))
                bucket = scored.setdefault(name, {"score": 0.0, "terms": {}})
                bucket["score"] += part
                bucket["terms"][term] = part
        hits = []
        for name, bucket in scored.items():
            if bucket["score"] < min_score:
                continue
            ordered = sorted(bucket["terms"].items(), key=lambda item: -item[1])
            shown = ", ".join(("concept " + t[1:] if t.startswith("@") else t) for t, _ in ordered[:4])
            entry = self.entries[name]
            hit = Hit(name, round(bucket["score"], 3), f"retrieval {bucket['score']:.2f}: matched {shown}", entry.kind,
                      entry.groups)
            hit.strong = bucket["score"] >= STRONG_SCORE and any(
                t in entry.core and not _is_light(t) for t in bucket["terms"])
            hits.append(hit)
        hits.sort(key=lambda h: (-h.score, h.name))
        return hits[:k]


_CACHE = {}


def index_for(tools, skills=()):
    """A cached Index for this exact tool set (names, descriptions, groups)."""
    key = (tuple((t.name, getattr(t, "description", ""), tuple(getattr(t, "groups", ()))) for t in tools),
           tuple(getattr(s, "name", "") for s in skills))
    built = _CACHE.get(key)
    if built is None:
        if len(_CACHE) > 4:
            _CACHE.clear()
        built = _CACHE[key] = Index(tools, skills)
    return built


def retrievable(entry, mode="assistant"):
    """Entries retrieval may propose at all. Rules can still offer a tool that retrieval may not."""
    if entry.kind == "skill":
        return True
    if entry.name in NEVER_RETRIEVED or set(entry.groups) & NEVER_RETRIEVED_GROUPS:
        return False
    if "shell" in entry.groups and mode != "advanced":
        return False  # shell is advanced-mode only, the same rule select_groups_info applies
    return True


def search(prompt, tools, mode="assistant", *, k=8, skills=(), min_score=MIN_SCORE):
    index = index_for(tools, skills)
    return index.search(prompt, k=k, allowed=lambda entry: retrievable(entry, mode), min_score=min_score)


# ---------------------------------------------------------------- selection
@dataclass
class Selection:
    tools: list
    groups: list
    matched: bool
    reasons: dict = field(default_factory=dict)   # tool name -> why it is offered
    hits: list = field(default_factory=list)
    skills: list = field(default_factory=list)    # suggested skill names (informational)
    used_model: bool = False


def _routable(groups, runtime):
    return [g for g in groups if g in runtime.KEYWORDS or str(g).startswith("mcp:")]


def augment_groups(prompt, tools, groups, matched, mode="assistant", *, hits=None):
    """Rule groups plus the groups of strong retrieved tools. Returns (groups, matched). Chat stays unmatched."""
    from . import runtime

    if matched and groups == ["claude"] and runtime.SELF_CHANGE.search(prompt):
        return list(groups), matched  # changing Iris itself is coding work: the rule is decisive
    hits = search(prompt, tools, mode) if hits is None else hits
    extra = []
    for hit in [h for h in hits if h.strong and h.kind != "skill"][:MAX_PINNED]:
        for group in _routable(hit.groups, runtime):
            if group not in extra and group not in groups:
                extra.append(group)
    extra = extra[:MAX_NEW_GROUPS]
    if not extra and not matched:
        strong = [h for h in hits if h.strong and h.kind != "skill"]
        if strong:  # strong hits whose groups are all unroutable: still no default groups for a clear request
            first = _routable(strong[0].groups, runtime)
            extra = first[:1]
    if not matched:
        return (extra, True) if extra else (list(groups), False)
    return list(groups) + extra, True


def select_groups_info(prompt, mode, tools):
    """Hybrid replacement for runtime.select_groups_info: (groups, matched)."""
    from . import runtime

    groups, matched = runtime.select_groups_info(prompt, mode)
    return augment_groups(prompt, tools, groups, matched, mode)


def select(prompt, tools, mode="assistant", *, groups=None, matched=None, allowed=None, model_pick=None,
           settings=None, skills=(), max_tools=None):
    """Choose the tools to offer. Rules and retrieval are merged first, then `allowed(tool)` is applied to the merged
    list (so retrieval can never add a tool the caller's filters exclude). The result never exceeds `max_tools`
    (default runtime.MAX_TOOLS), keeps PRIORITY order inside the rule layer and always keeps jarvis_status when allowed.

    groups/matched: the rule layer's answer if the caller already has it (it is recomputed otherwise).
    model_pick(prompt, candidates) -> [tool names]: used only when settings["tool_select_model"] is on and neither
    layer is sure; the names it returns must be among the candidates and still pass `allowed`.
    """
    from . import runtime, state

    limit = max_tools or runtime.MAX_TOOLS
    settings = state.load_settings() if settings is None else settings
    by_name = {tool.name: tool for tool in tools}
    if groups is None:
        groups, matched = runtime.select_groups_info(prompt, mode)
    matched = bool(matched)
    rule_groups_in = list(groups) if matched else []   # the rule layer's own groups (the defaults are not a match)
    hits = search(prompt, tools, mode, k=12, skills=skills)
    tool_hits = [h for h in hits if h.kind != "skill" and h.name in by_name]
    groups, matched = augment_groups(prompt, tools, list(groups), matched, mode, hits=tool_hits)
    reasons = {}
    picked = runtime.pick_tools(tools, groups) if tools else []
    status = by_name.get("jarvis_status")
    base = [t for t in picked if t is not status]
    rule_groups = set(rule_groups_in)
    for tool in base:
        group = next((g for g in groups[:4] if g in tool.groups), "?")
        reasons[tool.name] = ("rule: group " if group in rule_groups else "retrieval: group ") + group
    exclusive = matched and groups == ["claude"] and runtime.SELF_CHANGE.search(prompt)
    room = limit - (1 if status is not None else 0)
    # Only a tool the cut below could leave out takes a retrieved tool's place: matches that are offered anyway used them all up,
    # so a request to close a window that named a video was offered three video tools and no window tool (2026-12-29).
    sure = {t.name for t in base[: max(0, room - MAX_PINNED)]}
    strong = [] if exclusive or not matched else [by_name[h.name] for h in tool_hits if h.strong]
    pinned = [t for t in strong if t.name not in sure][:MAX_PINNED]
    # unmatched, nothing strong: default groups as before; the model fallback below may still pick
    used_model = False
    if (not exclusive and callable(model_pick) and settings.get("tool_select_model")
            and (not matched or not strong or _ambiguous(tool_hits))):
        weak = [h for h in search(prompt, tools, mode, k=12, min_score=0.5) if h.kind != "skill" and h.name in by_name]
        candidates = _candidates(tool_hits + weak, base, by_name)
        try:
            names = list(model_pick(prompt, candidates) or ())
        except Exception:  # noqa: BLE001 - a failing model must never break tool selection
            names = []
        ok = {c["name"] for c in candidates}
        extra = [by_name[n] for n in dict.fromkeys(names) if isinstance(n, str) and n in ok and n in by_name][:4]
        if extra:
            used_model = True
            pinned = (pinned + extra)[:MAX_PINNED + 4]
            for tool in extra:
                reasons.setdefault(tool.name, "model pick")
    hit_by_name = {h.name: h for h in tool_hits}
    in_base = {t.name for t in base}
    pinned = list({t.name: t for t in pinned if t is not status}.values())
    new = [t for t in pinned if t.name not in in_base]
    for tool in new:
        reasons[tool.name] = hit_by_name[tool.name].reason if tool.name in hit_by_name else reasons.get(tool.name, "model pick")
    wanted = {t.name for t in pinned}
    spare = max(0, room - len(pinned))      # the other places go to the rule layer's tools, in its order
    fill = {t.name for t in [t for t in base if t.name not in wanted][:spare]}
    keep = [t for t in base if t.name in fill or t.name in wanted]
    merged = keep + new
    merged = merged[:room]
    if status is not None:
        merged.append(status)
        reasons.setdefault("jarvis_status", "always offered")
    final = [t for t in merged if allowed is None or allowed(t)]   # the filters run on the merged result
    return Selection(final, groups, matched, {t.name: reasons.get(t.name, "") for t in final}, tool_hits,
                     [h.name[6:] for h in hits if h.kind == "skill"][:3], used_model)


def _ambiguous(hits):
    top = [h for h in hits if h.strong]
    return len(top) >= 2 and top[0].score - top[1].score < 0.15 * top[0].score and \
        set(top[0].groups).isdisjoint(top[1].groups)


def _candidates(hits, base, by_name):
    seen, out = set(), []
    for name in [h.name for h in hits] + [t.name for t in base]:
        if name in seen or name not in by_name:
            continue
        seen.add(name)
        tool = by_name[name]
        out.append({"name": name, "description": getattr(tool, "description", "")[:160],
                    "group": (getattr(tool, "groups", ()) or ("",))[0]})
        if len(out) >= 24:
            break
    return out


# ---------------------------------------------------------------- strongly typed arguments
_INT = re.compile(r"[+-]?\d+")
_NUM = re.compile(r"[+-]?(?:\d+\.?\d*|\.\d+)")
_LABEL = {"integer": "an integer", "number": "a number", "boolean": "true or false", "string": "text",
          "array": "a short list of text items"}


def _kind(value):
    if isinstance(value, bool):
        return "a boolean"
    if isinstance(value, int):
        return "an integer"
    if isinstance(value, float):
        return "a number"
    if isinstance(value, str):
        return "text"
    if isinstance(value, list):
        return "a list"
    if value is None:
        return "null"
    return type(value).__name__


def _coerce(value, wanted):
    """(new value, changed). Only lossless conversions: "5" -> 5, "2.5" -> 2.5, "true" -> True, 3.0 -> 3."""
    if wanted == "integer":
        if isinstance(value, float) and not isinstance(value, bool) and value.is_integer():
            return int(value), True
        if isinstance(value, str) and _INT.fullmatch(value.strip()):
            return int(value.strip()), True
    elif wanted == "number":
        if isinstance(value, str) and _NUM.fullmatch(value.strip()):
            text = value.strip()
            return (int(text) if _INT.fullmatch(text) else float(text)), True
    elif wanted == "boolean":
        if isinstance(value, str) and value.strip().casefold() in ("true", "false"):
            return value.strip().casefold() == "true", True
    return value, False


def validate_args(tool, args, *, coerce=True):
    """Typed argument check on top of tooling.validate. Returns
    {"ok": bool, "args": cleaned args, "errors": [{"arg", "code", "message"}], "coerced": [names]}.
    Messages are written for the model ("argument 'count' must be an integer, got text 'abc'"). Nothing is changed
    that is not lossless; a value that does not fit is reported, never guessed. tooling.validate stays the final
    authority: anything it rejects that this pass missed is reported with code "invalid"."""
    from . import tooling

    errors, coerced = [], []

    def error(arg, code, message):
        errors.append({"arg": arg, "code": code, "message": message})

    if not isinstance(args, dict):
        error(None, "not_object", "arguments must be a JSON object")
        return {"ok": False, "args": {}, "errors": errors, "coerced": coerced}
    cleaned = dict(args)
    for name in sorted(set(cleaned) - set(tool.properties)):
        error(name, "unknown_arg", f"argument '{name}' is not accepted by {tool.name} "
                                   f"(allowed: {', '.join(sorted(tool.properties)) or 'none'})")
        cleaned.pop(name)
    for name in tool.required:
        if name not in cleaned or cleaned[name] in ("", None):
            error(name, "missing", f"required argument '{name}' is missing")
    for name, value in list(cleaned.items()):
        spec = tool.properties[name]
        wanted = spec.get("type", "string")
        if value in ("", None) and name in tool.required:
            continue
        if coerce:
            value, changed = _coerce(value, wanted)
            if changed:
                cleaned[name] = value
                coerced.append(name)
        expected = tooling._TYPES.get(wanted, object)
        if isinstance(value, bool) and wanted in ("integer", "number"):
            error(name, "type", f"argument '{name}' must be {_LABEL[wanted]}, got a boolean")
            continue
        if not isinstance(value, expected):
            error(name, "type", f"argument '{name}' must be {_LABEL.get(wanted, wanted)}, got {_kind(value)}")
            continue
        if "enum" in spec and value not in spec["enum"]:
            error(name, "enum", f"argument '{name}' must be one of: {', '.join(map(str, spec['enum']))}")
        if isinstance(value, str):
            if len(value) > spec.get("maxLength", 4000):
                error(name, "too_long", f"argument '{name}' is too long (limit {spec.get('maxLength', 4000)} characters)")
            if any(ord(ch) < 32 and ch not in "\n\t" for ch in value):
                error(name, "control_chars", f"argument '{name}' contains control characters")
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            low, high = spec.get("minimum"), spec.get("maximum")
            if (low is not None and value < low) or (high is not None and value > high):
                error(name, "range", f"argument '{name}' must be between {low if low is not None else '-inf'} "
                                     f"and {high if high is not None else 'inf'}")
        if isinstance(value, list):
            if len(value) > spec.get("maxItems", 50) or not all(isinstance(item, str) for item in value):
                error(name, "list_items", f"argument '{name}' must be a list of at most "
                                          f"{spec.get('maxItems', 50)} text items")
    if not errors:
        try:
            tooling.validate(tool, cleaned)
        except ValueError as problem:
            error(None, "invalid", str(problem))
    return {"ok": not errors, "args": cleaned if not errors else dict(args), "errors": errors, "coerced": coerced}


def feedback(tool_name, errors):
    """One short message the loop can hand back to the model after a rejected call."""
    if not errors:
        return ""
    return f"{tool_name} was not run. " + "; ".join(e["message"] for e in errors) + ". Fix the arguments and call it again."


# ---------------------------------------------------------------- structured results
ERROR_KINDS = ("transient", "invalid_args", "not_found", "permission_denied", "unavailable", "other")
_KIND_RULES = (
    ("permission_denied", re.compile(r"\bdenied\b|not approved|declined|is paused|you stopped|not allowed|forbidden|"
                                     r"requires? (?:approval|confirmation)|blocked:", re.I)),
    ("invalid_args", re.compile(r"missing required|unexpected arguments?|must be (?:of type|a number|one of|an? )|"
                                r"outside the allowed|is too long|control characters|invalid argument", re.I)),
    ("not_found", re.compile(r"not found|no such|does not exist|doesn't exist|unknown (?:tool|app|folder|file)|"
                             r"cannot find|couldn't find|no (?:matching|results)", re.I)),
    ("transient", re.compile(r"timed? ?out|temporar|try again|rate.?limit|busy|connection (?:reset|refused|error)|"
                             r"retry|try later", re.I)),
    ("unavailable", re.compile(r"not installed|unavailable|not connected|no device|offline|not running|"
                               r"not configured|not available|isn't available|no adb|disabled", re.I)),
)
_FAILURE_START = re.compile(r"^\s*(?:error\b|failed\b|denied\b|could not\b|couldn't\b|unable to\b|cannot\b)", re.I)


def classify_error(text):
    text = str(text or "")
    for kind, pattern in _KIND_RULES:
        if pattern.search(text):
            return kind
    return "other"


def tool_result(ok, summary="", data=None, error_kind=None, side_effect="unknown"):
    """The result contract: {ok, summary, data, error_kind, side_effect}. error_kind is None when ok."""
    if error_kind is not None and error_kind not in ERROR_KINDS:
        raise ValueError(f"error_kind must be one of {ERROR_KINDS}")
    return {"ok": bool(ok), "summary": str(summary)[:500], "data": data, "error_kind": None if ok else (error_kind or "other"),
            "side_effect": side_effect}


def normalise(raw, *, tool=None, ok=None):
    """Wrap an existing tool result (a string, a dict, or a ToolResult-like object) in the contract. The original
    value is kept untouched in `data`; nothing about what a tool returns changes."""
    side = side_effect_of(tool) if tool is not None else "unknown"
    if isinstance(raw, dict) and set(raw) >= {"ok", "summary", "data", "error_kind", "side_effect"}:
        return raw
    content = getattr(raw, "content", None)
    if content is not None and hasattr(raw, "success"):   # OpenJarvis ToolResult
        ok, raw = bool(raw.success) if ok is None else ok, content
    if isinstance(raw, dict):
        failed = raw.get("ok") is False or "error" in raw and not raw.get("ok", False)
        message = str(raw.get("error") or raw.get("message") or raw.get("summary") or "")
        okay = (not failed) if ok is None else ok
        return tool_result(okay, message or ("done" if okay else "failed"), raw, None if okay else classify_error(message), side)
    text = "" if raw is None else str(raw)
    okay = (not _FAILURE_START.match(text)) if ok is None else ok
    first = text.strip().splitlines()[0] if text.strip() else ""
    return tool_result(okay, first[:200] or ("done" if okay else "failed"), text, None if okay else classify_error(text), side)


# ---------------------------------------------------------------- alternatives after a recoverable failure
RECOVERABLE = frozenset({"transient", "not_found", "unavailable"})
# Capability families: tools that serve the same purpose in a different way. Members must exist (tests check).
FAMILIES = {
    "web_lookup": ("web_search", "read_webpage", "browser_read"),
    "open_target": ("open_app", "open_path", "open_website", "browser_open"),
    "file_lookup": ("search_files", "list_folder", "find_duplicates", "folder_usage", "memory_search"),
    "file_read": ("read_document", "read_code", "list_folder", "search_files"),
    "sys_info": ("system_overview", "top_processes", "gpu_metrics", "disk_space", "network_status"),
    "phone_info": ("android_device_info", "connect_battery", "android_devices", "connect_phones"),
    "screen_read": ("describe_screen", "screen_elements", "read_window", "browser_read"),
    "media": ("play_on_youtube", "youtube_control", "youtube_search", "media_key"),
    "dev_info": ("project_overview", "find_project", "code_search", "read_code", "list_dev_processes",
                 "dev_process_output", "check_local_url"),
    "message_draft": ("android_whatsapp_draft", "android_sms_draft", "draft_email", "connect_send_text"),
    "call": ("android_call", "whatsapp_phone_call", "whatsapp_pc_call", "teams_call", "join_meeting"),
    "remind": ("add_reminder", "add_watch"),
}
# Permission scopes: everything the broker would treat alike. A denial in one scope removes the whole scope, and any
# denial of a non-read tool also removes the "exec" scope (a shell or coding agent could do the same thing).
SCOPES = {
    "files.mutate": ("write_file", "copy_or_move", "rename_path", "move_to_recycle_bin", "organize_folder",
                     "create_folder", "zip_create", "zip_extract", "create_document", "android_push_file",
                     "save_report"),
    "memory.mutate": ("forget_memory", "memory_forget", "remember_preference", "memory_save", "delete_prompt",
                      "save_prompt", "delete_reminder", "delete_watch"),
    "exec": ("run_shell", "run_dev_command", "start_dev_process", "stop_dev_process", "claude_code_start",
             "claude_code_send", "open_claude_code_window", "learn_skill", "android_install_apk"),
    "comms.send": ("android_sms_draft", "android_whatsapp_draft", "draft_email", "connect_send_text",
                   "connect_send_link", "connect_send_file"),
    "calls": ("android_call", "whatsapp_phone_call", "whatsapp_pc_call", "teams_call", "join_meeting"),
    "power": ("schedule_power_action", "cancel_shutdown", "lock_computer"),
    "desktop.input": ("type_text", "click_element", "screen_act", "press_shortcut", "window_action",
                      "scroll_window", "browser_click", "browser_type", "browser_press", "android_tap",
                      "android_swipe", "android_type_text", "android_key"),
}
_SCOPE_OF = {name: scope for scope, names in SCOPES.items() for name in names}
_FAMILY_OF = {}
for _family, _members in FAMILIES.items():
    for _member in _members:
        _FAMILY_OF.setdefault(_member, []).append(_family)


def scope_of(name, tools=None):
    scope = _SCOPE_OF.get(name)
    if scope or not tools or name not in tools:
        return scope
    tool = tools[name]
    risk = side_effect_of(tool)
    return None if risk == "read" else "group:" + (tool.groups[0] if tool.groups else "?")


def alternatives(tool_name, failure_kind, offered, denied=(), tools=None):
    """Other tools in the same capability family that may be tried after `tool_name` failed with `failure_kind`.

    Only recoverable failures (transient, not_found, unavailable) get alternatives; invalid_args means fix the call,
    and permission_denied is final. Candidates come only from `offered` (names or tool objects), never from `denied`,
    never from a permission scope that holds a denied tool, and, once anything non-read was denied, never from the
    "exec" scope (shell or coding agent). `tools` (name -> ToolDef) lets unknown tools be scoped by their risk."""
    if failure_kind not in RECOVERABLE:
        return []
    denied = set(denied or ())
    if tool_name in denied:
        return []
    names = [getattr(t, "name", t) for t in offered]
    offered_set = set(names)
    by_name = tools if isinstance(tools, dict) else ({t.name: t for t in tools} if tools else None)
    blocked = set(denied)
    blocked_scopes = set()
    for name in denied:
        scope = scope_of(name, by_name)
        if scope:
            blocked_scopes.add(scope)
        if scope or (name not in _FAMILY_OF and name not in _SCOPE_OF):  # non-read, or unknown: treat as non-read
            blocked_scopes.add("exec")
    out = []
    for family in _FAMILY_OF.get(tool_name, ()):
        for member in FAMILIES[family]:
            if member == tool_name or member not in offered_set or member in out or member in blocked:
                continue
            if scope_of(member, by_name) in blocked_scopes:
                continue
            out.append(member)
    return out
