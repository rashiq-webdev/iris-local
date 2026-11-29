"""Release metadata for the Desktop's manual update check."""

import re
from pathlib import Path

import httpx

RELEASES = "https://github.com/rashiq-webdev/jarvis/releases"
LATEST = "https://api.github.com/repos/rashiq-webdev/jarvis/releases/latest"
VERSION = Path(__file__).resolve().parents[1] / "VERSION"


def current():
    return VERSION.read_text(encoding="utf-8").strip()


def _fetch():
    return httpx.get(LATEST, headers={"User-Agent": "Jarvis-Desktop"},
                     trust_env=False, timeout=5.0, follow_redirects=False)


def _version(tag):
    """Compare numeric releases. Tags with prerelease suffixes are ignored."""
    if not isinstance(tag, str) or not re.fullmatch(r"v?[0-9]+\.[0-9]+\.[0-9]+", tag):
        return None
    try:
        return tuple(int(part) for part in tag.removeprefix("v").split("."))
    except ValueError:
        return None


def _asset(asset):
    if not isinstance(asset, dict):
        return None
    name, url = asset.get("name"), asset.get("browser_download_url")
    size, digest = asset.get("size"), asset.get("digest")
    if not isinstance(name, str) or not name.endswith(("_x64-setup.exe", ".apk")):
        return None
    if not isinstance(url, str) or not url.startswith(RELEASES + "/download/"):
        return None
    if type(size) is not int or size < 0:
        return None
    if not isinstance(digest, str) or not re.fullmatch(r"sha256:[0-9a-fA-F]{64}", digest):
        return None
    return {"name": name, "size": size, "sha256": digest[7:].lower(), "url": url}


def check(fetch=_fetch):
    """Check once. The injectable fetch returns an httpx.Response."""
    result = {"current": current(), "latest": None, "newer": False, "url": None, "assets": []}
    try:
        reply = fetch()
        if reply.status_code == 404:
            return result
        reply.raise_for_status()
        release = reply.json()
        if not isinstance(release, dict) or not isinstance(release.get("assets", []), list):
            raise ValueError("Invalid release metadata")
    except (httpx.HTTPError, OSError, ValueError):
        return {**result, "error": "Couldn't reach GitHub."}

    tag = release.get("tag_name")
    latest, installed = _version(tag), _version(result["current"])
    if release.get("draft") or release.get("prerelease") or latest is None:
        return result
    url = release.get("html_url")
    result["latest"] = tag.removeprefix("v")
    result["newer"] = installed is not None and latest > installed
    result["url"] = url if isinstance(url, str) and url.startswith(RELEASES + "/tag/") else RELEASES
    result["assets"] = [item for asset in release.get("assets", []) if (item := _asset(asset)) is not None]
    return result
