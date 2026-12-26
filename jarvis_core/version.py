"""The full version of Iris, and which published release is an update for it. Standard library only (build scripts use it).

The version has one source, two small files at the top of the repository:
- VERSION: the number, "2.0.0". The Windows installer, Tauri and Cargo carry only this. It must stay a plain number there: the
  installer compares versions, and "2.0.0-beta.5" over an installed "2.0.0" (every beta so far) would be called older.
- PRERELEASE: "beta.5" (or "beta.4.1") for a beta, "final" for a finished release. It is always present, so a missing or
  unreadable file means "unknown" (Betas 1 to 4 installed no such file) and is never taken for a finished release.

The rule for updates, shared with the Android app, is written with its test cases in tests/fixtures/update_rule.json.
"""

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FINAL = "final"
_NUMBER = r"(0|[1-9][0-9]{0,8})"
_BASE = re.compile(rf"{_NUMBER}\.{_NUMBER}\.{_NUMBER}")
_BETA = re.compile(rf"beta\.{_NUMBER}(?:\.{_NUMBER})?")
_FULL = re.compile(rf"v?({_BASE.pattern})(?:-({_BETA.pattern}))?")


def _read(name, root):
    try:
        return (Path(root) / name).read_text(encoding="utf-8").strip()
    except (OSError, ValueError):
        return ""


def current(root=ROOT):
    """(version, known): ("2.0.0-beta.5", True), ("2.0.0", True) for a finished release, ("2.0.0", False) when it can't be told."""
    base, pre = _read("VERSION", root), _read("PRERELEASE", root)
    if _BETA.fullmatch(pre):
        return f"{base}-{pre}", bool(_BASE.fullmatch(base))
    return base, pre == FINAL and bool(_BASE.fullmatch(base))


def for_release(root=ROOT):
    """The full version for a build that will be published. ValueError when the two files don't say it clearly."""
    text, known = current(root)
    if not known:
        raise ValueError('The version is not set. VERSION must hold a number like 2.0.0, and PRERELEASE "beta.5" for a beta or '
                         f'"{FINAL}" for a finished release.')
    return text


def key(text):
    """What versions are ordered by, or None: beta.4 < beta.4.1 < beta.5 < the finished version < the next number."""
    match = _FULL.fullmatch(text) if isinstance(text, str) else None
    if match is None:
        return None
    major, minor, patch, beta, number, fix = match.group(2, 3, 4, 5, 6, 7)
    return int(major), int(minor), int(patch), 0 if beta else 1, int(number or 0), int(fix or 0)


def is_beta(text):
    found = key(text)
    return found is not None and found[3] == 0


def pick(releases, installed, known, usable):
    """(release, newer): the newest release this copy may be offered, or None. newer is None when it can't be told.

    `usable(release)` says whether the release has a file for this platform.
    """
    betas = not known or is_beta(installed)  # a copy that can't name its beta is one of the first betas
    offered = [release for release in releases if isinstance(release, dict) and not release.get("draft")
               and key(release.get("tag_name")) and (betas or not is_beta(release["tag_name"]))
               and (is_beta(release["tag_name"]) or not release.get("prerelease")) and usable(release)]
    if not offered:
        return None, False
    best = max(offered, key=lambda release: key(release["tag_name"]))
    latest, mine = key(best["tag_name"]), key(installed)
    if mine is None:
        return best, None
    if known:
        return best, latest > mine
    return best, None if latest[:3] == mine[:3] else latest > mine


if __name__ == "__main__":
    try:
        print(for_release())
    except ValueError as error:
        sys.exit(str(error))
