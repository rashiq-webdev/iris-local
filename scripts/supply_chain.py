"""Shared supply-chain collectors and licence classification (release-candidate prep).

Used by scripts/license_audit.py and scripts/make_sbom.py. Nothing here touches the network, writes outside its
caller's chosen output, or records absolute paths, host names or user names. It does not replace
scripts/third_party_notices.py (which generates THIRD_PARTY_NOTICES.md); it covers what that file does not: the
native/ Rust workspace, the Android direct dependencies, tracked binary assets, model catalogs and drift checks.

A component is a dict:
    ecosystem  pypi | cargo | npm | maven | asset | model
    name, version, group (maven only, else "")
    licence    the raw licence text as declared (may be "")
    licence_source  where the licence text came from (metadata | classifier | lockfile-only | declared | catalog)
    scope      shipped | dev | user-installed | downloaded | optional | build
    origin     which manifest/lockfile it came from (repo-relative)
    hash       optional (alg, hex)
    note       free text
"""
import base64
import os
import json
import re
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

# ---------------------------------------------------------------------------------------------------------------
# Licence classification
# ---------------------------------------------------------------------------------------------------------------
PERMISSIVE, WEAK, STRONG, NONCOMMERCIAL, RESTRICTED, UNKNOWN = (
    "permissive", "weak-copyleft", "strong-copyleft", "non-commercial", "restricted-terms", "unknown")
RANK = {PERMISSIVE: 0, WEAK: 1, STRONG: 2, NONCOMMERCIAL: 3, RESTRICTED: 4, UNKNOWN: 5}
FLAGGED = {WEAK, STRONG, NONCOMMERCIAL, RESTRICTED, UNKNOWN}

# Order matters: the first matching rule wins, so the narrower names (LGPL, AGPL, NC) come before the broad ones.
_RULES = [
    (NONCOMMERCIAL, r"(?:\bcc[- ]?by[- ]?(?:sa[- ]?)?nc|non[- ]?commercial|research[- ]?(?:only|licen[cs]e)|\bnc\b)"),
    (RESTRICTED, r"(?:nvidia|proprietary|livekit model|llama|gemma|rail\b|open rail|terms of use|community licen[cs]e|"
                 r"commercial licen[cs]e|all rights reserved|eula|custom)"),
    (STRONG, r"(?:\bagpl|affero|\bsspl|(?<![l])\bgpl|gnu general public|\bcc[- ]?by[- ]?sa|eupl)"),
    (WEAK, r"(?:\blgpl|lesser general public|library general public|\bmpl|mozilla public|\bepl\b|eclipse public|"
           r"\bcddl|\bms-rl|\bcpl\b|common public)"),
    (PERMISSIVE, r"(?:^mit(?:-0|-cmu)?$|\bmit\b|mit licen|\bapache|\bbsd|\bisc\b|\bzlib\b|unlicense|\b0bsd\b|\bcc0|"
                 r"public domain|\bbsl-1|boost software|\bunicode|\bpsf\b|python software foundation|python-2|"
                 r"\bofl\b|open font|sil open|cdla-permissive|\bhpnd\b|\bwtfpl\b|\bncsa\b|blue ?oak|\bapache-2|"
                 r"\bcc-by-4|\bcc by 4|artistic|\bzope|\bzpl\b|\bpil\b|historical permission|\bflask\b|\bcnri\b)"),
]
_RULES = [(category, re.compile(pattern, re.I)) for category, pattern in _RULES]
_TOKEN = re.compile(r"\s*(\(|\)|\bAND\b|\bOR\b)\s*", re.I)


def _atom(text):
    """Category of one licence name (no AND/OR inside). Exceptions (WITH ...) never loosen the base licence."""
    text = re.split(r"\bWITH\b", text, maxsplit=1, flags=re.I)[0].strip().strip("'\"")
    if not text:
        return UNKNOWN
    for category, rule in _RULES:
        if rule.search(text):
            return category
    return UNKNOWN


def _add_term(terms, value, expecting_term):
    """Add a term. Two terms with no operator between them ("MIT (GPL-3.0 for bundled parts)") are one: the most
    restrictive recognised category wins, so a note in brackets can only tighten a licence, never loosen it."""
    if expecting_term or not terms:
        terms.append(value)
    elif terms[-1] == UNKNOWN:
        terms[-1] = value
    elif value != UNKNOWN:
        terms[-1] = max(terms[-1], value, key=RANK.get)


