"""Manage small text files inside the dedicated Jarvis workspace."""
from jarvis_core.data_root import data_root
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import tempfile
from jarvis_core.branding import ASSISTANT_NAME

ROOT = data_root() / "workspace"
LIMIT = 65_536
FILE_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9 _-]{0,58}\.(?:txt|md|csv|json)", re.I)
RESERVED = re.compile(r"(?:CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])\.", re.I)


def check(path, directory=False):
    info = path.stat(follow_symlinks=False)
    kind = stat.S_ISDIR if directory else stat.S_ISREG
    if getattr(info, "st_file_attributes", 0) & 0x400 or not kind(info.st_mode):
        raise ValueError("Reparse points and special files are outside this workspace scope")
    if not directory and (info.st_nlink != 1 or info.st_size > LIMIT):
        raise ValueError("Linked or oversized workspace files are outside the supported scope")


def file_path(root, name):
    if not FILE_NAME.fullmatch(name) or RESERVED.match(name):
        raise ValueError("Use a simple text filename inside the workspace")
    return root / name


def read(path):
    check(path)
    with path.open("rb") as stream:
        data = stream.read(LIMIT + 1)
    if len(data) > LIMIT:
        raise ValueError("File exceeds the workspace size limit")
    return data.decode("utf-8")


def create(path, content):
    data = content.encode("utf-8")
    if len(data) > LIMIT:
        raise ValueError("File exceeds the workspace size limit")
    with path.open("xb") as stream:
        stream.write(data)


def run(action, name=None, value=None, *, root=ROOT):
    root.parent.mkdir(parents=True, exist_ok=True)
    check(root.parent, directory=True)
    root.mkdir(exist_ok=True)
    check(root, directory=True)
    if action in {"list", "duplicates"}:
        files = []
        for path in sorted(root.iterdir()):
            if not FILE_NAME.fullmatch(path.name) or RESERVED.match(path.name):
                continue
            try:
                check(path)
            except (ValueError, OSError):
                continue
            files.append(path)
        if action == "list":
            pattern = (name or "").casefold()
            return {"files": [path.name for path in files if pattern in path.name.casefold()]}
        hashes = {}
        for path in files:
            digest = hashlib.sha256(read(path).encode("utf-8")).hexdigest()
            hashes.setdefault(digest, []).append(path.name)
        return {"duplicates": [names for names in hashes.values() if len(names) > 1]}
    path = file_path(root, name)
    if action == "read":
        return {"name": path.name, "content": read(path)}
    if (root.parent / "paused").exists():
        raise ValueError(f"{ASSISTANT_NAME} is paused")
    if action == "create":
        create(path, value)
    elif action == "copy":
        create(file_path(root, value), read(path))
    elif action == "rename":
        check(path)
        path.rename(file_path(root, value))
    elif action == "edit":
        check(path)
        data = value.encode("utf-8")
        if len(data) > LIMIT:
            raise ValueError("File exceeds the workspace size limit")
        with tempfile.NamedTemporaryFile(dir=root, delete=False) as stream:
            staged = Path(stream.name)
            stream.write(data)
        try:
            check(path)
            staged.replace(path)
        finally:
            staged.unlink(missing_ok=True)
    return {"action": action, "name": name}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parsers = parser.add_subparsers(dest="action", required=True)
    parsers.add_parser("list").add_argument("name", nargs="?")
    parsers.add_parser("duplicates")
    parsers.add_parser("read").add_argument("name")
    for action in ("create", "copy", "rename", "edit"):
        command = parsers.add_parser(action)
        command.add_argument("name")
        command.add_argument("value")
    args = parser.parse_args()
    try:
        print(json.dumps(run(args.action, getattr(args, "name", None), getattr(args, "value", None)), indent=2))
        return 0
    except (ValueError, OSError) as error:
        parser.exit(1, f"{error}\n")


if __name__ == "__main__":
    raise SystemExit(main())
