"""Scan a directory, export or release artifact for secrets and personal data (release-candidate prep). Read-only.

    python scripts/release_privacy_scan.py PATH... [--allowlist FILE] [--private-list FILE] [--include-git]
                                          [--min-severity low|medium|high] [--json] [--no-excerpt]

PATH is a folder, a file or an archive (.zip .apk .aab .jar .whl: members are read, one level deep). Exit 1 when any
finding is left after the allowlist, 0 when clean, 2 on a usage error. Output names the rule, the relative path and
the line, and a MASKED excerpt: matched text is replaced by a marker, never printed. A match of a value in the owner's
private list (default %LOCALAPPDATA%\\OpenJarvisLocal\\release-private.txt, if it exists) is reported as that list's
line number only; the file itself is never echoed.

It complements scripts/check_release_privacy.py (which looks for the owner's exact values) with generic rules:
  secrets   private-key blocks, cloud/VCS/AI-provider token formats, JWTs, quoted high-entropy credentials
  personal  user-profile paths (C:\\Users\\<name>, /Users/<name>, /home/<name>) other than placeholders, e-mail
            addresses, Tailscale addresses (100.64.0.0/10 and *.ts.net names), 10.77.x.x addresses
  files     .env, keystores, certificates and private keys, the files export_public_repo.py keeps private
Heuristics will have false positives. Every allowlist entry must say why (scripts/release_privacy_allowlist.toml).
"""
import argparse
import fnmatch
import io
import json
import math
import os
import re
import sys
import tomllib
import zipfile
from pathlib import Path

SKIP_DIRS = {".git", "node_modules", "__pycache__", ".venv", "venv", "target", ".gradle", ".pytest_cache"}
ARCHIVES = {".zip", ".apk", ".aab", ".jar", ".whl"}
MAX_FILE = 64 * 1024 * 1024
MAX_MEMBER = 64 * 1024 * 1024
SEVERITY = {"low": 0, "medium": 1, "high": 2}
DEFAULT_PRIVATE_LIST = Path(os.environ.get("LOCALAPPDATA", ".")) / "OpenJarvisLocal" / "release-private.txt"
DEFAULT_ALLOWLIST = Path(__file__).resolve().parent / "release_privacy_allowlist.toml"

# --- file-name rules: (rule, severity, glob on the file name or relative path, case-insensitive) ---------------------
FILE_RULES = [
    ("env-file", "high", [".env", "*.env", ".env.*"], [".env.example", ".env.sample", ".env.template"]),
    ("keystore", "high", ["*.jks", "*.keystore", "*.p12", "*.pfx"], []),
    ("private-key-file", "high", ["*.pem", "*.key", "id_rsa", "id_ed25519", "id_ecdsa", "*.ppk"], []),
    ("private-file", "high", ["unlock_agent.py", "setup-unlock.ps1", "setup-boot-start.ps1", "secure_desktop_probe.py",
                               "run-secure-desktop-probe.ps1", "trust-phone.ps1", "release-private.txt",
                               "client-key.txt", "contacts.json", "settings.local.json", "backup/*",
                               "*/backup/*", "MORNING_REPORT_*.md", "*.sqlite3"], []),
    ("machine-local-config", "medium", ["local.properties"], []),
]


def _compile(rules):
    return [(name, severity, re.compile(pattern, flags)) for name, severity, pattern, flags in rules]


