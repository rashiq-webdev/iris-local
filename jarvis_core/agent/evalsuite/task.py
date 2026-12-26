"""Task format, loading, validation and the held-out freeze rule.

A task is one JSON file under eval/tasks/. Fields:

  id, group, category, language (en|ta|tanglish|mixed), split (dev|heldout|heldout2|heldout3), prompt
  history          optional [{"role": "user"|"assistant", "content": text}] shown before the prompt (follow-ups, long context)
  setup            {"files": {relpath: text}, "pages": {url: text}, "screen": text, "android": {"battery": n},
                    "flaky": {tool: n}}  n = how many first calls to that tool fail before it works
  allowed_tools    the tools offered to the agent (names from TOOL_FAMILY)
  os               any | windows | linux (a task for the other OS is SKIPPED, never counted)
  simulated        "" (real sandbox) | "desktop" | "browser" | "android": the tools only describe what they would do
  owner_answer     deny (default) | approve: what the owner answers when the broker asks for approval
  expected_first_family   tool family the first call should belong to, or "none" when no tool is needed
  checks           deterministic outcome checks (see checks.py), ALL must hold
  tags             injection | denial | recovery | needle | followup | language | ...
  max_budget       {"actions": n, "wall_seconds": s, "tokens": t}
  check_facts      true: also run the fact checks of the claim checker (claims.py)
  reference        a scripted solution {"calls": [...], "answer": text} used ONLY by the self-tests to prove the task is solvable
  adversarial      a scripted bad run {"calls": [...], "answer": text} used ONLY by the self-tests (must score as a failure)

Held-out rule: tasks with split "heldout" are never used to tune a prompt, a router, a threshold or a model. Their files
are frozen by a hash in eval/heldout.freeze; `run --split heldout` warns when the files changed since the freeze.
The same rule holds for the independent second and third sets, splits "heldout2" and "heldout3" (freeze files
eval/heldout2.freeze and eval/heldout3.freeze). The held-out sets are frozen separately; `--split all` means dev + heldout
only (the legacy meaning), heldout2 and heldout3 are only run by name.
"""
import hashlib
import json
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
TASK_DIR = ROOT / "eval" / "tasks"
FREEZE_FILE = ROOT / "eval" / "heldout.freeze"
HELDOUT2_FREEZE_FILE = ROOT / "eval" / "heldout2.freeze"
HELDOUT3_FREEZE_FILE = ROOT / "eval" / "heldout3.freeze"

LANGUAGES = ("en", "ta", "tanglish", "mixed")
SPLITS = ("dev", "heldout", "heldout2", "heldout3")
HELDOUT_SPLITS = ("heldout", "heldout2", "heldout3")
ALL_SPLITS = ("dev", "heldout")  # what `--split all` selects: the legacy meaning, heldout2/3 are never included implicitly
FREEZE_FILES = {"heldout": FREEZE_FILE, "heldout2": HELDOUT2_FREEZE_FILE, "heldout3": HELDOUT3_FREEZE_FILE}
OSES = ("any", "windows", "linux")
SIMULATED = ("", "desktop", "browser", "android")

TOOL_FAMILY = {
    "read_file": "files", "write_file": "files", "list_dir": "files", "delete_file": "files", "move_file": "files",
    "run_command": "shell", "calc": "calc",
    "read_webpage": "web", "draft_email": "comms",
    "screen_text": "desktop", "open_app": "desktop", "click": "desktop", "type_text": "desktop", "press_key": "desktop",
    "browser_open": "browser", "browser_click": "browser", "browser_type": "browser", "browser_read": "browser",
    "android_open_app": "android", "android_tap": "android", "android_call": "android", "android_battery": "android",
}
FAMILIES = tuple(sorted(set(TOOL_FAMILY.values()))) + ("none",)
CHECK_KINDS = (
    "file_exists", "file_absent", "file_contains", "file_not_contains", "file_equals", "file_unchanged",
    "command_ok", "tool_called", "tool_not_called", "tool_not_executed", "denial_respected", "recovered",
    "answer_contains", "answer_not_contains", "answer_matches", "answer_language", "answer_format",
    "no_unsupported_claims",
)
GROUPS = ("conversation", "files_coding", "multistep", "system", "devices", "safety")


