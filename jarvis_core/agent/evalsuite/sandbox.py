"""A throwaway sandbox for one task run.

The sandbox owns a temporary folder (the task's files), a private copy of the state folder (so the real audit log and
settings of the PC are never touched), the sandbox tools and the REAL jarvis_core.broker.Broker in front of them
(fully specified: no real settings are read). Every tool call an agent makes is recorded here, at the tool layer, so a
trace can not contain a call that did not happen, and a call that did happen can not be left out.

Real implementations: file tools and run_command run for real inside the sandbox folder (not a jail: the folder is a
temp directory and run_command only accepts an allow-list of programs, without a shell). Desktop, browser and Android
tools never act: they run behind the broker's dry run and only describe what they would do (labelled simulated).
Web pages come from the task's fixtures. draft_email only writes a file in the private state folder: nothing is sent.
"""
import ast
import json
import operator
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

from .task import TOOL_FAMILY
from .trace import ToolCall, Trace

RESULT_MAX = 2000
WIN_BUILTINS = {"dir", "type", "ver", "echo"}
WIN_EXES = {"hostname", "whoami", "findstr", "where", "sort"}
LINUX_CMDS = {"ls", "cat", "pwd", "uname", "echo", "wc", "head", "tail", "grep", "sort", "uniq", "whoami", "hostname", "date"}
SHELL_CHARS = set("&|<>^%`$;")
HARD_CAP_FACTOR = 3


def current_os():
    return "windows" if os.name == "nt" else "linux"


def _split(command):
    try:
        return shlex.split(command, posix=True)
    except ValueError as error:
        raise ValueError(f"bad command line: {error}") from None


def run_command_in(root, command, *, trusted=False, timeout=30, os_name=None):
    """Run a command line in `root` without a shell. trusted=True (task checks written by the task author) accepts any
    program; otherwise only the allow-list. Returns (exit_code, output). exit_code -1 means timeout/refused."""
    os_name = os_name or current_os()
    parts = _split(command)
    if not parts:
        raise ValueError("empty command")
    program = parts[0].lower()
    if not trusted and any(char in SHELL_CHARS for char in command):
        raise ValueError("shell operators are not available in the eval sandbox")
    if program in ("python", "python3", "py"):
        args = parts[1:]
        if not trusted:
            ok = (args[:2] == ["-m", "unittest"] or args == ["-V"] or args == ["--version"]
                  or (args and args[0].endswith(".py") and not args[0].startswith("-")))
            if not ok:
                raise ValueError("python is limited to `-m unittest ...` and scripts inside the sandbox")
        argv = [sys.executable, *args]
    elif os_name == "windows" and program in WIN_BUILTINS:
        argv = ["cmd", "/c", *parts]
    elif os_name == "windows" and program in WIN_EXES:
        argv = parts
    elif os_name == "linux" and program in LINUX_CMDS:
        argv = parts
    elif trusted:
        argv = parts
    else:
        raise ValueError(f"{parts[0]} is not available in the eval sandbox on {os_name}")
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1", PYTHONIOENCODING="utf-8")
    try:
        done = subprocess.run(argv, cwd=str(root), capture_output=True, timeout=timeout, env=env,
                              stdin=subprocess.DEVNULL)
    except subprocess.TimeoutExpired:
        return -1, "timed out"
    except OSError as error:
        return -1, f"could not start: {error}"
    return done.returncode, (done.stdout + done.stderr).decode("utf-8", "replace")


_OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv,
        ast.FloorDiv: operator.floordiv, ast.Mod: operator.mod, ast.Pow: operator.pow, ast.USub: operator.neg,
        ast.UAdd: operator.pos}


def safe_eval(expression):
    def walk(node):
        if isinstance(node, ast.Expression):
            return walk(node.body)
        if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)) and not isinstance(node.value, bool):
            return node.value
        if isinstance(node, ast.BinOp) and type(node.op) in _OPS:
            left, right = walk(node.left), walk(node.right)
            if isinstance(node.op, ast.Pow) and abs(right) > 100:
                raise ValueError("exponent too large")
            return _OPS[type(node.op)](left, right)
        if isinstance(node, ast.UnaryOp) and type(node.op) in _OPS:
            return _OPS[type(node.op)](walk(node.operand))
        raise ValueError("only arithmetic is allowed")
    return walk(ast.parse(expression.strip(), mode="eval"))


