"""Installing and removing skills (Jarvis 2.0 milestone 7.1: versioned skills, permissions, consent, uninstall).

Built-in skills live in the repo (jarvis_skills/). Skills the user adds are installed into
%LOCALAPPDATA%\\OpenJarvisLocal\\skills\\<name>\\SKILL.md:

    iris-settings skills list
    iris-settings skills install C:\\path\\to\\my-skill          # a folder with SKILL.md, or the file itself
    iris-settings skills uninstall my-skill

A skill file's front matter may add:
    version: 1.2.0                 (shown, and a reinstall says what changes)
    requires: jarvis>=2.0          (refused when this Jarvis is older)

Install shows what the skill can do (its tools and their risk, computed by Jarvis from the tools themselves, not
taken from the skill's own words), and installs only after an explicit yes. The file's SHA-256 is recorded with the
consent: if the installed file changes afterwards (edited, or replaced by something else on this PC), it is not
loaded until it's approved again. A skill can never add permissions; every tool call still goes through the broker.
"""
from datetime import datetime
import hashlib
import json
from pathlib import Path
import re
import shutil

from . import skills as skill_files
from . import state
from .branding import ASSISTANT_NAME

JARVIS_VERSION = (2, 0, 0)
RISK_ORDER = ("read", "routine", "consequential", "advanced")


def folder():
    return state.ROOT / "skills"


def _registry_path():
    return folder() / "installed.json"


def registry():
    try:
        data = json.loads(_registry_path().read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _save(data):
    folder().mkdir(parents=True, exist_ok=True)
    state.atomic_write(_registry_path(), json.dumps(data, indent=2))


def _digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _meta(path):
    """The front matter as a dict (the fields skills.parse doesn't keep)."""
    text = Path(path).read_text(encoding="utf-8")
    found = re.match(r"^---\s*\n(.*?)\n---", text, re.S)
    meta = {}
    for line in (found.group(1).splitlines() if found else []):
        if ":" in line:
            key, value = line.split(":", 1)
            meta[key.strip().casefold()] = value.strip()
    return meta


def _version(text):
    parts = re.findall(r"\d+", text or "")
    return tuple(int(part) for part in (parts + ["0", "0", "0"])[:3]) if parts else None


def compatible(requires):
    """Whether this Jarvis meets 'jarvis>=X.Y' (missing = yes)."""
    found = re.match(r"^\s*jarvis\s*>=\s*([\d.]+)\s*$", requires or "", re.I)
    if not requires:
        return True
    if not found:
        return False  # a requirement Jarvis can't read: refuse rather than guess
    return JARVIS_VERSION >= _version(found.group(1))


def review(source):
    """What installing this skill means: {"name", "version", "description", "tools": [{"name", "risk"}],
    "highest_risk", "problems"}. Nothing is installed."""
    from . import runtime

    path = Path(source)
    path = path / "SKILL.md" if path.is_dir() else path
    skill = skill_files.parse(path)  # raises ValueError / re.error for a broken file
    meta = _meta(path)
    known = {tool.name: tool for tool in runtime.all_tools(None)}
    problems = []
    tools = []
    for name in skill.tools:
        tool = known.get(name)
        if tool is None:
            problems.append(f"unknown tool '{name}'")
            continue
        risk = tool.risk if isinstance(tool.risk, str) else "consequential"  # computed per call: assume the worst
        tools.append({"name": name, "risk": risk})
    if not compatible(meta.get("requires")):
        problems.append(f"needs {meta.get('requires')}; this is {ASSISTANT_NAME} {'.'.join(map(str, JARVIS_VERSION))}")
    if skill.name in {s.name for s in skill_files.load_all(installed=False)[0]}:
        problems.append(f"'{skill.name}' is a built-in skill name")
    highest = max((RISK_ORDER.index(tool["risk"]) for tool in tools), default=0)
    return {"name": skill.name, "version": meta.get("version", "0"), "description": skill.description,
            "tools": tools, "highest_risk": RISK_ORDER[highest], "exclusive": skill.exclusive,
            "file": str(path), "problems": problems}


def install(source, consent):
    """Install after review. `consent` is the user's explicit yes (True); anything else installs nothing."""
    details = review(source)
    if details["problems"]:
        raise ValueError("Not installed: " + "; ".join(details["problems"]))
    if consent is not True:
        raise PermissionError("Not installed: the user didn't approve it")
    target = folder() / details["name"]
    target.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(details["file"], target / "SKILL.md")
    data = registry()
    previous = data.get(details["name"], {})
    data[details["name"]] = {"version": details["version"], "sha256": _digest(target / "SKILL.md"),
                             "tools": [tool["name"] for tool in details["tools"]],
                             "highest_risk": details["highest_risk"],
                             "approved": datetime.now(state.IST).isoformat(timespec="seconds")}
    _save(data)
    state.audit("skill", "installed", {"name": details["name"], "version": details["version"],
                                      "replaced": previous.get("version")})
    return details


def uninstall(name):
    data = registry()
    if name not in data:
        raise LookupError(f"'{name}' isn't an installed skill (built-in skills can't be uninstalled)")
    shutil.rmtree(folder() / name, ignore_errors=True)
    data.pop(name)
    _save(data)
    state.audit("skill", "uninstalled", {"name": name})
    return True


def load_installed():
    """(skills, problems) for installed skills: only approved ones whose file is unchanged since approval."""
    loaded, problems = [], []
    data = registry()
    for name, record in data.items():
        path = folder() / name / "SKILL.md"
        try:
            if _digest(path) != record.get("sha256"):
                problems.append(f"{name}: changed since you approved it; reinstall it to use it again")
                continue
            skill = skill_files.parse(path)
            if skill.name != name or sorted(skill.tools) != sorted(record.get("tools", [])):
                problems.append(f"{name}: doesn't match what was approved")
                continue
            loaded.append(skill)
        except (OSError, ValueError, re.error) as error:
            problems.append(f"{name}: {error}")
    return loaded, problems