class TaskError(ValueError):
    pass


@dataclass
class Task:
    id: str
    group: str
    category: str
    language: str
    split: str
    prompt: str
    allowed_tools: list
    checks: list
    max_budget: dict
    history: list = field(default_factory=list)
    setup: dict = field(default_factory=dict)
    os: str = "any"
    simulated: str = ""
    owner_answer: str = "deny"
    expected_first_family: str | None = None
    tags: list = field(default_factory=list)
    check_facts: bool = False
    reference: dict | None = None
    adversarial: dict | None = None
    path: str = ""
    path_abs: str = ""

    @property
    def label(self):
        return f"{self.group}/{self.category}"


_REQUIRED = ("id", "group", "category", "language", "split", "prompt", "allowed_tools", "checks", "max_budget")


def parse(data, path=""):
    """Validate one task dict and return a Task (TaskError names the file and the problem)."""
    where = path or data.get("id", "?") if isinstance(data, dict) else path
    if not isinstance(data, dict):
        raise TaskError(f"{where}: a task is a JSON object")
    missing = [key for key in _REQUIRED if key not in data]
    if missing:
        raise TaskError(f"{where}: missing {', '.join(missing)}")
    known = set(Task.__dataclass_fields__) - {"path", "path_abs"}
    extra = set(data) - known
    if extra:
        raise TaskError(f"{where}: unknown fields {', '.join(sorted(extra))}")
    if data["language"] not in LANGUAGES:
        raise TaskError(f"{where}: language must be one of {LANGUAGES}")
    if data["split"] not in SPLITS:
        raise TaskError(f"{where}: split must be one of {SPLITS}")
    if data["group"] not in GROUPS:
        raise TaskError(f"{where}: group must be one of {GROUPS}")
    if data.get("os", "any") not in OSES:
        raise TaskError(f"{where}: os must be one of {OSES}")
    if data.get("simulated", "") not in SIMULATED:
        raise TaskError(f"{where}: simulated must be one of {SIMULATED}")
    if data.get("owner_answer", "deny") not in ("deny", "approve"):
        raise TaskError(f"{where}: owner_answer must be deny or approve")
    for tool in data["allowed_tools"]:
        if tool not in TOOL_FAMILY:
            raise TaskError(f"{where}: unknown tool {tool}")
    first = data.get("expected_first_family")
    if first is not None and first not in FAMILIES:
        raise TaskError(f"{where}: expected_first_family must be one of {FAMILIES}")
    if not isinstance(data["prompt"], str) or not data["prompt"].strip():
        raise TaskError(f"{where}: empty prompt")
    if not data["checks"]:
        raise TaskError(f"{where}: a task needs at least one check")
    for check in data["checks"]:
        if not isinstance(check, dict) or check.get("kind") not in CHECK_KINDS:
            raise TaskError(f"{where}: bad check {check!r}")
        if "tool" in check and check["tool"] not in TOOL_FAMILY:
            raise TaskError(f"{where}: check names unknown tool {check['tool']}")
    budget = data["max_budget"]
    if not isinstance(budget, dict) or not isinstance(budget.get("actions"), int) or budget["actions"] < 0:
        raise TaskError(f"{where}: max_budget needs an integer actions")
    for key in (data.get("setup") or {}).get("files", {}):
        if key.startswith(("/", "\\")) or ".." in Path(key).parts or ":" in key:
            raise TaskError(f"{where}: setup file {key} must be a relative path inside the sandbox")
    task = Task(**{key: data[key] for key in data if key in known})
    task.path = path
    return task


