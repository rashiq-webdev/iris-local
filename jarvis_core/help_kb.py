"""The Help Center knowledge base: loader and validation (offline, no model, no network).

The KB is a folder of JSON files (``help/kb/*.json``, UTF-8): a ``manifest.json`` and one file per topic group, each
``{"schema_version": 1, "articles": [...]}``. See docs/help/KB_SCHEMA.md for the schema.

Article text is untrusted DATA. The loader never executes, evaluates or follows anything in it: no URLs are allowed in
text, control characters are stripped, sizes are capped, and the ONLY way an article points at a screen is the
structured ``nav_actions`` field, which must pass jarvis_core.help_registry (registered ids, fixed parameters). Nothing
parses the prose for commands, links or instructions.
"""
from dataclasses import dataclass, field
import json
import re
import unicodedata
from pathlib import Path

from . import help_brand, help_registry

SCHEMA_VERSION = 1
KB_DIR = Path(__file__).resolve().parents[1] / "help" / "kb"
MANIFEST = "manifest.json"
TOURS_FILE = "tours.json"  # guided tours (jarvis_core/help_tours.py); not an article file

CATEGORIES = ("getting-started", "ai-models", "connecting", "remote-desktop", "voice", "companion", "productivity",
              "privacy-security", "install-update", "troubleshooting")
DIFFICULTIES = ("beginner", "standard", "advanced")
LANGUAGES = ("en", "ta")

MAX_FILE_BYTES = 512 * 1024
MAX_ARTICLES = 400
MAX_TITLE = 120
MAX_SUMMARY = 300
MAX_BODY = 4000
MAX_STEP = 400
MAX_STEPS = 12
MAX_LIST = 24
MAX_KEYWORD = 60
MAX_NAV = 6

ID_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*\.[a-z0-9]+(?:-[a-z0-9]+)*$")
VERSION_RE = re.compile(r"^\d+\.\d+\.\d+$")
COMMIT_RE = re.compile(r"^[0-9a-f]{7,40}$")
CODE_RE = re.compile(r"^[A-Z0-9_]{2,40}$")
URL_RE = re.compile(r"(?i)(?:\b[a-z][a-z0-9+.-]{1,15}://|\bwww\.[a-z0-9-]+\.|"
                    r"\b(?:javascript|data|vbscript|file|mailto|tel):\S|\b[a-z0-9-]+\.(?:com|org|net|io|co|dev|app|ai)\b)")
_CONTROL_RANGES = ((0, 8), (0x0b, 0x0c), (0x0e, 0x1f), (0x7f, 0x9f), (0x200b, 0x200f), (0x202a, 0x202e),
                   (0x2066, 0x2069))  # C0/C1 controls, zero-width and bidi override characters
CONTROL_RE = re.compile("[" + "".join(chr(a) + "-" + chr(b) for a, b in _CONTROL_RANGES) + "]")
PLACEHOLDER_RE = re.compile(r"\{([a-z_]+)\}")

ARTICLE_KEYS = {
    "id", "title", "category", "platform", "app_versions", "feature_id", "difficulty", "content", "keywords",
    "related_questions", "related", "troubleshooting", "flow_id", "nav_actions", "experimental", "last_verified_commit",
    "tamil_reviewed", "error_codes", "keywords_ta",
}
REQUIRED_KEYS = {"id", "title", "category", "platform", "app_versions", "feature_id", "difficulty", "content",
                 "keywords", "experimental", "last_verified_commit"}


class KBError(ValueError):
    """The knowledge base is invalid; ``problems`` lists every issue found."""

    def __init__(self, problems):
        self.problems = list(problems)
        super().__init__("; ".join(self.problems[:10]) + (f" (+{len(self.problems) - 10} more)" if len(self.problems) > 10 else ""))


def clean_text(value):
    """Untrusted text -> plain text: NFC, no control/bidi characters, placeholders filled from help_brand."""
    text = unicodedata.normalize("NFC", str(value))
    text = CONTROL_RE.sub("", text)
    return PLACEHOLDER_RE.sub(lambda m: help_brand.PLACEHOLDERS.get(m.group(1), m.group(0)), text).strip()


