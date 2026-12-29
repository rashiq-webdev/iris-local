"""Tools behind Iris's skills: coding assistant, prompt library, research & writing, teachable skills."""
from datetime import datetime
import json
import os
import sys
from pathlib import Path
import re
from urllib.parse import quote

from . import state
from .tooling import Assessment, ToolDef
from .branding import ASSISTANT_NAME

PROJECT_MARKERS = (".git", "package.json", "pyproject.toml", "requirements.txt", "go.mod", "Cargo.toml", "pom.xml",
                   "build.gradle", "composer.json", "Gemfile", "app.json", "pubspec.yaml")
SKIP_DIRS = {"node_modules", ".git", "__pycache__", "venv", ".venv", "dist", "build", ".next", ".expo", "target",
             "bin", "obj", ".idea", ".vscode", "coverage", "$RECYCLE.BIN", "AppData"}
CODE_EXTENSIONS = {".py", ".js", ".jsx", ".ts", ".tsx", ".go", ".java", ".kt", ".swift", ".rs", ".c", ".cpp", ".h",
                   ".cs", ".rb", ".php", ".html", ".css", ".scss", ".json", ".yaml", ".yml", ".toml", ".md", ".sql",
                   ".sh", ".ps1", ".vue", ".svelte", ".dart", ".txt", ".env.example", ".gradle", ".xml", ".ini", ".cfg"}
PROMPTS = state.ROOT / "prompts.json"


# ---------------------------------------------------------------- coding assistant
def _dirs(root, depth):
    stack = [(Path(root), 0)]
    while stack:
        folder, level = stack.pop()
        try:
            entries = list(os.scandir(folder))
        except OSError:
            continue
        yield folder, entries
        if level < depth:
            for entry in entries:
                if entry.is_dir(follow_symlinks=False) and entry.name not in SKIP_DIRS and not entry.name.startswith("."):
                    stack.append((Path(entry.path), level + 1))


def find_project(name):
    from .tools_files import roots

    wanted = name.casefold().strip()
    found = []
    for root in roots().values():
        for folder, entries in _dirs(root, 4):
            names = {entry.name for entry in entries}
            if wanted in folder.name.casefold() and names & set(PROJECT_MARKERS):
                found.append({"name": folder.name, "path": str(folder),
                              "type": sorted(names & set(PROJECT_MARKERS))[:4]})
            if len(found) >= 15:
                break
    return {"projects": found, "note": "Pass a path to project_overview or as cwd for run_dev_command."}


def project_overview(folder):
    from .tools_files import resolve_path
    from .tools_terminal import run_command

    root = resolve_path(folder)
    if not root.is_dir():
        raise ValueError("Choose a project folder")
    counts, total = {}, 0
    for directory, entries in _dirs(root, 6):
        for entry in entries:
            if entry.is_file(follow_symlinks=False):
                ext = Path(entry.name).suffix.casefold()
                if ext in CODE_EXTENSIONS:
                    counts[ext] = counts.get(ext, 0) + 1
                    total += 1
        if total > 20000:
            break
    result = {"folder": str(root), "markers": [m for m in PROJECT_MARKERS if (root / m).exists()],
              "top_level": sorted(p.name + ("/" if p.is_dir() else "") for p in root.iterdir())[:40],
              "files_by_type": dict(sorted(counts.items(), key=lambda kv: -kv[1])[:10])}
    package = root / "package.json"
    if package.is_file():
        try:
            data = json.loads(package.read_text(encoding="utf-8"))
            result["npm_scripts"] = data.get("scripts", {})
            result["dependencies"] = sorted({**data.get("dependencies", {}), **data.get("devDependencies", {})})[:40]
        except (OSError, ValueError):
            pass
    for readme in ("README.md", "readme.md", "README.txt"):
        if (root / readme).is_file():
            result["readme_start"] = (root / readme).read_text(encoding="utf-8", errors="replace")[:1200]
            break
    if (root / ".git").exists():
        status = run_command("git", ["status", "--short", "--branch"], str(root), 20)
        result["git"] = status.get("stdout", "")[:800]
    return result


