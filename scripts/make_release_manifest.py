"""Write a machine-readable manifest for a local release-candidate folder and verify its SHA256SUMS.txt.

    python scripts/make_release_manifest.py RC_FOLDER [--out manifest.json] [--commit SHA] [--note TEXT]

RC_FOLDER holds the candidate files and a SHA256SUMS.txt in the usual `<sha256>  <name>` format (what sha256sum
writes). Every file named in SHA256SUMS.txt is hashed again and compared; a missing file, a different hash or a file
in the folder that SHA256SUMS.txt does not list is a failure (exit 1; the manifest is still written, with
`"checksums_verified": false`, so the problem is visible, but it must not be published). The manifest records each
file's name, size and SHA-256, the commit the folder was built from (the repository this script lives in, unless
--commit is given), the build time (UTC, now) and the versions of the build tools that can be found.

Local only: nothing is uploaded or published.
"""
import argparse
import datetime
import hashlib
import json
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from jarvis_core.version import current as full_version  # noqa: E402  (standard library only)
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
SUMS = "SHA256SUMS.txt"
MANIFEST = "manifest.json"
LINE = re.compile(r"^([0-9a-fA-F]{64}) [ *](.+)$")


def sha256_of(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def parse_sums(text):
    """{name: sha256} from sha256sum-style text. Raises ValueError on a line that is not in that format."""
    entries = {}
    for number, line in enumerate(text.splitlines(), 1):
        if not line.strip():
            continue
        match = LINE.match(line.rstrip("\r"))
        if not match:
            raise ValueError(f"{SUMS} line {number} is not '<sha256>  <name>'")
        name = match.group(2)
        if name in entries:
            raise ValueError(f"{SUMS} lists {name} twice")
        entries[name] = match.group(1).lower()
    return entries


def verify(folder):
    """(files, problems): one record per file named in SHA256SUMS.txt, and what is wrong with the folder."""
    folder = Path(folder)
    problems = []
    sums_path = folder / SUMS
    if not sums_path.is_file():
        return [], [f"{SUMS} is missing"]
    try:
        expected = parse_sums(sums_path.read_text(encoding="utf-8"))
    except ValueError as error:
        return [], [str(error)]
    if not expected:
        problems.append(f"{SUMS} lists no files")
    files = []
    for name, wanted in sorted(expected.items()):
        path = folder / name
        if Path(name).name != name or not path.is_file():
            problems.append(f"{name}: listed in {SUMS} but not found in the folder")
            continue
        actual = sha256_of(path)
        if actual != wanted:
            problems.append(f"{name}: SHA-256 is {actual}, {SUMS} says {wanted}")
        files.append({"name": name, "size": path.stat().st_size, "sha256": actual})
    for child in sorted(folder.iterdir()):
        if child.is_file() and child.name not in expected and child.name not in (SUMS, MANIFEST):
            problems.append(f"{child.name}: in the folder but not listed in {SUMS}")
    return files, problems


def run_version(command, cwd=None):
    """First line a tool prints for its version, or None when it is not there."""
    try:
        done = subprocess.run(command, capture_output=True, text=True, timeout=60, cwd=cwd, creationflags=NO_WINDOW)
    except (OSError, subprocess.SubprocessError):
        return None
    output = (done.stdout or done.stderr or "").strip().splitlines()
    return output[0].strip() if done.returncode == 0 and output else None


def tool_versions():
    java_home = os.environ.get("JAVA_HOME")
    java = str(Path(java_home) / "bin" / "java.exe") if java_home else "java"
    versions = {
        "python": sys.version.split()[0],
        "node": run_version(["node", "--version"]),
        "rustc": run_version(["rustc", "--version"]),
        "cargo": run_version(["cargo", "--version"]),
        "java": run_version([java, "-version"]),
        "tauri-cli": None,
    }
    tauri = ROOT / "desktop" / "node_modules" / "@tauri-apps" / "cli" / "package.json"
    if tauri.is_file():
        try:
            versions["tauri-cli"] = json.loads(tauri.read_text(encoding="utf-8")).get("version")
        except ValueError:
            pass
    return versions


def build_commit():
    sha = run_version(["git", "rev-parse", "HEAD"], cwd=ROOT)
    dirty = run_version(["git", "status", "--porcelain"], cwd=ROOT)
    return sha, bool(dirty)


def make_manifest(folder, commit=None, note=None, now=None):
    files, problems = verify(folder)
    sha, dirty = (commit, None) if commit else build_commit()
    return {
        "product": "IRIS Local",
        "version": full_version()[0] or None,
        "build_commit": sha,
        "build_tree_dirty": dirty,
        "build_time_utc": (now or datetime.datetime.now(datetime.timezone.utc)).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "tools": tool_versions(),
        "files": files,
        "checksums_file": SUMS,
        "checksums_verified": not problems,
        "problems": problems,
        "note": note,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("folder")
    parser.add_argument("--out", help=f"manifest path (default: {MANIFEST} in the folder)")
    parser.add_argument("--commit", help="build commit to record (default: HEAD of this repository)")
    parser.add_argument("--note", help="free text stored in the manifest (for example 'debug-signed APK, not for release')")
    args = parser.parse_args(argv)
    folder = Path(args.folder)
    if not folder.is_dir():
        print(f"Not a folder: {folder}", file=sys.stderr)
        return 2
    manifest = make_manifest(folder, args.commit, args.note)
    out = Path(args.out) if args.out else folder / MANIFEST
    out.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    for item in manifest["files"]:
        print(f"{item['sha256']}  {item['size']:>12}  {item['name']}")
    if manifest["problems"]:
        for problem in manifest["problems"]:
            print(f"PROBLEM: {problem}", file=sys.stderr)
        print(f"Wrote {out} (checksums NOT verified).", file=sys.stderr)
        return 1
    print(f"Wrote {out}: {len(manifest['files'])} files, {SUMS} verified.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
