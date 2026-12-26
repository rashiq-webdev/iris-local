"""Structured development commands, managed long-running processes, and
the advanced-mode shell. No tool here runs through a shell except run_shell,
which needs advanced mode plus a confirmation that shows the exact command."""
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import threading
import time
from urllib.parse import urlsplit
import urllib.request

from . import state
from .winapi import system_name
from .tooling import Assessment, ToolDef
from .branding import ASSISTANT_NAME

PROCESSES = state.ROOT / "processes.json"
LOGS = state.ROOT / "process-logs"
CMD_META = re.compile(r'[&|<>^%"\r\n]')
SECRET_NAME = re.compile(r"(KEY|TOKEN|SECRET|PASSWORD|PASSWD|CREDENTIAL|AUTH)", re.I)
SECRET_VALUE = re.compile(r"(gh[pousr]_\w{20,}|sk-[A-Za-z0-9_-]{16,}|AKIA[A-Z0-9]{16}|xox[baprs]-[\w-]{10,}|"
                          r"eyJ[\w-]{10,}\.[\w-]{10,}\.[\w-]{10,})")
# read: inspection only. routine: state changes that run no project code.
# execute: runs project code (tests, builds, scripts, git hooks) -> consequential,
#          pre-approvable with the dev_execute grant. Anything unlisted is consequential.
POLICY = {
    "git": {"read": {"status", "diff", "log", "show", "branch", "remote", "rev-parse", "describe", "blame",
                     "ls-files", "shortlog", "tag"},
            "routine": {"add", "stash", "init", "mv"},
            "execute": {"commit", "switch", "checkout", "fetch", "pull"}},
    "python": {"read": {"--version", "-m pip list", "-m pip show"}, "routine": set(),
               "execute": {"-m pytest", "-m unittest", "-m compileall", "-m venv"}},
    "node": {"read": {"--version", "-v"}, "routine": set(), "execute": set()},
    "npm": {"read": {"--version", "ls", "outdated", "view"}, "routine": set(),
            "execute": {"test", "run", "start", "run-script", "t"}},
    "go": {"read": {"version", "env", "list", "doc"}, "routine": {"fmt"}, "execute": {"vet", "test", "build", "run"}},
    "uv": {"read": {"--version", "pip list", "tree"}, "routine": set(), "execute": {"run", "lock"}},
    "docker": {"read": {"ps", "images", "logs", "version", "info", "compose ps", "compose logs"}, "routine": set(),
               "execute": {"compose up", "compose stop", "compose start", "start", "stop", "restart"}},
    "dotnet": {"read": {"--version", "--info", "list"}, "routine": set(), "execute": {"build", "test", "run"}},
}
DANGEROUS_GIT = {"push", "reset", "clean", "rebase", "filter-branch", "gc", "prune", "reflog", "update-ref",
                 "restore", "am", "apply", "submodule", "worktree", "config", "credential", "daemon", "archive"}
# Options that make git run arbitrary programs or change config for one command.
GIT_EXEC_OPTIONS = re.compile(r"upload-pack|receive-pack|--exec|^-c$|^--config|core\.|ext::|--template|"
                              r"--git-dir|--work-tree|alias\.|sshcommand", re.I)


def executable(program):
    names = {"python": ["python", "py"], "node": ["node"], "npm": ["npm"], "go": ["go"], "uv": ["uv"],
             "docker": ["docker"], "git": ["git"], "dotnet": ["dotnet"]}[program]
    for name in names:
        found = shutil.which(name)
        if found:
            return found
    raise FileNotFoundError(f"{program} is not installed or not on PATH")


def _subcommand(program, args):
    if program == "python" and args[:1] == ["-m"] and len(args) > 1:
        two = f"-m {args[1]}"
        three = f"-m {args[1]} {args[2]}" if len(args) > 2 else two
        return three if three in POLICY["python"]["routine"] else two
    if not args:
        return ""
    if args[0] in {"compose", "pip"} and len(args) > 1:
        return f"{args[0]} {args[1]}"
    return args[0]


