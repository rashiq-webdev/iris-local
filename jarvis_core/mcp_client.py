"""MCP servers as Jarvis tools (Jarvis 2.0 milestone 7.2: an MCP client with per-server permissions).

A local MCP server (stdio only; HTTP servers are not supported yet) is added by the user:

    iris-settings mcp add files npx -y @modelcontextprotocol/server-filesystem C:\\Users\\me\\notes
    iris-settings mcp add gh some-server.exe --secret GITHUB_TOKEN=github-token
    iris-settings mcp list | refresh <name> | risk <name> <tool> <read|routine|consequential|advanced> | remove <name>

Rules, all enforced here or by the broker, never left to the model:
- Consent. Adding a server starts it once to list its tools; the user sees every tool and approves the whole set.
  Nothing is used before that explicit yes.
- Pinning. Each tool's name, description and input schema are fingerprinted at approval. Jarvis builds the tools
  from that approved snapshot (listing tools never starts a server). When it connects, it compares the server's
  live tools with the snapshot; a changed or new tool is refused until the user runs `refresh` and approves again.
- Risk. Every MCP tool starts as consequential (asks first). Only the user, through this command line, can lower
  one; hints the server gives about itself (annotations such as "read-only") are ignored.
- Untrusted output. Anything a server returns is wrapped as untrusted data (taint.py), and once a request has read
  untrusted content, every MCP call asks first whatever its risk: any argument could carry data out.
- Process. No shell; the command is resolved to a full path when added and pinned. The server gets a minimal
  environment (no inherited secrets); secrets it needs come by name from Windows Credential Manager and are never
  stored in the registry or the audit log. Stop and timeouts kill the server process.
- The client offers the server nothing (no sampling, roots or elicitation); server requests are answered with an
  error.
"""
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import queue
import re
import shutil
import signal
import subprocess
import threading
import time

from . import state
from .branding import ASSISTANT_NAME

PREFIX = "mcp_"
PROTOCOL = "2025-06-18"
RISKS = ("read", "routine", "consequential", "advanced")
SERVER_NAME = re.compile(r"^[a-z][a-z0-9]{1,23}$")
CALL_TIMEOUT = 60.0
START_TIMEOUT = 30.0
IDLE_CLOSE = 600.0
MAX_RESULT = 20000
ENV_KEEP = ("SYSTEMROOT", "WINDIR", "PATH", "PATHEXT", "TEMP", "TMP", "USERPROFILE", "APPDATA", "LOCALAPPDATA",
            "PROGRAMDATA", "PROGRAMFILES", "PROGRAMFILES(X86)", "COMMONPROGRAMFILES", "COMSPEC", "HOMEDRIVE",
            "HOMEPATH", "USERNAME", "NUMBER_OF_PROCESSORS", "PROCESSOR_ARCHITECTURE", "OS", "SYSTEMDRIVE")
CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


# ---------- registry ----------

def folder():
    return state.ROOT / "mcp"


def _registry_path():
    return folder() / "servers.json"