def version_tuple(text):
    return tuple(int(part) for part in text.split("."))


@dataclass(frozen=True)
class Article:
    id: str
    title: dict
    category: str
    platform: str
    min_version: str
    max_version: str | None
    feature_id: str
    difficulty: str
    content: dict          # {"en": {"summary", "body", "steps"}, "ta": {...}?}
    keywords: tuple
    keywords_ta: tuple
    related_questions: tuple
    related: tuple
    troubleshooting: tuple  # ({"en": str, "ta"?: str}, ...)
    flow_id: str | None
    nav_actions: tuple      # validated registry entries
    experimental: bool
    last_verified_commit: str
    tamil_reviewed: bool
    error_codes: tuple

    @property
    def has_tamil(self):
        return bool(self.content.get("ta", {}).get("body")) and bool(self.title.get("ta"))

    def applies_to(self, app_version=None, platform=None):
        if platform in ("windows", "android") and self.platform not in ("both", platform):
            return False
        if app_version:
            try:
                value = version_tuple(app_version.split("-")[0])  # a beta has the help of its number
            except ValueError:
                return True
            if value < version_tuple(self.min_version):
                return False
            if self.max_version and value > version_tuple(self.max_version):
                return False
        return True

    def render(self, lang="en"):
        """Plain-data view of the article in `lang` ("en", "ta" or "mixed"). Falls back to English when there is no
        Tamil text and says so (``tamil_fallback``); Tamil text carries ``tamil_reviewed``."""
        wanted = lang if lang in ("en", "ta", "mixed") else "en"
        fallback = wanted in ("ta", "mixed") and not self.has_tamil
        shown = "en" if (wanted == "en" or fallback) else ("ta" if wanted == "ta" else "en+ta")

        def part(code):
            block = self.content.get(code, {})
            steps = list(block.get("steps", []))
            return {"title": self.title.get(code, ""), "summary": block.get("summary", ""), "body": block.get("body", ""),
                    "steps": steps, "troubleshooting": [item.get(code, "") for item in self.troubleshooting if item.get(code)]}

        out = {"id": self.id, "category": self.category, "platform": self.platform, "feature_id": self.feature_id,
               "difficulty": self.difficulty, "experimental": self.experimental, "language_requested": wanted,
               "language_shown": shown, "tamil_fallback": fallback, "tamil_reviewed": self.tamil_reviewed,
               "nav_actions": [dict(a) for a in self.nav_actions], "related": list(self.related),
               "error_codes": list(self.error_codes), "flow_id": self.flow_id,
               "last_verified_commit": self.last_verified_commit}
        if shown == "en":
            out.update(part("en"))
        elif shown == "ta":
            out.update(part("ta"))
        else:
            out.update(part("ta"))
            out["english"] = part("en")
        if wanted != "en" and self.has_tamil and not self.tamil_reviewed:
            out["notice"] = "tamil_not_reviewed"
        if fallback:
            out["notice"] = "tamil_unavailable_showing_english"
        return out


@dataclass
class KnowledgeBase:
    version: str
    articles: dict = field(default_factory=dict)  # id -> Article, in file order
    manifest: dict = field(default_factory=dict)
    tours: dict = field(default_factory=dict)  # id -> help_tours.Tour (help/kb/tours.json)

    def get(self, article_id):
        return self.articles.get(article_id)

    def __len__(self):
        return len(self.articles)

    def by_category(self, category):
        return [a for a in self.articles.values() if a.category == category]

    def counts(self):
        total = len(self.articles)
        tamil = sum(1 for a in self.articles.values() if a.has_tamil)
        return {"articles": total, "english": total, "tamil": tamil}


def _text(value, limit, where, problems, *, allow_empty=False):
    if not isinstance(value, str):
        problems.append(f"{where}: must be text")
        return ""
    cleaned = clean_text(value)
    if not cleaned and not allow_empty:
        problems.append(f"{where}: empty")
    if len(cleaned) > limit:
        problems.append(f"{where}: too long ({len(cleaned)} > {limit})")
    if URL_RE.search(cleaned):
        problems.append(f"{where}: URLs are not allowed in help text")
    for name in PLACEHOLDER_RE.findall(value):
        if name not in help_brand.PLACEHOLDERS:
            problems.append(f"{where}: unknown placeholder {{{name}}}")
    return cleaned