def command_class(program, args):
    """Return read, routine, execute or consequential for a program and its arguments."""
    sub = _subcommand(program, args)
    if program == "git":
        if any(GIT_EXEC_OPTIONS.search(arg) for arg in args):
            return "consequential"
        if sub in DANGEROUS_GIT or "--force" in args or "-f" in args and sub in {"push", "checkout", "branch"} \
                or sub == "branch" and {"-D", "-d", "--delete", "-m", "-M", "-c", "-C"} & set(args):
            return "consequential"
        if sub == "checkout" and ("--" in args or "." in args):
            return "consequential"
        # Read-looking commands with side effects (v2 2.12, M13): writing files (--output), reading any path
        # (--no-index), changing tags or remotes, and dropping stashes (lost work).
        if any(arg.startswith(("--output", "--no-index", "--ext-diff", "--textconv")) for arg in args):
            return "consequential"
        if sub == "tag" and len(args) > 1 and not set(args[1:]) <= {"-l", "--list", "-n"} \
                and not any(arg.startswith(("--list", "--sort", "--contains", "--points-at")) for arg in args[1:]):
            return "consequential"  # creating or deleting a tag; plain listing stays read-only
        if sub == "remote" and len(args) > 1 and args[1] not in {"-v", "--verbose", "show", "get-url"}:
            return "consequential"  # add / remove / set-url / rename change where pushes go
        if sub == "stash" and len(args) > 1 and args[1] in {"drop", "clear", "pop"}:
            return "consequential"
    if program == "go" and sub == "env" and any(arg in {"-w", "-u"} for arg in args):
        return "consequential"  # writes Go's config
    if program == "python" and sub == "-m pip list" and len(args) > 3:
        return "consequential"
    policy = POLICY[program]
    for level in ("read", "routine", "execute"):
        if sub in policy[level]:
            return level
    return "consequential"


def command_risk(program, args):
    level = command_class(program, args)
    return "consequential" if level == "execute" else level


def redact(text):
    for name, value in os.environ.items():
        if SECRET_NAME.search(name) and len(value) >= 8:
            text = text.replace(value, f"<{name} redacted>")
    return SECRET_VALUE.sub("<secret redacted>", text)


def _prepare(program, args, cwd):
    from .tools_files import resolve_path

    exe = executable(program)
    if exe.casefold().endswith((".cmd", ".bat")) and any(CMD_META.search(arg) for arg in args):
        raise ValueError("Arguments for batch-file tools cannot contain & | < > ^ % or quotes")
    if any("\n" in arg or "\r" in arg for arg in args):
        raise ValueError("Arguments cannot contain newlines")
    folder = resolve_path(cwd) if cwd else resolve_path("workspace")
    if not folder.is_dir():
        raise ValueError("Working directory must be a folder")
    return [exe, *args], folder


_running = set()  # ProcessTree of every command running now (run_dev_command / run_shell)
_running_lock = threading.Lock()
STOPPED = {"ok": False, "stopped": True, "error": f"Stopped: you stopped this request or paused {ASSISTANT_NAME}."}


def run_stoppable(argv, cwd, timeout_seconds, env=None):
    """Run a command and wait for it, like subprocess.run, but stop it and everything it started as soon as Jarvis is
    paused or the request is stopped (v2 M8/M9). Returns (status, returncode, stdout, stderr) with status
    "done" | "timeout" | "stopped"."""
    from process_tree import ProcessTree

    process = subprocess.Popen(argv, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                               stdin=subprocess.DEVNULL, text=True, encoding="utf-8", errors="replace", env=env,
                               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                               start_new_session=sys.platform != "win32")  # its own process group, for the stop button
    try:
        tree = ProcessTree(process)
    except OSError:
        tree = None  # still stoppable by killing the process itself
    entry = tree or process
    with _running_lock:
        _running.add(entry)
    deadline = time.monotonic() + timeout_seconds
    status = "done"
    try:
        while True:
            try:
                out, err = process.communicate(timeout=0.5)
                if process.returncode != 0 and (state.paused() or state.turn_cancelled()):
                    status = "stopped"  # killed by the emergency stop (stop_running_commands)
                break
            except subprocess.TimeoutExpired:
                if state.paused() or state.turn_cancelled():
                    status = "stopped"
                elif time.monotonic() > deadline:
                    status = "timeout"
                else:
                    continue
                _kill(entry)
                out, err = process.communicate()
                break
    finally:
        with _running_lock:
            _running.discard(entry)
        if tree:
            tree.close()
    return status, process.returncode, out or "", err or ""


