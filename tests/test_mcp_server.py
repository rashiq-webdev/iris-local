"""Iris MCP server: framing, allowlist, approval/dry-run paths, HTTP token + loopback, broker audit per call."""
from pathlib import Path
import io
import json
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from unittest import mock

PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT))

from jarvis_core import mcp_server, state  # noqa: E402
from jarvis_core.tooling import Assessment, ToolDef  # noqa: E402

RAN = []


def _run(name):
    def handler(**args):
        RAN.append(name)
        return f"{name} ran"
    return handler


def fake_tools():
    return [
        ToolDef("list_windows", "windows", _run("list_windows"), {"filter": {"type": "string"}}, risk="read"),
        ToolDef("screen_act", "act", _run("screen_act"), {"number": {"type": "integer"}}, ("number",), "routine"),
        ToolDef("type_text", "type", _run("type_text"), {"text": {"type": "string"}}, ("text",),
                lambda a: Assessment("consequential", "Type text")),
        ToolDef("run_command", "shell", _run("run_command"), risk="advanced"),  # never on the allowlist
    ]


def rpc(method, params=None, ident=1):
    message = {"jsonrpc": "2.0", "method": method}
    if ident is not None:
        message["id"] = ident
    if params is not None:
        message["params"] = params
    return message


class Base(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name)
        for patch in (mock.patch.object(state, "ROOT", root), mock.patch.object(state, "SETTINGS", root / "s.json"),
                      mock.patch.object(state, "AUDIT", root / "audit.jsonl")):
            patch.start()
            self.addCleanup(patch.stop)
        from jarvis_core import storage

        storage._ready.clear()
        RAN.clear()
        self.audit = root / "audit.jsonl"
        self.set(mcp_server=True)
        self.server = mcp_server.McpServer(fake_tools())

    def set(self, **values):
        state.save_settings({**state.load_settings(), **values})

    def call(self, name, args=None):
        reply = self.server.handle(rpc("tools/call", {"name": name, "arguments": args or {}}))
        return reply["result"]

    def audit_entries(self):
        if not self.audit.exists():
            return []
        entries = [json.loads(line) for line in self.audit.read_text(encoding="utf-8").splitlines()]
        for entry in entries:  # state.audit stores details as masked JSON text
            if isinstance(entry["details"], str):
                try:
                    entry["details"] = json.loads(entry["details"])
                except ValueError:
                    pass
        return entries

    def approvals(self):
        return [e for e in self.audit_entries() if e["kind"] == "approval"]


class SettingTests(unittest.TestCase):
    def test_default_off_and_refuses_to_start(self):
        self.assertIs(state.DEFAULTS["mcp_server"], False)
        self.assertIs(state.DEFAULTS["mcp_server_live_actions"], False)
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            with mock.patch.object(state, "ROOT", root), mock.patch.object(state, "SETTINGS", root / "s.json"):
                with self.assertRaises(mcp_server.McpDisabled):
                    mcp_server.McpServer(fake_tools())
                self.assertEqual(mcp_server.main([]), 2)


class ProtocolTests(Base):
    def test_initialize_list_ping_and_errors(self):
        init = self.server.handle(rpc("initialize", {"protocolVersion": "2024-11-05"}))["result"]
        self.assertEqual(init["protocolVersion"], "2024-11-05")
        self.assertIn("tools", init["capabilities"])
        self.assertEqual(self.server.handle(rpc("initialize", {"protocolVersion": "1999"}))["result"]
                         ["protocolVersion"], mcp_server.SUPPORTED_PROTOCOLS[0])
        self.assertEqual(self.server.handle(rpc("ping"))["result"], {})
        self.assertIsNone(self.server.handle(rpc("notifications/initialized", ident=None)))
        self.assertEqual(self.server.handle(rpc("nope"))["error"]["code"], -32601)
        self.assertEqual(self.server.handle({"id": 3})["error"]["code"], -32600)
        self.assertEqual(self.server.handle(rpc("tools/list", [1]))["error"]["code"], -32602)

    def test_stdio_framing(self):
        lines = [json.dumps(rpc("ping", ident=7)), "", "{not json", json.dumps(rpc("tools/list", ident=8))]
        out = io.StringIO()
        self.server.serve_stdio(io.StringIO("\n".join(lines) + "\n"), out)
        replies = [json.loads(line) for line in out.getvalue().splitlines()]
        self.assertEqual([r.get("id") for r in replies], [7, None, 8])
        self.assertEqual(replies[1]["error"]["code"], -32700)
        self.assertEqual(replies[0]["jsonrpc"], "2.0")


class AllowlistTests(Base):
    def test_tools_list_is_only_the_allowlist(self):
        names = {t["name"] for t in self.server.handle(rpc("tools/list"))["result"]["tools"]}
        self.assertEqual(names, {"list_windows", "screen_act", "type_text"})
        self.assertNotIn("run_command", names)
        tool = self.server.handle(rpc("tools/list"))["result"]["tools"][0]
        self.assertEqual(tool["inputSchema"]["type"], "object")

    def test_real_allowlist_has_no_shell_delete_or_close(self):
        banned = ("terminal", "shell", "command", "delete", "close", "execute", "write", "send", "power", "lock")
        for name in mcp_server.ALLOWLIST:
            self.assertFalse(any(word in name for word in banned), name)
        found = {tool.name for tool in mcp_server.default_tools()}
        self.assertEqual(found, set(mcp_server.ALLOWLIST))

    def test_unlisted_tool_is_refused_and_audited(self):
        result = self.call("run_command")
        self.assertTrue(result["isError"])
        self.assertEqual(RAN, [])
        self.assertEqual(self.approvals()[-1]["outcome"], "denied")


