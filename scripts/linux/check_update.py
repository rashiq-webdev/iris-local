#!/usr/bin/env python3
"""Check for and download an Iris update on Linux. Never installs, never runs by itself (docs/linux/UPDATES.md).

    check_update.py check    [--manifest URL] [--current X.Y.Z]
    check_update.py download [--manifest URL] [--dest DIR] [--current X.Y.Z] [--force]

The manifest URL comes from --manifest, else $IRIS_UPDATE_MANIFEST, else the saved setting `linux_update_manifest_url`
(DATA/settings.json). With none of them this does nothing and exits 0: there is no default server. The manifest is JSON:
{"version": "2.1.0", "url": "iris-2.1.0.tar.gz" (relative to the manifest, or absolute), "sha256": "<64 hex>", "notes": "..."}.
Allowed schemes: https, file, and http only to localhost / 127.0.0.1 (tests). The archive's SHA-256 is checked; a mismatch
deletes the download and exits 3. Standard library only. Exit: 0 ok or nothing to do, 1 error, 2 usage, 3 checksum mismatch.
"""
import argparse
import hashlib
import json
import os
import re
import sys
import urllib.parse
import urllib.request
from pathlib import Path

MAX_MANIFEST = 64 * 1024
MAX_ARCHIVE = 1024 * 1024 * 1024
TIMEOUT = 30
# the order of jarvis_core/version.py (tests compare the two): beta.4 < beta.4.1 < beta.5 < the finished version
VERSION = re.compile(r"v?([0-9]+(?:\.[0-9]+){0,3})(?:-beta\.([0-9]+)(?:\.([0-9]+))?)?")


class UpdateError(Exception):
    pass


class Mismatch(UpdateError):
    pass


def data_dir():
    if os.environ.get("IRIS_DATA_DIR"):
        return Path(os.environ["IRIS_DATA_DIR"])
    return Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share") / "iris-local"


def manifest_url(arg=None, env=None, data=None):
    """The configured manifest URL, or "" (nothing configured: do nothing)."""
    env = os.environ if env is None else env
    if arg:
        return arg.strip()
    if env.get("IRIS_UPDATE_MANIFEST"):
        return env["IRIS_UPDATE_MANIFEST"].strip()
    try:
        settings = json.loads(((data or data_dir()) / "settings.json").read_text(encoding="utf-8"))
        return str(settings.get("linux_update_manifest_url") or "").strip()
    except (OSError, ValueError, AttributeError):
        return ""


def check_url(url):
    parts = urllib.parse.urlsplit(url)
    if parts.scheme in ("https", "file"):
        return url
    if parts.scheme == "http" and parts.hostname in ("127.0.0.1", "localhost", "::1"):
        return url
    raise UpdateError(f"Refusing {parts.scheme or 'this'} URL: use https (or file://, or http to localhost for tests).")


