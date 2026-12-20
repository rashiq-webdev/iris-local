"""Scoped memory and context building (Intelligence 2.0, M5), behind the setting `memory_v2` (default off).

Three scopes, one table (`memory_items` in jarvis.sqlite3, schema version 3, see storage.MIGRATIONS):
  user      preferences and facts about the owner                      (key "")
  project   notes about one project, keyed by its root folder          (key = normalised absolute path)
  app       notes about one application, keyed by its process name     (key = lower-case name, e.g. "chrome.exe")
Every record has: source (user | assistant | import | settings), created and updated time, scope, importance 0..1 and a
`sensitive` flag. Nothing is learned from the screen or from other apps; records are written only through add() (the
owner, the memory tools or the routes). Things that look like passwords, keys or card numbers are refused (the same check
as memory.save_note).

Retrieval (retrieve_for_context) searches ONLY the user scope plus the current project's and the current app's records,
ranks them with the offline BM25 retriever (agent/retrieval.py) and returns only records that share terms with the
query. It never returns "the store". Deleting a record removes the row, so the next retrieval cannot find it.

Who may see a record in a prompt (context_policy), reading the existing rules and not weakening them:
  * strict local mode (`local_only_mode`) or a cloud brain without the owner's "send everything" consent
    (runtime.cloud_for_all): NOTHING from this store goes to a cloud brain (same as the memory tools, which are not
    cloud-safe). With that consent: only records created since the consent time, exactly like runtime.consented_context.
  * the local brain sees everything, except that sensitive records are withheld while Privacy Mode is on (or its state
    can't be read). The same withholding applies to a cloud brain that the consent allows.
All writes, edits, deletes and exports are audited (ids and sizes, never the text).
"""
from contextlib import closing
from datetime import datetime, timezone
import json
import os
import re
import threading

from . import app_notes, memory, state, storage
from .agent import context as context_builder
from .agent import retrieval

SCOPES = ("user", "project", "app")
SOURCES = ("user", "assistant", "import", "settings")
TEXT_MAX = 1000
TAGS_MAX = 8
TOTAL_MAX = 2000
DEFAULT_BUDGET = 1500
_lock = threading.RLock()


def enabled(settings=None):
    return bool((settings if settings is not None else state.load_settings()).get("memory_v2"))


def _now():
    return datetime.now(state.IST).isoformat(timespec="seconds")


# ------------------------------------------------------------------------------------------------ keys and records

def normalize_key(scope, key):
    """The stored key for a scope: "" for user, the normalised absolute path for a project, the process name for an app."""
    if scope not in SCOPES:
        raise ValueError("scope must be one of: " + ", ".join(SCOPES))
    if scope == "user":
        return ""
    if scope == "app":
        return app_notes.normalize_app(key)
    key = str(key or "").strip()
    if not key:
        raise ValueError("A project note needs the project's folder.")
    return os.path.normcase(os.path.abspath(key)).rstrip("\\/") or os.path.normcase(os.path.abspath(key))


def _view(row):
    return {"id": row["id"], "scope": row["scope"], "scope_key": row["scope_key"], "text": row["text"],
            "source": row["source"], "created": row["created"], "updated": row["updated"],
            "importance": row["importance"], "sensitive": bool(row["sensitive"]), "tags": json.loads(row["tags"] or "[]")}


def _clean_text(text):
    text = re.sub(r"[\x00-\x08\x0b-\x1f\x7f]", " ", str(text or ""))
    text = " ".join(text.split())
    if not text or len(text) > TEXT_MAX:
        raise ValueError(f"A memory is 1 to {TEXT_MAX} characters")
    if memory.looks_secret(text):
        raise ValueError("That looks like a password, key or card number; memory doesn't keep those")
    return text


def _clean_tags(tags):
    out = []
    for tag in tags or ():
        tag = re.sub(r"[^\w .-]", "", str(tag)).strip().casefold()[:30]
        if tag and tag not in out:
            out.append(tag)
    return out[:TAGS_MAX]


def _importance(value):
    try:
        number = float(value)
    except (TypeError, ValueError):
        raise ValueError("importance must be a number from 0 to 1") from None
    if not 0.0 <= number <= 1.0:
        raise ValueError("importance must be a number from 0 to 1")
    return number


def _writable():
    if (state.ROOT / "memory-disabled").exists() or state.paused():
        raise ValueError("Saving to memory is turned off")


def _audit(action, **details):
    state.audit("memory_v2", action, details)