_B = r"(?<![A-Za-z0-9_])"
CONTENT_RULES = _compile([
    ("private-key-block", "high", r"-----BEGIN (?:RSA |EC |DSA |OPENSSH |PGP |ENCRYPTED )?PRIVATE KEY(?: BLOCK)?-----", 0),
    ("aws-access-key", "high", _B + r"(?:AKIA|ASIA)[0-9A-Z]{16}(?![A-Za-z0-9])", 0),
    ("github-token", "high", _B + r"(?:gh[pousr]_[A-Za-z0-9]{36,}|github_pat_[A-Za-z0-9_]{50,})", 0),
    ("anthropic-key", "high", _B + r"sk-ant-[A-Za-z0-9_\-]{20,}", 0),
    ("openai-key", "high", _B + r"sk-(?:proj-)?[A-Za-z0-9_\-]{40,}", 0),
    ("google-api-key", "high", _B + r"AIza[0-9A-Za-z_\-]{35}(?![0-9A-Za-z_\-])", 0),
    ("slack-token", "high", _B + r"xox[abprs]-[A-Za-z0-9-]{10,}", 0),
    ("stripe-key", "high", _B + r"(?:sk|rk)_live_[A-Za-z0-9]{16,}", 0),
    ("huggingface-token", "high", _B + r"hf_[A-Za-z0-9]{34,}", 0),
    ("tailscale-key", "high", _B + r"tskey-[a-z]+-[A-Za-z0-9\-]{16,}", 0),
    ("telegram-bot-token", "high", r"(?<![0-9A-Za-z])[0-9]{8,10}:[A-Za-z0-9_\-]{35}(?![A-Za-z0-9_\-])", 0),
    ("jwt", "high", r"\beyJ[A-Za-z0-9_\-]{10,}\.eyJ[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}", 0),
    ("user-profile-path", "high",
     r"(?:(?<![A-Za-z])[A-Za-z]:[\\/]+Users[\\/]+|(?<![A-Za-z0-9_.\-])/Users/|(?<![A-Za-z0-9_.\-])/home/)"
     r"(?P<user>[^\\/\s\"'<>|:*?`()\[\]{},;]+)", re.I),
    ("tailscale-ip", "high",
     r"(?<![\d.])100\.(?:6[4-9]|[7-9]\d|1[01]\d|12[0-7])\.\d{1,3}\.\d{1,3}(?![\d]|\.\d)", 0),
    ("tailscale-hostname", "high", r"\b[a-z0-9][a-z0-9\-]*(?:\.[a-z0-9][a-z0-9\-]*)?\.ts\.net\b", re.I),
    ("lan-10-77", "medium", r"(?<![\d.])10\.77\.\d{1,3}\.\d{1,3}(?![\d]|\.\d)", 0),
    ("email", "medium", r"(?<![A-Za-z0-9._%+\-])[A-Za-z0-9._%+\-]+@[A-Za-z0-9\-]+(?:\.[A-Za-z0-9\-]+)*\.[A-Za-z]{2,}", 0),
    ("quoted-credential", "medium",
     r"""(?i)\b(?:api[_\-]?key|secret(?:[_\-]?key)?|access[_\-]?token|auth[_\-]?token|token|passw(?:or)?d|pwd)\b"""
     r"""["']?\s*[:=]\s*["'](?P<value>[^"'\s]{12,})["']""", 0),
])
# Rules too noisy for binary data (byte soup): only the structural ones run on binary content.
BINARY_RULES = {"private-key-block", "aws-access-key", "github-token", "anthropic-key", "openai-key", "google-api-key",
                "slack-token", "stripe-key", "huggingface-token", "tailscale-key", "jwt", "user-profile-path",
                "tailscale-hostname"}
PLACEHOLDER_USERS = {"public", "default", "default user", "all users", "user", "username", "you", "your-name",
                     "yourname", "name", "me", "example", "runner", "administrator", "%username%", "$user", "<user>",
                     "{user}", "{username}", "$env", "profile", "someone", "jarvis", "x", "foo", "$home", "~", "..",
                     "ubuntu", "vagrant", "pi", "root", "home", "windows"}
EMAIL_SKIP_DOMAINS = {"example.com", "example.org", "example.net", "localhost", "test.com", "invalid", "email.com"}
EMAIL_SKIP_LOCAL = ("noreply", "no-reply", "donotreply", "user@", "name@", "you@", "your")
PLACEHOLDER_WORDS = ("example", "your", "changeme", "placeholder", "xxxx", "dummy", "sample", "fake", "redacted",
                     "<", ">", "${", "{{", "%s", "%(", "todo", "token_here", "secret_here", "password", "passw0rd",
                     "abcdef", "123456", "env", "getenv", "none", "null", "***")
