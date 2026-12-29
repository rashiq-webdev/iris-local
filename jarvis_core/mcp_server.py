"""Iris as an MCP server: Claude Code and Codex can use Iris's screen and desktop tools.

Protocol: the small JSON-RPC 2.0 subset MCP needs (initialize, ping, tools/list, tools/call), over stdio
(newline-delimited JSON) or over HTTP on 127.0.0.1 with a random bearer token. No MCP library is used.

Safety (everything is enforced by the existing Broker, never here):
  * Off unless the setting mcp_server is on; the server refuses to start otherwise.
  * Every tools/call goes through Broker.before_tool_call on the restricted channel "mcp" (approvals, Stop, pause,
    audit log, untrusted-content gate, safe mode, dry run all apply) and then through the same executor adapter the
    model tools use. There is no other way to run a tool.
  * The channel has no confirmer: anything that would need approval is refused with "needs approval on the PC".
  * Conservative allowlist: read-only tools run. Action tools only plan ("would do X") unless the owner also turns
    on mcp_server_live_actions; even then only routine-tier calls run. Nothing that runs shells or deletes is listed.
  * The HTTP token lives in the OS secret vault (secret_store), never in a file or a log.
"""
import argparse
import hmac
import json
import secrets
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from . import state
from .branding import ASSISTANT_NAME
from .broker import Broker

CHANNEL = "mcp"
SUPPORTED_PROTOCOLS = ("2025-06-18", "2025-03-26", "2024-11-05")
TOKEN_SECRET = "mcp_server_token"
LOOPBACK = "127.0.0.1"
MAX_BODY = 256 * 1024

# Read-only tools: run for real.
READ_TOOLS = ("jarvis_status", "list_windows", "active_window", "read_window", "screen_elements", "system_overview",
              "gpu_metrics")
# Action tools: dry run unless mcp_server_live_actions is on (and then still only if the broker rates them routine).
ACTION_TOOLS = ("screen_act", "click_element", "type_text", "press_shortcut", "scroll_window", "open_app")
ALLOWLIST = READ_TOOLS + ACTION_TOOLS

NEEDS_APPROVAL = "needs approval on the PC: an MCP client cannot approve this action"


def dry_flag(dry):
    """The Broker's dry_run argument: True to force a plan, else None (never an explicit False, which would override the
    stored dry_run setting)."""
    return True if dry else None


class McpDisabled(RuntimeError):
    pass


def enabled():
    return bool(state.load_settings().get("mcp_server"))


def require_enabled():
    if not enabled():
        raise McpDisabled(f"The {ASSISTANT_NAME} MCP server is off. Turn on the setting mcp_server (it is off by default).")


def default_tools():
    """The allowlisted ToolDefs, taken from the real tool modules (the very objects the model uses)."""
    from . import tools_desktop, tools_misc, tools_system

    pool = [*tools_desktop.TOOLS, *tools_system.TOOLS, *tools_misc.tools(lambda: (None, None))]
    wanted = {tool.name: tool for tool in pool if tool.name in ALLOWLIST}
    return [wanted[name] for name in ALLOWLIST if name in wanted]


def get_token(create=True):
    """The HTTP bearer token from the secret vault; created on first use. Raises SecretStoreUnavailable with no vault."""
    from . import secret_store

    token = secret_store.get_secret(TOKEN_SECRET)
    if not token and create:
        token = secrets.token_urlsafe(32)
        secret_store.set_secret(TOKEN_SECRET, token)
    return token


def rotate_token():
    from . import secret_store

    secret_store.delete_secret(TOKEN_SECRET)
    return get_token()