class _CheckedRedirects(urllib.request.HTTPRedirectHandler):
    """A redirect is a new URL: it must pass the same scheme rules (no https to http downgrade, no other host schemes)."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        check_url(urllib.parse.urljoin(req.full_url, newurl))
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def safe_urlopen(url, timeout=None):
    return urllib.request.build_opener(_CheckedRedirects).open(url, timeout=timeout)


def fetch(url, limit, opener=safe_urlopen):
    check_url(url)
    with opener(url, timeout=TIMEOUT) as response:
        data = response.read(limit + 1)
    if len(data) > limit:
        raise UpdateError("The download is larger than the allowed size.")
    return data


def parse_version(text):
    found = VERSION.fullmatch(str(text or ""))
    if not found:
        raise UpdateError(f"Not a version number: {str(text)[:40]!r}")
    numbers = [int(part) for part in found.group(1).split(".")]
    beta = found.group(2)
    return (*numbers, *[0] * (4 - len(numbers)), 0 if beta else 1, int(beta or 0), int(found.group(3) or 0))


def current_version():
    """The installed version from the app's VERSION and PRERELEASE files, or "" when unknown. The first betas have no
    PRERELEASE file and call themselves 2.0.0: that is not taken for the finished version."""
    for root in (data_dir() / "app", Path(__file__).resolve().parents[2]):
        if not (root / "VERSION").is_file() and not (root / "pyproject.toml").is_file():
            continue
        try:
            base, pre = ((root / name).read_text(encoding="utf-8").strip() for name in ("VERSION", "PRERELEASE"))
            text = base if pre == "final" else f"{base}-{pre}"
            parse_version(text)
            return text
        except (OSError, ValueError, UpdateError):
            return ""
    return ""


def load_manifest(url, opener=safe_urlopen):
    try:
        manifest = json.loads(fetch(url, MAX_MANIFEST, opener).decode("utf-8"))
    except (ValueError, UnicodeDecodeError) as error:
        raise UpdateError(f"The manifest is not valid JSON: {error}") from None
    if not isinstance(manifest, dict):
        raise UpdateError("The manifest must be a JSON object.")
    parse_version(manifest.get("version"))
    digest = str(manifest.get("sha256") or "").lower()
    if not re.fullmatch(r"[0-9a-f]{64}", digest):
        raise UpdateError("The manifest has no valid SHA-256 for the archive.")
    archive = urllib.parse.urljoin(url, str(manifest.get("url") or ""))
    if not manifest.get("url"):
        raise UpdateError("The manifest has no archive url.")
    check_url(archive)
    return {"version": manifest["version"], "sha256": digest, "url": archive, "notes": str(manifest.get("notes") or "")[:2000]}


def newer(candidate, current):
    try:
        return parse_version(candidate) > parse_version(current)
    except UpdateError:
        return True  # current unknown: offer it, the owner decides


def download(manifest, dest, opener=safe_urlopen):
    """Fetch the archive into dest, verify SHA-256, return its path. A mismatch deletes it and raises Mismatch."""
    dest = Path(dest)
    dest.mkdir(parents=True, exist_ok=True)
    name = re.sub(r"[^A-Za-z0-9._-]", "_", Path(urllib.parse.urlsplit(manifest["url"]).path).name) or "iris-update.tar.gz"
    if not name.endswith((".tar.gz", ".tgz")):
        raise UpdateError("The archive must be a .tar.gz or .tgz file.")
    target, part = dest / name, dest / (name + ".part")
    hasher, size = hashlib.sha256(), 0
    check_url(manifest["url"])
    try:
        with opener(manifest["url"], timeout=TIMEOUT) as response, open(part, "wb") as out:
            while True:
                chunk = response.read(1024 * 1024)
                if not chunk:
                    break
                size += len(chunk)
                if size > MAX_ARCHIVE:
                    raise UpdateError("The download is larger than the allowed size.")
                hasher.update(chunk)
                out.write(chunk)
        if hasher.hexdigest() != manifest["sha256"]:
            raise Mismatch(f"SHA-256 mismatch: expected {manifest['sha256']}, got {hasher.hexdigest()}. Download deleted.")
        os.replace(part, target)
    finally:
        if part.exists():
            part.unlink()
    return target


def main(argv=None, out=sys.stdout, err=sys.stderr, opener=safe_urlopen):
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("command", choices=("check", "download"))
    parser.add_argument("--manifest")
    parser.add_argument("--dest")
    parser.add_argument("--current")
    parser.add_argument("--force", action="store_true", help="download even when the version is not newer")
    args = parser.parse_args(argv)
    url = manifest_url(args.manifest)
    if not url:
        print("No update source is configured (--manifest, $IRIS_UPDATE_MANIFEST or setting linux_update_manifest_url). "
              "Nothing to do.", file=out)
        return 0
    try:
        manifest = load_manifest(check_url(url), opener)
        current = args.current if args.current is not None else current_version()
        has_update = newer(manifest["version"], current) if current else True
        print(f"installed: {current or 'unknown'}\navailable: {manifest['version']}\n"
              f"{'update available' if has_update else 'up to date'}", file=out)
        if args.command == "check" or (not has_update and not args.force):
            return 0
        path = download(manifest, args.dest or data_dir() / "updates", opener)
        print(f"downloaded and verified (SHA-256 ok): {path}\nInstall it yourself: scripts/linux/install.sh --update "
              f"--source {path}", file=out)
        return 0
    except Mismatch as error:
        print(f"ERROR: {error}", file=err)
        return 3
    except (UpdateError, OSError) as error:
        print(f"ERROR: {error}", file=err)
        return 1


if __name__ == "__main__":
    sys.exit(main())
