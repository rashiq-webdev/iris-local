"""Local memory: notes the user asks Jarvis to keep, and search over folders the user chooses (Jarvis 2.0 7.3).

Everything stays in %LOCALAPPDATA%\\OpenJarvisLocal\\memory.sqlite3 on this PC:

    iris-settings memory status | list | search <words> | forget <id> | forget-all
    iris-settings memory add-folder <path> | remove-folder <path> | reindex
    iris-settings memory embed-model <ollama model or "off">

Search is keyword search (SQLite FTS5, BM25) and, when the user has chosen a local embedding model served by Jarvis's
own Ollama, also meaning-based search; the two rankings are merged. Without an embedding model it is keyword only.
Nothing here ever goes to a cloud service (the memory tools are not cloud-safe, so requests using them stay local).

Rules:
- Notes are saved only by the memory_save tool or this command line. After a request has read untrusted content,
  saving asks first (taint.py), so a web page can't plant "facts". Things that look like credentials are refused.
- Folders are added only from this command line (no Jarvis tool can add one). Indexing only reads; it skips hidden,
  system and dependency folders, links/junctions, big files and Jarvis's own data. Document text found by search is
  untrusted content (someone else may have written it).
- Deleting really deletes: secure_delete overwrites freed pages, the journal isn't kept (no WAL copy), and
  forget-all removes the database file itself.
"""
from array import array
from contextlib import closing
from datetime import datetime
import math
import os
from pathlib import Path
import re
import sqlite3
import stat
import threading

from . import state
from .branding import ASSISTANT_NAME

TEXT_TYPES = {".txt", ".md", ".markdown", ".rst", ".csv", ".log", ".json", ".yaml", ".yml", ".toml", ".ini", ".cfg",
              ".html", ".htm", ".xml", ".py", ".js", ".ts", ".tsx", ".jsx", ".java", ".kt", ".go", ".rs", ".c", ".h",
              ".cpp", ".cs", ".rb", ".php", ".sql", ".sh", ".ps1", ".bat"}
DOC_TYPES = {".pdf", ".docx"}
SKIP_DIRS = {".git", ".hg", ".svn", "node_modules", "venv", ".venv", "__pycache__", ".idea", ".vscode", "dist",
             "build", ".next", ".gradle", "target", "$recycle.bin", "appdata"}
MAX_FILE = 2 * 1024 * 1024
MAX_FILES = 5000
CHUNK = 900
OVERLAP = 120
NOTE_MAX = 2000
SECRET_WORDS = re.compile(r"\b(password|passphrase|passcode|\bpin\b|secret|credential|token|private key|api key|"
                          r"otp|cvv)\b", re.I)
SECRET_VALUES = re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----|\b(?:sk-[\w-]{16,}|gh[pousr]_\w{20,}|AKIA[A-Z0-9]{16}|"
                           r"AIza[\w-]{30,}|xox[abpr]-[\w-]{10,})\b|\b\d{13,19}\b", re.I)
SCHEMA = """
CREATE TABLE IF NOT EXISTS notes (id INTEGER PRIMARY KEY, text TEXT NOT NULL, created TEXT NOT NULL,
                                  source TEXT NOT NULL, embedding BLOB, model TEXT);
CREATE VIRTUAL TABLE IF NOT EXISTS notes_fts USING fts5(text, tokenize='unicode61 remove_diacritics 2');
CREATE TABLE IF NOT EXISTS folders (id INTEGER PRIMARY KEY, path TEXT NOT NULL UNIQUE, added TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS files (id INTEGER PRIMARY KEY, folder_id INTEGER NOT NULL, path TEXT NOT NULL UNIQUE,
                                  mtime REAL NOT NULL, size INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS chunks (id INTEGER PRIMARY KEY, file_id INTEGER NOT NULL, ord INTEGER NOT NULL,
                                   text TEXT NOT NULL, embedding BLOB, model TEXT);
CREATE INDEX IF NOT EXISTS chunks_file ON chunks (file_id);
CREATE VIRTUAL TABLE IF NOT EXISTS chunks_fts USING fts5(text, tokenize='unicode61 remove_diacritics 2');
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
"""
_lock = threading.RLock()


