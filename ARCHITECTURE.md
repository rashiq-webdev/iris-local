# Architecture

```
 Dashboard (Tk + tray + hotkey)   Terminal (jarvis.ps1)   Voice (mic / phone call over Tailscale)
            │ child process                │                         │
            └──────────────► assistant.run_request(prompt, channel) ◄┘
                                    │
                     jarvis_core.runtime.build()
                       ├─ select_groups(): keyword router → ≤18 tools (keeps the 9B prompt small)
                       ├─ LocalEngine (OpenJarvis OllamaEngine, pinned to 127.0.0.1:11436, local allowlist,
                       │   cold-load retry, JSON tool-call fallback when Ollama's qwen3.5 parser rejects output)
                       ├─ Broker (permission modes, channels, approvals, audit) ── before_tool_call hook
                       └─ OpenJarvis OrchestratorAgent (function calling, max 8 turns, sequential tools)
                                    │
             ToolDef handlers (jarvis_core/tools_*.py) via the to_openjarvis() BaseTool adapter
   system · desktop (UI Automation) · files · terminal/dev · android (ADB :5038) · calls · web · memory · tasks · vision

 Background (no LLM): skills/claude-status/scripts/monitor_claude.py — Task Scheduler, current user
   Claude status every 300 s (backoff on network errors) · reminders (repeating) · watches every 60 s · toasts
```

## Components

| Path | Role |
|---|---|
| `assistant.py` | CLI entry point, emergency stop, `run_request()` used by every channel |
| `jarvis_core/state.py` | Settings (`settings.json`), pause/mute flags, masked audit log |
| `jarvis_core/tooling.py` | `ToolDef`, schema validation, risk assessment, OpenJarvis `BaseTool` adapter |
| `jarvis_core/broker.py` | Mode × channel × risk decisions, trusted confirmers (MessageBox / typed YES) |
| `jarvis_core/runtime.py` | Local engine, keyword tool routing, agent construction |
| `jarvis_core/tools_*.py` | 120 structured tools, counted at runtime by `scripts/count_tools.py` on 2026-12-07 (see CAPABILITIES.md) |
| `dashboard.py` | Assistant, System, Tasks, Memory, Security tabs; tray; global emergency hotkey |
| `voice_call_server.py` + `voice_call.html` | Phone voice calls: Whisper STT → Jarvis → TTS, via `jarvis_core/speech.py` (Whisper large-v3-turbo on GPU, Kokoro English, MMS Tamil, old engines as fallback) |
| `reminders.py`, `notify.py`, `personal_memory.py` | Standard-library scheduler, toasts, preference store |
| `settings.py` | Trusted settings CLI |
| `skills/claude-status`, `skills/android-adb-caller` | Status checker/monitor and the interactive call CLI |
| `ollama_runtime.py` | Dedicated Ollama listener (1 model, 1 request, 4k context, 5 min keep-alive, no cloud) |

## Design decisions

- **OpenJarvis is used as the agent framework, not replaced.** Its `OrchestratorAgent`, `OllamaEngine`,
  `ToolSpec`/`BaseTool`, `ToolExecutor`, `before_tool_call` governance hook, web search (DuckDuckGo backend, no
  key), SSRF guard and injection scanner are reused. OpenJarvis's built-in `shell_exec`, `file_write` and
  `code_interpreter` are **not** exposed, because they bypass the argument-level policy (shell=True, broad paths).
- **Tools are registered per request, not through `SKILL.md` discovery.** OpenJarvis instruction-only skills do
  not execute code on their own, and loading all 120 tool schemas into a 4k-context 9B model degrades tool choice.
  The router picks up to 18 relevant tools; `jarvis_status` is always present.
- **One permission broker for all entry points.** Dashboard, terminal, JSON, voice and phone calls all call
  `run_request()` with a channel; the channel decides who may confirm.
- **Background work is deterministic.** Polling, thresholds and reminders never invoke the LLM or the GPU.
- **Runtime data lives outside the source tree** in `%LOCALAPPDATA%\OpenJarvisLocal`.

## Measured behaviour (RTX 4070 Laptop, 8 GB)

qwen3.5:9b Q4_K_M, 100% GPU, 5.6 GB VRAM at 4,096 context, ~41 tokens/s generation when warm; single-tool
requests 2–5 s, multi-step desktop tasks 10–12 s; phone voice turn (STT + agent + TTS) 6.4 s.