def code_search(folder, text, regex=False, extension=""):
    from .tools_files import resolve_path

    root = resolve_path(folder)
    pattern = re.compile(text if regex else re.escape(text), re.I)
    ext = ("." + extension.lstrip(".")).casefold() if extension else ""
    hits, scanned = [], 0
    for directory, entries in _dirs(root, 12):
        for entry in entries:
            if not entry.is_file(follow_symlinks=False):
                continue
            suffix = Path(entry.name).suffix.casefold()
            if (ext and suffix != ext) or suffix not in CODE_EXTENSIONS:
                continue
            try:
                if entry.stat().st_size > 400_000:
                    continue
                lines = Path(entry.path).read_text(encoding="utf-8", errors="ignore").splitlines()
            except OSError:
                continue
            scanned += 1
            for number, line in enumerate(lines, 1):
                if pattern.search(line):
                    hits.append(f"{Path(entry.path).relative_to(root)}:{number}: {line.strip()[:160]}")
                    if len(hits) >= 40:
                        return {"matches": hits, "truncated": True, "files_scanned": scanned}
    return {"matches": hits, "truncated": False, "files_scanned": scanned}


def read_code(path, start=1, lines=120):
    from .tools_files import resolve_path

    target = resolve_path(path)
    if not target.is_file() or target.stat().st_size > 2_000_000:
        raise ValueError("Choose a source file under 2 MB")
    content = target.read_text(encoding="utf-8", errors="replace").splitlines()
    start = max(1, start)
    chunk = content[start - 1:start - 1 + lines]
    return {"path": str(target), "total_lines": len(content), "from": start,
            "code": "\n".join(f"{start + i:>5}  {line}" for i, line in enumerate(chunk))}