def path():
    return state.ROOT / "memory.sqlite3"


def connect():
    state.ROOT.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path(), timeout=10)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA secure_delete = ON")       # freed pages are overwritten, not left readable
    connection.execute("PRAGMA journal_mode = DELETE")    # no WAL file keeping old copies of deleted text
    connection.executescript(SCHEMA)
    return connection


def _now():
    return datetime.now(state.IST).isoformat(timespec="seconds")


def _get_meta(connection, key, default=""):
    row = connection.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
    return row["value"] if row else default


def embed_model():
    with _lock, closing(connect()) as connection:
        return _get_meta(connection, "embed_model")


def set_embed_model(model):
    """The user's choice of local embedding model ("" = keyword search only). Embeddings from another model are
    dropped, since their vectors can't be compared."""
    model = "" if model in ("", "off", "none") else model.strip()
    if model and not re.fullmatch(r"[\w.\-:/]{1,80}", model):
        raise ValueError("That doesn't look like an Ollama model name")
    if model:
        embed(["test"], model)  # fails clearly if the model isn't available locally
    with _lock, closing(connect()) as connection, connection:
        connection.execute("INSERT INTO meta VALUES ('embed_model', ?) ON CONFLICT(key) DO UPDATE SET value = "
                           "excluded.value", (model,))
        connection.execute("UPDATE notes SET embedding = NULL, model = NULL WHERE model IS NOT ? ", (model or None,))
        connection.execute("UPDATE chunks SET embedding = NULL, model = NULL WHERE model IS NOT ?", (model or None,))
    state.audit("memory", "embed_model", {"model": model or "off"})
    return model


# ---------- embeddings (optional, local Ollama only) ----------

def embed(texts, model):
    """Vectors from Jarvis's own Ollama (never a cloud service)."""
    import httpx

    from .runtime import ENDPOINT

    with httpx.Client(base_url=ENDPOINT, timeout=httpx.Timeout(60, connect=3), trust_env=False) as client:
        response = client.post("/api/embed", json={"model": model, "input": list(texts)})
        response.raise_for_status()
        vectors = response.json().get("embeddings") or []
    if len(vectors) != len(texts):
        raise RuntimeError("the embedding model returned the wrong number of vectors")
    return vectors


def _pack(vector):
    norm = math.sqrt(sum(value * value for value in vector)) or 1.0
    return array("f", (value / norm for value in vector)).tobytes()


def _unpack(blob):
    values = array("f")
    values.frombytes(blob)
    return values


def _embed_missing(connection, model, limit=64):
    """Fill in vectors for notes and chunks that don't have one (in batches; called by indexing and the loop)."""
    for table in ("notes", "chunks"):
        rows = connection.execute(f"SELECT id, text FROM {table} WHERE embedding IS NULL LIMIT ?", (limit,)).fetchall()
        if not rows:
            continue
        vectors = embed([row["text"] for row in rows], model)
        with connection:
            connection.executemany(f"UPDATE {table} SET embedding = ?, model = ? WHERE id = ?",
                                   [(_pack(vector), model, row["id"]) for row, vector in zip(rows, vectors)])


# ---------- notes ----------

def looks_secret(text):
    return bool(SECRET_WORDS.search(text) or SECRET_VALUES.search(text))


def save_note(text, source="user"):
    text = re.sub(r"[\x00-\x08\x0b-\x1f\x7f]", " ", str(text or "")).strip()
    if not text or len(text) > NOTE_MAX:
        raise ValueError(f"A note is 1 to {NOTE_MAX} characters")
    if looks_secret(text):
        raise ValueError(f"That looks like a password, key or card number; {ASSISTANT_NAME} doesn't keep those in memory")
    if (state.ROOT / "memory-disabled").exists() or state.paused():
        raise ValueError("Saving to memory is turned off")
    with _lock, closing(connect()) as connection:
        with connection:
            cursor = connection.execute("INSERT INTO notes (text, created, source) VALUES (?, ?, ?)",
                                        (text, _now(), source))
            note_id = cursor.lastrowid
            connection.execute("INSERT INTO notes_fts (rowid, text) VALUES (?, ?)", (note_id, text))
        model = _get_meta(connection, "embed_model")
        if model:
            try:
                _embed_missing(connection, model)
            except Exception:  # noqa: BLE001 - keyword search still finds it; the loop fills the vector in later
                pass
    state.audit("memory", "note_saved", {"id": note_id, "source": source, "chars": len(text)})
    return {"saved": note_id}