def _add_term(terms, value, expecting_term):
    """Add a term. Two terms with no operator between them ("MIT (GPL-3.0 for bundled parts)") are one: the most
    restrictive recognised category wins, so a note in brackets can only tighten a licence, never loosen it."""
    if expecting_term or not terms:
        terms.append(value)
    elif terms[-1] == UNKNOWN:
        terms[-1] = value
    elif value != UNKNOWN:
        terms[-1] = max(terms[-1], value, key=RANK.get)


def _parse(tokens, pos):
    """Recursive SPDX-ish evaluation. OR = the most permissive alternative, AND = the most restrictive."""
    terms, ops = [], []
    expecting_term = True
    while pos < len(tokens):
        token = tokens[pos]
        upper = token.upper()
        if token == ")":
            break
        if token == "(":
            value, pos = _parse(tokens, pos + 1)
            if pos >= len(tokens) or tokens[pos] != ")":
                return UNKNOWN, len(tokens)  # unbalanced: do not guess
            _add_term(terms, value, expecting_term)
            expecting_term = False
        elif upper in ("AND", "OR"):
            ops.append(upper)
            expecting_term = True
        else:
            _add_term(terms, _atom(token), expecting_term)
            expecting_term = False
        pos += 1
    if expecting_term and terms:
        return UNKNOWN, pos  # trailing operator
    if not terms:
        return UNKNOWN, pos
    # AND binds tighter than OR.
    groups, current = [], [terms[0]]
    for op, term in zip(ops, terms[1:]):
        if op == "AND":
            current.append(term)
        else:
            groups.append(current)
            current = [term]
    groups.append(current)
    group_values = [max(group, key=RANK.get) for group in groups]
    return min(group_values, key=RANK.get), pos


def classify(licence, ecosystem=""):
    """Category of a licence string or SPDX expression. Empty, 'see the package' and long free text are unknown.

    Cargo's old style 'MIT/Apache-2.0' means OR. Anything over 120 characters or spanning lines is licence text,
    not a name, and is not guessed at.
    """
    text = (licence or "").strip()
    if not text or len(text) > 120 or "\n" in text:
        return UNKNOWN
    if re.search(r"\bsee (?:the )?(?:package|crate|licen[cs]e)|\bunknown\b|\bunlicensed\b|\bother\b|^none$", text, re.I):
        return UNKNOWN
    if ecosystem == "cargo" and "/" in text and not re.search(r"\bOR\b|\bAND\b", text):
        text = text.replace("/", " OR ")
    tokens = [t for t in _TOKEN.split(text) if t and t.strip()]
    tokens = [t.strip() for t in tokens]
    value, pos = _parse(tokens, 0)
    if pos < len(tokens):  # a stray ')' left over
        return UNKNOWN
    return value


def is_flagged(category):
    return category in FLAGGED


# Valid SPDX ids we emit as CycloneDX `license.id`. Anything else becomes `license.name` (or an expression).
_KNOWN_SPDX = {
    "MIT", "MIT-0", "Apache-2.0", "BSD-2-Clause", "BSD-3-Clause", "ISC", "Zlib", "Unlicense", "0BSD", "CC0-1.0",
    "BSL-1.0", "MPL-2.0", "LGPL-2.1", "LGPL-2.1-only", "LGPL-2.1-or-later", "LGPL-3.0", "LGPL-3.0-only",
    "LGPL-3.0-or-later", "GPL-2.0", "GPL-2.0-only", "GPL-2.0-or-later", "GPL-3.0", "GPL-3.0-only",
    "GPL-3.0-or-later", "AGPL-3.0", "AGPL-3.0-only", "AGPL-3.0-or-later", "OFL-1.1", "Unicode-3.0",
    "Unicode-DFS-2016", "CC-BY-4.0", "CC-BY-NC-4.0", "CC-BY-NC-SA-4.0", "Python-2.0", "PSF-2.0", "EPL-2.0",
    "BSD-1-Clause", "BlueOak-1.0.0", "CDLA-Permissive-2.0", "NCSA", "HPND", "WTFPL", "Artistic-2.0",
}
# Checked against the official bom-1.5 spdx.schema.json enum (all other ids in _KNOWN_SPDX are in it).
_NOT_IN_CDX15_ENUM = {"Unicode-3.0"}
_KNOWN_SPDX_LOWER = {s.lower(): s for s in _KNOWN_SPDX}


