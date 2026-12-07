"""Guided tours: validated data for the in-app coach marks (help/kb/tours.json).

A tour is a list of steps. A step may point at ONE anchor from help_registry.TOUR_ANCHORS (a fixed registry of real UI
elements, found in the app by a `data-tour` attribute) and names the screen (and optionally the tab) the app should show
first. Tour text is untrusted data, handled exactly like article text (plain text, no URLs, placeholders from help_brand).
Nothing in a tour can name a selector, script, URL or free-form target.
"""
from dataclasses import dataclass
import re

from . import help_kb, help_registry

MAX_TOURS = 12
MAX_STEPS = 10
MAX_TITLE = 80
MAX_BODY = 300
TOUR_ID_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
TOUR_KEYS = {"id", "title", "summary", "article_id", "tamil_reviewed", "steps"}
STEP_KEYS = {"anchor", "screen", "tab", "title", "body"}


@dataclass(frozen=True)
class Tour:
    id: str
    title: dict
    summary: dict
    article_id: str | None
    tamil_reviewed: bool
    steps: tuple  # ({"anchor", "screen", "tab", "title": {en, ta?}, "body": {en, ta?}}, ...)

    @property
    def has_tamil(self):
        return bool(self.title.get("ta")) and all(s["title"].get("ta") and s["body"].get("ta") for s in self.steps)

    def render(self, lang="en"):
        wanted = lang if lang in ("en", "ta", "mixed") else "en"
        use_ta = wanted != "en" and self.has_tamil
        code = "ta" if use_ta else "en"
        out = {"id": self.id, "title": self.title[code], "summary": self.summary[code], "article_id": self.article_id,
               "language_shown": code, "tamil_fallback": wanted != "en" and not use_ta,
               "tamil_reviewed": self.tamil_reviewed,
               "steps": [{"anchor": s["anchor"], "screen": s["screen"], "tab": s["tab"], "title": s["title"][code],
                          "body": s["body"][code]} for s in self.steps]}
        if use_ta and not self.tamil_reviewed:
            out["notice"] = "tamil_not_reviewed"
        if out["tamil_fallback"]:
            out["notice"] = "tamil_unavailable_showing_english"
        return out


def _pair(value, limit, where, problems, *, required=True):
    out = {}
    if not isinstance(value, dict) or not isinstance(value.get("en"), str) or set(value) - {"en", "ta"}:
        problems.append(f"{where}: needs English text (en, optional ta)")
        return out
    for code in ("en", "ta"):
        if code in value:
            out[code] = help_kb._text(value[code], limit, f"{where}.{code}", problems)
    return out


def validate_tour(raw, article_ids=None):
    """Return (Tour | None, problems)."""
    problems = []
    if not isinstance(raw, dict):
        return None, ["tour must be an object"]
    ident = raw.get("id")
    name = ident if isinstance(ident, str) else "<no id>"
    extra = set(raw) - TOUR_KEYS
    if extra:
        problems.append(f"tour {name}: unknown keys {sorted(extra)}")
    if not isinstance(ident, str) or not TOUR_ID_RE.match(ident) or len(ident) > 40:
        problems.append(f"tour {name}: id must be lower-case words joined by hyphens")
    title = _pair(raw.get("title"), MAX_TITLE, f"tour {name}.title", problems)
    summary = _pair(raw.get("summary"), MAX_BODY, f"tour {name}.summary", problems)
    article_id = raw.get("article_id")
    if article_id is not None and (not isinstance(article_id, str) or (article_ids is not None and article_id not in article_ids)):
        problems.append(f"tour {name}: unknown article_id {article_id!r}")
        article_id = None
    reviewed = raw.get("tamil_reviewed")
    if not isinstance(reviewed, bool):
        problems.append(f"tour {name}: tamil_reviewed must be true or false")
        reviewed = False
    steps_raw = raw.get("steps")
    steps = []
    if not isinstance(steps_raw, list) or not 1 <= len(steps_raw) <= MAX_STEPS:
        problems.append(f"tour {name}: needs 1 to {MAX_STEPS} steps")
    else:
        for i, step in enumerate(steps_raw):
            where = f"tour {name}.steps[{i}]"
            if not isinstance(step, dict):
                problems.append(f"{where}: must be an object")
                continue
            if set(step) - STEP_KEYS:
                problems.append(f"{where}: unknown keys {sorted(set(step) - STEP_KEYS)}")
            screen, tab, anchor = step.get("screen"), step.get("tab"), step.get("anchor")
            if screen not in help_registry.DESKTOP_SECTIONS:
                problems.append(f"{where}: screen must be a registered desktop section")
            if tab is not None and tab not in help_registry.TABS_BY_SCREEN.get(screen, ()):
                problems.append(f"{where}: tab {tab!r} is not a tab of {screen!r}")
            if anchor is not None:
                if not isinstance(anchor, str) or anchor not in help_registry.TOUR_ANCHORS:
                    problems.append(f"{where}: anchor {anchor!r} is not in the tour anchor registry")
                elif help_registry.TOUR_ANCHORS[anchor] not in (None, screen):
                    problems.append(f"{where}: anchor {anchor!r} is on screen {help_registry.TOUR_ANCHORS[anchor]!r}, not {screen!r}")
            st = _pair(step.get("title"), MAX_TITLE, f"{where}.title", problems)
            sb = _pair(step.get("body"), MAX_BODY, f"{where}.body", problems)
            steps.append({"anchor": anchor, "screen": screen, "tab": tab, "title": st, "body": sb})
    if problems:
        return None, problems
    return Tour(id=ident, title=title, summary=summary, article_id=article_id, tamil_reviewed=reviewed, steps=tuple(steps)), []


def build_tours(data, article_ids=None):
    """Validate the parsed tours file ({"schema_version", "tours": [...]}) -> {id: Tour}, or raise help_kb.KBError."""
    problems, tours = [], {}
    if not isinstance(data, dict) or data.get("schema_version") != help_kb.SCHEMA_VERSION or not isinstance(data.get("tours"), list):
        raise help_kb.KBError([f"{TOURS_FILE}: needs schema_version {help_kb.SCHEMA_VERSION} and a tours list"])
    if len(data["tours"]) > MAX_TOURS:
        problems.append(f"too many tours (limit {MAX_TOURS})")
    for raw in data["tours"]:
        tour, found = validate_tour(raw, article_ids)
        problems.extend(found)
        if tour is None:
            continue
        if tour.id in tours:
            problems.append(f"tour {tour.id}: duplicate id")
            continue
        tours[tour.id] = tour
    if problems:
        raise help_kb.KBError(problems)
    return tours


TOURS_FILE = "tours.json"
