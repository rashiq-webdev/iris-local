# Iris as an MCP server (experimental, off by default)

Lets Claude Code and Codex use Iris's screen and desktop tools. Code: `jarvis_core/mcp_server.py`.

## Turn it on

The server refuses to start until the setting `mcp_server` is `true` in Iris settings (default `false`).
`mcp_server_live_actions` (default `false`) lets routine action tools run for real; without it they only plan.

## What a client gets

- Read-only, run for real: `jarvis_status`, `list_windows`, `active_window`, `read_window`, `screen_elements`,
  `system_overview`, `gpu_metrics`.
- Actions: `screen_act`, `click_element`, `type_text`, `press_shortcut`, `scroll_window`, `open_app`. By default they
  return "Dry run, nothing was done: would ..." and do nothing. With `mcp_server_live_actions` on, only calls the broker
  rates routine run; anything consequential or advanced is refused with "needs approval on the PC".
- Not available: shells, file deletion or writes, power, sending messages, closing windows.

Every call goes through the Iris Broker on the restricted channel `mcp` (no confirmer): emergency stop, pause, Stop,
safe mode, the untrusted-content gate and the audit log (`kind: approval`, `channel: mcp`) all apply.

## Launch

Stdio (preferred): `<venv>\Scripts\python.exe -m jarvis_core.mcp_server` (run from the Iris folder).

HTTP, 127.0.0.1 only: `python -m jarvis_core.mcp_server --http --port 8765`. Requests need
`Authorization: Bearer <token>` to `POST http://127.0.0.1:8765/mcp`. The token is random, kept in the OS secret vault
(never in a file or log); show it with `--print-token`, replace it with `--rotate-token`. With no vault (headless
Linux, WSL) HTTP does not start.

## Claude Code

```
claude mcp add iris -- "C:\Users\<you>\AppData\Local\OpenJarvisLocal\venv\Scripts\python.exe" -m jarvis_core.mcp_server
```
or `.mcp.json` in a project (set `cwd` to the Iris folder):
```json
{"mcpServers": {"iris": {"command": "C:\\Users\\<you>\\AppData\\Local\\OpenJarvisLocal\\venv\\Scripts\\python.exe",
  "args": ["-m", "jarvis_core.mcp_server"], "cwd": "C:\\path\\to\\iris"}}}
```

## Codex (`~/.codex/config.toml`)

```toml
[mcp_servers.iris]
command = "C:\\Users\\<you>\\AppData\\Local\\OpenJarvisLocal\\venv\\Scripts\\python.exe"
args = ["-m", "jarvis_core.mcp_server"]
cwd = "C:\\path\\to\\iris"
```