class BrokerPathTests(Base):
    def test_read_tool_runs_with_audit_entry_on_mcp_channel(self):
        result = self.call("list_windows")
        self.assertFalse(result["isError"])
        self.assertEqual(RAN, ["list_windows"])
        entry = self.approvals()[-1]
        self.assertEqual((entry["outcome"], entry["details"]["tool"], entry["details"]["channel"]),
                         ("allowed", "list_windows", "mcp"))

    def test_action_is_dry_run_by_default(self):
        result = self.call("screen_act", {"number": 3})
        self.assertFalse(result["isError"])
        self.assertIn("Dry run, nothing was done", result["content"][0]["text"])
        self.assertEqual(RAN, [])
        self.assertEqual(self.approvals()[-1]["details"]["channel"], "mcp")

    def test_live_actions_setting_runs_routine_only(self):
        self.set(mcp_server_live_actions=True)
        self.assertFalse(self.call("screen_act", {"number": 3})["isError"])
        self.assertEqual(RAN, ["screen_act"])

    def test_consequential_needs_approval_and_never_runs(self):
        for live in (False, True):
            self.set(mcp_server_live_actions=live)
            result = self.call("type_text", {"text": "hi"})
            self.assertTrue(result["isError"])
            self.assertIn("needs approval on the PC", result["content"][0]["text"])
        self.assertEqual(RAN, [])
        self.assertTrue(all(e["outcome"] == "denied" for e in self.approvals()))
        self.assertEqual(len(self.approvals()), 2)

    def test_pause_and_safe_mode_and_bad_args(self):
        state.pause()
        self.addCleanup(lambda: (state.ROOT / "paused").unlink(missing_ok=True))
        self.assertTrue(self.call("list_windows")["isError"])
        (state.ROOT / "paused").unlink()
        self.set(mode="safe", mcp_server_live_actions=True)
        self.assertTrue(self.call("screen_act", {"number": 1})["isError"])
        self.assertTrue(self.call("list_windows", {"bogus": 1})["isError"])
        self.assertEqual(RAN, [])
        self.assertEqual(len(self.approvals()), 3)


class HttpTests(Base):
    TOKEN = "t" * 40

    def setUp(self):
        super().setUp()
        self.httpd = mcp_server.make_http_server(self.server, self.TOKEN, 0)
        self.addCleanup(self.httpd.server_close)
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        self.addCleanup(self.httpd.shutdown)
        self.url = f"http://127.0.0.1:{self.httpd.server_address[1]}/mcp"

    def post(self, body, token=None, headers=None):
        request = urllib.request.Request(self.url, json.dumps(body).encode(), method="POST",
                                         headers={"Content-Type": "application/json", **(headers or {}),
                                                  **({"Authorization": f"Bearer {token}"} if token else {})})
        try:
            with urllib.request.urlopen(request, timeout=10) as reply:
                return reply.status, reply.read()
        except urllib.error.HTTPError as error:
            return error.code, error.read()

    def test_token_required(self):
        self.assertEqual(self.post(rpc("ping"))[0], 401)
        self.assertEqual(self.post(rpc("ping"), "wrong" * 8)[0], 401)
        status, body = self.post(rpc("ping"), self.TOKEN)
        self.assertEqual((status, json.loads(body)["result"]), (200, {}))
        self.assertEqual(self.post(rpc("notifications/initialized", ident=None), self.TOKEN)[0], 202)

    def test_web_page_origin_and_foreign_host_refused(self):
        self.assertEqual(self.post(rpc("ping"), self.TOKEN, {"Origin": "https://evil.example"})[0], 401)
        self.assertEqual(self.post(rpc("ping"), self.TOKEN, {"Host": "evil.example"})[0], 401)

    def test_call_over_http_is_audited(self):
        status, body = self.post(rpc("tools/call", {"name": "list_windows", "arguments": {}}), self.TOKEN)
        self.assertEqual(status, 200)
        self.assertFalse(json.loads(body)["result"]["isError"])
        self.assertEqual(self.approvals()[-1]["details"]["channel"], "mcp")

    def test_loopback_only_bind(self):
        self.assertEqual(self.httpd.server_address[0], "127.0.0.1")
        for host in ("0.0.0.0", "192.168.1.5", ""):
            with self.assertRaises(ValueError):
                mcp_server.make_http_server(self.server, self.TOKEN, 0, host)
        with self.assertRaises(ValueError):
            mcp_server.make_http_server(self.server, "", 0)

    def test_token_not_in_audit_log(self):
        self.post(rpc("tools/call", {"name": "list_windows", "arguments": {}}), self.TOKEN)
        self.assertNotIn(self.TOKEN, self.audit.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