def cyclonedx_licence(licence, ecosystem=""):
    """The CycloneDX 1.5 `licenses` array for a raw licence string. Returns [] when nothing is declared.

    One valid SPDX id -> {"license": {"id": ...}}; an SPDX expression (AND/OR/WITH, or Cargo's '/') -> one
    {"expression": ...}; anything else -> {"license": {"name": ...}} (name text only, never licence bodies).
    """
    text = (licence or "").strip()
    if not text or len(text) > 120 or "\n" in text:
        return []
    if ecosystem == "cargo" and "/" in text and not re.search(r"\bOR\b|\bAND\b", text):
        text = text.replace("/", " OR ")
    if text.lower() in _KNOWN_SPDX_LOWER:
        spdx = _KNOWN_SPDX_LOWER[text.lower()]
        if spdx in _NOT_IN_CDX15_ENUM:  # valid SPDX, but CycloneDX 1.5's `id` enum predates it: name is allowed
            return [{"license": {"name": spdx}}]
        return [{"license": {"id": spdx}}]
    if _spdx_expression_ok(text):
        return [{"expression": text}]
    return [{"license": {"name": text}}]


def _spdx_expression_ok(text):
    """True for a plain SPDX expression whose every id is a known SPDX id (an operator must be present)."""
    words = [w for w in re.sub(r"[()]", " ", text).split() if w]
    if len(words) < 3:
        return False
    expect_id, saw_operator = True, False
    for word in words:
        if word.upper() in ("AND", "OR", "WITH"):
            if expect_id:
                return False
            expect_id, saw_operator = True, True
            continue
        base = word[:-1] if word.endswith("+") else word
        known = base.lower() in _KNOWN_SPDX_LOWER or base.endswith("-exception")
        if not expect_id or not known:
            return False
        expect_id = False
    return saw_operator and not expect_id


# ---------------------------------------------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------------------------------------------
def norm_py(name):
    return re.sub(r"[-_.]+", "-", name).lower()


def component(ecosystem, name, version="", licence="", licence_source="", scope="shipped", origin="", group="",
              hash_=None, note=""):
    return {"ecosystem": ecosystem, "name": name, "version": version or "", "group": group,
            "licence": (licence or "").strip(), "licence_source": licence_source, "scope": scope,
            "origin": origin, "hash": hash_, "note": note}


def _run(command, timeout=300, cwd=None):
    return subprocess.run(command, capture_output=True, text=True, encoding="utf-8", errors="replace",
                          timeout=timeout, cwd=cwd, creationflags=NO_WINDOW)


# ---------------------------------------------------------------------------------------------------------------
# Python
# ---------------------------------------------------------------------------------------------------------------
_DUMP = r"""
import importlib.metadata as m, json
out = []
for d in m.distributions():
    md = d.metadata
    first = ''
    for f in (d.files or []):
        text = str(f).replace(chr(92), '/')
        if '.dist-info/' in text and text.split('/')[-1].upper().startswith(('LICENSE', 'LICENCE', 'COPYING')):
            try:
                first = next((l.strip() for l in f.locate().read_text(errors='replace').splitlines() if l.strip()), '')[:80]
            except Exception:
                pass
            break
    out.append({'name': md.get('Name') or '', 'version': md.get('Version') or '', 'licfile': first,
                'expr': md.get('License-Expression') or '', 'license': (md.get('License') or '')[:400],
                'classifiers': [c for c in (md.get_all('Classifier') or []) if c.startswith('License ::')]})
print(json.dumps(out))
"""


def parse_lock(text):
    """{normalised name: (name, version)} from requirements.lock text."""
    pins = {}
    for line in text.splitlines():
        match = re.match(r"^([A-Za-z0-9_.\-]+)==([^\s;#]+)", line.strip())
        if match:
            pins[norm_py(match.group(1))] = (match.group(1), match.group(2))
    return pins


def installed_python(python):
    """[{name, version, expr, license, classifiers}] from a Python interpreter, via `python -I -c`."""
    done = _run([str(python), "-I", "-c", _DUMP], timeout=120)
    if done.returncode:
        raise RuntimeError("could not read the package list from the given Python")
    return json.loads(done.stdout)


# Packages whose metadata declares nothing usable, set by hand after reading what the wheel carries. Shown in the
# audit as "manual", never presented as metadata.
PY_OVERRIDES = {
    "espeakng-loader": ("MIT AND GPL-3.0-or-later",
                        "metadata declares no licence and the wheel has no licence file; it bundles the espeak-ng DLL "
                        "and data (GPL-3.0-or-later upstream). The MIT half (the loader code) is unverified"),
}