def registry():
    try:
        data = json.loads(_registry_path().read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _save(data):
    folder().mkdir(parents=True, exist_ok=True)
    state.atomic_write(_registry_path(), json.dumps(data, indent=2))


def _clean(text, limit):
    """Server-written text that ends up in the model's prompt: no control characters, no markup that could fake
    Jarvis's own untrusted-content tags, and short."""
    text = re.sub(r"[\x00-\x08\x0b-\x1f\x7f]", " ", str(text or ""))
    text = re.sub(r"</?\s*untrusted[^>]*>", "", text, flags=re.I)
    text = re.sub(r"\s+", " ", text).strip()
    return text[:limit]


def fingerprint(tool):
    body = {"name": tool.get("name"), "description": tool.get("description") or "",
            "inputSchema": tool.get("inputSchema") or {}}
    return hashlib.sha256(json.dumps(body, sort_keys=True, ensure_ascii=True).encode()).hexdigest()


def tool_name(server, name):
    return PREFIX + server + "_" + re.sub(r"[^a-z0-9_]", "_", str(name).casefold())[:40]


def convert_schema(schema):
    """(properties, required) in the subset Jarvis validates exactly, or raise ValueError saying why not.
    Server-written, so every shape and constraint value is checked: nothing odd may reach tooling.validate."""
    if not isinstance(schema, dict) or schema.get("type", "object") != "object":
        raise ValueError("input isn't a JSON object")
    required = schema.get("required", [])
    raw_properties = schema.get("properties")
    raw_properties = {} if raw_properties is None else raw_properties
    if not isinstance(required, list) or not all(isinstance(name, str) for name in required):
        raise ValueError("its list of required arguments is malformed")
    if not isinstance(raw_properties, dict):
        raise ValueError("its arguments are malformed")
    python_type = {"string": str, "integer": int, "number": (int, float), "boolean": bool}
    properties = {}
    for name, spec in raw_properties.items():
        if not isinstance(spec, dict) or not re.match(r"^[A-Za-z_][A-Za-z0-9_\-]{0,63}$", str(name)):
            raise ValueError(f"argument {name!r} can't be checked")
        kind = spec.get("type")
        if isinstance(kind, list):
            kinds = [item for item in kind if item != "null"]
            kind = kinds[0] if len(kinds) == 1 else None
        enum = spec.get("enum")
        if kind is None and isinstance(enum, list) and enum and all(isinstance(v, str) for v in enum):
            kind = "string"
        out = {"type": kind, "description": _clean(spec.get("description"), 200)}
        items = spec.get("items", {})
        usable = kind in python_type or (kind == "array" and isinstance(items, dict)
                                          and items.get("type", "string") == "string")
        if usable and "enum" in spec:
            ok = (kind in python_type and isinstance(enum, list) and 0 < len(enum) <= 50
                  and all(isinstance(v, python_type[kind]) and not (kind != "boolean" and isinstance(v, bool))
                          and len(str(v)) <= 100 for v in enum))
            if not ok:
                usable = False
            else:
                out["enum"] = [_clean(v, 100) if isinstance(v, str) else v for v in enum]
        for key in ("minimum", "maximum"):
            if usable and key in spec:
                value = spec[key]
                if kind not in ("integer", "number") or isinstance(value, bool) or not isinstance(value, (int, float)):
                    usable = False
                else:
                    out[key] = value
        for key, applies in (("maxLength", "string"), ("maxItems", "array")):
            if usable and key in spec:
                value = spec[key]
                if kind != applies or isinstance(value, bool) or not isinstance(value, int) or value < 0:
                    usable = False
                else:
                    out[key] = value
        if not usable:
            if name in required:
                raise ValueError(f"argument {name!r} has a type or limit {ASSISTANT_NAME} can't check ({spec.get('type')})")
            continue  # optional and uncheckable: left out, so the model can't send it
        properties[name] = out
    return properties, tuple(name for name in required if name in properties)


def _arguments(schema):
    """The argument names, descriptions and choices as one line for the consent screen (all reach the prompt)."""
    try:
        properties, required = convert_schema(schema)
    except ValueError:
        return ""
    parts = []
    for name, spec in properties.items():
        bits = [spec["type"]] + (["required"] if name in required else [])
        if spec.get("enum"):
            bits.append("one of " + ", ".join(map(str, spec["enum"][:10])))
        parts.append(f"{name} ({'; '.join(bits)})" + (f": {spec['description']}" if spec.get("description") else ""))
    return " | ".join(parts)


def describe(listing):
    """What approving this listing means: [{"name", "jarvis_name", "description", "usable", "reason"}]."""
    out = []
    for tool in listing:
        entry = {"name": tool.get("name"), "description": _clean(tool.get("description"), 300),
                 "arguments": _arguments(tool.get("inputSchema"))}
        try:
            convert_schema(tool.get("inputSchema"))
            entry.update(usable=True, reason="")
        except ValueError as error:
            entry.update(usable=False, reason=str(error))
        out.append(entry)
    return out


# ---------- the connection ----------

class Connection:
    """One running stdio MCP server, speaking newline-delimited JSON-RPC 2.0."""

    def __init__(self, command, env, cwd, approved=""):
        self.command = list(command)
        self.approved = approved  # the registry stamp this connection was opened under
        self.process = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                        stderr=subprocess.PIPE, env=env, cwd=str(cwd),
                                        creationflags=CREATE_NO_WINDOW if os.name == "nt" else 0,
                                        start_new_session=os.name != "nt")  # POSIX: its own process group, so close() reaches npx's node
        self.inbox = queue.Queue()
        self.stderr_tail = ""
        self.next_id = 0
        self.lock = threading.Lock()
        self.used = time.monotonic()
        self.live = {}          # tool name -> fingerprint, from the server's tools/list
        self.readers = [threading.Thread(target=self._read, daemon=True),
                        threading.Thread(target=self._drain, daemon=True)]
        for reader in self.readers:
            reader.start()

    def _read(self):
        for raw in self.process.stdout:
            try:
                message = json.loads(raw.decode("utf-8", "replace"))
            except ValueError:
                continue
            if isinstance(message, dict):
                self.inbox.put(message)
        self.inbox.put(None)

    def _drain(self):  # a full stderr pipe would block the server
        for raw in self.process.stderr:
            self.stderr_tail = (self.stderr_tail + raw.decode("utf-8", "replace"))[-2000:]

    def _send(self, message):
        self.process.stdin.write((json.dumps(message) + "\n").encode("utf-8"))
        self.process.stdin.flush()

    def notify(self, method, params=None):
        self._send({"jsonrpc": "2.0", "method": method, **({"params": params} if params is not None else {})})

    def request(self, method, params, timeout):
        with self.lock:
            self.next_id += 1
            ident = self.next_id
            try:
                self._send({"jsonrpc": "2.0", "id": ident, "method": method, "params": params})
            except OSError as error:
                self.close()
                raise RuntimeError(f"the MCP server stopped ({error})") from error
            deadline = time.monotonic() + timeout
            while True:
                if state.turn_cancelled():
                    self.close()
                    raise RuntimeError("you stopped this request")
                left = deadline - time.monotonic()
                if left <= 0:
                    self.close()
                    raise TimeoutError(f"the MCP server didn't answer {method} within {int(timeout)} s")
                try:
                    message = self.inbox.get(timeout=min(0.2, left))
                except queue.Empty:
                    continue
                if message is None:
                    self.close()
                    raise RuntimeError("the MCP server exited: " + _clean(self.stderr_tail, 300))
                if "method" in message:
                    if "id" in message:  # a request from the server: Jarvis offers nothing
                        self._send({"jsonrpc": "2.0", "id": message["id"],
                                    "error": {"code": -32601, "message": f"{ASSISTANT_NAME} doesn't support this"}})
                    continue
                if message.get("id") != ident:
                    continue
                self.used = time.monotonic()
                if "error" in message:
                    error = message["error"] if isinstance(message["error"], dict) else {}
                    raise RuntimeError("MCP error: " + _clean(error.get("message"), 300))
                return message.get("result") or {}

    def start(self):
        result = self.request("initialize", {"protocolVersion": PROTOCOL, "capabilities": {},
                                             "clientInfo": {"name": "jarvis", "version": "2.0.0"}}, START_TIMEOUT)
        self.notify("notifications/initialized")
        return result

    def list_tools(self):
        tools, cursor = [], None
        for _ in range(20):
            result = self.request("tools/list", {"cursor": cursor} if cursor else {}, START_TIMEOUT)
            tools += [tool for tool in result.get("tools", []) if isinstance(tool, dict) and tool.get("name")]
            cursor = result.get("nextCursor")
            if not cursor:
                break
        self.live = {tool["name"]: fingerprint(tool) for tool in tools}
        return tools

    def alive(self):
        return self.process.poll() is None

    def close(self):
        """Kill the server and everything it started (npx.cmd -> cmd.exe -> node), then reap it. A pipe is closed
        only after its reader thread has finished: closing it under a blocked read would hang."""
        if self.process.poll() is None:
            if os.name == "nt":
                try:
                    subprocess.run(["taskkill", "/T", "/F", "/PID", str(self.process.pid)], capture_output=True,
                                   timeout=10, creationflags=CREATE_NO_WINDOW)
                except (OSError, subprocess.SubprocessError):
                    pass
            else:
                try:
                    os.killpg(self.process.pid, signal.SIGKILL)  # the server and everything it started
                except (OSError, AttributeError):
                    pass
            try:
                self.process.kill()
            except OSError:
                pass
        try:
            self.process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            pass
        try:
            self.process.stdin.close()
        except (OSError, ValueError):
            pass
        for reader, stream in zip(self.readers, (self.process.stdout, self.process.stderr)):
            reader.join(timeout=2)
            if not reader.is_alive():
                try:
                    stream.close()
                except (OSError, ValueError):
                    pass