class McpServer:
    def __init__(self, tools=None, *, check_enabled=True):
        if check_enabled:
            require_enabled()
        tools = list(tools) if tools is not None else default_tools()
        self.tools = {tool.name: tool for tool in tools if tool.name in ALLOWLIST}
        self.tainted = set()  # untrusted tools whose output this client session read (carried between calls)
        self.seen_urls = set()
        self._lock = threading.Lock()

    # ----- JSON-RPC -----
    def handle(self, message):
        """One decoded JSON-RPC message in, the response dict out (None for a notification)."""
        if isinstance(message, list):
            return _error(None, -32600, "Batches are not supported")
        if not isinstance(message, dict) or message.get("jsonrpc") != "2.0" or not isinstance(message.get("method"), str):
            return _error(message.get("id") if isinstance(message, dict) else None, -32600, "Invalid request")
        ident, method, params = message.get("id"), message["method"], message.get("params") or {}
        notification = "id" not in message
        if not isinstance(params, dict):
            return None if notification else _error(ident, -32602, "params must be an object")
        try:
            if method == "initialize":
                result = self._initialize(params)
            elif method == "ping":
                result = {}
            elif method == "tools/list":
                result = {"tools": self.list_tools()}
            elif method == "tools/call":
                result = self.call_tool(params.get("name"), params.get("arguments") or {})
            elif notification:  # notifications/initialized, notifications/cancelled, ...
                return None
            else:
                return _error(ident, -32601, f"Method not found: {method}")
        except ValueError as error:
            return None if notification else _error(ident, -32602, str(error))
        return None if notification else {"jsonrpc": "2.0", "id": ident, "result": result}

    def _initialize(self, params):
        wanted = params.get("protocolVersion")
        version = wanted if wanted in SUPPORTED_PROTOCOLS else SUPPORTED_PROTOCOLS[0]
        return {"protocolVersion": version, "capabilities": {"tools": {"listChanged": False}},
                "serverInfo": {"name": f"{ASSISTANT_NAME.lower()}-local", "version": "1"},
                "instructions": f"{ASSISTANT_NAME}'s screen and desktop tools. Read-only tools run; action tools "
                                "may only plan unless the owner enabled live actions; anything needing approval "
                                "is refused."}

    def list_tools(self):
        return [{"name": tool.name,
                 "description": tool.description + ("" if tool.name in READ_TOOLS else
                                                    " (Plan only unless the owner enabled live actions.)"),
                 "inputSchema": tool.schema()} for tool in self.tools.values()]

    # ----- tools/call: always through the Broker -----
    def call_tool(self, name, arguments):
        if not isinstance(name, str) or name not in self.tools:
            state.audit("approval", "denied", {"tool": str(name)[:80], "reason": "not on the MCP allowlist",
                                               "channel": CHANNEL})
            return _tool_result("That tool is not available through the MCP server.", True)
        tool = self.tools[name]
        try:
            settings = state.load_settings()
            live = bool(settings.get("mcp_server_live_actions")) and name in ACTION_TOOLS
            dry = name in ACTION_TOOLS and not live
            token = state.start_request(CHANNEL)
            try:
                broker = Broker(list(self.tools.values()), CHANNEL, cancel=token, dry_run=dry_flag(dry))
                with self._lock:
                    broker.tainted, broker.seen_urls = set(self.tainted), set(self.seen_urls)
                from .tooling import to_openjarvis

                if not broker.before_tool_call(name, arguments):
                    reason = broker.last_denial or "denied"
                    return _tool_result(NEEDS_APPROVAL if "approv" in reason or "confirm" in reason else
                                        f"Refused: {reason}", True)
                outcome = to_openjarvis(tool, broker).execute(**arguments)
                with self._lock:
                    self.tainted |= broker.tainted
                    self.seen_urls |= broker.seen_urls
                return _tool_result(outcome.content, not outcome.success)
            finally:
                state.finish_request(token)
        except (ValueError, OSError, RuntimeError, LookupError) as error:
            return _tool_result(f"Error: {error}", True)

    # ----- stdio -----
    def serve_stdio(self, stdin=None, stdout=None):
        stdin, stdout = stdin or sys.stdin, stdout or sys.stdout
        for line in stdin:
            line = line.strip()
            if not line:
                continue
            try:
                response = self.handle(json.loads(line))
            except json.JSONDecodeError:
                response = _error(None, -32700, "Parse error")
            if response is not None:
                stdout.write(json.dumps(response, ensure_ascii=False) + "\n")
                stdout.flush()


