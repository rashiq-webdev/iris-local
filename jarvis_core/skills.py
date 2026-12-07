"""Teachable skills: instruction files that make Jarvis better at a kind of task.

Each skill is `jarvis_skills/<name>/SKILL.md`:

    ---
    name: prompt-engineer
    description: One line shown in skill lists.
    triggers: write a prompt, improve (?:my|this) prompt     (regular expressions separated by ", ")
    tools: save_prompt, list_prompts, claude_code_start      (existing tool names only)
    exclusive: yes                                            (optional: when it matches, other skills step aside)
    ---
    Instructions Jarvis follows while the skill is active.

When a request matches a skill's triggers, its instructions are added to Jarvis's system prompt and its tools are
made available for that request. Skills cannot add permissions: every tool call still goes through the broker, and
a skill whose tools can touch personal data keeps the request on the local brain.
"""
from pathlib import Path
import re
from .branding import ASSISTANT_NAME

SKILLS_DIR = Path(__file__).resolve().parents[1] / "jarvis_skills"
MAX_ACTIVE = 2
MAX_INSTRUCTIONS = 1800
NAME = re.compile(r"^[a-z0-9][a-z0-9-]{1,40}$")


class Skill:
    def __init__(self, name, description, triggers, tools, instructions, path, exclusive=False):
        self.name, self.description, self.triggers = name, description, triggers
        self.tools, self.instructions, self.path = tools, instructions, path
        self.exclusive = exclusive

    def matches(self, prompt):
        return any(pattern.search(prompt) for pattern in self.triggers)


def parse(path):
    text = Path(path).read_text(encoding="utf-8")
    match = re.match(r"^---\s*\n(.*?)\n---\s*\n(.*)$", text, re.S)
    if not match:
        raise ValueError(f"{path}: missing --- front matter ---")
    meta = {}
    for line in match.group(1).splitlines():
        if ":" in line:
            key, value = line.split(":", 1)
            meta[key.strip().casefold()] = value.strip()
    name = meta.get("name", "")
    if not NAME.match(name):
        raise ValueError(f"{path}: name must be lowercase letters, digits and dashes")
    triggers = []
    # Separate triggers with ", " (comma + space) so regex quantifiers like {0,30} stay intact.
    for raw in (part.strip() for part in re.split(r",\s+", meta.get("triggers", ""))):
        if raw:
            triggers.append(re.compile(raw, re.I))  # raises re.error on a bad pattern
    if not triggers:
        raise ValueError(f"{path}: at least one trigger is required")
    tools = [tool.strip() for tool in meta.get("tools", "").split(",") if tool.strip()]
    instructions = match.group(2).strip()
    if not instructions:
        raise ValueError(f"{path}: instructions are empty")
    exclusive = meta.get("exclusive", "").casefold() in ("yes", "true", "1")
    return Skill(name, meta.get("description", ""), triggers, tools, instructions[:MAX_INSTRUCTIONS], Path(path),
                 exclusive)


def load_all(directory=None, installed=True):
    """Return (skills, problems): built-in skills, plus (by default) the ones the user installed and approved
    (jarvis_core/skill_store.py). A broken skill file is reported, never fatal."""
    skills, problems = [], []
    folder = Path(directory or SKILLS_DIR)
    for path in sorted(folder.glob("*/SKILL.md")) if folder.is_dir() else []:
        try:
            skills.append(parse(path))
        except (OSError, ValueError, re.error) as error:
            problems.append(f"{path.parent.name}: {error}")
    if installed and directory is None:
        from . import skill_store

        extra, extra_problems = skill_store.load_installed()
        built_in = {skill.name for skill in skills}
        skills += [skill for skill in extra if skill.name not in built_in]
        problems += extra_problems
    return skills, problems


def active_for(prompt, skills=None):
    """Matching skills. An exclusive skill (e.g. writing a prompt *about* code) sets the others aside."""
    skills = load_all()[0] if skills is None else skills
    matched = [skill for skill in skills if skill.matches(prompt)]
    exclusive = [skill for skill in matched if skill.exclusive]
    return (exclusive or matched)[:MAX_ACTIVE]


def validate_tools(skill, known_tools):
    unknown = [tool for tool in skill.tools if tool not in known_tools]
    return unknown


def list_skills():
    skills, problems = load_all()
    return {"skills": [{"name": s.name, "description": s.description, "tools": s.tools} for s in skills],
            "problems": problems,
            "how_to_add": f"Say 'learn a new skill: <what it should do>' and {ASSISTANT_NAME} asks Claude Code to write and test it."}