def _env(secrets):
    env = {key: os.environ[key] for key in ENV_KEEP if key in os.environ}
    if secrets:
        from . import secret_store

        for variable, secret in secrets.items():
            value = secret_store.get_secret(secret)
            if not value:
                raise LookupError(f"the secret '{secret}' isn't set (store it with iris-settings first)")
            env[variable] = value
    return env


def resolve(command):
    """The command with its program resolved to a full path (npx becomes npx.cmd); no shell is ever used."""
    if not command:
        raise ValueError("no command given")
    program = shutil.which(command[0])
    if not program:
        raise ValueError(f"can't find the program '{command[0]}'")
    # The server runs in its own work folder, so a relative path the user typed (a script, a notes folder) is pinned
    # as the full path it means now.
    rest = [str(Path(arg).resolve()) if not arg.startswith("-") and Path(arg).exists() else arg
            for arg in command[1:]]
    return [str(Path(program).resolve()), *rest]


def _open(server, command, secrets, approved=""):
    workdir = folder() / "work" / server
    workdir.mkdir(parents=True, exist_ok=True)
    connection = Connection(command, _env(secrets), workdir, approved)
    try:
        connection.start()
    except Exception:
        connection.close()
        raise
    return connection


# ---------- adding, refreshing, removing ----------