def _py_licence(record):
    """(licence text, source). PEP 639 expression first, then the short License field, then trove classifiers."""
    expr = (record.get("expr") or "").strip()
    if expr:
        return expr, "metadata"
    short = (record.get("license") or "").strip()
    if short and len(short) <= 80 and "\n" not in short and short.upper() != "UNKNOWN":
        return short, "metadata"
    first = (record.get("licfile") or "").strip()
    if first and not (record.get("classifiers")):
        return first, "licence-file"  # first line of the dist-info LICENSE, e.g. "MIT License"
    cls = [c.split("::")[-1].strip() for c in record.get("classifiers") or []]
    cls = [c for c in cls if c and not c.lower().startswith(("osi approved", "other/proprietary"))] or \
          [c.split("::")[-1].strip() for c in record.get("classifiers") or []]
    if cls:
        # Several classifiers usually mean a dual licence, but can also mean bundled parts: AND is the safe reading.
        return " AND ".join(dict.fromkeys(cls)), "classifier"
    return "", "none"


def python_components(root=ROOT, python=None, lock_name="requirements.lock"):
    """(components, findings). Pins come from requirements.lock; licences from `python` when given.

    Findings are drift between the interpreter's installed set and the lock (a package that is installed but
    unlocked, locked but missing, or at a different version).
    """
    lock = Path(root) / lock_name
    pins = parse_lock(lock.read_text(encoding="utf-8")) if lock.is_file() else {}
    installed = {}
    findings = []
    if python:
        for record in installed_python(python):
            if record["name"]:
                installed[norm_py(record["name"])] = record
        for key in sorted(set(installed) - set(pins)):
            findings.append(f"installed but not in {lock_name}: {installed[key]['name']} {installed[key]['version']}")
        for key in sorted(set(pins) - set(installed)):
            findings.append(f"in {lock_name} but not installed: {pins[key][0]} {pins[key][1]}")
        for key in sorted(set(pins) & set(installed)):
            if installed[key]["version"] != pins[key][1]:
                findings.append(f"version drift {pins[key][0]}: installed {installed[key]['version']}, "
                                f"lock {pins[key][1]}")
    rows = []
    for key in sorted(pins):
        name, version = pins[key]
        record = installed.get(key)
        licence, source = _py_licence(record) if record else ("", "lockfile-only")
        note = "" if record else "licence not read (no interpreter given)"
        if key in PY_OVERRIDES and (record and (not licence or source == "licence-file")):
            licence, note = PY_OVERRIDES[key]
            source = "manual"
        rows.append(component("pypi", name, version, licence, source, "user-installed", lock_name, note=note))
    return rows, findings


def native_libs(python):
    """Names of bundled shared libraries inside installed wheels (`*.libs` folders), without paths."""
    code = ("import site,sys,json,os\nout={}\n"
            "for base in site.getsitepackages():\n"
            "    if os.path.isdir(base):\n"
            "        for d in sorted(os.listdir(base)):\n"
            "            if d.endswith('.libs'):\n"
            "                out[d]=sorted(os.listdir(os.path.join(base,d)))\n"
            "print(json.dumps(out))\n")
    done = _run([str(python), "-I", "-c", code], timeout=120)
    return json.loads(done.stdout) if done.returncode == 0 and done.stdout.strip() else {}


_FFMPEG_PROBE = r"""
import glob, json, os, re, site
out = {}
for base in site.getsitepackages():
    for dll in sorted(glob.glob(os.path.join(base, 'av.libs', 'avcodec*.dll'))):
        data = open(dll, 'rb').read()
        match = re.search(rb'libavcodec license: ([^\x00]{1,60})', data)
        config = re.search(rb'--disable-static [^\x00]{0,3000}', data)
        text = config.group(0).decode('latin-1') if config else ''
        out = {'license': match.group(1).decode('latin-1') if match else '', 'config_found': bool(config),
               'enable_gpl': '--enable-gpl' in text, 'enable_nonfree': '--enable-nonfree' in text,
               'libx264': '--enable-libx264' in text, 'libx265': '--enable-libx265' in text}
        break
print(json.dumps(out))
"""


def ffmpeg_build_info(python):
    """What the avcodec DLL in the venv's PyAV wheel says about its own build ({} if there is none)."""
    done = _run([str(python), "-I", "-c", _FFMPEG_PROBE], timeout=120)
    try:
        return json.loads(done.stdout) if done.returncode == 0 and done.stdout.strip() else {}
    except ValueError:
        return {}


_FFMPEG_PROBE = r"""
import glob, json, os, re, site
out = {}
for base in site.getsitepackages():
    for dll in sorted(glob.glob(os.path.join(base, 'av.libs', 'avcodec*.dll'))):
        data = open(dll, 'rb').read()
        match = re.search(rb'libavcodec license: ([^\x00]{1,60})', data)
        config = re.search(rb'--disable-static [^\x00]{0,3000}', data)
        text = config.group(0).decode('latin-1') if config else ''
        out = {'license': match.group(1).decode('latin-1') if match else '', 'config_found': bool(config),
               'enable_gpl': '--enable-gpl' in text, 'enable_nonfree': '--enable-nonfree' in text,
               'libx264': '--enable-libx264' in text, 'libx265': '--enable-libx265' in text}
        break
print(json.dumps(out))
"""