# ---------------------------------------------------------------- prompt library
def _prompts():
    try:
        data = json.loads(PROMPTS.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _prompt_key(name):
    key = " ".join(name.casefold().split())
    if not key or len(key) > 80:
        raise ValueError("Use a prompt name of 1-80 characters")
    return key


def save_prompt(name, text, tags=""):
    prompts = _prompts()
    key = _prompt_key(name)
    prompts[key] = {"text": text, "tags": tags[:200], "saved": datetime.now(state.IST).isoformat(timespec="seconds")}
    state.atomic_write(PROMPTS, json.dumps(prompts, ensure_ascii=False, indent=1))
    return {"ok": True, "saved": key, "prompts_in_library": len(prompts)}


def list_prompts(search=""):
    needle = search.casefold()
    rows = [{"name": key, "tags": value.get("tags", ""), "start": value["text"][:90]} for key, value in _prompts().items()
            if needle in key or needle in value.get("tags", "").casefold() or needle in value["text"].casefold()]
    return {"prompts": rows[:40], "total": len(rows)}


def get_prompt(name):
    entry = _prompts().get(_prompt_key(name))
    if not entry:
        raise LookupError("No saved prompt with that name; use list_prompts")
    return {"name": _prompt_key(name), **entry}


def delete_prompt(name):
    prompts = _prompts()
    removed = prompts.pop(_prompt_key(name), None) is not None
    state.atomic_write(PROMPTS, json.dumps(prompts, ensure_ascii=False, indent=1))
    return {"ok": True, "removed": removed}


# ---------------------------------------------------------------- research & writing
def save_report(title, content, format="md"):
    from .tools_files import create_document, known_folder

    safe = re.sub(r"[^A-Za-z0-9 _.-]+", "", title).strip()[:80] or "Iris report"
    folder = known_folder("documents") / "Iris Reports"
    folder.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(state.IST).strftime("%Y-%m-%d %H%M")
    if format == "docx":
        target = folder / f"{safe} {stamp}.docx"
        create_document(str(target), "docx", title, content)
    else:
        target = folder / f"{safe} {stamp}.md"
        state.atomic_write(target, f"# {title}\n\n{content}\n")
    return {"ok": True, "saved": str(target)}


def draft_email(subject, body, to=""):
    if to and not re.fullmatch(r"[^@\s,;]+@[^@\s,;]+\.[^@\s,;]+", to):
        raise ValueError("Use a single email address, or leave 'to' empty")
    url =f"mailto:{quote(to)}?subject={quote(subject)}&body={quote(body)}"
    if len(url) > 1900:
        raise ValueError("The draft is too long for an email link; save it as a report instead")
    if sys.platform == "darwin":
        from . import macos_system

        macos_system.open_link(url)
    elif sys.platform.startswith("linux"):
        from . import linux_system

        linux_system.open_link(url)
    else:
        os.startfile(url)
    return {"ok": True, "draft_opened_for": to or "(no recipient)", "sent": False,
            "note": "The draft is open in your mail app. You review it and press Send yourself."}


# ---------------------------------------------------------------- teachable skills
SKILL_TASK = """Create a new """ + ASSISTANT_NAME + """ skill: {description}

Write it as jarvis_skills/{name}/SKILL.md following the format in jarvis_core/skills.py and the existing skills in
jarvis_skills/ (front matter: name, description, triggers as comma-separated regular expressions, tools as existing
tool names only; then concise instructions). Use only tools that already exist (see jarvis_core/runtime.py
all_tools). If the skill truly needs a new tool, add it in jarvis_core/tools_skills.py with a strict schema and a
risk tier, never weakening the permission broker. Add a test in tests/test_core.py that the skill loads and its
triggers match two example requests, run .\\scripts\\verify.ps1, and report what the skill does."""


def learn_skill(name, description):
    from .tools_misc import claude_code_start

    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{1,40}", name):
        raise ValueError("Skill name: lowercase letters, digits and dashes")
    return claude_code_start(SKILL_TASK.format(name=name, description=description), "jarvis")


def assess_learn(args):
    from .tools_misc import PROJECT, folder_trusted

    trust = "" if folder_trusted(PROJECT) else f"\n(The {ASSISTANT_NAME} folder isn't trusted in Claude Code yet, so it won't start.)"
    return Assessment("consequential", f"Ask Claude Code to create the {ASSISTANT_NAME} skill '{args['name']}' in the {ASSISTANT_NAME} "
                      f"project (it edits {ASSISTANT_NAME}'s files and runs the tests):\n{args['description']}{trust}")


def list_skills():
    from .skills import list_skills as listing

    return listing()


FOLDER = {"type": "string", "maxLength": 400, "description": "project folder (full path or e.g. documents/myapp)"}
TOOLS = [
    ToolDef("find_project", "Find coding projects by name in your folders.", find_project,
            {"name": {"type": "string", "maxLength": 80}}, ("name",), groups=("dev", "code"), timeout=60),
    ToolDef("project_overview", "Overview of a project: type, files, npm scripts, dependencies, README, git status.",
            project_overview, {"folder": FOLDER}, ("folder",), groups=("dev", "code"), timeout=60),
    ToolDef("code_search", "Search a project's source files for text (or a regex).", code_search,
            {"folder": FOLDER, "text": {"type": "string", "maxLength": 200}, "regex": {"type": "boolean"},
             "extension": {"type": "string", "maxLength": 12}}, ("folder", "text"), groups=("dev", "code"), timeout=90),
    ToolDef("read_code", "Read lines of a source file with line numbers.", read_code,
            {"path": {"type": "string", "maxLength": 400}, "start": {"type": "integer", "minimum": 1},
             "lines": {"type": "integer", "minimum": 1, "maximum": 400}}, ("path",), groups=("dev", "code")),
    ToolDef("save_prompt", "Save a prompt to the user's prompt library.", save_prompt,
            {"name": {"type": "string", "maxLength": 80}, "text": {"type": "string", "maxLength": 20000},
             "tags": {"type": "string", "maxLength": 200}}, ("name", "text"), "routine", ("prompt",)),
    ToolDef("list_prompts", "List or search saved prompts.", list_prompts, {"search": {"type": "string", "maxLength": 80}},
            groups=("prompt",)),
    ToolDef("get_prompt", "Get a saved prompt's full text.", get_prompt, {"name": {"type": "string", "maxLength": 80}},
            ("name",), groups=("prompt",)),
    ToolDef("delete_prompt", "Delete a saved prompt.", delete_prompt, {"name": {"type": "string", "maxLength": 80}},
            ("name",), "routine", ("prompt",)),
    ToolDef("save_report", "Save a report or document you wrote to Documents/Iris Reports (md or docx).", save_report,
            {"title": {"type": "string", "maxLength": 120}, "content": {"type": "string", "maxLength": 60000},
             "format": {"type": "string", "enum": ["md", "docx"]}}, ("title", "content"), "routine",
            ("research", "writing")),
    ToolDef("draft_email", "Open an email draft in the user's mail app (never sends).", draft_email,
            {"to": {"type": "string", "maxLength": 200}, "subject": {"type": "string", "maxLength": 200},
             "body": {"type": "string", "maxLength": 1500}}, ("subject", "body"), "routine", ("writing", "comms")),
    ToolDef("list_skills", f"List {ASSISTANT_NAME}'s skills.", list_skills, groups=("skills",)),
    ToolDef("learn_skill", f"Teach {ASSISTANT_NAME} a new skill: Claude Code writes and tests it (needs approval).", learn_skill,
            {"name": {"type": "string", "maxLength": 40}, "description": {"type": "string", "maxLength": 1500}},
            ("name", "description"), assess_learn, ("skills",), timeout=120),
]