def _error(ident, code, message):
    return {"jsonrpc": "2.0", "id": ident, "error": {"code": code, "message": message}}


def _tool_result(text, is_error):
    return {"content": [{"type": "text", "text": str(text)}], "isError": bool(is_error)}


# ----- HTTP (127.0.0.1 only, bearer token) -----
def make_http_server(server, token, port=0, host=LOOPBACK):
    """An HTTP server bound to loopback. Any other host is refused. POST /mcp with Authorization: Bearer <token>."""
    if host not in (LOOPBACK, "localhost"):
        raise ValueError("The MCP server only binds to 127.0.0.1")
    if not token or len(token) < 16:
        raise ValueError("A bearer token is required")
    expected = token.encode()

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *args):  # never log request lines (no token, no tool arguments)
            pass

        def _send(self, code, body=b"", content_type="application/json"):
            self.send_response(code)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            if code >= 400:  # an error may leave an unread body behind: do not keep this connection
                self.send_header("Connection", "close")
                self.close_connection = True
            self.end_headers()
            self.wfile.write(body)

        def _authorized(self):
            header = self.headers.get("Authorization", "")
            given = header[7:].strip().encode() if header[:7].lower() == "bearer " else b""
            host = (self.headers.get("Host") or "").rsplit(":", 1)[0].strip("[]").lower()
            origin = self.headers.get("Origin")
            if host not in ("127.0.0.1", "localhost") or origin:  # DNS rebinding / a web page is not a CLI client
                return False
            return hmac.compare_digest(given, expected)

        def do_POST(self):
            try:
                length = int(self.headers.get("Content-Length", "0"))
            except ValueError:
                length = -1
            # Read the (size-limited) body first, even for a refused request: answering and closing with the body
            # unread makes some clients see a connection reset instead of the 401.
            body = self.rfile.read(length) if 0 < length <= MAX_BODY else b""
            if not self._authorized():
                return self._send(401, b'{"error":"unauthorized"}')
            if self.path.split("?")[0] != "/mcp":
                return self._send(404, b'{"error":"not found"}')
            if not 0 < length <= MAX_BODY:
                return self._send(413, b'{"error":"bad body size"}')
            try:
                response = server.handle(json.loads(body))
            except json.JSONDecodeError:
                response = _error(None, -32700, "Parse error")
            if response is None:
                return self._send(202)
            self._send(200, json.dumps(response, ensure_ascii=False).encode("utf-8"))

        def do_GET(self):
            self._send(405, b'{"error":"POST only"}')

    return ThreadingHTTPServer((LOOPBACK, port), Handler)


def main(argv=None):
    parser = argparse.ArgumentParser(prog="python -m jarvis_core.mcp_server",
                                     description=f"{ASSISTANT_NAME} MCP server (off unless the setting mcp_server is on)")
    parser.add_argument("--http", action="store_true", help="serve HTTP on 127.0.0.1 instead of stdio")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--print-token", action="store_true", help="print the HTTP bearer token once and exit")
    parser.add_argument("--rotate-token", action="store_true", help="make a new HTTP bearer token and exit")
    args = parser.parse_args(argv)
    try:
        require_enabled()
        if args.print_token or args.rotate_token:
            print(rotate_token() if args.rotate_token else get_token())
            return 0
        server = McpServer()
        if args.http:
            httpd = make_http_server(server, get_token(), args.port)
            print(f"{ASSISTANT_NAME} MCP server on http://127.0.0.1:{httpd.server_address[1]}/mcp", file=sys.stderr)
            httpd.serve_forever()
        else:
            server.serve_stdio()
    except McpDisabled as error:
        print(str(error), file=sys.stderr)
        return 2
    except Exception as error:  # noqa: BLE001 - e.g. no secret vault: say so, never print a token
        print(f"MCP server did not start: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    from . import native_preload

    native_preload.load()  # before the HTTP server's threads
    sys.exit(main())
