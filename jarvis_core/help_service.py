"""The Help Center service behind /api/v1/help: one shared knowledge base and search index, plain-data answers.

Everything here is offline and read-only except the local feedback file. The Help AI (help_ai) is optional and only
rephrases; sources, articles and navigation actions are built here from the retrieved articles and the registry BEFORE
and independently of any model call.
"""
import hashlib
import json
import re
import threading
import time

from . import help_ai, help_brand, help_diagnostics, help_errors, help_kb, help_registry, help_search, help_troubleshoot, state

LANGS = ("en", "ta", "mixed")
MAX_QUERY = 300
MAX_NOTE = 500
MAX_FEEDBACK_LINES = 500
FEEDBACK_KINDS = ("helpful", "not_helpful", "incorrect")
CATEGORY_LABELS = {
    "getting-started": ("Getting started", "தொடங்குதல்"), "ai-models": ("AI and models", "AI மற்றும் மாடல்கள்"),
    "connecting": ("Connecting devices", "சாதனங்களை இணைத்தல்"), "remote-desktop": ("Remote desktop", "ரிமோட் டெஸ்க்டாப்"),
    "voice": ("Voice assistant", "குரல் உதவியாளர்"), "companion": ("Floating Companion", "மிதக்கும் துணை"),
    "productivity": ("Productivity", "உற்பத்தித்திறன்"), "privacy-security": ("Privacy and security", "தனியுரிமை மற்றும் பாதுகாப்பு"),
    "install-update": ("Installation and updates", "நிறுவல் மற்றும் புதுப்பிப்புகள்"),
    "troubleshooting": ("Troubleshooting", "சிக்கல் தீர்வு"),
}
MAX_ACTIONS = 4

_lock = threading.RLock()
_loaded = {"kb": None, "index": None}


class HelpUnavailable(RuntimeError):
    """The knowledge base could not be loaded."""


def _ready():
    with _lock:
        if _loaded["kb"] is None:
            try:
                kb = help_kb.load_kb()
            except (help_kb.KBError, OSError, ValueError) as error:
                raise HelpUnavailable("The Help knowledge base could not be loaded.") from error
            _loaded["kb"], _loaded["index"] = kb, help_search.SearchIndex(kb)
        return _loaded["kb"], _loaded["index"]


def use_kb(kb):
    """Replace the shared knowledge base (tests, or a reload)."""
    with _lock:
        if _loaded["index"] is not None:
            _loaded["index"].close()
        _loaded["kb"], _loaded["index"] = (kb, help_search.SearchIndex(kb)) if kb is not None else (None, None)


def _lang(value):
    return value if value in LANGS else "en"


def _label(entry, lang):
    label = entry.get("label")
    if isinstance(label, dict):
        return (label.get("ta") if lang != "en" and label.get("ta") else label.get("en")) or ""
    return label if isinstance(label, str) else ""


def verified_actions(articles, lang="en", platform="windows", limit=MAX_ACTIONS):
    """Navigation buttons for these retrieved articles: only entries the registry validates, resolved to a fixed
    descriptor. Nothing else (no model text, no question text) can add one."""
    seen, out = set(), []
    for article in articles:
        for entry in article.nav_actions:
            if help_registry.validate_action(entry) is not None:
                continue
            resolved = help_registry.resolve(entry)
            if resolved["platform"] != platform:
                continue
            key = (resolved["action"], tuple(sorted(entry.get("params", {}).items())))
            if key in seen:
                continue
            seen.add(key)
            out.append({"action": resolved["action"], "params": dict(entry.get("params", {})), "target": resolved["target"],
                        "label": _label(entry, lang) or help_registry.ACTIONS[resolved["action"]].label})
    return out[:limit]


def brand():
    return {"product": help_brand.PRODUCT_NAME, "formal": help_brand.FORMAL_NAME, "assistant": help_brand.ASSISTANT_NAME,
            "color": help_brand.PRIMARY_COLOR}