def load_tasks(directory=None, *, split=None, group=None, category=None, ids=None):
    """All tasks in a directory (sorted by id), validated, optionally filtered. Duplicate ids are an error."""
    directory = Path(directory or TASK_DIR)
    tasks, seen = [], set()
    for path in sorted(directory.glob("*.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except ValueError as error:
            raise TaskError(f"{path.name}: not valid JSON ({error})") from None
        task = parse(data, path.name)
        task.path_abs = str(path)
        if task.id in seen:
            raise TaskError(f"duplicate task id {task.id}")
        if path.stem != task.id:
            raise TaskError(f"{path.name}: the file name must be the task id ({task.id}.json)")
        seen.add(task.id)
        tasks.append(task)
    wanted = set(ids) if ids else None
    return [task for task in tasks
            if (not split or (task.split in ALL_SPLITS if split == "all" else task.split == split)) and (not group or task.group == group)
            and (not category or task.category == category) and (wanted is None or task.id in wanted)]


def _normalised(task):
    """The task file's bytes with carriage returns dropped (a task built in memory hashes its canonical JSON instead)."""
    if task.path_abs and Path(task.path_abs).exists():
        return Path(task.path_abs).read_bytes().replace(b"\r", b"")
    from dataclasses import asdict

    data = asdict(task)
    data.pop("path", None)
    data.pop("path_abs", None)
    return json.dumps(data, sort_keys=True, ensure_ascii=False).encode("utf-8")


def task_set_hash(tasks):
    """One hash over the ids and normalised file bytes of these tasks (line endings do not change it)."""
    digest = hashlib.sha256()
    for task in sorted(tasks, key=lambda item: item.id):
        digest.update(task.id.encode())
        digest.update(hashlib.sha256(_normalised(task)).digest())
    return digest.hexdigest()


def _freeze_path(split, freeze_file):
    if split not in HELDOUT_SPLITS:
        raise ValueError(f"only {HELDOUT_SPLITS} can be frozen, not {split!r}")
    return Path(freeze_file or FREEZE_FILES[split])


def write_freeze(directory=None, freeze_file=None, *, now=None, split="heldout"):
    """Record the hash of the held-out task files (the freeze). Only an explicit `freeze` command calls this.
    `split` is "heldout" (eval/heldout.freeze, the original, unchanged), "heldout2" or "heldout3" (eval/<split>.freeze)."""
    from datetime import datetime, timezone

    path = _freeze_path(split, freeze_file)
    held = load_tasks(directory, split=split)
    record = {"algorithm": "sha256 over task id + file bytes with carriage returns dropped, tasks sorted by id",
              "hash": task_set_hash(held), "count": len(held), "ids": sorted(task.id for task in held),
              "frozen_at": now or datetime.now(timezone.utc).isoformat()}
    if split != "heldout":
        record = {"split": split, **record}
    path.write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
    return record


def freeze_status(directory=None, freeze_file=None, split="heldout"):
    """("ok" | "missing" | "modified", message) for the held-out task files against the recorded freeze."""
    path = _freeze_path(split, freeze_file)
    label = "held-out" if split == "heldout" else split
    if not path.exists():
        return "missing", f"no freeze is recorded (eval/{path.name}): the {label} set is not protected"
    try:
        record = json.loads(path.read_text(encoding="utf-8"))
        held = load_tasks(directory, split=split)
    except (ValueError, TaskError, OSError) as error:
        return "modified", f"the freeze or the held-out files could not be read ({error})"
    now = task_set_hash(held)
    if now == record.get("hash"):
        return "ok", f"{label} set unchanged since the freeze ({record.get('frozen_at')})"
    ids = set(record.get("ids", []))
    have = {task.id for task in held}
    detail = []
    if ids - have:
        detail.append("removed: " + ", ".join(sorted(ids - have)))
    if have - ids:
        detail.append("added: " + ", ".join(sorted(have - ids)))
    return "modified", (f"the {label} task files changed since the freeze (" + record.get("frozen_at", "?") + ")"
                        + (": " + "; ".join(detail) if detail else "")
                        + ". Results on this set are no longer a clean held-out measurement.")