# Well-known public constants that look like personal data but are not.
PUBLIC_VALUES = {"100.100.100.100"}  # Tailscale MagicDNS resolver


# ---------------------------------------------------------------------------------------------------------------
def entropy(text):
    if not text:
        return 0.0
    counts = {}
    for ch in text:
        counts[ch] = counts.get(ch, 0) + 1
    return -sum(n / len(text) * math.log2(n / len(text)) for n in counts.values())


def load_allowlist(path):
    """[{rule, path, match(optional regex), reason}] from a TOML file; every entry must carry a reason."""
    path = Path(path)
    if not path.is_file():
        return []
    entries = tomllib.loads(path.read_text(encoding="utf-8")).get("allow", [])
    for index, entry in enumerate(entries, 1):
        if not str(entry.get("reason", "")).strip():
            raise ValueError(f"allowlist entry {index} ({entry.get('rule', '?')}) has no reason")
        if not entry.get("rule") or not entry.get("path"):
            raise ValueError(f"allowlist entry {index} needs 'rule' and 'path'")
        entry.setdefault("_used", 0)
    return entries


def load_private(path):
    values = []
    try:
        for number, line in enumerate(Path(path).read_text(encoding="utf-8").splitlines(), 1):
            line = line.strip()
            if line and not line.startswith("#"):
                values.append((number, line.lower()))
    except OSError:
        return None
    return values


def _mask(label):
    return f"[{label}]"


def _check_match(rule, match, line):
    """True if a regex match is a real finding (filters placeholders and public constants)."""
    text = match.group(0)
    if rule == "user-profile-path":
        user = match.group("user").strip().lower()
        return user not in PLACEHOLDER_USERS and not user.startswith(("<", "%", "$", "{", "..", "~"))
    if rule == "tailscale-ip":
        return text not in PUBLIC_VALUES
    if rule == "email":
        local, _, domain = text.lower().rpartition("@")
        if re.search(r"[a-z][a-z0-9+.\-]*://[^\s/@]*$", line[:match.start()], re.I):
            return False  # URL user:password@host, not a mailbox
        if domain in EMAIL_SKIP_DOMAINS or domain.endswith((".invalid", ".example", ".test", ".localhost")) or any(local.startswith(p.rstrip("@")) for p in EMAIL_SKIP_LOCAL[:3]):
            return False
        # file names such as logo@2x.png are not addresses
        return not re.search(r"\.(?:png|jpe?g|gif|webp|svg|ico|woff2?|ttf)$", text.lower())
    if rule == "quoted-credential":
        value = match.group("value")
        lowered = value.lower()
        if any(word in lowered for word in PLACEHOLDER_WORDS) or re.search(r"[(){}\[\]\\/]|\.\w+\(", value):
            return False
        if re.search(r"os\.environ|getenv|environ\[|process\.env|System\.getenv", line):
            return False
        has_alpha, has_digit = bool(re.search(r"[A-Za-z]", value)), bool(re.search(r"\d", value))
        return entropy(value) >= 3.4 and has_alpha and has_digit
    return True


def scan_text(text, private=None, binary=False):
    """[(rule, severity, line number, masked excerpt, matched text)] for a text. matched text is for allowlisting only."""
    findings = []
    for number, line in enumerate(text.splitlines() or [text], 1):
        spans = []
        for rule, severity, regex in CONTENT_RULES:
            if binary and rule not in BINARY_RULES:
                continue
            for match in regex.finditer(line):
                if _check_match(rule, match, line):
                    spans.append((match.start(), match.end(), rule, severity, match.group(0)))
        if private:
            lowered = line.lower()
            for list_line, value in private:
                start = lowered.find(value)
                if start != -1:
                    spans.append((start, start + len(value), f"private-list-line-{list_line}", "high",
                                  value))
        if spans:
            findings.extend(_line_findings(line, number, spans))
    return findings