def ffmpeg_build_info(python):
    """What the avcodec DLL in the venv's PyAV wheel says about its own build ({} if there is none)."""
    done = _run([str(python), "-I", "-c", _FFMPEG_PROBE], timeout=120)
    try:
        return json.loads(done.stdout) if done.returncode == 0 and done.stdout.strip() else {}
    except ValueError:
        return {}


# ---------------------------------------------------------------------------------------------------------------
# Rust
# ---------------------------------------------------------------------------------------------------------------
def parse_cargo_lock(text):
    data = tomllib.loads(text)
    rows = []
    for package in data.get("package", []):
        rows.append({"name": package["name"], "version": package["version"], "source": package.get("source"),
                     "checksum": package.get("checksum")})
    return rows


def cargo_components(workspace_dir, label, root=ROOT, use_metadata=True):
    """(components, note) for a Rust workspace folder holding Cargo.toml and Cargo.lock.

    Licences come from `cargo metadata --offline --locked` when the crates are in the local registry cache; if that
    fails the lockfile alone is used and the licence is left empty (reported as unknown, never guessed).
    Workspace members (no registry source) are skipped: they are Jarvis's own code.
    """
    workspace_dir = Path(workspace_dir)
    lock = workspace_dir / "Cargo.lock"
    if not lock.is_file():
        return [], f"{label}: no Cargo.lock"
    packages = parse_cargo_lock(lock.read_text(encoding="utf-8"))
    licences, note = {}, "licences from cargo metadata --offline"
    if use_metadata:
        cargo = shutil.which("cargo") or str(Path.home() / ".cargo" / "bin" / "cargo.exe")
        try:
            done = _run([cargo, "metadata", "--format-version", "1", "--offline", "--locked",
                         "--manifest-path", str(workspace_dir / "Cargo.toml")], timeout=300)
            meta = json.loads(done.stdout) if done.returncode == 0 else None
        except (OSError, ValueError, subprocess.SubprocessError):
            meta = None
        if meta:
            licences = {(p["name"], p["version"]): (p.get("license") or "") for p in meta.get("packages", [])}
        else:
            note = "cargo metadata unavailable: licences not read"
    else:
        note = "cargo metadata not used: licences not read"
    try:
        origin = str(workspace_dir.resolve().relative_to(Path(root).resolve()).as_posix()) + "/Cargo.lock"
    except ValueError:
        origin = label + "/Cargo.lock"
    rows = []
    for package in packages:
        if not package["source"]:
            continue
        licence = licences.get((package["name"], package["version"]), "")
        checksum = package.get("checksum")
        rows.append(component("cargo", package["name"], package["version"], licence,
                              "metadata" if licence else "lockfile-only", "build", origin,
                              hash_=("SHA-256", checksum) if checksum else None))
    return rows, f"{label}: {note}"


# ---------------------------------------------------------------------------------------------------------------
# npm
# ---------------------------------------------------------------------------------------------------------------
def _integrity_hash(integrity):
    algorithms = {"sha512": "SHA-512", "sha256": "SHA-256", "sha1": "SHA-1"}
    algorithm, _, b64 = (integrity or "").partition("-")
    if algorithm not in algorithms or not b64:
        return None
    try:
        return algorithms[algorithm], base64.b64decode(b64).hex()
    except ValueError:
        return None


def npm_components(lock_path, root=ROOT):
    lock_path = Path(lock_path)
    if not lock_path.is_file():
        return []
    data = json.loads(lock_path.read_text(encoding="utf-8"))
    try:
        origin = lock_path.resolve().relative_to(Path(root).resolve()).as_posix()
    except ValueError:
        origin = lock_path.name
    rows = []
    for path, info in sorted((data.get("packages") or {}).items()):
        if not path.startswith("node_modules/"):
            continue
        name = path.split("node_modules/")[-1]
        scope = "dev" if info.get("dev") else ("optional" if info.get("optional") else "shipped")
        licence = info.get("license") or ""
        if isinstance(licence, dict):
            licence = licence.get("type", "")
        rows.append(component("npm", name, info.get("version", ""), licence, "lockfile" if licence else "none",
                              scope, origin, hash_=_integrity_hash(info.get("integrity"))))
    return rows