def _string_list(value, where, problems, *, limit=MAX_KEYWORD, max_items=MAX_LIST, optional=True):
    if value is None and optional:
        return ()
    if not isinstance(value, list) or len(value) > max_items:
        problems.append(f"{where}: must be a list of at most {max_items} items")
        return ()
    return tuple(_text(item, limit, f"{where}[{i}]", problems) for i, item in enumerate(value))


def _lang_block(block, where, problems, *, required):
    out = {"summary": "", "body": "", "steps": []}
    if not isinstance(block, dict):
        problems.append(f"{where}: must be an object")
        return out
    extra = set(block) - {"summary", "body", "steps"}
    if extra:
        problems.append(f"{where}: unknown keys {sorted(extra)}")
    out["summary"] = _text(block.get("summary", ""), MAX_SUMMARY, f"{where}.summary", problems, allow_empty=not required)
    out["body"] = _text(block.get("body", ""), MAX_BODY, f"{where}.body", problems, allow_empty=not required)
    steps = block.get("steps", [])
    if not isinstance(steps, list) or len(steps) > MAX_STEPS:
        problems.append(f"{where}.steps: must be a list of at most {MAX_STEPS} items")
    else:
        out["steps"] = [_text(s, MAX_STEP, f"{where}.steps[{i}]", problems) for i, s in enumerate(steps)]
    return out