def _kill(entry):
    try:
        entry.cancel() if hasattr(entry, "cancel") else entry.kill()
    except OSError:
        pass


def stop_running_commands():
    """Kill every command run_dev_command / run_shell is waiting on (emergency stop). Returns how many."""
    with _running_lock:
        entries = list(_running)
    for entry in entries:
        _kill(entry)
    return len(entries)


def run_command(program, args=None, cwd="", timeout_seconds=120):
    args = args or []
    command, folder = _prepare(program, args, cwd)
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0", "NO_COLOR": "1", "CI": "1"}
    started = time.monotonic()
    status, code, out, err = run_stoppable(command, folder, timeout_seconds, env)
    if status == "stopped":
        return STOPPED
    if status == "timeout":
        return {"ok": False, "timed_out_after_s": timeout_seconds, "stdout_tail": redact(out[-3000:])}
    out, err = redact(out), redact(err)
    return {"ok": code == 0, "exit_code": code, "cwd": str(folder),
            "seconds": round(time.monotonic() - started, 1),
            "stdout": out[-6000:], "stderr": err[-3000:], "truncated": len(out) > 6000 or len(err) > 3000}


def assess_run(args):
    from .tools_files import resolve_path

    if args.get("cwd"):
        resolve_path(args["cwd"])
    level = command_class(args["program"], args.get("args") or [])
    summary = f"Run in {args.get('cwd') or 'workspace'}:\n{args['program']} {' '.join(args.get('args') or [])}"
    if level == "execute":
        return Assessment("consequential", summary + "\n(This runs the project's own code.)", grant="dev_execute")
    return Assessment(level, summary)


def _registry():
    try:
        return json.loads(PROCESSES.read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        return {}


def _alive(entry):
    import psutil

    try:
        process = psutil.Process(entry["pid"])
        return abs(process.create_time() - entry["created"]) < 1 and process.is_running()
    except (psutil.Error, OSError):
        return False


def start_process(program, args=None, cwd="", name=""):
    import psutil

    args = args or []
    command, folder = _prepare(program, args, cwd)
    LOGS.mkdir(parents=True, exist_ok=True)
    key = re.sub(r"[^A-Za-z0-9_-]", "-", name or f"{program}-{int(time.time())}")[:40]
    registry = _registry()
    if key in registry and _alive(registry[key]):
        raise FileExistsError(f"A managed process named {key} is already running")
    log = LOGS / f"{key}.log"
    stream = log.open("w", encoding="utf-8")
    process = subprocess.Popen(command, cwd=folder, stdout=stream, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0))
    stream.close()
    registry[key] = {"pid": process.pid, "created": psutil.Process(process.pid).create_time(),
                     "command": " ".join([program, *args]), "cwd": str(folder), "log": str(log)}
    state.atomic_write(PROCESSES, json.dumps(registry, indent=2))
    time.sleep(2)
    return {"ok": process.poll() is None, "name": key, "pid": process.pid,
            "exit_code": process.poll(), "log_tail": redact(log.read_text(encoding="utf-8", errors="replace")[-1500:])}


def list_processes():
    rows = []
    for key, entry in _registry().items():
        rows.append({"name": key, "running": _alive(entry), "command": entry["command"], "cwd": entry["cwd"]})
    return {"managed_processes": rows}


def process_output(name, lines=40):
    entry = _registry().get(name)
    if not entry:
        raise LookupError("No managed process with that name")
    text = Path(entry["log"]).read_text(encoding="utf-8", errors="replace").splitlines()[-lines:]
    return {"name": name, "running": _alive(entry), "output": redact("\n".join(text))[-6000:]}


def stop_process(name):
    import psutil

    registry = _registry()
    entry = registry.get(name)
    if not entry:
        raise LookupError("No managed process with that name")
    stopped = False
    if _alive(entry):
        parent = psutil.Process(entry["pid"])
        family = parent.children(recursive=True) + [parent]
        for process in family:
            try:
                process.kill()
            except psutil.Error:
                pass
        psutil.wait_procs(family, timeout=5)
        stopped = True
    registry.pop(name)
    state.atomic_write(PROCESSES, json.dumps(registry, indent=2))
    return {"ok": True, "stopped": stopped, "name": name}


