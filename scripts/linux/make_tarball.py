#!/usr/bin/env python3
"""Build the Iris Linux (or macOS) release tarball from the files the public repository carries.

    python scripts/linux/make_tarball.py [--out DIR] [--version X.Y.Z] [--system macos]

Writes <out>/iris-<version>-linux.tar.gz (or -macos: the same files, another name) and <out>/SHA256SUMS. The archive is reproducible (sorted names, one fixed
modification time taken from the last commit, root ownership, normalised modes), has one top folder `iris-<version>/`, never
holds absolute or `..` paths or links, and contains only files the public export would publish (no private notes, no
recordings, no personal data). `install.sh --source FILE.tar.gz` installs from it. Nothing is signed or uploaded here.
"""
import argparse
import gzip
import hashlib
import io
import re
import subprocess
import sys
import tarfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

# The server install needs the Python sources, requirements, scripts and docs, not the phone app, the website, the agent
# notes or the desktop (Tauri) sources: those are built or served elsewhere.
LEFT_OUT = ("android/", "website/", "desktop/", ".claude/")
REQUIRED = ("voice_call_server.py", "scripts/linux/install.sh", "scripts/linux/iris_server.py")
MACOS_REQUIRED = ("scripts/macos/install.sh", "scripts/macos/iris_server.py", "scripts/macos/launch_agent.py", "requirements/macos.lock")


def version(root=ROOT):
    match = re.search(r'(?m)^version\s*=\s*"([^"]+)"', (Path(root) / "pyproject.toml").read_text(encoding="utf-8"))
    if not match:
        raise SystemExit("No version in pyproject.toml.")
    return match.group(1)


def git(*args, root=ROOT):
    return subprocess.run(["git", *args], cwd=root, capture_output=True, text=True, check=True).stdout


def tracked(root=ROOT):
    """[(path, mode)] of the committed files that are public and belong in the server tarball."""
    import export_public_repo

    public = set(export_public_repo.public_files())
    rows = []
    for line in git("ls-files", "-s", root=root).splitlines():
        meta, _, path = line.partition("\t")
        mode = meta.split()[0]
        if path in public and not path.startswith(LEFT_OUT):
            rows.append((path, mode))
    return sorted(rows)


def blob(path, root=ROOT):
    """The committed bytes of a file: the same on every machine, with no line-ending conversion from the work tree."""
    return subprocess.run(["git", "show", f"HEAD:{path}"], cwd=root, capture_output=True, check=True).stdout


def safe(name):
    return (bool(name) and not name.startswith(("/", "\\")) and ".." not in Path(name.replace("\\", "/")).parts
            and ":" not in name)


def build(files, read, out_dir, release, mtime, system="linux"):
    """files: [(path, git mode)], read(path) -> bytes. Returns (archive path, sha256)."""
    names = {path for path, _ in files}
    missing = [path for path in REQUIRED + (MACOS_REQUIRED if system == "macos" else ()) if path not in names]
    if missing:
        raise SystemExit(f"The tarball would lack: {', '.join(missing)}")
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    top = f"iris-{release}"
    target = out_dir / f"{top}-{system}.tar.gz"
    buffer = io.BytesIO()
    with gzip.GzipFile(fileobj=buffer, mode="wb", mtime=mtime, compresslevel=9) as zipped:
        with tarfile.open(fileobj=zipped, mode="w", format=tarfile.PAX_FORMAT) as archive:
            for path, mode in files:
                if mode == "120000":
                    raise SystemExit(f"{path} is a symbolic link: not allowed in the tarball.")
                if not safe(path):
                    raise SystemExit(f"Unsafe path in the tarball: {path}")
                data = read(path)
                info = tarfile.TarInfo(f"{top}/{path}")
                info.size, info.mtime, info.uid, info.gid, info.uname, info.gname = len(data), mtime, 0, 0, "", ""
                info.mode = 0o755 if mode == "100755" else 0o644
                archive.addfile(info, io.BytesIO(data))
    payload = buffer.getvalue()
    target.write_bytes(payload)
    digest = hashlib.sha256(payload).hexdigest()
    (out_dir / "SHA256SUMS").write_text(f"{digest}  {target.name}\n", encoding="utf-8")
    return target, digest


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--out", default=str(ROOT / "dist-linux"))
    parser.add_argument("--version", default="")
    parser.add_argument("--system", choices=("linux", "macos"), default="linux")
    args = parser.parse_args(argv)
    release = args.version or version()
    rows = tracked()
    mtime = int(git("log", "-1", "--format=%ct").strip())
    target, digest = build(rows, blob, args.out, release, mtime, args.system)
    print(f"{target}  {target.stat().st_size} bytes  {len(rows)} files")
    print(f"sha256 {digest}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