def validate_article(raw, *, known_flows=None):
    """Return (Article | None, problems). Problems are plain strings naming the article id."""
    problems = []
    if not isinstance(raw, dict):
        return None, ["article must be an object"]
    ident = raw.get("id")
    name = ident if isinstance(ident, str) else "<no id>"
    where = lambda part: f"{name}.{part}"  # noqa: E731

    extra = set(raw) - ARTICLE_KEYS
    if extra:
        problems.append(f"{name}: unknown keys {sorted(extra)}")
    missing = REQUIRED_KEYS - set(raw)
    if missing:
        problems.append(f"{name}: missing keys {sorted(missing)}")
    if not isinstance(ident, str) or not ID_RE.match(ident) or len(ident) > 60:
        problems.append(f"{name}: id must look like 'group.topic-name'")

    title_raw = raw.get("title")
    title = {}
    if not isinstance(title_raw, dict) or not isinstance(title_raw.get("en"), str) or not title_raw.get("en", "").strip():
        problems.append(f"{name}: missing English title")
    else:
        if set(title_raw) - set(LANGUAGES):
            problems.append(f"{name}: title languages must be en or ta")
        for code in LANGUAGES:
            if code in title_raw:
                title[code] = _text(title_raw[code], MAX_TITLE, where(f"title.{code}"), problems)

    category = raw.get("category")
    if category not in CATEGORIES:
        problems.append(f"{name}: unknown category {category!r}")
    platform = raw.get("platform")
    if platform not in help_registry.PLATFORMS:
        problems.append(f"{name}: platform must be windows, android or both")
    difficulty = raw.get("difficulty")
    if difficulty not in DIFFICULTIES:
        problems.append(f"{name}: difficulty must be beginner, standard or advanced")

    versions = raw.get("app_versions")
    min_version, max_version = "0.0.0", None
    if not isinstance(versions, dict) or set(versions) - {"min", "max"} or not isinstance(versions.get("min"), str):
        problems.append(f"{name}: app_versions must be {{'min': 'X.Y.Z', 'max': 'X.Y.Z' or null}}")
    else:
        min_version, max_version = versions["min"], versions.get("max")
        if not VERSION_RE.match(min_version) or (max_version is not None and not (
                isinstance(max_version, str) and VERSION_RE.match(max_version))):
            problems.append(f"{name}: app_versions must be X.Y.Z")
            min_version, max_version = "0.0.0", None
        elif max_version and version_tuple(max_version) < version_tuple(min_version):
            problems.append(f"{name}: app_versions max is below min")

    feature_id = raw.get("feature_id")
    feat = help_registry.feature(feature_id) if isinstance(feature_id, str) else None
    if feat is None:
        problems.append(f"{name}: unknown feature_id {feature_id!r}")
    experimental = raw.get("experimental")
    if not isinstance(experimental, bool):
        problems.append(f"{name}: experimental must be true or false")
    elif feat is not None and not feat.stable and not experimental:
        problems.append(f"{name}: feature {feature_id} is not stable, so the article must be marked experimental")
    if feat is not None and platform in ("windows", "android") and feat.platform not in ("both", platform):
        problems.append(f"{name}: feature {feature_id} is a {feat.platform} feature, article is {platform}")

    commit = raw.get("last_verified_commit")
    if not isinstance(commit, str) or not COMMIT_RE.match(commit):
        problems.append(f"{name}: last_verified_commit must be a git commit hash")

    content_raw = raw.get("content")
    content = {}
    if not isinstance(content_raw, dict) or "en" not in content_raw:
        problems.append(f"{name}: missing English content")
    else:
        if set(content_raw) - set(LANGUAGES):
            problems.append(f"{name}: content languages must be en or ta")
        content["en"] = _lang_block(content_raw["en"], where("content.en"), problems, required=True)
        if "ta" in content_raw:
            content["ta"] = _lang_block(content_raw["ta"], where("content.ta"), problems, required=True)
            if "ta" not in title:
                problems.append(f"{name}: Tamil content needs a Tamil title")
    tamil_reviewed = raw.get("tamil_reviewed", False)
    if not isinstance(tamil_reviewed, bool):
        problems.append(f"{name}: tamil_reviewed must be true or false")
        tamil_reviewed = False
    if "ta" in content and "tamil_reviewed" not in raw:
        problems.append(f"{name}: Tamil content must say tamil_reviewed")

    keywords = _string_list(raw.get("keywords"), where("keywords"), problems, optional=False)
    if not keywords:
        problems.append(f"{name}: keywords must not be empty")
    keywords_ta = _string_list(raw.get("keywords_ta"), where("keywords_ta"), problems)
    questions = _string_list(raw.get("related_questions"), where("related_questions"), problems, limit=160)
    related = raw.get("related") or []
    if not isinstance(related, list) or not all(isinstance(i, str) for i in related) or len(related) > MAX_LIST:
        problems.append(f"{name}: related must be a list of article ids")
        related = []
    elif ident in related:
        problems.append(f"{name}: related lists the article itself")

    trouble = []
    trouble_raw = raw.get("troubleshooting") or []
    if not isinstance(trouble_raw, list) or len(trouble_raw) > MAX_STEPS:
        problems.append(f"{name}: troubleshooting must be a list")
    else:
        for i, item in enumerate(trouble_raw):
            if not isinstance(item, dict) or "en" not in item or set(item) - set(LANGUAGES):
                problems.append(f"{name}.troubleshooting[{i}]: needs English text (en, optional ta)")
                continue
            trouble.append({code: _text(item[code], MAX_STEP, where(f"troubleshooting[{i}].{code}"), problems)
                            for code in LANGUAGES if code in item})
    flow_id = raw.get("flow_id")
    if flow_id is not None:
        if not isinstance(flow_id, str):
            problems.append(f"{name}: flow_id must be text")
        elif known_flows is not None and flow_id not in known_flows:
            problems.append(f"{name}: unknown troubleshooting flow {flow_id!r}")

    nav = []
    nav_raw = raw.get("nav_actions") or []
    if not isinstance(nav_raw, list) or len(nav_raw) > MAX_NAV:
        problems.append(f"{name}: nav_actions must be a list of at most {MAX_NAV} entries")
    else:
        for i, entry in enumerate(nav_raw):
            bad = help_registry.validate_action(entry)
            if bad:
                problems.append(f"{name}.nav_actions[{i}]: {bad}")
            else:
                nav.append(_frozen_entry(entry))
                if platform in ("windows", "android") and help_registry.ACTIONS[entry["action"]].platform != platform:
                    problems.append(f"{name}.nav_actions[{i}]: a {help_registry.ACTIONS[entry['action']].platform} action in a {platform} article")

    codes = raw.get("error_codes") or []
    if not isinstance(codes, list) or not all(isinstance(c, str) and CODE_RE.match(c) for c in codes):
        problems.append(f"{name}: error_codes must be upper-case tokens such as ECONNREFUSED or HTTP_401")
        codes = []

    if problems:
        return None, problems
    return Article(
        id=ident, title=title, category=category, platform=platform, min_version=min_version, max_version=max_version,
        feature_id=feature_id, difficulty=difficulty, content=content, keywords=keywords, keywords_ta=keywords_ta,
        related_questions=questions, related=tuple(related), troubleshooting=tuple(trouble), flow_id=flow_id,
        nav_actions=tuple(nav), experimental=experimental, last_verified_commit=commit, tamil_reviewed=tamil_reviewed,
        error_codes=tuple(codes)), []