# ---------------------------------------------------------------------------------------------------------------
# Android (Gradle)
# ---------------------------------------------------------------------------------------------------------------
_GRADLE_DEP = re.compile(r'\b(implementation|api|ksp|kapt|debugImplementation|releaseImplementation|'
                         r'testImplementation|androidTestImplementation)\(\s*(platform\()?\s*"([^"]+)"')

# Hand-checked in docs/product/OPEN_SOURCE_READINESS.md. Declared, not re-read from the artifacts' POMs.
_ANDROID_LICENCES = [
    ("androidx.", "Apache-2.0"), ("org.jetbrains.kotlinx", "Apache-2.0"), ("org.jetbrains.kotlin", "Apache-2.0"),
    ("com.squareup.okhttp3", "Apache-2.0"), ("com.squareup.okio", "Apache-2.0"), ("com.anthropic", "Apache-2.0"),
    ("com.fasterxml.jackson", "Apache-2.0"), ("com.microsoft.onnxruntime", "MIT"),
    ("junit", "EPL-1.0"),  # test-only
    ("org.json", "JSON License (Good, not Evil; not an OSI licence)"),  # test-only, the real org.json
]


def parse_gradle_deps(text):
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
    text = re.sub(r"(?m)(^|\s)//.*$", r"", text)  # comments: a commented-out dependency is not a dependency
    rows = []
    for configuration, is_bom, coordinate in _GRADLE_DEP.findall(text):
        parts = coordinate.split(":")
        if len(parts) < 2:
            continue
        group, artifact = parts[0], parts[1]
        version = parts[2] if len(parts) > 2 else ""
        rows.append((configuration, bool(is_bom), group, artifact, version))
    return rows


def android_components(root=ROOT):
    gradle = Path(root) / "android" / "app" / "build.gradle.kts"
    if not gradle.is_file():
        return []
    rows = parse_gradle_deps(gradle.read_text(encoding="utf-8"))
    bom_note = ", ".join(f"{g}:{a}" for _, is_bom, g, a, _v in rows if is_bom)
    out = []
    for configuration, is_bom, group, artifact, version in rows:
        licence = next((lic for prefix, lic in _ANDROID_LICENCES if group.startswith(prefix)), "")
        scope = "dev" if "test" in configuration.lower() or configuration == "ksp" else "shipped"
        note = "direct dependency only; transitive dependencies not enumerated (no Gradle lockfile)"
        if not version:
            note = f"version managed by a BOM ({bom_note or 'none found'}); " + note
        out.append(component("maven", artifact, version or "bom-managed", licence,
                             "declared" if licence else "none", scope, "android/app/build.gradle.kts", group=group,
                             note=note))
    return sorted(out, key=lambda c: (c["group"], c["name"], c["version"]))


_TREE_LINE = re.compile(r"^[\s|+\\-]*([\w.\-]+):([\w.\-]+)(?::([\w.\-+]+))?(?: -> ([\w.\-+]+))?(?: \((?:\*|c|n)\))?\s*$")


def parse_gradle_tree(text):
    """{(group, artifact, resolved version)} from `gradlew :app:dependencies --configuration X` output."""
    found = set()
    for line in text.splitlines():
        match = _TREE_LINE.match(line)
        if match and (match.group(3) or match.group(4)):
            found.add((match.group(1), match.group(2), match.group(4) or match.group(3)))
    return found


def gradle_cache_dir(home=None):
    base = Path(home) if home else Path(os.environ.get("GRADLE_USER_HOME") or Path.home() / ".gradle")
    return base / "caches" / "modules-2" / "files-2.1"


def _pom_text(cache, group, artifact, version):
    folder = Path(cache) / group / artifact / version
    if folder.is_dir():
        for pom in sorted(folder.glob("*/*.pom")):
            try:
                return pom.read_text(encoding="utf-8", errors="replace")
            except OSError:
                return ""
    return ""


def pom_licence(cache, group, artifact, version, depth=0):
    """Licence names from a cached POM (or its parent POM, up to 3 levels). Empty when the POM is not cached."""
    text = _pom_text(cache, group, artifact, version)
    if not text:
        return ""
    block = re.search(r"<licenses>(.*?)</licenses>", text, re.S)
    if block:
        names = [re.sub(r"\s+", " ", n).strip() for n in re.findall(r"<name>(.*?)</name>", block.group(1), re.S)]
        names = [n for n in names if n]
        if names:
            return " OR ".join(dict.fromkeys(names)) if len(names) > 1 else names[0]
    parent = re.search(r"<parent>(.*?)</parent>", text, re.S)
    if parent and depth < 3:
        fields = {tag: (re.search(rf"<{tag}>(.*?)</{tag}>", parent.group(1), re.S) or [None, ""])[1].strip()
                  for tag in ("groupId", "artifactId", "version")}
        if all(fields.values()):
            return pom_licence(cache, fields["groupId"], fields["artifactId"], fields["version"], depth + 1)
    return ""