def categories(lang="en"):
    kb, _ = _ready()
    lang = _lang(lang)
    out = []
    for category in help_kb.CATEGORIES:
        en, ta = CATEGORY_LABELS.get(category, (category, category))
        out.append({"id": category, "label": ta if lang != "en" else en, "label_en": en, "label_ta": ta,
                    "count": len(kb.by_category(category))})
    return {"categories": out, "kb_version": kb.version, "counts": kb.counts()}


def _clip_context(context):
    """Only a registry feature id is kept from the screen context; anything else is dropped."""
    if isinstance(context, dict):
        for key in ("feature_id", "screen"):
            value = context.get(key)
            if isinstance(value, str) and help_registry.is_feature(value):
                return {"feature_id": value, "platform": "windows"}
    return {"platform": "windows"}


def list_articles(category=None, lang="en"):
    kb, index = _ready()
    pool = kb.by_category(category) if category in help_kb.CATEGORIES else list(kb.articles.values())
    out = []
    for article in pool:
        if article.platform == "android":
            continue
        out.append(index._hit(article, 0.0, ["category"], _lang(lang)).as_dict())
    return out


def search(query, lang="en", context=None, category=None, limit=8):
    _, index = _ready()
    query = help_errors.sanitize_text(query if isinstance(query, str) else "", MAX_QUERY)
    filters = {"category": category} if category in help_kb.CATEGORIES else {}
    with _lock:
        hits = index.search(query, lang=_lang(lang), context=_clip_context(context), filters=filters,
                            limit=max(1, min(int(limit), 20)))
    return [hit.as_dict() for hit in hits]


def for_context(context, lang="en", limit=5):
    _, index = _ready()
    with _lock:
        return [h.as_dict() for h in index.for_context(_clip_context(context), lang=_lang(lang), limit=limit)]


def article(article_id, lang="en"):
    kb, index = _ready()
    found = kb.get(article_id) if isinstance(article_id, str) else None
    if found is None:
        return None
    view = found.render(_lang(lang))
    view["title_en"] = found.title.get("en", "")
    view["nav_actions"] = verified_actions([found], _lang(lang))
    with _lock:
        view["related"] = [h.as_dict() for h in index.related(found.id, lang=_lang(lang), limit=5)]
    return view


def faq(lang="en", category=None):
    """Question and short answer per article, in the chosen language (English where there is no Tamil)."""
    kb, _ = _ready()
    lang = _lang(lang)
    out = []
    for item in (kb.by_category(category) if category in help_kb.CATEGORIES else kb.articles.values()):
        if item.platform == "android":
            continue
        view = item.render(lang)
        question = (item.related_questions[0] if item.related_questions and view["language_shown"] == "en" else view["title"])
        out.append({"id": item.id, "category": item.category, "question": question, "answer": view["summary"],
                    "language_shown": view["language_shown"], "tamil_fallback": view["tamil_fallback"],
                    "tamil_reviewed": item.tamil_reviewed and item.has_tamil, "experimental": item.experimental})
    return out


def flows():
    return [{"id": f.id, "title": f.title, "article_id": f.article_id} for f in help_troubleshoot.FLOWS.values()]


def run_flow(flow_id, snapshot=None):
    """Run a troubleshooting flow on the snapshot the user previewed (normalised again: only allow-listed fields)."""
    if flow_id not in help_troubleshoot.FLOWS:
        raise ValueError("Unknown troubleshooting guide.")
    return help_troubleshoot.run_flow(flow_id, help_diagnostics.normalize_snapshot(snapshot or {}))


def diagnostics_preview(sources=None, extra=None):
    """What a read-only check would use: the allow-listed snapshot, as readable rows. Nothing is stored or sent."""
    snapshot = help_diagnostics.build_snapshot(sources, extra)
    rows = []
    for key in help_diagnostics.SNAPSHOT_FIELDS:
        if key == "snapshot_version" or key not in snapshot or snapshot[key] in (None, {}, []):
            continue
        value = snapshot[key]
        rows.append({"field": key, "value": json.dumps(value, ensure_ascii=False) if isinstance(value, (dict, list)) else str(value)})
    return {"snapshot": snapshot, "rows": rows, "sources_failed": snapshot.get("sources_failed", []),
            "note": "Nothing leaves this PC. These values are only used to run the checks you choose."}