def _frozen_entry(entry):
    out = {"action": entry["action"], "params": dict(entry.get("params", {}))}
    if "label" in entry:
        label = entry["label"]
        out["label"] = {k: clean_text(v) for k, v in label.items()} if isinstance(label, dict) else {"en": clean_text(label)}
    return out


def build_kb(files, manifest=None, *, known_flows=None):
    """Validate parsed article files ([{"schema_version", "articles": [...]}, ...]) into a KnowledgeBase, or raise
    KBError listing every problem (duplicate ids, unknown related ids, oversize and so on)."""
    problems, articles = [], {}
    for index, data in enumerate(files):
        label = f"file {index}"
        if not isinstance(data, dict) or data.get("schema_version") != SCHEMA_VERSION or not isinstance(data.get("articles"), list):
            problems.append(f"{label}: needs schema_version {SCHEMA_VERSION} and an articles list")
            continue
        for raw in data["articles"]:
            article, found = validate_article(raw, known_flows=known_flows)
            problems.extend(found)
            if article is None:
                continue
            if article.id in articles:
                problems.append(f"{article.id}: duplicate id")
                continue
            articles[article.id] = article
    if len(articles) > MAX_ARTICLES:
        problems.append(f"too many articles ({len(articles)} > {MAX_ARTICLES})")
    for article in articles.values():
        for other in article.related:
            if other not in articles:
                problems.append(f"{article.id}: related article {other!r} does not exist")
    if problems:
        raise KBError(problems)
    version = str((manifest or {}).get("kb_version", "0"))
    return KnowledgeBase(version=version, articles=articles, manifest=dict(manifest or {}))


def _read_json(path):
    if path.stat().st_size > MAX_FILE_BYTES:
        raise KBError([f"{path.name}: file too large (limit {MAX_FILE_BYTES} bytes)"])
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (ValueError, UnicodeError) as error:
        raise KBError([f"{path.name}: not valid UTF-8 JSON ({error})"]) from None


def load_kb(directory=None, *, check_flows=True):
    """Load and validate the KB folder (default: help/kb). Raises KBError; never returns a half-valid KB."""
    folder = Path(directory) if directory is not None else KB_DIR
    if not folder.is_dir():
        raise KBError([f"knowledge base folder not found: {folder.name}"])
    manifest = {}
    manifest_path = folder / MANIFEST
    if manifest_path.is_file():
        manifest = _read_json(manifest_path)
        if not isinstance(manifest, dict):
            raise KBError([f"{MANIFEST}: must be an object"])
    files = [_read_json(path) for path in sorted(folder.glob("*.json")) if path.name not in (MANIFEST, TOURS_FILE)]
    flows = None
    if check_flows:
        from . import help_troubleshoot
        flows = set(help_troubleshoot.FLOW_IDS)
    kb = build_kb(files, manifest, known_flows=flows)
    tours_path = folder / TOURS_FILE
    if tours_path.is_file():
        from . import help_tours
        kb.tours = help_tours.build_tours(_read_json(tours_path), set(kb.articles))
    return kb
