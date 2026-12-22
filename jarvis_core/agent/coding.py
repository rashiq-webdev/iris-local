"""What the agent loop knows about code work, read from its observations only (no model, no tool call).

A small model fixing a failing test needs to read the failure, to know which files it points at, and must not finish on a
change nobody checked. All three are decided here, by rules:

    output_text / clip     a tool's JSON result as the text it carries: real line breaks, indentation kept, and for a
                           command the end of the output kept (that is where the assertion is)
    files_involved         the files a failing command and the request name: "not read yet", "read" or "you changed it"
    unchecked_edit         code was changed after the last test or build run, so that run proves nothing about it

The tool names are the production ones (run_dev_command, run_shell, read_document, read_code) and the eval sandbox's.
"""
import json
import os
import re
import shlex

COMMAND_TOOLS = frozenset({"run_command", "run_tests", "shell", "terminal_run", "run_dev_command", "run_shell"})
READ_TOOLS = ("read_file", "read_document", "read_code")
EDIT_TOOLS = frozenset({"write_file", "copy_or_move", "rename_path"})
CODE_EXT = ("py", "pyi", "js", "jsx", "mjs", "cjs", "ts", "tsx", "go", "rs", "java", "kt", "kts", "cs", "c", "cc", "cpp", "h",
            "hpp", "rb", "php", "swift", "sql", "html", "css", "json", "toml", "yaml", "yml", "ini", "cfg", "xml")
# Written after a passing run, these prove nothing was left unchecked: a report or a data file is not code under test.
DATA_EXT = ("html", "css", "json", "toml", "yaml", "yml", "ini", "cfg", "xml")
MAX_FILES = 4

_EXT = "(?:" + "|".join(sorted(CODE_EXT, key=len, reverse=True)) + ")"
_FRAME = re.compile(r'File "(?P<quoted>[^"\n]{1,300})", line (?P<n1>\d+)'                              # Python
                    r"|(?P<plain>(?:[A-Za-z]:)?[\w.@+\\/-]*[\w-]\." + _EXT + r")(?::|\()(?P<n2>\d+)")   # pytest, node, tsc, go
_NAMED = re.compile(r"(?:[A-Za-z]:)?[\w.@+\\/-]*[\w-]\." + _EXT + r"\b", re.I)
_LIBRARY = re.compile(r"(?:^|/)(?:site-packages|dist-packages|node_modules)/|python[^/]*/lib/|/lib/python\d|^<|^node:|"
                      r"/lib/(?:unittest|importlib|asyncio)/", re.I)
_SAFE_PATH = re.compile(r"[\w .@+:\\/~()-]{1,260}")     # a path from command output is shown to the model: nothing but a path
_TEST_FILE = re.compile(r"^(?:tests?_.+|.+_tests?|.+[.-](?:test|spec))\.\w+$", re.I)
_FIELD = re.compile(r'"(?:content|code|output|stdout|stderr|text)": "((?:[^"\\]|\\.)*)', re.S)
_SHELL_META = re.compile(r"[;&|<>`$\n]")
_NOT_A_RUN = {"--version", "-V", "--help", "-h", "--collect-only", "--co", "--listTests", "--list"}
DRY_RUN = "Dry run"
_RUNNER = re.compile(r"test|jest|mocha|spec\b|build|check|lint|compile|verify|\bmake\b|tox|nox", re.I)
_LOOKING = re.compile(r"^\s*(?:dir|ls|cat|type|more|head|tail|echo|git|find|findstr|grep|rg|where|which|cd|pwd|copy|cp|mkdir)\b(?!.*&&)", re.I)


# ------------------------------------------------------------------------------------------- reading a tool's result

def _unescape(body):
    body = re.sub(r"\\(?:u[0-9a-fA-F]{0,3})?$", "", body) if not body.endswith("\\\\") else body   # cut inside an escape
    try:
        return json.loads(f'"{body}"', strict=False)
    except ValueError:
        return body.replace("\\r", "").replace("\\n", "\n").replace("\\t", "\t").replace('\\"', '"').replace("\\\\", "\\")


def output_text(result):
    """The text inside a JSON result (file content, stdout and stderr), also when the JSON was cut off; "" when the result
    is not such a JSON object."""
    result = str(result or "")
    if not re.match(r"\s*(?:<untrusted\b[^>]*>.*?\n)?\s*\{", result, re.S):
        return ""
    parts = [_unescape(body) for body in _FIELD.findall(result)]
    return "\n".join(p.replace("\r\n", "\n").strip("\n") for p in parts if p.strip())


def is_code(path):
    """Source code by its file name (settings, data and mark-up files are not)."""
    ext = _leaf(path).rsplit(".", 1)[-1].casefold()
    return ext in CODE_EXT and ext not in DATA_EXT


