"""Jarvis's own state in one SQLite database (Jarvis 2.0 milestone 3.2, finding B4).

Settings and the short-term conversation used to be JSON files rewritten whole by every process that changed them:
the voice server, the settings CLI, both dashboards, child assistant.py processes and hooks. Two writers at once
lost one update (read, change, write back). SQLite serialises writers across processes, and settings are now
changed key by key, so concurrent changes to different settings both survive.

    %LOCALAPPDATA%\\OpenJarvisLocal\\jarvis.sqlite3   (WAL mode; the schema version is PRAGMA user_version)

On first use the old settings.json / conversation.json are imported (and kept as they were). settings.json is also
re-written after every change as a mirror, so going back to an older Jarvis version keeps your settings.
Standard library only.
"""
from contextlib import closing
import json
import sqlite3
import threading

from . import state

NAME = "jarvis.sqlite3"
# Each entry upgrades the schema by one version. Never edit a released entry: add a new one.
MIGRATIONS = [
    """
    CREATE TABLE settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
    CREATE TABLE conversation (
        id INTEGER PRIMARY KEY AUTOINCREMENT, time TEXT NOT NULL, user TEXT NOT NULL, reply TEXT NOT NULL,
        tools TEXT NOT NULL DEFAULT '', brain TEXT NOT NULL, channel TEXT NOT NULL,
        unfinished INTEGER NOT NULL DEFAULT 0, groups_json TEXT NOT NULL DEFAULT '[]');
    CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
    """,
    # v2: the task engine (jarvis_core/tasks.py, Jarvis 2.0 Phase 4).
    """
    CREATE TABLE tasks (
        id TEXT PRIMARY KEY, kind TEXT NOT NULL, title TEXT NOT NULL DEFAULT '', channel TEXT NOT NULL DEFAULT '',
        state TEXT NOT NULL, payload TEXT NOT NULL DEFAULT '{}', checkpoint TEXT NOT NULL DEFAULT '{}',
        result TEXT, error TEXT, attempts INTEGER NOT NULL DEFAULT 0, max_attempts INTEGER NOT NULL DEFAULT 1,
        backoff REAL NOT NULL DEFAULT 5, timeout REAL NOT NULL DEFAULT 600, next_run REAL NOT NULL DEFAULT 0,
        lease_until REAL NOT NULL DEFAULT 0, lease_owner TEXT NOT NULL DEFAULT '', cancel_requested INTEGER NOT NULL DEFAULT 0,
        approval TEXT, idempotency_key TEXT UNIQUE, created REAL NOT NULL, updated REAL NOT NULL);
    CREATE INDEX tasks_due ON tasks (state, next_run);
    CREATE TABLE task_steps (
        task_id TEXT NOT NULL, name TEXT NOT NULL, state TEXT NOT NULL, repeatable INTEGER NOT NULL,
        output TEXT, started REAL NOT NULL, finished REAL, PRIMARY KEY (task_id, name));
    CREATE TABLE task_events (
        id INTEGER PRIMARY KEY AUTOINCREMENT, task_id TEXT NOT NULL, time REAL NOT NULL, kind TEXT NOT NULL,
        data TEXT NOT NULL DEFAULT '{}');
    CREATE INDEX task_events_task ON task_events (task_id, id);
    """,
    # v3: scoped memory (jarvis_core/memory_v2.py, Intelligence 2.0 M5): user, project and application records.
    """
    CREATE TABLE memory_items (
        id INTEGER PRIMARY KEY AUTOINCREMENT, scope TEXT NOT NULL, scope_key TEXT NOT NULL DEFAULT '',
        text TEXT NOT NULL, source TEXT NOT NULL, created TEXT NOT NULL, updated TEXT NOT NULL,
        importance REAL NOT NULL DEFAULT 0.5, sensitive INTEGER NOT NULL DEFAULT 0, tags TEXT NOT NULL DEFAULT '[]');
    CREATE INDEX memory_items_scope ON memory_items (scope, scope_key);
    """,
]
_ready = set()  # database paths already migrated in this process
_ready_lock = threading.Lock()


def path():
    return state.ROOT / NAME


def connect():
    """A connection with the schema up to date (created and migrated on first use)."""
    target = path()
    target.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(str(target), timeout=15, isolation_level=None)  # explicit transactions below
    connection.row_factory = sqlite3.Row
    if str(target) not in _ready:
        with _ready_lock:
            if str(target) not in _ready:
                _migrate(connection)
                _ready.add(str(target))
    return connection