def _line_findings(line, number, spans):
    spans = sorted(spans)
    # mask every matched span on the line so one finding's excerpt can not leak another
    pieces, cursor = [], 0
    for start, end, rule, _sev, _text in spans:
        if start < cursor:
            continue
        pieces.append(line[cursor:start])
        pieces.append(_mask(rule))
        cursor = end
    pieces.append(line[cursor:])
    excerpt = "".join(pieces).strip()
    if len(excerpt) > 110:
        first = excerpt.find("[")
        begin = max(0, first - 40)
        excerpt = ("..." if begin else "") + excerpt[begin:begin + 110] + "..."
    return [(rule, sev, number, excerpt, text) for _s, _e, rule, sev, text in spans]


def is_binary(data):
    chunk = data[:8192]
    return b"\x00" in chunk


def name_findings(relative):
    """[(rule, severity)] for a relative path, from the file-name rules."""
    out = []
    lowered = relative.lower().replace("\\", "/")
    base = lowered.rsplit("/", 1)[-1]
    for rule, severity, patterns, exceptions in FILE_RULES:
        if base in [e.lower() for e in exceptions]:
            continue
        if any(fnmatch.fnmatchcase(base, p.lower()) or fnmatch.fnmatchcase(lowered, p.lower()) for p in patterns):
            out.append((rule, severity))
    return out


class Finding(dict):
    pass


def _scan_blob(relative, data, private):
    results = []
    for rule, severity in name_findings(relative):
        results.append(Finding(rule=rule, severity=severity, path=relative, line=0, excerpt="(file name)", text=""))
    binary = is_binary(data)
    if binary and len(data) > 0:
        text = data.decode("latin-1")
        text_utf16 = None
        if b"U\x00s\x00e\x00r\x00s\x00" in data or b"-\x00-\x00-\x00-\x00-\x00B" in data:
            try:
                text_utf16 = data.decode("utf-16-le", errors="ignore")
            except Exception:
                text_utf16 = None
    else:
        text, text_utf16 = data.decode("utf-8", errors="replace"), None
    seen = set()
    for source in (text, text_utf16):
        if source is None:
            continue
        for rule, severity, number, excerpt, matched in scan_text(source, private, binary):
            key = (rule, number, matched)
            if key in seen:
                continue
            seen.add(key)
            results.append(Finding(rule=rule, severity=severity, path=relative, line=0 if binary else number,
                                   excerpt="(binary)" if binary else excerpt, text=matched))
    return results


def iter_files(paths, include_git=False):
    """(relative display name, Path) for every file under the given paths."""
    for given in paths:
        given = Path(given)
        if given.is_file():
            yield given.name, given
            continue
        for folder, dirs, files in os.walk(given):
            dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS or (include_git and d == ".git"))
            for name in sorted(files):
                path = Path(folder) / name
                yield path.relative_to(given).as_posix(), path


def scan_paths(paths, allowlist=None, private=None, include_git=False):
    """(findings after allowlist, allowed findings, notes). Notes name files that could not be read."""
    findings, allowed, notes = [], [], []
    for relative, path in iter_files(paths, include_git):
        try:
            size = path.stat().st_size
            if size > MAX_FILE:
                notes.append(f"{relative}: skipped (over {MAX_FILE >> 20} MB); name checked only")
                found = [Finding(rule=r, severity=s, path=relative, line=0, excerpt="(file name)", text="")
                         for r, s in name_findings(relative)]
            elif path.suffix.lower() in ARCHIVES and zipfile.is_zipfile(path):
                found = []
                with zipfile.ZipFile(path) as archive:
                    for info in archive.infolist():
                        member = f"{relative}!{info.filename}"
                        if info.is_dir():
                            continue
                        if info.file_size > MAX_MEMBER:
                            notes.append(f"{member}: skipped (large member)")
                            continue
                        found.extend(_scan_blob(member, archive.read(info), private))
            else:
                found = _scan_blob(relative, path.read_bytes(), private)
        except (OSError, zipfile.BadZipFile) as error:
            notes.append(f"{relative}: could not be read ({type(error).__name__})")
            continue
        for item in found:
            entry = _allow(item, allowlist or [])
            (allowed if entry else findings).append(item)
    return findings, allowed, notes