def part_note(result):
    """"(lines from 200 of 900)" when a read says it shows only part of a file, else ""."""
    said = dict(re.findall(r'"(total_lines|from|truncated)": (\d+|true)', str(result or "")))
    bits = ([f"lines from {said['from']}"] if said.get("from", "1") not in ("0", "1") else []) + (
        [f"{said['total_lines']} lines in the file"] if "total_lines" in said else []) + (
        ["cut short: not the whole file"] if said.get("truncated") == "true" else [])
    return f"({', '.join(bits)})" if bits else ""


def clip(text, limit, keep_end=False):
    """At most `limit` characters; keep_end keeps the start and (more of) the end: a failure is explained at the end."""
    if len(text) <= limit:
        return text
    if not keep_end:
        return text[: limit - 1] + "\u2026"
    head = limit // 4
    start = len(text) - (limit - head - 3)
    while start < len(text) and text[start - 1] == "\\":      # never start inside an escape such as \\" of a JSON result
        start += 1
    return text[:head] + "\n\u2026\n" + text[start:]


# ----------------------------------------------------------------------------------------------- commands and checks

def ran_and_failed(obs):
    """A command that ran and exited non-zero (a failing test, a compiler error): information for the next round, not a
    broken step. A refusal, a timeout or a bad argument is not. The exit code in the result itself settles it: a failing
    test whose output says "not found" or "denied" still ran."""
    if obs.get("tool") not in COMMAND_TOOLS or obs.get("ok") or obs.get("denied"):
        return False
    if re.search(r'"exit_code":\s*[1-9]', str(obs.get("result", ""))):
        return True
    if obs.get("error_kind") in ("permission_denied", "invalid_args", "timeout", "not_found"):
        return False
    text = f"{obs.get('error', '')} {obs.get('result', '')}"
    return bool(re.search(r'"exit_code":\s*[1-9]', text)) and "timed out" not in text.casefold()


def _argv(obs):
    args = obs.get("args") if isinstance(obs.get("args"), dict) else {}
    if args.get("program"):
        return [str(args["program"]), *map(str, args.get("args") or [])]
    line = str(args.get("command") or "")
    if _SHELL_META.search(line):
        return []            # a pipeline or a chain: its exit code is not the test's, and it may do more than test
    try:
        return [word.strip("\"'") for word in shlex.split(line, posix=False)]
    except ValueError:
        return []


def command_text(obs):
    args = obs.get("args") if isinstance(obs.get("args"), dict) else {}
    return " ".join([str(args["program"]), *map(str, args.get("args") or [])]) if args.get("program") else \
        str(args.get("command") or "")


def is_check(obs):
    """Does this call run tests, a build or a type check (and nothing else)? Only such a command may be run again after an
    edit without counting as a repeated side effect, so an unknown command is never one."""
    if obs.get("tool") not in COMMAND_TOOLS:
        return False
    argv = _argv(obs)
    if not argv or _NOT_A_RUN & set(argv):
        return False
    program = re.sub(r"\.(?:exe|cmd|bat)$", "", _norm(argv[0]).rsplit("/", 1)[-1])
    rest = argv[1:]
    if program == "uv" and rest[:1] == ["run"] and len(rest) > 1:
        program, rest = rest[1].casefold(), rest[2:]
    first = rest[0] if rest else ""
    if re.fullmatch(r"py|python[\d.]*", program):
        if first == "-m":
            return rest[1:2] in (["unittest"], ["pytest"], ["compileall"], ["mypy"])
        return bool(_TEST_FILE.match(_norm(first).rsplit("/", 1)[-1]))
    if program in ("pytest", "mypy", "tsc", "jest"):
        return True
    if program == "npm":
        return first in ("test", "t") or (first in ("run", "run-script") and bool(
            re.fullmatch(r"(?:test|build|typecheck|lint)", rest[1] if len(rest) > 1 else "")))
    if program == "node":
        return first == "--test"
    return first in {"go": ("test", "vet", "build"), "cargo": ("test", "check", "build"), "dotnet": ("test", "build")}.get(program, ())


def _real(obs):
    return not obs.get("duplicate") and not obs.get("denied") and not str(obs.get("result", "")).startswith(DRY_RUN)


def _finished_runs(observations, only=lambda obs: True):
    return [i for i, o in enumerate(observations)
            if o.get("tool") in COMMAND_TOOLS and _real(o) and (o.get("ok") or ran_and_failed(o)) and only(o)]


def _may_clear(obs):
    """A green command that can count as the check passing: a known check, or a project's own runner (`make test`, `python
    manage.py test`, `cd app && pytest`). Never one whose exit code hides the test's (a pipe, `;`, `||`) or that only looks."""
    line = command_text(obs)
    return is_check(obs) or (bool(_RUNNER.search(line)) and not _LOOKING.match(line) and not re.search(r"[|;`\n]|\$\(", line)
                             and not _NOT_A_RUN & set(line.split()))


