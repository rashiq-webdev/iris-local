"""Release metadata for the Desktop's manual update check."""

import re

import httpx

from . import version

RELEASES = "https://github.com/rashiq-webdev/iris-local/releases"
# The list, not ".../releases/latest": that one leaves out every beta (the rule: jarvis_core/version.py).
LIST = "https://api.github.com/repos/rashiq-webdev/iris-local/releases?per_page=30"
# The repository was renamed from rashiq-webdev/jarvis. GitHub redirects the old name, and releases published before
# the rename can still carry old-name URLs, so both prefixes are trusted (nothing else is).
LEGACY_RELEASES = "https://github.com/rashiq-webdev/jarvis/releases"
TRUSTED_RELEASES = (RELEASES, LEGACY_RELEASES)
MAX_REDIRECTS = 3
INSTALLER = "_x64-setup.exe"


def current():
    return version.current()[0]


def _trusted(url, section):
    return isinstance(url, str) and any(url.startswith(base + section) for base in TRUSTED_RELEASES)


def _fetch(get=httpx.get):
    """GET the newest releases, following GitHub's rename redirect by hand and only to https://api.github.com/."""
    url = LIST
    for _ in range(MAX_REDIRECTS + 1):
        reply = get(url, headers={"User-Agent": "Jarvis-Desktop"},
                    trust_env=False, timeout=5.0, follow_redirects=False)
        if reply.status_code not in (301, 302, 307, 308):
            return reply
        url = reply.headers.get("location", "")
        if not url.startswith("https://api.github.com/"):
            break
    raise httpx.TooManyRedirects("Untrusted or too many redirects")


def _asset(asset):
    if not isinstance(asset, dict):
        return None
    name, url = asset.get("name"), asset.get("browser_download_url")
    size, digest = asset.get("size"), asset.get("digest")
    if not isinstance(name, str) or not name.endswith((INSTALLER, ".apk")):
        return None
    if not isinstance(url, str) or not _trusted(url, "/download/"):
        return None
    if type(size) is not int or size < 0:
        return None
    if not isinstance(digest, str) or not re.fullmatch(r"sha256:[0-9a-fA-F]{64}", digest):
        return None
    return {"name": name, "size": size, "sha256": digest[7:].lower(), "url": url}


def _for_windows(release):
    assets = release.get("assets")
    return isinstance(assets, list) and any(
        isinstance(asset, dict) and str(asset.get("name")).endswith(INSTALLER)
        and _trusted(asset.get("browser_download_url"), "/download/") for asset in assets)


def check(fetch=_fetch):
    """Check once. The injectable fetch returns an httpx.Response.

    known: whether this copy can say which version it is. newer: None when that can't be told (then latest is shown anyway).
    """
    installed, known = version.current()
    result = {"current": installed, "known": known, "latest": None, "newer": False, "url": None, "assets": []}
    try:
        reply = fetch()
        if reply.status_code == 404:
            return result
        reply.raise_for_status()
        releases = reply.json()
        if not isinstance(releases, list):
            raise ValueError("Invalid release metadata")
    except (httpx.HTTPError, OSError, ValueError):
        return {**result, "error": "Couldn't reach GitHub."}

    release, result["newer"] = version.pick(releases, installed, known, _for_windows)
    if release is None:
        return result
    url = release.get("html_url")
    result["latest"] = release["tag_name"].removeprefix("v")
    result["url"] = url if _trusted(url, "/tag/") else RELEASES
    result["assets"] = [item for asset in release["assets"] if (item := _asset(asset)) is not None]
    return result