# ------------------------------------------------------------------------------------------------ the API

def add(text, scope="user", key="", *, source="user", sensitive=False, importance=0.5, tags=()):
    """Save one memory. An identical text in the same scope and key is not stored twice (its time is refreshed)."""
    if source not in SOURCES:
        raise ValueError("source must be one of: " + ", ".join(SOURCES))
    text, key, importance, tags = _clean_text(text), normalize_key(scope, key), _importance(importance), _clean_tags(tags)
    _writable()
    with _lock, closing(storage.connect()) as connection:
        connection.execute("BEGIN IMMEDIATE")
        try:
            same = connection.execute("SELECT id FROM memory_items WHERE scope = ? AND scope_key = ? AND text = ?",
                                      (scope, key, text)).fetchone()
            if same:
                connection.execute("UPDATE memory_items SET updated = ? WHERE id = ?", (_now(), same["id"]))
                item_id, duplicate = same["id"], True
            else:
                if connection.execute("SELECT COUNT(*) FROM memory_items").fetchone()[0] >= TOTAL_MAX:
                    raise ValueError(f"There are already {TOTAL_MAX} memories. Delete some first.")
                now = _now()
                item_id = connection.execute(
                    "INSERT INTO memory_items (scope, scope_key, text, source, created, updated, importance, sensitive, "
                    "tags) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (scope, key, text, source, now, now, importance, int(bool(sensitive)), json.dumps(tags))).lastrowid
                duplicate = False
            connection.execute("COMMIT")
        except BaseException:
            connection.execute("ROLLBACK")
            raise
    _audit("add", id=item_id, scope=scope, source=source, chars=len(text), sensitive=bool(sensitive), duplicate=duplicate)
    return {**get(item_id), "duplicate": duplicate}


def get(item_id):
    with closing(storage.connect()) as connection:
        row = connection.execute("SELECT * FROM memory_items WHERE id = ?", (int(item_id),)).fetchone()
    return _view(row) if row else None


def list_items(scope=None, key=None, *, include_sensitive=True, limit=100, offset=0):
    """Records, newest first, a page of at most 500 (limit=None: all of them). `key` narrows a project or app scope
    (normalised the same way as when saved)."""
    query, args = "SELECT * FROM memory_items WHERE 1 = 1", []
    if scope is not None:
        if scope not in SCOPES:
            raise ValueError("scope must be one of: " + ", ".join(SCOPES))
        query += " AND scope = ?"
        args.append(scope)
        if key is not None and scope != "user":
            query += " AND scope_key = ?"
            args.append(normalize_key(scope, key))
    if not include_sensitive:
        query += " AND sensitive = 0"
    # limit=None: every record (export, search and retrieval must never silently stop at a page size)
    paging = ("", []) if limit is None else (" LIMIT ? OFFSET ?", [max(1, min(int(limit), 500)), max(0, int(offset))])
    if limit is None and offset:
        paging = (" LIMIT -1 OFFSET ?", [max(0, int(offset))])
    with closing(storage.connect()) as connection:
        rows = connection.execute(query + " ORDER BY id DESC" + paging[0], args + paging[1]).fetchall()
    return [_view(row) for row in rows]


def _documents(items):
    return [retrieval.Document(id=item["id"], text=item["text"] + " " + " ".join(item["tags"]), created=item["created"],
                               importance=item["importance"], meta=item) for item in items]


def search(query, scope=None, key=None, *, limit=10, now=None, embed_fn=None):
    """For the inspection screen: records that match the words, within the given scope (all scopes when none)."""
    query = str(query or "").strip()
    if not query:
        raise ValueError("Say what to look for")
    found = retrieval.retrieve(query, _documents(list_items(scope, key, limit=None)), limit=max(1, min(int(limit), 50)),
                               now=now, embed_fn=embed_fn)
    return [{**document.meta, "score": score} for document, score in found]


def update(item_id, *, text=None, sensitive=None, importance=None, tags=None):
    """Change a record (its source and creation time stay; `updated` moves). Returns the new record, or None."""
    current = get(item_id)
    if current is None:
        return None
    changes, sets = {}, []
    if text is not None:
        changes["text"] = _clean_text(text)
    if sensitive is not None:
        changes["sensitive"] = int(bool(sensitive))
    if importance is not None:
        changes["importance"] = _importance(importance)
    if tags is not None:
        changes["tags"] = json.dumps(_clean_tags(tags))
    if not changes:
        return current
    _writable()
    with _lock, closing(storage.connect()) as connection:
        connection.execute("UPDATE memory_items SET " + ", ".join(f"{name} = ?" for name in changes) + ", updated = ? "
                           "WHERE id = ?", [*changes.values(), _now(), current["id"]])
    _audit("update", id=current["id"], scope=current["scope"], fields=sorted(changes))
    return get(current["id"])


def delete(item_id):
    """Remove one record for good (works while paused, and with the feature off). Returns whether it existed."""
    with _lock, closing(storage.connect()) as connection:
        connection.execute("PRAGMA secure_delete = ON")        # freed pages are overwritten
        row = connection.execute("SELECT scope FROM memory_items WHERE id = ?", (int(item_id),)).fetchone()
        removed = connection.execute("DELETE FROM memory_items WHERE id = ?", (int(item_id),)).rowcount
        try:
            connection.execute("PRAGMA wal_checkpoint(TRUNCATE)")  # and not left readable in the write-ahead log
        except Exception:  # noqa: BLE001 - another process holds the log; the page overwrite above still applies
            pass
    _audit("delete", id=int(item_id), scope=row["scope"] if row else "", found=bool(removed))
    return bool(removed)


def export(scope=None, key=None):
    """Everything in a scope as one JSON-able document (the owner's copy of their data)."""
    items = list_items(scope, key, limit=None)
    _audit("export", scope=scope or "all", count=len(items))
    return {"format": "iris-memory-v2", "exported": _now(), "scope": scope or "all", "count": len(items), "items": items}


# ------------------------------------------------------------------------------------------------ who may see what

def _privacy_on():
    from . import privacy_mode

    try:
        return bool(privacy_mode._journal().get("on"))  # noqa: SLF001
    except Exception:  # noqa: BLE001 - an unreadable journal is treated as "on": sensitive records stay out
        return True


def context_policy(for_cloud, settings=None):
    """{"allowed": bool, "since": ISO time or None, "include_sensitive": bool, "why": str} for one brain. See the module
    docstring. This reuses runtime.cloud_for_all (strict local mode, provider ready, consent) and never widens it."""
    from . import runtime, strict_local

    settings = settings if settings is not None else state.load_settings()
    privacy = _privacy_on()
    if not for_cloud:
        return {"allowed": True, "since": None, "include_sensitive": not privacy,
                "why": "local brain" + ("; privacy mode withholds sensitive records" if privacy else "")}
    if strict_local.enabled(settings):
        return {"allowed": False, "since": None, "include_sensitive": False, "why": "strict local mode"}
    if not runtime.cloud_for_all(settings):
        return {"allowed": False, "since": None, "include_sensitive": False,
                "why": "no consent to send everything to the cloud brain"}
    since = (settings.get("cloud_consent") or {}).get("since") or "9999"
    return {"allowed": True, "since": since, "include_sensitive": not privacy,
            "why": "cloud consent (records created since the consent)"}


def retrieve_for_context(query, *, project=None, app=None, policy=None, limit=6, now=None, embed_fn=None):
    """Records relevant to `query` in the user scope, the current `project` folder and the current `app`, as
    {"user": [...], "project": [...], "app": [...]}. Nothing outside those three, nothing that shares no terms with the
    query, nothing the policy withholds."""
    empty = {"user": [], "project": [], "app": []}
    policy = policy if policy is not None else context_policy(False)
    if not policy["allowed"] or not str(query or "").strip():
        return empty
    pool = list_items("user", limit=None)
    if project:
        pool += list_items("project", project, limit=None)
    if app:
        pool += list_items("app", app, limit=None)
    pool = [item for item in pool if (policy["include_sensitive"] or not item["sensitive"])
            and (not policy["since"] or item["created"] > policy["since"])]
    out = {"user": [], "project": [], "app": []}
    for document, score in retrieval.retrieve(query, _documents(pool), limit=limit, now=now, embed_fn=embed_fn):
        out[document.meta["scope"]].append({**document.meta, "score": score})
    return out


# ------------------------------------------------------------------------------------------------ assistant hook

def build_request_context(prompt, turns, *, for_cloud=False, settings=None, project=None, app=None, budget=None,
                          checkpoint=None, plan=None, summarize_fn=None, embed_fn=None, summary=None):
    """The context text the assistant puts in front of `prompt` when memory_v2 is on (ends with "Now the user says:")."""
    settings = settings if settings is not None else state.load_settings()
    policy = context_policy(for_cloud, settings)
    found = retrieve_for_context(prompt, project=project, app=app, policy=policy, embed_fn=embed_fn)
    budget = budget or int(settings.get("memory_v2_budget") or DEFAULT_BUDGET)
    result = context_builder.build_context(
        prompt, budget_tokens=budget, turns=turns, memories=found["user"], project_memory=found["project"],
        app_memory=found["app"], checkpoint=checkpoint, plan=plan, summarize_fn=summarize_fn, embed_fn=embed_fn,
        summary=None if for_cloud else summary, include_request=False, allow_sensitive=policy["include_sensitive"])
    return result


SUMMARY_KEY = "memory_v2_summary"
WINDOW_KEEP = 10          # turns kept as they were said; older ones are folded into the rolling summary
SUMMARY_TOKENS = 400


def _meta_get(key):
    with closing(storage.connect()) as connection:
        row = connection.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
    return row["value"] if row else None


def _meta_set(key, value):
    with closing(storage.connect()) as connection:
        if value is None:
            connection.execute("DELETE FROM meta WHERE key = ?", (key,))
        else:
            connection.execute("INSERT INTO meta (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = "
                               "excluded.value", (key, value))


def clear_rolling_summary():
    """Forget the persisted rolling summary of the conversation (it is also dropped when the conversation goes idle)."""
    _meta_set(SUMMARY_KEY, None)


def rolling_state():
    """(Summary or None, time of the newest folded turn): the conversation's summary kept between requests."""
    from .agent import summarize

    try:
        data = json.loads(_meta_get(SUMMARY_KEY) or "")
        return summarize.Summary.from_dict(data["summary"]), str(data.get("upto", ""))
    except (ValueError, KeyError, TypeError):
        return None, ""


def fold_window(window, summarize_fn=None):
    """Keep the conversation continuous past the short-term store (12 turns, 30 minutes): turns beyond the newest
    WINDOW_KEEP are rolled into a persisted summary before the store drops them. Returns (summary or None, the turns not
    folded yet, oldest first). An idle conversation (empty window) starts again from nothing."""
    from .agent import summarize

    if not window:
        clear_rolling_summary()
        return None, []
    summary, upto = rolling_state()
    pending = [turn for turn in window if str(turn.get("time", "")) > upto]
    if len(pending) > WINDOW_KEEP:
        fold, pending = pending[:len(pending) - WINDOW_KEEP], pending[len(pending) - WINDOW_KEEP:]
        summary = summarize.roll(summary, fold, max_tokens=SUMMARY_TOKENS, summarize_fn=summarize_fn)
        _meta_set(SUMMARY_KEY, json.dumps({"summary": summary.to_dict(), "upto": str(fold[-1].get("time", ""))}))
    return (summary if summary and summary.text else None), pending


def _foreground_app():
    """The process name of the window in front (local, read-only), or "" when there is none or it can't be read."""
    try:
        from . import tools_desktop

        return str(tools_desktop.active_window().get("process", "") or "")
    except Exception:  # noqa: BLE001 - no foreground window, or not Windows
        return ""


def assistant_context(prompt, settings, *, deep=False, project=None, app=None, summarize_fn=None):
    """(context, cloud_context) for assistant._run_request with memory_v2 on. Same brain rules as the classic path:
    `context` for the local brain, `cloud_context` only from exchanges the cloud brain handled itself, and under the
    owner's "send everything" consent only what was said since the consent.

    The current project is `project`, else the setting `memory_v2_project` (a folder the owner chose); the current app is
    `app`, else the window in front. Both only select which scoped records the query may match. The persisted rolling
    summary mixes local and cloud turns, so it is used for the local brain only, never in a cloud build."""
    from . import conversation, runtime

    project = project or str(settings.get("memory_v2_project") or "") or None
    app = app or _foreground_app() or None
    window = conversation.recent()
    summary, turns = fold_window(window, summarize_fn)
    context = build_request_context(prompt, turns, summary=summary, settings=settings, project=project, app=app,
                                    summarize_fn=summarize_fn).text
    turns = window
    cloud_turns = [turn for turn in turns if turn.get("brain") == "cloud"]
    cloud = build_request_context(prompt, cloud_turns, for_cloud=True, settings=settings, project=project, app=app).text
    if not deep and runtime.cloud_for_all(settings):
        since = (settings.get("cloud_consent") or {}).get("since") or "9999"
        context = build_request_context(prompt, [t for t in turns if str(t.get("time", "")) > since], for_cloud=True,
                                        settings=settings, project=project, app=app).text
    return context, cloud