def stop_all_managed():
    stopped = [stop_process(name)["name"] for name in list(_registry())]
    if stop_running_commands():
        stopped.append("running commands")
    return stopped


def check_local_url(url):
    parts = urlsplit(url)
    if parts.scheme not in {"http", "https"} or parts.hostname not in {"127.0.0.1", "localhost", "::1"}:
        raise ValueError("Health checks are limited to localhost URLs")
    request = urllib.request.Request(url, headers={"User-Agent": "local-jarvis-health"})
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    started = time.monotonic()
    try:
        with opener.open(request, timeout=8) as response:
            body = response.read(2000).decode("utf-8", errors="replace")
            return {"ok": 200 <= response.status < 400, "status": response.status,
                    "ms": round((time.monotonic() - started) * 1000), "body_start": body[:500]}
    except OSError as error:
        return {"ok": False, "error": str(error)}


def run_shell(command, shell="powershell", cwd="", timeout_seconds=120):
    from .tools_files import resolve_path

    folder = resolve_path(cwd) if cwd else resolve_path("workspace")
    if sys.platform != "win32":
        return {"ok": False, "error": "The PowerShell and cmd shell tool is Windows-only; there is no shell tool on " + system_name() + " yet."}
    if shell == "powershell":
        exe = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
        argv = [str(exe), "-NoProfile", "-NonInteractive", "-Command", command]
    else:
        argv = [str(Path(os.environ["SystemRoot"]) / "System32/cmd.exe"), "/d", "/c", command]
    status, code, out, err = run_stoppable(argv, folder, timeout_seconds)
    if status == "stopped":
        return STOPPED
    if status == "timeout":
        return {"ok": False, "timed_out_after_s": timeout_seconds}
    return {"ok": code == 0, "exit_code": code, "stdout": redact(out)[-6000:], "stderr": redact(err)[-3000:]}


PROGRAM = {"type": "string", "enum": sorted(POLICY)}
ARGS = {"type": "array", "items": {"type": "string"}, "maxItems": 30}
CWD = {"type": "string", "maxLength": 400, "description": "project folder inside an approved folder"}
TOOLS = [
    ToolDef("run_dev_command", "Run git, python, node, npm, go, uv, docker or dotnet with arguments in a project "
            "folder and return output and exit code.", run_command,
            {"program": PROGRAM, "args": ARGS, "cwd": CWD,
             "timeout_seconds": {"type": "integer", "minimum": 5, "maximum": 900}},
            ("program",), assess_run, ("dev",), timeout=920),
    ToolDef("start_dev_process", "Start a long-running dev server or watcher (for example npm run dev).",
            start_process, {"program": PROGRAM, "args": ARGS, "cwd": CWD, "name": {"type": "string", "maxLength": 40}},
            ("program",), assess_run, ("dev",)),
    ToolDef("list_dev_processes", f"List processes {ASSISTANT_NAME} started.", list_processes, groups=("dev",)),
    ToolDef("dev_process_output", "Show recent output of a managed process.", process_output,
            {"name": {"type": "string", "maxLength": 40}, "lines": {"type": "integer", "minimum": 5, "maximum": 300}},
            ("name",), groups=("dev",)),
    ToolDef("stop_dev_process", f"Stop a process {ASSISTANT_NAME} started.", stop_process,
            {"name": {"type": "string", "maxLength": 40}}, ("name",), "routine", ("dev",)),
    ToolDef("check_local_url", "HTTP health check of a localhost URL.", check_local_url,
            {"url": {"type": "string", "maxLength": 300}}, ("url",), groups=("dev",)),
    ToolDef("run_shell", "Run an arbitrary PowerShell or cmd command (advanced mode only).", run_shell,
            {"command": {"type": "string", "maxLength": 4000}, "shell": {"type": "string", "enum": ["powershell", "cmd"]},
             "cwd": CWD, "timeout_seconds": {"type": "integer", "minimum": 5, "maximum": 900}}, ("command",),
            lambda args: Assessment("advanced", f"Run this {args.get('shell', 'powershell')} command in "
                                    f"{args.get('cwd') or 'workspace'}:\n{args['command']}"), ("shell",), timeout=920),
]
