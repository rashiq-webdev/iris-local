"""Write and verify SHA256SUMS.txt for release artifacts (release-candidate prep). Local only.

    python scripts/make_checksums.py create PATH... [--base DIR] [--out FILE] [--recursive]
    python scripts/make_checksums.py verify FOLDER_OR_SUMS_FILE [--allow-extra]

create: PATH is a folder (its files; subfolders only with --recursive) or individual files. Names in the output are
relative to --base (default: the folder when one folder is given, else the common parent of the files) and sorted;
every file must be inside the base. The default output is SHA256SUMS.txt in the base. The sums file and
manifest.json are never listed. The format is what `sha256sum` writes ("<sha256>  <name>", LF), and
scripts/make_release_manifest.py reads it unchanged. The file name is SHA256SUMS.txt, not bare SHA256SUMS, because
that is the name make_release_manifest.py already expects.

verify: re-hashes every listed file (listed subfolder paths included). Exit 1 for a missing file, a different hash, a file in the folder that the list
does not mention (top level only, like create; --recursive also looks in subfolders; --allow-extra skips this), a duplicated name, a malformed line, or an unsafe name (absolute, drive
letter, backslash, "..": such a name is reported and never opened).
"""
import argparse
import hashlib
import os
import re
import sys
from pathlib import Path

SUMS = "SHA256SUMS.txt"
MANIFEST = "manifest.json"
LINE = re.compile(r"^([0-9a-fA-F]{64}) [ *](.+)$")
EXCLUDED = {SUMS, MANIFEST}


def sha256_of(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def unsafe_name(name):
    """Why a listed name must not be opened, or None."""
    if not name or name != name.strip():
        return "empty or padded name"
    if "\\" in name:
        return "contains a backslash"
    if name.startswith("/") or re.match(r"^[A-Za-z]:", name):
        return "absolute path"
    parts = name.split("/")
    if any(part in ("..", ".", "") for part in parts):
        return "contains a ., .. or empty segment"
    if any("\x00" in part or "\n" in part for part in parts):
        return "control character"
    return None


def parse(text):
    """([(name, sha256)], [problems]). Keeps going after a bad line so every problem is reported once."""
    entries, problems, seen = [], [], set()
    for number, line in enumerate(text.splitlines(), 1):
        if not line.strip():
            continue
        match = LINE.match(line.rstrip("\r"))
        if not match:
            problems.append(f"line {number}: not '<sha256>  <name>'")
            continue
        name = match.group(2)
        if name in seen:
            problems.append(f"{name}: listed twice")
            continue
        seen.add(name)
        entries.append((name, match.group(1).lower()))
    return entries, problems


def gather(paths, base=None, recursive=False):
    """(base, [relative posix names]) for folders and files. Raises ValueError when something is not usable."""
    paths = [Path(p) for p in paths]
    if not paths:
        raise ValueError("no paths given")
    for path in paths:
        if not path.exists():
            raise ValueError(f"{path.name}: does not exist")
    if base is None:
        if len(paths) == 1 and paths[0].is_dir():
            base = paths[0]
        else:
            base = Path(os.path.commonpath([str(p.resolve().parent) for p in paths]))
    base = Path(base).resolve()
    files = []
    for path in paths:
        if path.is_dir():
            walker = os.walk(path) if recursive else [next(os.walk(path))]
            for folder, _dirs, names in walker:
                files.extend(Path(folder) / n for n in names)
        else:
            files.append(path)
    names = set()
    for file in files:
        if file.is_symlink():
            raise ValueError(f"{file.name}: is a symbolic link; refusing to list it")
        resolved = file.resolve()
        try:
            relative = resolved.relative_to(base).as_posix()
        except ValueError:
            raise ValueError(f"{file.name}: is outside the base folder") from None
        if relative.rsplit("/", 1)[-1] in EXCLUDED:
            continue
        if unsafe_name(relative):
            raise ValueError(f"{relative}: {unsafe_name(relative)}")
        names.add(relative)
    if not names:
        raise ValueError("nothing to list")
    return base, sorted(names)


def create(paths, base=None, out=None, recursive=False):
    """Write the sums file; returns (path written, [(name, sha256)])."""
    base, names = gather(paths, base, recursive)
    entries = [(name, sha256_of(base / name)) for name in names]
    out = Path(out) if out else base / SUMS
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes("".join(f"{digest}  {name}\n" for name, digest in entries).encode("utf-8"))
    return out, entries


def verify(target, allow_extra=False, recursive=False):
    """[problems] for a folder holding SHA256SUMS.txt or for a sums file (checked against its own folder)."""
    target = Path(target)
    sums = target / SUMS if target.is_dir() else target
    folder = sums.parent.resolve()
    if not sums.is_file():
        return [f"{SUMS} is missing"]
    try:
        text = sums.read_bytes().decode("utf-8")
    except UnicodeDecodeError:
        return [f"{sums.name} is not UTF-8"]
    entries, problems = parse(text)
    if not entries and not problems:
        problems.append(f"{sums.name} lists no files")
    listed = set()
    for name, wanted in entries:
        reason = unsafe_name(name)
        if reason:
            problems.append(f"{name!r}: unsafe name ({reason}); not opened")
            continue
        listed.add(name)
        path = folder / name
        if path.is_symlink() or not path.is_file():
            problems.append(f"{name}: listed but not found as a regular file")
            continue
        try:
            path.resolve().relative_to(folder)
        except ValueError:
            problems.append(f"{name}: resolves outside the folder; not read")
            continue
        actual = sha256_of(path)
        if actual != wanted:
            problems.append(f"{name}: SHA-256 is {actual}, list says {wanted}")
    if not allow_extra:
        found = folder.rglob("*") if recursive else folder.glob("*")  # the same reach as `create`
        for file in sorted(p for p in found if p.is_file()):
            relative = file.relative_to(folder).as_posix()
            if relative not in listed and relative.rsplit("/", 1)[-1] not in EXCLUDED | {sums.name}:
                problems.append(f"{relative}: in the folder but not listed")
    return problems


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)
    c = sub.add_parser("create")
    c.add_argument("paths", nargs="+")
    c.add_argument("--base")
    c.add_argument("--out")
    c.add_argument("--recursive", action="store_true")
    v = sub.add_parser("verify")
    v.add_argument("target")
    v.add_argument("--allow-extra", action="store_true")
    v.add_argument("--recursive", action="store_true", help="also report unlisted files in subfolders")
    args = parser.parse_args(argv)
    if args.command == "create":
        try:
            out, entries = create(args.paths, args.base, args.out, args.recursive)
        except ValueError as error:
            print(f"error: {error}", file=sys.stderr)
            return 1
        print(f"wrote {out.name}: {len(entries)} files")
        return 0
    problems = verify(args.target, args.allow_extra, args.recursive)
    for problem in problems:
        print(f"FAIL: {problem}")
    print("OK: every listed file matches" if not problems else f"{len(problems)} problem(s)")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