def still_failing(observations, step_id=None):
    """The newest command run failed, or the newest test/build run did and only unrelated commands came after it (a green
    `dir` does not make red tests green). Of one step, or of the whole task when step_id is None."""
    mine = [o for o in observations if step_id in (None, o.get("step"))]
    runs = [o for o in mine if o.get("tool") in COMMAND_TOOLS and not o.get("duplicate")]
    checks = _finished_runs(mine, lambda o: _may_clear(o) if o.get("ok") else is_check(o))
    return bool(runs) and (ran_and_failed(runs[-1]) or bool(checks) and ran_and_failed(mine[checks[-1]]))


def _edited_code(obs):
    if obs.get("tool") not in EDIT_TOOLS or not obs.get("ok") or not _real(obs):
        return ""
    args = obs.get("args") if isinstance(obs.get("args"), dict) else {}
    for name in ("path", "destination", "source", "new_name"):
        if re.search(r"\." + _EXT + "$", str(args.get(name) or ""), re.I):
            return str(args[name])
    return ""


def unchecked_edit(observations):
    """"" or one sentence: a code file changed after the task's last test or build run, and which command to run again."""
    checks = _finished_runs(observations, _may_clear)
    if not checks:
        return ""
    changed = [name for name in map(_edited_code, observations[checks[-1] + 1:])
               if name and name.rsplit(".", 1)[-1].casefold() not in DATA_EXT]
    if not changed:
        return ""
    names = ", ".join(dict.fromkeys(_leaf(n) for n in changed[-3:]))
    return f"{names} changed after the last test run, so run `{command_text(observations[checks[-1]])[:160]}` again before DONE"


# ------------------------------------------------------------------------------------------------- the files involved

def _norm(path):
    return re.sub(r"^\./", "", str(path or "").replace("\\", "/")).casefold()


def _leaf(path):
    return str(path).replace("\\", "/").rsplit("/", 1)[-1]


def same_file(one, other):
    """The same file written differently ("a.py", "./a.py", "C:\\\\work\\\\a.py")."""
    one, other = _norm(one), _norm(other)
    return bool(one and other) and (one == other or one.endswith("/" + other) or other.endswith("/" + one))


def path_of(obs):
    args = obs.get("args") if isinstance(obs.get("args"), dict) else {}
    return str(args.get("path") or args.get("file") or "")


def _state(observations, path):
    for obs in reversed(observations):
        if not obs.get("ok") or obs.get("duplicate"):
            continue
        if _edited_code(obs) and same_file(_edited_code(obs), path):
            return "you changed it"
        if obs.get("tool") in READ_TOOLS and same_file(path_of(obs), path):
            return "read"
    return "not read yet"


def files_involved(goal, observations, exists=os.path.isfile):
    """While the newest test or command run is red: one line naming the files it and the request point at, code before
    tests, the newest frame first. Library frames are left out. A test file also brings the module it is named after
    (test_x.py -> x.py) when that file exists. "" when nothing is red or nothing is named."""
    if not still_failing(observations):
        return ""
    red = next(o for o in reversed(observations) if ran_and_failed(o) and not o.get("duplicate"))
    text = output_text(red.get("result")) or str(red.get("result") or red.get("error") or "")
    folder = re.search(r'"cwd": "((?:[^"\\]|\\.)*)"', str(red.get("result", "")))
    folder = _unescape(folder.group(1)) if folder else ""
    known = [path_of(o) for o in observations if o.get("tool") in READ_TOOLS and o.get("ok")]
    asked = [m.group(0) for m in _NAMED.finditer(goal or "")]
    found = []          # [path, line]

    def add(path, line=""):
        """True when the path may be used at all (a network path from a command's output is never touched)."""
        plain = path.replace("\\", "/")
        if not _SAFE_PATH.fullmatch(path) or plain.startswith("//") or _LIBRARY.search(plain):
            return False
        if any(same_file(path, row[0]) for row in found):
            return True
        spelled = next((p for p in asked + known if same_file(p, path)), None)
        if spelled is None and folder and not os.path.isabs(path):
            spelled = os.path.join(folder, path)
        found.append([spelled or path, line])
        return True

    frames = [(m.group("quoted") or m.group("plain"), m.group("n1") or m.group("n2")) for m in _FRAME.finditer(text)]
    for path, line in reversed(frames):
        if not add(path, line):
            continue
        named_after = re.sub(r"^tests?_|_tests?(?=\.\w+$)|[.-](?:test|spec)(?=\.\w+$)", "", _leaf(path), flags=re.I)
        if named_after != _leaf(path):
            full = path if os.path.isabs(path) else os.path.join(folder, path) if folder else ""
            here = os.path.dirname(full)
            for candidate in (os.path.join(here, named_after), os.path.join(os.path.dirname(here), named_after)) if full else ():
                if exists(candidate):
                    add(candidate)
                    break
    for path in asked:
        add(path)
    found.sort(key=lambda row: bool(_TEST_FILE.match(_leaf(row[0]))))      # stable: code first, then tests
    rows = [f"{path}{f' line {line}' if line else ''} ({_state(observations, path)})" for path, line in found[:MAX_FILES]]
    return "Files involved: " + "; ".join(rows) if rows else ""