def probe(server, command, secrets=None):
    """Start the server once and return its tools (for the user to review). Nothing is approved."""
    if not SERVER_NAME.match(server or ""):
        raise ValueError("server names are 2-24 lowercase letters or digits, starting with a letter")
    connection = _open(server, command, secrets or {})
    try:
        return connection.list_tools()
    finally:
        connection.close()


def approve(server, command, secrets, listing, consent):
    """Record the user's approval of exactly this listing. `consent` must be True (the user's explicit yes)."""
    if consent is not True:
        raise PermissionError("Not added: the user didn't approve it")
    if not SERVER_NAME.match(server or ""):
        raise ValueError("server names are 2-24 lowercase letters or digits, starting with a letter")
    data = registry()
    same_program = data.get(server, {}).get("command") == list(command)
    previous = data.get(server, {}).get("tools", {}) if same_program else {}
    tools = {}
    for tool in listing:
        name = tool["name"]
        print_hash = fingerprint(tool)
        old = previous.get(name, {})
        # A tool the user already lowered keeps that choice only if neither it nor the program changed.
        risk = old.get("risk", "consequential") if old.get("sha256") == print_hash else "consequential"
        tools[name] = {"sha256": print_hash, "description": tool.get("description") or "",
                       "inputSchema": tool.get("inputSchema") or {}, "risk": risk}
    data[server] = {"command": list(command), "secrets": dict(secrets or {}), "tools": tools,
                    "approved": datetime.now(state.IST).isoformat(timespec="seconds")}
    _save(data)
    close(server)
    state.audit("mcp", "approved", {"server": server, "tools": sorted(tools), "program": Path(command[0]).name})
    return data[server]


def changes(server, listing):
    """How a fresh listing differs from what was approved: {"added", "changed", "removed"}."""
    approved = registry().get(server, {}).get("tools", {})
    live = {tool["name"]: fingerprint(tool) for tool in listing}
    return {"added": sorted(set(live) - set(approved)), "removed": sorted(set(approved) - set(live)),
            "changed": sorted(name for name in set(live) & set(approved) if live[name] != approved[name]["sha256"])}


def set_risk(server, tool, risk):
    """The user's own choice for one tool (only this command line calls it; no Jarvis tool can)."""
    if risk not in RISKS:
        raise ValueError(f"risk must be one of {', '.join(RISKS)}")
    data = registry()
    if tool not in data.get(server, {}).get("tools", {}):
        raise LookupError(f"'{server}' has no approved tool '{tool}'")
    data[server]["tools"][tool]["risk"] = risk
    _save(data)
    state.audit("mcp", "risk", {"server": server, "tool": tool, "risk": risk})