def overlay_direct(components, tree_text, cache=None):
    """Replace the declared version and hand-table licence of direct Gradle dependencies with the resolved version
    (from the dependency tree, where the dependency is on that classpath) and the licence in the cached POM."""
    cache = cache or gradle_cache_dir()
    resolved = {(g, a): v for g, a, v in parse_gradle_tree(tree_text)}
    for item in components:
        if item["ecosystem"] != "maven":
            continue
        version = resolved.get((item["group"], item["name"]))
        if version:
            item["version"] = version
        if item["version"] and item["version"] != "bom-managed" and Path(cache).is_dir():
            licence = pom_licence(cache, item["group"], item["name"], item["version"])
            if licence:
                item["licence"], item["licence_source"] = licence, "pom"
        base = item["note"].split("; transitive")[0]
        item["note"] = ("direct dependency; " + ("version resolved from the Gradle tree"
                                                   if version else "not on the release runtime classpath (declared version)")
                        + ("; licence from the cached POM" if item["licence_source"] == "pom" else ""))
        del base


def android_transitive(tree_text, cache=None, direct=()):
    """Components for every artifact in a Gradle dependency tree, licences read from the local Gradle POM cache.

    `direct` is a set of (group, artifact) already listed as direct dependencies (skipped here).
    """
    cache = cache or gradle_cache_dir()
    rows = []
    for group, artifact, version in sorted(parse_gradle_tree(tree_text)):
        if (group, artifact) in direct:
            continue
        licence = pom_licence(cache, group, artifact, version) if Path(cache).is_dir() else ""
        if not licence:
            licence = next((lic for prefix, lic in _ANDROID_LICENCES if group.startswith(prefix)), "")
            source = "declared" if licence else "none"
        else:
            source = "pom"
        rows.append(component("maven", artifact, version, licence, source, "shipped",
                              "android/app (releaseRuntimeClasspath)", group=group,
                              note="transitive; licence from the cached POM" if source == "pom" else
                                   "transitive; no licence found in the cached POM"))
    return rows


def llama_cpp_pin(root=ROOT):
    cmake = Path(root) / "android" / "app" / "src" / "main" / "cpp" / "CMakeLists.txt"
    if cmake.is_file():
        match = re.search(r"--branch\s+(v[0-9][\w.]*)\s+https://github\.com/ggml-org/llama\.cpp", cmake.read_text(
            encoding="utf-8"))
        if match:
            return match.group(1)
    return ""


# ---------------------------------------------------------------------------------------------------------------
# Assets and models
# ---------------------------------------------------------------------------------------------------------------
BINARY_EXT = {".onnx", ".bin", ".gguf", ".safetensors", ".jks", ".keystore", ".ico", ".png", ".jpg", ".jpeg",
              ".ttf", ".otf", ".woff", ".woff2", ".wav", ".mp3", ".ogg", ".exe", ".dll", ".so", ".aar", ".jar"}
_ASSET_LICENCES = [  # (path prefix, licence, source note); first match wins
    ("android/app/src/main/res/font/", "OFL-1.1", "Inter typeface; declared in THIRD_PARTY_NOTICES.md"),
    ("desktop/src/fonts/", "OFL-1.1", "Inter typeface; declared in THIRD_PARTY_NOTICES.md"),
    ("static/fonts/", "OFL-1.1", "Inter typeface; declared in THIRD_PARTY_NOTICES.md"),
    ("android/app/src/main/assets/wakeword/", "Apache-2.0", "LiveKit wake word model; declared"),
    ("android/gradle/wrapper/", "Apache-2.0", "Gradle wrapper (build tool, not in the APK); Apache-2.0 upstream, declared"),
]
_BUILD_ONLY_ASSETS = ("android/gradle/wrapper/",)
_ICON_PREFIXES = ("desktop/src-tauri/icons/", "static/icons/", "android/app/src/main/res/mipmap")


def asset_components(root=ROOT):
    """Tracked binary files (git ls-files) with the declared licence of each, or empty if not declared."""
    try:
        done = _run(["git", "ls-files", "-z"], cwd=str(root), timeout=60)
        files = [f for f in done.stdout.split("\0") if f] if done.returncode == 0 else []
    except (OSError, subprocess.SubprocessError):
        files = []
    rows = []
    for path in sorted(files):
        if Path(path).suffix.lower() not in BINARY_EXT:
            continue
        licence, note = "", "no licence declared for this file"
        for prefix, declared, why in _ASSET_LICENCES:
            if path.startswith(prefix):
                licence, note = declared, why
                break
        else:
            if path.startswith(_ICON_PREFIXES):
                note = "artwork origin to be confirmed by the owner (OPEN_SOURCE_READINESS.md)"
        scope = "dev" if path.startswith(_BUILD_ONLY_ASSETS) else "shipped"
        rows.append(component("asset", path, "", licence, "declared" if licence else "none", scope, path,
                              note=note))
    return rows