def notes(limit=200):
    with _lock, closing(connect()) as connection:
        rows = connection.execute("SELECT id, text, created FROM notes ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    return [dict(row) for row in rows]


def note(note_id):
    with _lock, closing(connect()) as connection:
        row = connection.execute("SELECT id, text, created FROM notes WHERE id = ?", (int(note_id),)).fetchone()
    return dict(row) if row else None


def forget_note(note_id):
    with _lock, closing(connect()) as connection, connection:
        removed = connection.execute("DELETE FROM notes WHERE id = ?", (int(note_id),)).rowcount
        connection.execute("DELETE FROM notes_fts WHERE rowid = ?", (int(note_id),))
    state.audit("memory", "note_forgotten", {"id": int(note_id), "found": bool(removed)})
    return {"forgotten": bool(removed), "id": int(note_id)}


def forget_all():
    """Delete every note and the whole document index: the database file itself is removed."""
    with _lock:
        for suffix in ("", "-journal", "-wal", "-shm"):
            Path(str(path()) + suffix).unlink(missing_ok=True)
    state.audit("memory", "forget_all", {})
    return {"forgotten": "everything"}


# ---------- folders and indexing ----------

def _blocked():
    from .tools_files import protected_dirs

    blocked = [state.ROOT, *protected_dirs(), Path(os.environ.get("SYSTEMROOT", r"C:\Windows")),
               Path(os.environ.get("PROGRAMFILES", r"C:\Program Files"))]
    return [Path(os.path.abspath(folder)) for folder in blocked]


def _protected(target, blocked=None):
    target = Path(os.path.abspath(target))
    return any(target == folder or folder in target.parents for folder in (blocked or _blocked()))


def add_folder(folder):
    target = Path(os.path.abspath(folder))
    if not target.is_dir():
        raise ValueError(f"{target} isn't a folder")
    if _protected(target) or target == Path(target.anchor):
        raise PermissionError(f"{ASSISTANT_NAME} doesn't index that folder (system, program or {ASSISTANT_NAME}'s own files, or a whole "
                              "drive)")
    with _lock, closing(connect()) as connection, connection:
        connection.execute("INSERT OR IGNORE INTO folders (path, added) VALUES (?, ?)", (str(target), _now()))
    state.audit("memory", "folder_added", {"folder": target.name})
    return str(target)


def folders():
    with _lock, closing(connect()) as connection:
        return [dict(row) for row in connection.execute(
            "SELECT f.id, f.path, f.added, (SELECT COUNT(*) FROM files WHERE folder_id = f.id) AS files "
            "FROM folders f ORDER BY f.path")]


def _drop_file(connection, file_id):
    for row in connection.execute("SELECT id FROM chunks WHERE file_id = ?", (file_id,)).fetchall():
        connection.execute("DELETE FROM chunks_fts WHERE rowid = ?", (row["id"],))
    connection.execute("DELETE FROM chunks WHERE file_id = ?", (file_id,))
    connection.execute("DELETE FROM files WHERE id = ?", (file_id,))


def remove_folder(folder):
    target = str(Path(os.path.abspath(folder)))
    with _lock, closing(connect()) as connection, connection:
        row = connection.execute("SELECT id FROM folders WHERE path = ? COLLATE NOCASE", (target,)).fetchone()
        if not row:
            raise LookupError(f"{target} isn't an indexed folder")
        for file_row in connection.execute("SELECT id FROM files WHERE folder_id = ?", (row["id"],)).fetchall():
            _drop_file(connection, file_row["id"])
        connection.execute("DELETE FROM folders WHERE id = ?", (row["id"],))
    state.audit("memory", "folder_removed", {"folder": Path(target).name})
    return target


def _is_link(entry):
    try:
        info = entry.stat(follow_symlinks=False)
    except OSError:
        return True
    return entry.is_symlink() or bool(getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT)


def _walk(root):
    """Indexable files under root: no hidden/system/dependency folders, no links or junctions, at most MAX_FILES."""
    found, pending, blocked = [], [Path(root)], _blocked()
    while pending and len(found) < MAX_FILES:
        current = pending.pop()
        try:
            entries = list(os.scandir(current))
        except OSError:
            continue
        for entry in entries:
            name = entry.name
            if name.startswith(".") or name.startswith("~$") or _is_link(entry):
                continue
            try:
                attributes = getattr(entry.stat(follow_symlinks=False), "st_file_attributes", 0)
            except OSError:
                continue
            if attributes & (stat.FILE_ATTRIBUTE_HIDDEN | stat.FILE_ATTRIBUTE_SYSTEM):
                continue
            if entry.is_dir(follow_symlinks=False):
                if name.casefold() not in SKIP_DIRS and not _protected(entry.path, blocked):
                    pending.append(Path(entry.path))
            elif Path(name).suffix.casefold() in TEXT_TYPES | DOC_TYPES:
                found.append(Path(entry.path))
                if len(found) >= MAX_FILES:
                    break
    return found


def extract(file):
    suffix = file.suffix.casefold()
    if suffix == ".pdf":
        from pypdf import PdfReader

        return "\n".join((page.extract_text() or "") for page in PdfReader(str(file)).pages[:200])
    if suffix == ".docx":
        import docx

        return "\n".join(paragraph.text for paragraph in docx.Document(str(file)).paragraphs)
    data = file.read_bytes()
    if b"\x00" in data[:4096]:
        return ""  # binary despite its name
    return data.decode("utf-8", "replace")


def chunks_of(text):
    text = re.sub(r"[ \t]+", " ", text.replace("\r", "")).strip()
    out, start = [], 0
    while start < len(text):
        end = min(len(text), start + CHUNK)
        if end < len(text):  # end at a paragraph, line or sentence break when one is near
            window = text[start:end]
            cut = max(window.rfind("\n\n"), window.rfind("\n"), window.rfind(". "))
            if cut > CHUNK // 2:
                end = start + cut + 1
        piece = text[start:end].strip()
        if piece:
            out.append(piece)
        if end >= len(text):
            break
        start = max(end - OVERLAP, start + 1)
    return out


def reindex(embed_now=True):
    """Bring the index up to date: new and changed files are (re)read, deleted ones dropped. Returns counts."""
    counts = {"added": 0, "updated": 0, "removed": 0, "skipped": 0}
    with _lock, closing(connect()) as connection:
        for folder in connection.execute("SELECT id, path FROM folders").fetchall():
            root = Path(folder["path"])
            present = {str(file): file for file in _walk(root)} if root.is_dir() else {}
            known = {row["path"]: row for row in connection.execute(
                "SELECT id, path, mtime, size FROM files WHERE folder_id = ?", (folder["id"],)).fetchall()}
            for gone in set(known) - set(present):
                with connection:
                    _drop_file(connection, known[gone]["id"])
                counts["removed"] += 1
            for name, file in present.items():
                try:
                    info = file.stat()
                except OSError:
                    continue
                old = known.get(name)
                if old and old["mtime"] == info.st_mtime and old["size"] == info.st_size:
                    continue
                if info.st_size > MAX_FILE:
                    counts["skipped"] += 1
                    continue
                try:
                    pieces = chunks_of(extract(file))
                except Exception:  # noqa: BLE001 - an unreadable file is skipped, not fatal
                    counts["skipped"] += 1
                    continue
                with connection:
                    if old:
                        _drop_file(connection, old["id"])
                    file_id = connection.execute(
                        "INSERT INTO files (folder_id, path, mtime, size) VALUES (?, ?, ?, ?)",
                        (folder["id"], name, info.st_mtime, info.st_size)).lastrowid
                    for order, piece in enumerate(pieces):
                        chunk_id = connection.execute("INSERT INTO chunks (file_id, ord, text) VALUES (?, ?, ?)",
                                                      (file_id, order, piece)).lastrowid
                        connection.execute("INSERT INTO chunks_fts (rowid, text) VALUES (?, ?)", (chunk_id, piece))
                counts["updated" if old else "added"] += 1
        model = _get_meta(connection, "embed_model")
        if model and embed_now:
            try:
                while connection.execute("SELECT 1 FROM chunks WHERE embedding IS NULL UNION ALL "
                                         "SELECT 1 FROM notes WHERE embedding IS NULL LIMIT 1").fetchone():
                    _embed_missing(connection, model)
            except Exception as error:  # noqa: BLE001 - keyword search keeps working
                counts["embedding_error"] = str(error)[:200]
    return counts


# ---------- search ----------

def _fts_query(words):
    """User words as a safe FTS5 query: each word quoted (no FTS syntax from the input), any of them may match."""
    terms = [term for term in re.findall(r"\w+", words.casefold()) if len(term) > 1][:12]
    return " OR ".join(f'"{term}"' for term in terms)


def search(query, limit=5):
    """Notes and document passages for the query, best first: [{"kind", "id", "text", "where", "score"}]."""
    query = str(query or "").strip()
    if not query:
        raise ValueError("Say what to look for")
    if (state.ROOT / "memory-disabled").exists():
        raise ValueError("Memory is turned off")
    limit = max(1, min(int(limit), 10))
    ranked = {}
    with _lock, closing(connect()) as connection:
        match = _fts_query(query)
        lists = []
        if match:
            lists.append([("note", row["rowid"]) for row in connection.execute(
                "SELECT rowid FROM notes_fts WHERE notes_fts MATCH ? ORDER BY bm25(notes_fts) LIMIT 30", (match,))])
            lists.append([("chunk", row["rowid"]) for row in connection.execute(
                "SELECT rowid FROM chunks_fts WHERE chunks_fts MATCH ? ORDER BY bm25(chunks_fts) LIMIT 30", (match,))])
        model = _get_meta(connection, "embed_model")
        if model:
            try:
                wanted = _unpack(_pack(embed([query], model)[0]))
                scored = []
                for kind, table in (("note", "notes"), ("chunk", "chunks")):
                    for row in connection.execute(f"SELECT id, embedding FROM {table} WHERE model = ?", (model,)):
                        vector = _unpack(row["embedding"])
                        if len(vector) == len(wanted):
                            scored.append((sum(a * b for a, b in zip(vector, wanted)), (kind, row["id"])))
                scored.sort(reverse=True)
                lists.append([key for score, key in scored[:30] if score > 0.3])
            except Exception:  # noqa: BLE001 - the model isn't running: keyword results still count
                pass
        for found in lists:  # reciprocal rank fusion
            for rank, key in enumerate(found):
                ranked[key] = ranked.get(key, 0.0) + 1.0 / (60 + rank)
        results = []
        for (kind, item_id), score in sorted(ranked.items(), key=lambda item: -item[1])[:limit]:
            if kind == "note":
                row = connection.execute("SELECT text, created FROM notes WHERE id = ?", (item_id,)).fetchone()
                if row:
                    results.append({"kind": "note", "id": item_id, "text": row["text"],
                                    "where": f"your note from {row['created'][:10]}", "score": round(score, 4)})
            else:
                row = connection.execute("SELECT c.text, f.path FROM chunks c JOIN files f ON f.id = c.file_id "
                                         "WHERE c.id = ?", (item_id,)).fetchone()
                if row:
                    results.append({"kind": "document", "id": item_id, "text": row["text"][:1200],
                                    "where": row["path"], "score": round(score, 4)})
    return results


def status():
    with _lock, closing(connect()) as connection:
        counts = {table: connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
                  for table in ("notes", "folders", "files", "chunks")}
        counts["with_vectors"] = connection.execute(
            "SELECT (SELECT COUNT(*) FROM notes WHERE embedding IS NOT NULL) + "
            "(SELECT COUNT(*) FROM chunks WHERE embedding IS NOT NULL)").fetchone()[0]
        counts["embed_model"] = _get_meta(connection, "embed_model") or "off (keyword search only)"
    counts["database"] = str(path())
    return counts