def _migrate(connection):
    connection.execute("PRAGMA journal_mode=WAL")
    connection.execute("BEGIN IMMEDIATE")  # one process migrates; the others wait, then see the new version
    try:
        version = connection.execute("PRAGMA user_version").fetchone()[0]
        for number, script in enumerate(MIGRATIONS[version:], start=version + 1):
            for statement in (part.strip() for part in script.split(";")):
                if statement:
                    connection.execute(statement)
            connection.execute(f"PRAGMA user_version = {number}")
        connection.execute("COMMIT")
    except BaseException:
        connection.execute("ROLLBACK")
        raise
    _import_legacy(connection)


def schema_version():
    with closing(connect()) as connection:
        return connection.execute("PRAGMA user_version").fetchone()[0]


def _import_legacy(connection):
    """The JSON files from before 3.2, once (they are left in place)."""
    connection.execute("BEGIN IMMEDIATE")
    try:
        done = {row["key"] for row in connection.execute("SELECT key FROM meta")}
        if "imported_settings" not in done:
            try:
                data = json.loads(state.SETTINGS.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                data = {}
            for key, value in (data.items() if isinstance(data, dict) else []):
                connection.execute("INSERT OR IGNORE INTO settings (key, value) VALUES (?, ?)",
                                   (str(key), json.dumps(value)))
            connection.execute("INSERT INTO meta (key, value) VALUES ('imported_settings', '1')")
        if "imported_conversation" not in done:
            try:
                items = json.loads((state.ROOT / "conversation.json").read_text(encoding="utf-8"))
            except (OSError, ValueError):
                items = []
            for item in items if isinstance(items, list) else []:
                if isinstance(item, dict) and item.get("time"):
                    _insert_turn(connection, item)
            connection.execute("INSERT INTO meta (key, value) VALUES ('imported_conversation', '1')")
        connection.execute("COMMIT")
    except BaseException:
        connection.execute("ROLLBACK")
        raise


# ------------------------------------------------------------------ settings ------------------------------------

def read_settings():
    with closing(connect()) as connection:
        return {row["key"]: json.loads(row["value"]) for row in connection.execute("SELECT key, value FROM settings")}


def write_settings(changes):
    """Change only these keys (other processes' changes to other keys are kept). Returns every stored setting."""
    connection = connect()
    try:
        connection.execute("BEGIN IMMEDIATE")
        try:
            for key, value in changes.items():
                connection.execute("INSERT INTO settings (key, value) VALUES (?, ?) "
                                   "ON CONFLICT(key) DO UPDATE SET value = excluded.value", (str(key), json.dumps(value)))
            stored = {row["key"]: json.loads(row["value"])
                      for row in connection.execute("SELECT key, value FROM settings")}
            connection.execute("COMMIT")
        except BaseException:
            connection.execute("ROLLBACK")
            raise
    finally:
        connection.close()
    try:  # the mirror for older Jarvis versions; never the source of truth
        state.atomic_write(state.SETTINGS, json.dumps(stored, indent=2))
    except OSError:
        pass
    return stored


# ------------------------------------------------------------------ conversation --------------------------------

def _insert_turn(connection, item):
    connection.execute(
        "INSERT INTO conversation (time, user, reply, tools, brain, channel, unfinished, groups_json) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (str(item.get("time", "")), str(item.get("user", "")), str(item.get("reply", "")),
         str(item.get("tools", "")), str(item.get("brain", "local")), str(item.get("channel", "")),
         int(bool(item.get("unfinished"))), json.dumps(list(item.get("groups") or []))))


def add_turn(item, keep):
    connection = connect()
    try:
        connection.execute("BEGIN IMMEDIATE")
        try:
            _insert_turn(connection, item)
            connection.execute("DELETE FROM conversation WHERE id NOT IN "
                               "(SELECT id FROM conversation ORDER BY id DESC LIMIT ?)", (keep,))
            connection.execute("COMMIT")
        except BaseException:
            connection.execute("ROLLBACK")
            raise
    finally:
        connection.close()


def turns(limit):
    with closing(connect()) as connection:
        rows = connection.execute("SELECT * FROM conversation ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    return [{"time": row["time"], "user": row["user"], "reply": row["reply"], "tools": row["tools"],
             "brain": row["brain"], "channel": row["channel"], "unfinished": bool(row["unfinished"]),
             "groups": json.loads(row["groups_json"] or "[]")} for row in reversed(rows)]


def delete_turns(user_text):
    """Remove exchanges with exactly this request (test runs clean up after themselves)."""
    connection = connect()
    try:
        connection.execute("DELETE FROM conversation WHERE user = ?", (user_text,))
    finally:
        connection.close()