def _speech_licence(text):
    return text.rsplit(",", 1)[-1].strip()


def model_components(root=ROOT):
    """Models named in the repo's catalogs. None is bundled; each is downloaded on the user's machine."""
    root = Path(root)
    rows = []
    speech = root / "requirements" / "speech-models.json"
    if speech.is_file():
        seen = set()
        for entry in json.loads(speech.read_text(encoding="utf-8")).get("models", []):
            label = entry.get("licence", "")
            if label in seen:
                continue
            seen.add(label)
            name = label.rsplit(",", 1)[0].strip()
            rows.append(component("model", name, "", _speech_licence(label), "catalog", "downloaded",
                                  "requirements/speech-models.json",
                                  note="downloaded by scripts/install.ps1 -Speech, SHA-256 pinned; declared, not "
                                       "re-verified"))
    for relative, scope in (("config/model_catalog.json", "downloaded"), ("config/community_catalog.json", "optional")):
        path = root / relative
        if not path.is_file():
            continue
        for entry in json.loads(path.read_text(encoding="utf-8")).get("models", []):
            info = entry.get("license") or {}
            name = info.get("name") or ""
            note = "declared in the catalog, not re-verified"
            if info.get("commercial") is False:
                name = (name + " (non-commercial)").strip()
                note += "; the catalog marks it commercial=false"
            if info.get("restrictions"):
                note += "; restrictions stated: " + info["restrictions"][:160]
            rows.append(component("model", entry.get("name") or entry.get("id", ""), "", name, "catalog", scope,
                                  relative, note=note))
    return rows


def declared_components():
    """Hand-checked vendored / downloaded / Android items from third_party_notices.py (declared, not re-verified)."""
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import third_party_notices as notices
    rows = []
    for name, licence, _src in notices.VENDORED:
        rows.append(component("asset", name, "", licence, "declared", "shipped", "THIRD_PARTY_NOTICES.md",
                              note="vendored/ported in the repository"))
    for name, licence, _src in notices.DOWNLOADED:
        rows.append(component("model", name, "", licence, "declared", "downloaded", "THIRD_PARTY_NOTICES.md",
                              note="fetched on the user's machine; declared, not re-verified"))
    return rows


# ---------------------------------------------------------------------------------------------------------------
def collect_all(root=ROOT, python=None, use_cargo_metadata=True, include_declared=True, gradle_tree=None,
                gradle_cache=None):
    """(components, findings, notes). Same-ecosystem duplicates (one crate in both Rust workspaces) are merged."""
    root = Path(root)
    components, findings, notes = [], [], []
    py_rows, py_findings = python_components(root, python)
    components += py_rows
    findings += py_findings
    for folder, label in (("native", "native workspace"), ("desktop/src-tauri", "desktop workspace")):
        rows, note = cargo_components(root / folder, label, root, use_cargo_metadata)
        components += rows
        notes.append(note)
    components += npm_components(root / "desktop" / "package-lock.json", root)
    components += android_components(root)
    if gradle_tree:
        direct = {(c["group"], c["name"]) for c in components if c["ecosystem"] == "maven"}
        overlay_direct(components, gradle_tree, gradle_cache)
        components += android_transitive(gradle_tree, gradle_cache, direct)
        notes.append("android: transitive dependencies from the supplied Gradle dependency tree")
    else:
        notes.append("android: direct dependencies only (no Gradle dependency tree supplied)")
    components += asset_components(root)
    components += model_components(root)
    if include_declared:
        components += declared_components()
    merged = {}
    for item in components:
        key = (item["ecosystem"], item["group"], item["name"], item["version"])
        have = merged.get(key)
        if have is None:
            merged[key] = item
            continue
        if item["origin"] != have["origin"]:
            have["origin"] = ", ".join(sorted(set(have["origin"].split(", ")) | {item["origin"]}))
        if not have["licence"] and item["licence"]:
            have["licence"], have["licence_source"] = item["licence"], item["licence_source"]
    ordered = sorted(merged.values(), key=lambda c: (c["ecosystem"], c["group"].lower(), c["name"].lower(),
                                                      c["version"], c["scope"]))
    return ordered, findings, notes