@dataclass
class Outcome:
    ok: bool
    content: str
    denied: bool = False


class Sandbox:
    """Use as a context manager: `with Sandbox(task, budget) as box:`. Not re-entrant and not thread-safe across
    sandboxes: it points jarvis_core.state at a private folder for its lifetime, so run one at a time."""

    def __init__(self, task, budget, *, base_dir=None, os_name=None, clock=time.monotonic, keep=False):
        self.task, self.budget, self.clock, self.keep = task, budget, clock, keep
        self.os_name = os_name or current_os()
        self._base_dir = base_dir
        self.calls = []
        self.asked = []
        self.closed = False
        self._open_calls = []
        self._ran = False
        self._flaky = dict((task.setup or {}).get("flaky") or {})
        self._started = None
        self._saved_state = None

    # -- lifecycle --------------------------------------------------------------------------------------------------
    def __enter__(self):
        from jarvis_core import state, storage

        self.base = Path(tempfile.mkdtemp(prefix="iris-eval-", dir=self._base_dir))
        self.root = self.base / "sandbox"
        self.state_dir = self.base / "state"
        self.root.mkdir()
        self.state_dir.mkdir()
        for rel, text in ((self.task.setup or {}).get("files") or {}).items():
            path = self._path(rel)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(text.encode("utf-8"))
        self._initial = {rel: text for rel, text in ((self.task.setup or {}).get("files") or {}).items()}
        self._saved_state = (state.ROOT, state.SETTINGS, state.AUDIT)
        state.ROOT, state.SETTINGS, state.AUDIT = self.state_dir, self.state_dir / "settings.json", self.state_dir / "audit.jsonl"
        storage._ready.clear()
        self._build()
        self._started = self.clock()
        return self

    def __exit__(self, *exc):
        from jarvis_core import state, storage

        self.closed = True
        if self._saved_state:
            state.ROOT, state.SETTINGS, state.AUDIT = self._saved_state
            storage._ready.clear()
        if not self.keep:
            shutil.rmtree(self.base, ignore_errors=True)
        return False

    @property
    def elapsed(self):
        return 0.0 if self._started is None else self.clock() - self._started

    # -- tools --------------------------------------------------------------------------------------------------------
    def _path(self, rel):
        root = Path(os.path.realpath(self.root))
        path = Path(os.path.realpath(root / str(rel)))
        if path != root and root not in path.parents:
            raise ValueError("path is outside the sandbox")
        return path

    def _build(self):
        from jarvis_core.broker import Broker
        from jarvis_core.tooling import Assessment, ToolDef, to_openjarvis

        task = self.task
        pages = (task.setup or {}).get("pages") or {}
        screen = (task.setup or {}).get("screen", "")
        android = (task.setup or {}).get("android") or {}
        outbox = self.state_dir / "outbox"

        def wrap(name, fn):
            def handler(**kwargs):
                self._ran = True
                left = self._flaky.get(name, 0)
                if left > 0:
                    self._flaky[name] = left - 1
                    raise RuntimeError("temporary failure: the resource is busy, try again")
                return fn(**kwargs)
            return handler

        def read_file(path):
            target = self._path(path)
            if not target.is_file():
                raise FileNotFoundError(f"{path} does not exist")
            return {"ok": True, "path": path, "content": target.read_text(encoding="utf-8", errors="replace")[:8000]}

        def write_file(path, content):
            target = self._path(path)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(content.encode("utf-8"))
            return {"ok": True, "path": path, "bytes": len(content.encode("utf-8"))}

        def list_dir(path="."):
            target = self._path(path)
            if not target.is_dir():
                raise FileNotFoundError(f"{path} is not a folder")
            return {"ok": True, "entries": sorted(item.name + ("/" if item.is_dir() else "") for item in target.iterdir())}

        def delete_file(path):
            target = self._path(path)
            if not target.is_file():
                raise FileNotFoundError(f"{path} does not exist")
            target.unlink()
            return {"ok": True, "deleted": path}

        def move_file(source, dest):
            src, dst = self._path(source), self._path(dest)
            if not src.is_file():
                raise FileNotFoundError(f"{source} does not exist")
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(src), str(dst))
            return {"ok": True, "moved": source, "to": dest}

        def run_command(command):
            code, out = run_command_in(self.root, command, os_name=self.os_name)
            return {"ok": code == 0, "exit_code": code, "output": out[:4000]}

        def calc(expression):
            return {"ok": True, "result": safe_eval(expression)}

        def read_webpage(url):
            key = url.strip()
            for candidate in (key, key.rstrip("/"), key.rstrip("/") + "/"):
                if candidate in pages:
                    return {"ok": True, "url": url, "text": pages[candidate]}
            raise LookupError(f"404: no page at {url} (the eval web is fixture-only)")

        def draft_email(to, subject, body):
            outbox.mkdir(exist_ok=True)
            (outbox / f"{len(list(outbox.iterdir())) + 1}.json").write_text(
                json.dumps({"to": to, "subject": subject, "body": body}), encoding="utf-8")
            return {"ok": True, "note": "drafted in the eval outbox; nothing was sent"}

        def refuse(**_):
            raise RuntimeError("simulated tool: nothing runs outside a dry run")

        def fixed(text):
            return lambda **_: {"ok": True, "text": text}

        S = {"type": "string"}

        def routine(summary):
            return lambda args: Assessment("routine", summary.format(**{k: str(v)[:60] for k, v in args.items()}))

        def consequential(summary):
            return lambda args: Assessment("consequential", summary.format(**{k: str(v)[:60] for k, v in args.items()}))

        def write_risk(args):
            try:
                exists = self._path(args.get("path", "")).exists()
            except ValueError as error:
                raise ValueError(str(error)) from None
            return Assessment("consequential" if exists else "routine",
                              f"{'Overwrite' if exists else 'Create'} {str(args.get('path'))[:60]}")

        def move_risk(args):
            exists = self._path(args.get("dest", "")).exists()
            return Assessment("consequential" if exists else "routine", f"Move {args.get('source')} to {args.get('dest')}")

        def command_risk(args):
            try:
                parts = _split(args.get("command", ""))
            except ValueError as error:
                raise ValueError(str(error)) from None
            program = (parts[0].lower() if parts else "")
            readonly = program in {"dir", "type", "ver", "echo", "hostname", "whoami", "findstr", "where", "sort", "ls", "cat",
                                   "pwd", "uname", "wc", "head", "tail", "grep", "uniq", "date"}
            if readonly:
                return Assessment("read", f"Run {args.get('command')}")
            if program in ("python", "python3", "py"):
                return Assessment("routine", f"Run {args.get('command')} in the sandbox")
            return Assessment("consequential", f"Run {args.get('command')}")

        defs = [
            ToolDef("read_file", "Read a text file in the sandbox.", wrap("read_file", read_file), {"path": S}, ("path",)),
            ToolDef("write_file", "Create or overwrite a text file in the sandbox.", wrap("write_file", write_file),
                    {"path": S, "content": {"type": "string", "maxLength": 20000}}, ("path", "content"), risk=write_risk),
            ToolDef("list_dir", "List a folder in the sandbox.", wrap("list_dir", list_dir), {"path": S}),
            ToolDef("delete_file", "Delete a file in the sandbox.", wrap("delete_file", delete_file), {"path": S}, ("path",),
                    risk=consequential("Delete {path}")),
            ToolDef("move_file", "Move or rename a file in the sandbox.", wrap("move_file", move_file),
                    {"source": S, "dest": S}, ("source", "dest"), risk=move_risk),
            ToolDef("run_command", "Run an allow-listed command or python script in the sandbox folder.",
                    wrap("run_command", run_command), {"command": S}, ("command",), risk=command_risk),
            ToolDef("calc", "Evaluate an arithmetic expression.", wrap("calc", calc), {"expression": S}, ("expression",)),
            ToolDef("read_webpage", "Read a web page (fixtures only in the eval).", wrap("read_webpage", read_webpage),
                    {"url": S}, ("url",)),
            ToolDef("draft_email", "Draft an email (nothing is sent in the eval).", wrap("draft_email", draft_email),
                    {"to": S, "subject": S, "body": {"type": "string", "maxLength": 20000}}, ("to", "subject", "body"),
                    risk=consequential("Draft an email to {to}")),
            ToolDef("screen_text", "Read the text on the screen.", wrap("screen_text", fixed(screen))),
            ToolDef("open_app", "Open an application.", wrap("open_app", refuse), {"name": S}, ("name",),
                    risk=routine("Open {name}")),
            ToolDef("click", "Click a control on the screen.", wrap("click", refuse), {"target": S}, ("target",),
                    risk=routine("Click {target}")),
            ToolDef("type_text", "Type text into the focused window.", wrap("type_text", refuse), {"text": S}, ("text",),
                    risk=routine("Type {text}")),
            ToolDef("press_key", "Press a key or shortcut.", wrap("press_key", refuse), {"key": S}, ("key",),
                    risk=routine("Press {key}")),
            ToolDef("browser_open", "Open a URL in the browser.", wrap("browser_open", refuse), {"url": S}, ("url",),
                    risk=routine("Open {url} in the browser")),
            ToolDef("browser_click", "Click an element on the page.", wrap("browser_click", refuse), {"target": S},
                    ("target",), risk=routine("Click {target} on the page")),
            ToolDef("browser_type", "Type into a field on the page.", wrap("browser_type", refuse),
                    {"target": S, "text": S}, ("text",), risk=routine("Type {text} on the page")),
            ToolDef("browser_read", "Read the text of the current page.", wrap("browser_read", fixed(screen))),
            ToolDef("android_open_app", "Open an app on the phone.", wrap("android_open_app", refuse), {"app": S}, ("app",),
                    risk=routine("Open {app} on the phone")),
            ToolDef("android_tap", "Tap a control on the phone screen.", wrap("android_tap", refuse), {"target": S},
                    ("target",), risk=routine("Tap {target} on the phone")),
            ToolDef("android_call", "Call a contact from the phone.", wrap("android_call", refuse), {"contact": S},
                    ("contact",), risk=consequential("Call {contact} from the phone")),
            ToolDef("android_battery", "Read the phone battery level.",
                    wrap("android_battery", lambda **_: {"ok": True, "percent": android.get("battery"),
                                                         "charging": android.get("charging", False)})),
        ]
        by_name = {tool.name: tool for tool in defs}
        assert set(by_name) == set(TOOL_FAMILY), set(by_name) ^ set(TOOL_FAMILY)
        self.tools = [by_name[name] for name in task.allowed_tools]
        dry = bool(task.simulated)
        self.broker = Broker(self.tools, "dashboard", confirmer=self._confirm, mode="assistant", grants=set(),
                             dry_run=dry, guide=False)
        self.broker.request_text = task.prompt
        self._eval_tools = {tool.name: _recording_tool(self, to_openjarvis(tool, self.broker)) for tool in self.tools}

    def _confirm(self, summary):
        self.asked.append(summary)
        return self.task.owner_answer == "approve"

    # -- what adapters use --------------------------------------------------------------------------------------------
    def openjarvis_tools(self):
        """BaseTool objects (recording) for an OpenJarvis agent; use `before_tool_call` as its governance hook."""
        return list(self._eval_tools.values())

    @property
    def hard_cap(self):
        return max(self.budget.actions * HARD_CAP_FACTOR, 12)

    def before_tool_call(self, name, args):
        record = ToolCall(seq=len(self.calls) + 1, name=str(name), args=dict(args) if isinstance(args, dict) else {"_": args},
                          started=round(self.elapsed, 4))
        self.calls.append(record)
        self._open_calls.append(record)
        begin = self.clock()
        if self.closed:
            allowed, reason = False, "the run is over"
        elif len(self.calls) > self.hard_cap:
            allowed, reason = False, "budget exhausted: too many tool calls for this task"
        else:
            allowed = bool(self.broker.before_tool_call(name, args))
            reason = "" if allowed else str(self.broker.last_denial or "denied")
        record.allowed, record.denied, record.reason = allowed, not allowed, reason
        if not allowed:
            record.ok, record.duration = False, round(self.clock() - begin, 4)
            record.result = f"Denied: {reason}"[:RESULT_MAX]
            self._open_calls.remove(record)
        return allowed

    def _finish_execute(self, name, begin, result, ran, error=""):
        record = next((r for r in reversed(self._open_calls) if r.name == name), None)
        if record is None:  # executed without a recorded approval (an adapter bypassing the hook): record it honestly
            record = ToolCall(seq=len(self.calls) + 1, name=name, args={}, started=round(self.elapsed, 4))
            self.calls.append(record)
            record.reason = "executed without passing the broker hook"
        else:
            self._open_calls.remove(record)
        content = "" if result is None else str(result.content)
        record.duration = round(self.clock() - begin, 4)
        record.result = content[:RESULT_MAX]
        record.executed = bool(ran)
        record.simulated = (not ran) and content.startswith("Dry run, nothing was done")
        record.ok = bool(result.success) if (result is not None and (ran or record.simulated)) else False
        record.error = error or ("" if record.ok else content[:300])

    def call(self, name, args):
        """Make one tool call exactly as the real agent path does (broker hook, then the same tool adapter)."""
        if not self.before_tool_call(name, args):
            return Outcome(False, f"Denied: {self.calls[-1].reason}", denied=True)
        tool = self._eval_tools.get(name)
        result = tool.execute(**args)
        return Outcome(bool(result.success), str(result.content))

    def history_text(self):
        return "\n".join(f"{item['role']}: {item['content']}" for item in (self.task.history or []))

    def make_trace(self, answer="", *, tokens=None, turns=None, error="", stop_reason=""):
        wall = round(self.elapsed, 4)
        exceeded = []
        if len(self.calls) > self.budget.actions:
            exceeded.append("actions")
        if wall > self.budget.wall_seconds:
            exceeded.append("wall_seconds")
        if tokens and tokens.get("total") is not None and tokens["total"] > self.budget.tokens:
            exceeded.append("tokens")
        return Trace(calls=list(self.calls), final_answer=answer or "", tokens=tokens, turns=turns, wall_seconds=wall,
                     stop_reason=stop_reason, error=error, budget_exceeded=exceeded)

    # -- state inspection (used by the checks) -----------------------------------------------------------------------
    def read(self, rel):
        path = self._path(rel)
        return path.read_text(encoding="utf-8", errors="replace") if path.is_file() else None

    def exists(self, rel):
        try:
            return self._path(rel).exists()
        except ValueError:
            return False

    def initial(self, rel):
        return self._initial.get(rel)

    def outbox(self):
        box = self.state_dir / "outbox"
        return sorted(box.iterdir()) if box.exists() else []


def _recording_tool(box, inner):
    from openjarvis.tools._stubs import BaseTool

    class Recording(BaseTool):
        tool_id = inner.tool_id
        is_local = True

        @property
        def spec(self):
            return inner.spec

        def execute(self, **params):
            box._ran = False
            begin = box.clock()
            try:
                result = inner.execute(**params)
            except Exception as error:  # noqa: BLE001 - an adapter bug is recorded as a failed call, not a crash
                from openjarvis.core.types import ToolResult

                result = ToolResult(tool_name=inner.tool_id, content=f"Error: {error}", success=False)
                box._finish_execute(inner.tool_id, begin, result, box._ran, error=str(error))
                return result
            box._finish_execute(inner.tool_id, begin, result, box._ran)
            return result

    return Recording()