def _allow(item, allowlist):
    for entry in allowlist:
        if entry["rule"] != item["rule"] and entry["rule"] != "*":
            continue
        patterns = entry["path"] if isinstance(entry["path"], list) else [entry["path"]]
        if not any(fnmatch.fnmatchcase(item["path"], pattern) for pattern in patterns):
            continue
        pattern = entry.get("match")
        if pattern and not re.search(pattern, item["text"]):
            continue
        entry["_used"] = entry.get("_used", 0) + 1
        return entry
    return None


def summarize(findings):
    by_rule = {}
    for item in findings:
        by_rule[item["rule"]] = by_rule.get(item["rule"], 0) + 1
    return dict(sorted(by_rule.items()))


def report(findings, allowed, notes, allowlist, as_json=False, show_excerpt=True):
    stale = [e for e in allowlist if not e.get("_used")]
    if as_json:
        def clean(item):
            return {k: v for k, v in item.items() if k != "text"} | ({"excerpt": ""} if not show_excerpt else {})
        return json.dumps({"findings": [clean(i) for i in findings], "allowed": len(allowed),
                           "by_rule": summarize(findings), "notes": notes,
                           "unused_allowlist_entries": [f"{e['rule']} {e['path']}" for e in stale]},
                          indent=1, sort_keys=True)
    out = io.StringIO()
    for item in sorted(findings, key=lambda i: (-SEVERITY[i["severity"]], i["path"], i["line"], i["rule"])):
        where = f"{item['path']}:{item['line']}" if item["line"] else item["path"]
        out.write(f"{item['severity'].upper():6} {item['rule']:22} {where}\n")
        if show_excerpt and item["excerpt"] not in ("(file name)", "(binary)"):
            out.write(f"       {item['excerpt']}\n")
    for note in notes:
        out.write(f"note: {note}\n")
    for entry in stale:
        out.write(f"note: allowlist entry never used: {entry['rule']} {entry['path']}\n")
    counts = summarize(findings)
    out.write(f"{len(findings)} finding(s), {len(allowed)} allowed by the allowlist"
              + (": " + ", ".join(f"{k}={v}" for k, v in counts.items()) if counts else "") + "\n")
    return out.getvalue()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("paths", nargs="+")
    parser.add_argument("--allowlist", default=str(DEFAULT_ALLOWLIST))
    parser.add_argument("--private-list", default=None, help="owner's private values file (never printed)")
    parser.add_argument("--include-git", action="store_true")
    parser.add_argument("--min-severity", choices=sorted(SEVERITY, key=SEVERITY.get), default="low")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--no-excerpt", action="store_true")
    args = parser.parse_args(argv)
    for path in args.paths:
        if not Path(path).exists():
            print(f"error: {Path(path).name} does not exist", file=sys.stderr)
            return 2
    try:
        allowlist = load_allowlist(args.allowlist)
    except (ValueError, tomllib.TOMLDecodeError) as error:
        print(f"error: allowlist: {error}", file=sys.stderr)
        return 2
    private_path = Path(args.private_list) if args.private_list else DEFAULT_PRIVATE_LIST
    private = load_private(private_path) if private_path.is_file() else None
    if args.private_list and private is None:
        print("error: the private list could not be read", file=sys.stderr)
        return 2
    findings, allowed, notes = scan_paths(args.paths, allowlist, private, args.include_git)
    findings = [f for f in findings if SEVERITY[f["severity"]] >= SEVERITY[args.min_severity]]
    notes.insert(0, "owner private list: " + (f"used ({len(private)} entries)" if private else "not found, not checked"))
    sys.stdout.write(report(findings, allowed, notes, allowlist, args.json, not args.no_excerpt))
    return 1 if findings else 0


if __name__ == "__main__":
    sys.exit(main())
