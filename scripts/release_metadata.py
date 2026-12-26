"""Write website/data/releases.json from a PUBLISHED GitHub Release (launch milestone E).

    python scripts/release_metadata.py TAG [--repo OWNER/NAME] [--channel stable|beta|nightly] [--download]

Reads the release with `gh api repos/OWNER/NAME/releases/tags/TAG` (needs the GitHub CLI, signed in), takes only the
files attached to it, at their real GitHub download URLs, and records each one's size and SHA-256: GitHub's own
checksum of the asset (its "digest"), or with --download, the hash of the downloaded file (also checked against the
digest when there is one). Nothing is typed in by hand, drafts are refused, and files the website doesn't list (source
archives, checksum files) are skipped. The newest release comes first; an existing entry for the same version is
replaced. When the release has a SHA256SUMS.txt, its address is recorded too, and each file it lists is marked; a checksum
there that differs from GitHub's stops the run.
"""
import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "website" / "data" / "releases.json"
CHECKSUMS = "SHA256SUMS.txt"
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

# What the download page lists: file name pattern -> (platform, kind, requirements).
KINDS = [
    (re.compile(r".*_x64-setup\.exe$", re.I), "windows", "EXE installer", "Windows 10 22H2 or 11, x64"),
    (re.compile(r".*\.msi$", re.I), "windows", "MSI", "Windows 10 22H2 or 11, x64"),
    (re.compile(r".*\.apk$", re.I), "android", "APK", "Android 8.0+"),
    (re.compile(r"^iris-[0-9][\w.+-]*-linux\.tar\.gz$", re.I), "linux", "tar.gz", "Ubuntu 22.04+, x86_64"),
]


def gh_release(repo, tag):
    encoded_tag = urllib.parse.quote(tag, safe="")
    output = subprocess.run(["gh", "api", f"repos/{repo}/releases/tags/{encoded_tag}"], capture_output=True, text=True,
                            encoding="utf-8", check=True, creationflags=NO_WINDOW).stdout
    return json.loads(output)


def _download_sha256(url):
    digest = hashlib.sha256()
    with urllib.request.urlopen(url, timeout=60) as response:  # noqa: S310 - a GitHub Release asset URL
        for chunk in iter(lambda: response.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def entry(release, repo, channel, download=False, fetch=_download_sha256):
    """The website's record for one GitHub Release (the API's JSON)."""
    if release.get("draft"):
        raise SystemExit("That release is a draft: publish it first.")
    prefix = f"https://github.com/{repo}/releases/download/"
    assets = []
    for asset in release.get("assets", []):
        name, url = asset["name"], asset["browser_download_url"]
        match = next(((platform, kind, needs) for pattern, platform, kind, needs in KINDS if pattern.match(name)), None)
        if match is None:
            continue
        if not url.startswith(prefix):
            raise SystemExit(f"{name}: its URL isn't a {repo} release download.")
        digest = str(asset.get("digest") or "")
        known = digest.split(":", 1)[1].lower() if digest.startswith("sha256:") else ""
        sha256 = known
        if download or not known:
            sha256 = fetch(url)
            if known and sha256 != known:
                raise SystemExit(f"{name}: the downloaded file doesn't match GitHub's checksum.")
        platform, kind, needs = match
        assets.append({"platform": platform, "kind": kind, "name": name, "url": url, "size_bytes": int(asset["size"]),
                       "sha256": sha256, "requires": needs})
    if not assets:
        raise SystemExit("That release has no Windows installer or Android APK attached.")
    return {"version": release["tag_name"].lstrip("v"), "date": str(release.get("published_at") or "")[:10],
            "channel": channel, "notes_url": release["html_url"], "assets": assets}


def _download_text(url):
    with urllib.request.urlopen(url, timeout=60) as response:  # noqa: S310 - a GitHub Release asset URL
        return response.read(1 << 20).decode("utf-8")


def add_checksums(item, release, repo, fetch=_download_text):
    """Record the release's own checksum file, and which of the listed files it really covers."""
    url = next((asset["browser_download_url"] for asset in release.get("assets", []) if asset["name"] == CHECKSUMS), "")
    if not url:
        return item
    if not url.startswith(f"https://github.com/{repo}/releases/download/"):
        raise SystemExit(f"{CHECKSUMS}: its URL isn't a {repo} release download.")
    lines = re.findall(r"^([0-9a-fA-F]{64}) [ *](.+?)\s*$", fetch(url), re.M)
    listed = {name: digest.lower() for digest, name in lines}
    for asset in item["assets"]:
        if asset["name"] in listed and listed[asset["name"]] != asset["sha256"]:
            raise SystemExit(f"{asset['name']}: {CHECKSUMS} doesn't match GitHub's checksum.")
    assets = [{**asset, "in_checksums_file": asset["name"] in listed} for asset in item["assets"]]
    return {**item, "checksums_url": url, "assets": assets}


def merge(existing, new):
    """Newest first; an existing entry for the same version is replaced."""
    kept = [item for item in existing.get("releases", []) if item.get("version") != new["version"]]
    releases = sorted([new, *kept], key=lambda item: item.get("date") or "", reverse=True)
    return {**existing, "releases": releases}


def write_releases(path, releases):
    temporary = tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False)
    temp_path = Path(temporary.name)
    try:
        with temporary:
            temporary.write(json.dumps(releases, indent=2) + "\n")
        os.replace(temp_path, path)
    finally:
        temp_path.unlink(missing_ok=True)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("tag")
    parser.add_argument("--repo", default="", help="OWNER/NAME (default: this checkout's GitHub repository)")
    parser.add_argument("--channel", default="beta", choices=("stable", "beta", "nightly"))
    parser.add_argument("--download", action="store_true", help="hash the downloaded files too")
    args = parser.parse_args(argv)
    repo = args.repo or subprocess.run(["gh", "repo", "view", "--json", "nameWithOwner", "-q", ".nameWithOwner"],
                                       capture_output=True, text=True, check=True, cwd=ROOT,
                                       creationflags=NO_WINDOW).stdout.strip()
    release = gh_release(repo, args.tag)
    new = add_checksums(entry(release, repo, args.channel, args.download), release, repo)
    existing = json.loads(OUT.read_text(encoding="utf-8"))
    write_releases(OUT, merge(existing, new))
    print(f"{OUT.relative_to(ROOT)}: {new['version']} with {len(new['assets'])} file(s).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