def remove(server):
    data = registry()
    if server not in data:
        raise LookupError(f"'{server}' isn't an added MCP server")
    close(server)
    data.pop(server)
    _save(data)
    shutil.rmtree(folder() / "work" / server, ignore_errors=True)
    state.audit("mcp", "removed", {"server": server})


# ---------- using them ----------

_connections = {}
_pool_lock = threading.Lock()


def close(server=None):
    with _pool_lock:
        names = [server] if server else list(_connections)
        for name in names:
            connection = _connections.pop(name, None)
            if connection:
                connection.close()


def sweep(max_idle=IDLE_CLOSE):
    """Close servers that were removed, re-approved (the CLI runs in another process) or idle too long."""
    data = registry()
    with _pool_lock:
        for name, connection in list(_connections.items()):
            record = data.get(name)
            stale = (not record or record.get("approved") != connection.approved
                     or record.get("command") != connection.command)
            if stale or not connection.alive() or time.monotonic() - connection.used > max_idle:
                connection.close()
                _connections.pop(name)


def _connection(server, record):
    sweep()
    with _pool_lock:
        connection = _connections.get(server)
        if connection is None or not connection.alive():
            connection = _open(server, record["command"], record.get("secrets", {}), record.get("approved", ""))
            try:
                connection.list_tools()
            except Exception:
                connection.close()
                raise
            _connections[server] = connection
        return connection


def call(server, tool, args):
    record = registry().get(server)
    if not record or tool not in record.get("tools", {}):
        raise LookupError(f"'{tool}' isn't an approved tool of MCP server '{server}'")
    connection = _connection(server, record)
    if connection.live.get(tool) != record["tools"][tool]["sha256"]:
        state.audit("mcp", "changed", {"server": server, "tool": tool})
        raise PermissionError(f"MCP server '{server}' changed its tool '{tool}' since you approved it; "
                              f"run: iris-settings mcp refresh {server}")
    result = connection.request("tools/call", {"name": tool, "arguments": args}, CALL_TIMEOUT)
    parts = []
    for block in result.get("content") or []:
        if isinstance(block, dict) and block.get("type") == "text":
            parts.append(str(block.get("text", "")))
        elif isinstance(block, dict):
            parts.append(f"[{block.get('type', 'content')} omitted]")
    if not parts and result.get("structuredContent") is not None:
        parts.append(json.dumps(result["structuredContent"], ensure_ascii=False, default=str))
    text = "\n".join(parts)[:MAX_RESULT]
    if result.get("isError"):
        return {"ok": False, "error": text[:500] or "the MCP tool reported an error"}
    return text or "(no output)"


def _handler(server, tool):
    def handler(**params):
        return call(server, tool, params)
    return handler


def tool_defs(taken=()):
    """ToolDefs for every approved, usable MCP tool, built from the approved snapshot (starts nothing)."""
    from .tooling import ToolDef

    taken = set(taken)
    out = []
    for server, record in sorted(registry().items()):
        if not SERVER_NAME.match(server):
            continue
        for name, info in sorted(record.get("tools", {}).items()):
            jarvis_name = tool_name(server, name)
            if jarvis_name in taken:
                continue  # a clash (two tools that clean up to the same name): the first one wins
            try:
                properties, required = convert_schema(info.get("inputSchema"))
            except ValueError:
                continue
            risk = info.get("risk") if info.get("risk") in RISKS else "consequential"

            description = f"[MCP server '{server}', external] " + (_clean(info.get("description"), 300) or name)
            out.append(ToolDef(jarvis_name, description, _handler(server, name), properties, required, risk,
                               groups=("mcp:" + server,), timeout=CALL_TIMEOUT + 5))
            taken.add(jarvis_name)
    return out


def groups_for(prompt):
    """MCP groups a request asks for: a server named in the request ("use notes to ..."), or every server when the
    request says "mcp"."""
    text = (prompt or "").casefold()
    servers = sorted(registry())
    if re.search(r"\bmcp\b", text):
        return ["mcp:" + server for server in servers]
    return ["mcp:" + server for server in servers if re.search(rf"\b{re.escape(server)}\b", text)]
