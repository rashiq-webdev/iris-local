"""Check release files for the owner's personal values before anything is published (public launch).

The values themselves never go in the repository: they live in a private list on the build machine, one per line
(blank lines and lines starting with # are ignored), by default %LOCALAPPDATA%\\OpenJarvisLocal\\release-private.txt.

    python scripts/check_release_privacy.py [--list FILE] PATH...

PATH can be a folder, a file, or an archive (.zip, .apk, .aab, .jar: each member is read). Text is matched without
case, in UTF-8 and UTF-16 (Windows executables keep many strings in UTF-16). Exit 1 if anything is found; the report
names the file and which entry of the list matched (its line number), never the value, so the output can be pasted.
"""
import argparse
import io
import os
import re
import sys
import zipfile
from pathlib import Path

DEFAULT_LIST = Path(os.environ.get("LOCALAPPDATA", ".")) / "OpenJarvisLocal" / "release-private.txt"
ARCHIVES = {".zip", ".apk", ".aab", ".jar"}
MAX_ARCHIVE_DEPTH = 3
MAX_MEMBER_SIZE = 2 * 1024 ** 3
SKIP_DIRS = {".git", "node_modules", "__pycache__", ".venv", "venv"}


def load_values(path):
    values = []
    for number, line in enumerate(Path(path).read_text(encoding="utf-8").splitlines(), 1):
        line = line.strip()
        if line and not line.startswith("#"):
            values.append((number, line))
    if not values:
        raise SystemExit(f"{path} has no values to look for.")
    return values


def patterns(values):
    """(line number, byte patterns) for each value in UTF-8 and UTF-16-LE."""
    return [
        (number, {form.encode(encoding)
                  for form in {value, value.lower(), value.upper(), value.casefold()}
                  for encoding in ("utf-8", "utf-16-le")})
        for number, value in values
    ]


def matches(data, compiled):
    lowered = data.lower()
    return [number for number, forms in compiled if any(form in data or form in lowered for form in forms)]


def scan_bytes(name, data, compiled, found):
    for number in matches(data, compiled):
        found.append((name, number))


def redact(name, values):
    folded = name.casefold()
    needles = [value for _, value in values if value in folded]
    if not needles:
        return name

    # Case folding can expand characters. Map folded offsets back to the original name.
    offsets = [index for index, char in enumerate(name) for _ in char.casefold()]
    characters = list(name)
    for value in needles:
        start = folded.find(value)
        while start != -1:
            first = offsets[start]
            end = offsets[start + len(value) - 1] + 1
            characters[first:end] = ["\0"] * (end - first)
            start = folded.find(value, start + 1)
    return re.sub("\0+", "***", "".join(characters))


def scan_name(subject, name, values, found):
    safe_name = redact(name, values)
    folded = subject.casefold()
    for number, value in values:
        if value in folded:
            found.append((f"the name of {safe_name}", number))
    return safe_name


def scan_archive(source, name, values, compiled, found, depth):
    with zipfile.ZipFile(source) as archive:
        for member in archive.infolist():
            path = f"{name}!{member.filename}"
            safe_name = scan_name(member.filename, path, values, found)
            if member.is_dir():
                continue
            if member.file_size > MAX_MEMBER_SIZE:
                print(f"NOTE skipped {safe_name} because its uncompressed size exceeds 2 GB.")
                continue
            data = archive.read(member)
            scan_bytes(safe_name, data, compiled, found)
            if depth < MAX_ARCHIVE_DEPTH and Path(member.filename).suffix.lower() in ARCHIVES:
                nested = io.BytesIO(data)
                if zipfile.is_zipfile(nested):
                    scan_archive(nested, path, values, compiled, found, depth + 1)


def scan_path(path, values, compiled, found, base=None):
    path = Path(path)
    if path.is_dir():
        for item in sorted(path.rglob("*")):
            if item.is_file() and not SKIP_DIRS.intersection(item.parts):
                scan_path(item, values, compiled, found, base=path)
        return
    name = str(path)
    # Only the part of the name that ships is checked: the path inside the folder being scanned (or the file's own
    # name), never the build machine's folders above it, which name its account.
    shipped = str(path.relative_to(base)) if base is not None else path.name
    safe_name = scan_name(shipped, name, values, found)
    if path.suffix.lower() in ARCHIVES and zipfile.is_zipfile(path):
        scan_archive(path, name, values, compiled, found, depth=1)
    scan_bytes(safe_name, path.read_bytes(), compiled, found)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("paths", nargs="+")
    parser.add_argument("--list", default=str(DEFAULT_LIST), help="the private list of values")
    args = parser.parse_args(argv)
    if not Path(args.list).is_file():
        print(f"No private list at {args.list}. Create it (one value per line) before checking a release.")
        return 2
    values = load_values(args.list)
    compiled = patterns(values)
    names = [(number, value.casefold()) for number, value in values]
    found = []
    for path in args.paths:
        scan_path(path, names, compiled, found)
    for name, number in found:
        print(f"FOUND list entry {number} in {name}")
    print(f"{len(found)} finding(s) in {len(args.paths)} path(s), {len(compiled)} value(s) checked.")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