def tours(lang="en"):
    kb, _ = _ready()
    return [{"id": t.id, "title": r["title"], "summary": r["summary"], "steps": len(t.steps), "language_shown": r["language_shown"],
             "tamil_fallback": r["tamil_fallback"], "tamil_reviewed": r["tamil_reviewed"], "notice": r.get("notice")}
            for t, r in ((t, t.render(_lang(lang))) for t in kb.tours.values())]


def tour(tour_id, lang="en"):
    kb, _ = _ready()
    found = kb.tours.get(tour_id) if isinstance(tour_id, str) else None
    return found.render(_lang(lang)) if found else None


def quick_check(snapshot=None):
    """Run every troubleshooting flow on the (re-normalised) snapshot the user previewed and report only the problems found.
    Pure: no new reads, nothing stored."""
    snap = help_diagnostics.normalize_snapshot(snapshot or {})
    findings, inconclusive = [], 0
    for flow_id in help_troubleshoot.FLOWS:
        result = help_troubleshoot.run_flow(flow_id, snap)
        if result["outcome"] == "inconclusive":
            inconclusive += 1
        if result["outcome"] != "problem_found":
            continue
        step = next((s for s in result["steps"] if s["id"] == result["primary"]), result["steps"][0])
        findings.append({"flow_id": flow_id, "title": result["title"], "question": step["question"],
                         "explanation": step["explanation"], "article_id": result["article_id"],
                         "next_actions": result["next_actions"]})
    return {"findings": findings, "checked": len(help_troubleshoot.FLOWS), "inconclusive": inconclusive}


# --- support report ----------------------------------------------------------------------------------------------------
REPORT_VERSION = 1
MAX_ERROR_CODES = 10
MAX_REPORT_FILES = 20
_previews = {}  # digest -> previewed report text (the last few, in memory only)
MAX_PREVIEWS = 4
_CODE = re.compile(r"^[A-Z0-9_]{2,40}$")
_DAY = re.compile(r"^\d{4}-\d{2}-\d{2}$")
NOT_INCLUDED = ("conversations, memory, API keys, tokens, PINs, file names and contents, folder paths, user names, "
                "IP addresses, Wi-Fi names, device names")


def _default_errors():
    """Recent error codes from existing local records: failed model downloads (code and day only, never the message)."""
    from . import model_downloads

    out = []
    for record in model_downloads.history(MAX_ERROR_CODES * 3):
        if record.get("outcome") == "failed":
            out.append({"code": "MODEL_DOWNLOAD_FAILED", "when": str(record.get("time", ""))[:10]})
    return out


def _clean_errors(found):
    out = []
    for item in found if isinstance(found, list) else []:
        code, when = (item.get("code"), item.get("when")) if isinstance(item, dict) else (None, None)
        if isinstance(code, str) and _CODE.match(code):
            out.append({"code": code, "when": when if isinstance(when, str) and _DAY.match(when) else "unknown"})
    return out[-MAX_ERROR_CODES:]


def support_report(sources=None, extra=None, errors=None):
    """The support report as plain text for the user to read first. Only allow-listed diagnostic fields (the same snapshot
    as the read-only check) and sanitised error CODES (shape-checked, no messages). `digest` identifies the content so a save
    can only write what was previewed. Nothing is stored or sent here."""
    kb, _ = _ready()
    preview = diagnostics_preview(sources, extra)
    rows = [r for r in preview["rows"] if r["field"] != "last_error"]
    try:
        codes = _clean_errors((errors or _default_errors)())
    except Exception:  # noqa: BLE001 - a broken record must not break the report
        codes = []
    lines = [f"{help_brand.FORMAL_NAME} support report (version {REPORT_VERSION})", f"Knowledge base: {kb.version}", "",
             "== PC status (allow-listed fields) =="]
    lines += [f"{r['field']}: {r['value']}" for r in rows] or ["(nothing could be read)"]
    lines += ["", "== Recent error codes =="]
    lines += [f"{c['when']}  {c['code']}" for c in codes] or ["(none)"]
    lines += ["", "== Not included ==", NOT_INCLUDED + ".", "",
              "This file was made on your PC. Nothing was sent anywhere. You choose whether to attach it to a support request."]
    body = "\n".join(lines) + "\n"
    digest = hashlib.sha256(body.encode("utf-8")).hexdigest()[:16]
    with _lock:  # remembered so a save writes exactly what the user read, even if a live value (free memory) moved since
        _previews[digest] = body
        while len(_previews) > MAX_PREVIEWS:
            _previews.pop(next(iter(_previews)))
    return {"text": body, "digest": digest, "rows": rows, "error_codes": codes, "sources_failed": preview["sources_failed"]}


