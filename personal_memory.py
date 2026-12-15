"""Manage explicitly saved personal preferences in a local SQLite database."""
from jarvis_core.data_root import data_root
import argparse
from contextlib import closing
import json
import os
from pathlib import Path
import re
import sqlite3

ROOT = data_root()
SECRET_KEY = re.compile(r"\b(password|passphrase|pin|secret|credential|token|private key|api key)\b", re.I)
SECRET_VALUE = re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----|\b(?:sk-\S{16,}|gh[pousr]_\w{20,}|AKIA[A-Z0-9]{16})\b", re.I)


def connect(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, timeout=5)
    with conn:
        conn.execute("CREATE TABLE IF NOT EXISTS preferences (name TEXT PRIMARY KEY, value TEXT NOT NULL)")
    return conn


def canonical(name):
    key = " ".join(name.casefold().split())
    if not key or len(key) > 100:
        raise ValueError("Use a preference name between 1 and 100 characters.")
    return key


def save(conn, name, value):
    key = canonical(name)
    if not value.strip() or len(value) > 1000:
        raise ValueError("Use a preference value between 1 and 1000 characters.")
    if SECRET_KEY.search(key) or SECRET_VALUE.search(value):
        raise ValueError("This preference looks like a credential.")
    with conn:
        conn.execute("INSERT INTO preferences VALUES (?, ?) ON CONFLICT(name) DO UPDATE SET value=excluded.value", (key, value))
    return {"saved": key}


def list_preferences(conn):
    return dict(conn.execute("SELECT name, value FROM preferences ORDER BY name"))


def forget(conn, name):
    key = canonical(name)
    with conn:
        removed = conn.execute("DELETE FROM preferences WHERE name = ?", (key,)).rowcount == 1
    return {"removed": removed, "name": key}


def run(action, name=None, value=None, *, root=ROOT):
    disabled = root / "memory-disabled"
    if action == "disable":
        root.mkdir(parents=True, exist_ok=True)
        disabled.touch()
        return {"enabled": False}
    if action == "enable":
        disabled.unlink(missing_ok=True)
        return {"enabled": True}
    if action == "set" and (disabled.exists() or (root / "paused").exists()):
        raise ValueError("Saving preferences is paused.")
    if action in {"list", "export"} and disabled.exists():
        raise ValueError("Preference retrieval is disabled.")
    with closing(connect(root / "preferences.sqlite3")) as conn:
        if action == "set":
            return save(conn, name, value)
        if action == "forget":
            return forget(conn, name)
        return list_preferences(conn)


def direct_request(text):
    match = re.fullmatch(r"remember (?:that )?(.+?) (?:is|=) (.+)", text.strip(" ."), re.I)
    if match:
        return "set", *match.groups()
    if text.strip(" ?.").casefold() in {"what do you remember", "what do you remember about me", "show my preferences"}:
        return ("list",)
    return None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    commands.add_parser("set").add_argument("preference", nargs=2, metavar=("NAME", "VALUE"))
    commands.add_parser("forget").add_argument("preference")
    for action in ("list", "export", "disable", "enable"):
        commands.add_parser(action)
    args = parser.parse_args()
    params = getattr(args, "preference", None)
    if isinstance(params, str):
        params = [params]
    try:
        print(json.dumps(run(args.action, *(params or [])), ensure_ascii=True, indent=2))
        return 0
    except (OSError, ValueError, sqlite3.Error) as error:
        parser.exit(1, f"{error}\n")


if __name__ == "__main__":
    raise SystemExit(main())