def _report_dir():
    return state.ROOT / "support_reports"


class ReportChanged(RuntimeError):
    """The PC status changed since the preview; the user must review the new report."""


def save_support_report(digest):
    """Write the report the user previewed (the exact text, found by its digest) to a local file. Refused when there is no
    such preview, so nothing the user has not seen can be saved."""
    with _lock:
        text = _previews.get(digest) if isinstance(digest, str) else None
    if text is None:
        raise ReportChanged("The report changed since you looked at it. Review it again before saving.")
    folder = _report_dir()
    name = time.strftime("iris-support-report-%Y%m%d-%H%M%S.txt", time.localtime())
    header = f"Generated: {time.strftime('%Y-%m-%d %H:%M:%S', time.localtime())}\n\n"
    with _lock:
        folder.mkdir(parents=True, exist_ok=True)
        state.atomic_write(folder / name, header + text)
        old = sorted(folder.glob("iris-support-report-*.txt"))[:-MAX_REPORT_FILES]
        for path in old:
            path.unlink(missing_ok=True)
    return {"file": name, "folder": str(folder), "digest": digest}


def _feedback_path():
    return state.ROOT / "help_feedback.jsonl"


def save_feedback(kind, article_id=None, note="", lang="en"):
    """Keep a rating or an incorrect-help report in a local file (never sent anywhere). Returns the saved entry."""
    if kind not in FEEDBACK_KINDS:
        raise ValueError("Choose helpful, not helpful or incorrect.")
    kb, _ = _ready()
    if article_id is not None and (not isinstance(article_id, str) or kb.get(article_id) is None):
        raise ValueError("Unknown help article.")
    entry = {"at": time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime()), "kind": kind, "article_id": article_id,
             "kb_version": kb.version, "lang": _lang(lang),
             "note": help_errors.sanitize_text(note if isinstance(note, str) else "", MAX_NOTE)}
    path = _feedback_path()
    with _lock:
        lines = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
        lines.append(json.dumps(entry, ensure_ascii=False))
        state.atomic_write(path, "\n".join(lines[-MAX_FEEDBACK_LINES:]) + "\n")
    return entry


def feedback_count():
    path = _feedback_path()
    return len(path.read_text(encoding="utf-8").splitlines()) if path.exists() else 0


def ask(question, lang="en", context=None, rewrite=False, rewriter=None):
    """Answer from the knowledge base. `articles`, `sources` and `actions` come from retrieval and the registry; the
    optional model text (`answer`) is extra and can never change them. mode is "model" only when a validated rewrite
    was produced, otherwise "offline" (articles shown unmodified)."""
    kb, index = _ready()
    lang = _lang(lang)
    clean = help_ai.clean_question(question)
    with _lock:
        hits = index.search(clean, lang=lang, context=_clip_context(context), limit=3) if clean else []
    found = [kb.articles[h.id] for h in hits]
    views = [a.render(lang) for a in found]
    out = {"mode": "offline", "answer": None, "articles": [dict(v, title_en=a.title.get("en", "")) for v, a in zip(views, found)],
           "sources": [{"id": a.id, "title": v["title"]} for a, v in zip(found, views)],
           "actions": verified_actions(found, lang), "matched": bool(found)}
    if rewrite is True and found:
        text = help_ai.rewrite(clean, views, rewriter)
        if text:
            out["mode"], out["answer"] = "model", text
    return out
