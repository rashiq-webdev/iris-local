# Jarvis 2.0 — target architecture

> **Jarvis — your private AI agent for work, development and everyday life.**
> First audience: developers and technical power users. Lead with the parts that already work and set Jarvis apart:
> Claude Code / Codex integration, remote approvals, PC control and local inference, combined into a reliable
> **AI developer command center**.

## Product line and build order

| # | Product | What it is | Built on |
|---|---|---|---|
| 1 | **Jarvis Core** | Secure, modular local runtime: API gateway, orchestrator, permission engine, task engine, model providers, memory, events | Today's Python backend, refactored in place |
| 2 | **Jarvis Desktop** | Installable Windows app (Tauri + React + TypeScript) | Core API v1; the current HUD stays until the new app reaches parity |
| 3 | **Jarvis Developer** | Coding-agent command center: Claude Code / Codex sessions, approvals, retries, terminals, repo tasks | `claude_code_hook`, `agent_prompts`, `claude_retry`, `codex_status`, rebuilt on the task engine |
| 4 | **Jarvis Connect** | Secure cross-device link: phone app, device registry, scoped keys, push, live view | Today's Android app + `/screen/ws` + device keys, rebuilt on the device manager |
| 5 | **Jarvis Studio** | Visual workflows over the task engine | Task engine (Phase 4) |
| 6 | **Jarvis Marketplace** | Versioned skills SDK, MCP, permissioned plugins | Skill/tool registry (Phase 7) |
| 7 | **Jarvis Enterprise** | Optional commercial platform (policy, fleet, audit export) | Everything above; never required by the local product |

Each product ships only after Core reaches the milestone it depends on (see [IMPLEMENTATION_ROADMAP.md](IMPLEMENTATION_ROADMAP.md)).

## Principles

1. **Local-first and private by default.** Everything works with no account, cloud or subscription. Cloud brains, cloud TTS and phone cloud calls are opt-in for each provider. Consent is recorded, shows exactly what is sent, and can be revoked.
2. **The model never holds authority.** Every side effect goes through one permission engine, whether it was requested by the model, the HUD, the phone or a hook. Approvals are bound to the exact action and expire. Emergency stop wins over everything.
3. **Evolve the code, don't rewrite it.** New modules wrap existing code behind interfaces (strangler pattern). The old path is removed only after the new one passes the same tests, plus new ones.
4. **One process owns the runtime.** A single Core service owns models, GPU, state and devices. UIs, the CLI, hooks and helpers are clients of its API, so there are no more competing writers or three Ollama owners.
5. **Deterministic first.** Clocks, timers, app launches, volume and status checks are handled without an LLM. The model is used for language and planning only.

## Target module layout (inside one Python package, `jarvis/`)

```
jarvis/
  api/            Local API gateway — FastAPI app, /api/v1 (REST + WebSocket events); the legacy routes stay mounted
  auth/           Identity: owner, devices (scoped keys, revoke), sessions, Tailscale identity, local HUD token
  permissions/    Permission engine — policy (mode x channel x risk x device scope), approvals (bound + expiring),
                  emergency stop, audit with redaction
  orchestrator/   Agent orchestrator — request -> route (deterministic | local | cloud) -> plan -> task
  tasks/          Task engine — SQLite-backed tasks/steps, checkpoints, retries, timeouts, cancel tokens, events
  models/         Provider adapters: ollama, llamacpp (optional), anthropic/openai-compatible (optional);
                  hardware probe + profiles; GPU scheduler (one heavy allocation at a time)
  tools/          Tool registry: ToolDef + risk assessment (today's tools_*.py move here, unchanged at first)
  skills/         Skill loader + SDK (versioned manifest, permissions, compatibility); MCP client
  memory/         Conversation, preferences, semantic memory (local embeddings), document retrieval, deletion
  voice/          STT, TTS, wake word, voice lock — with an explicit VRAM budget
  devices/        Device manager: phone link, push, live view, remote input; Windows session helpers
  platform/       Windows adapters (desktop UI automation, sessions, unlock), Android bridge (ADB)
  events/         In-process event bus -> WebSocket /api/v1/events, push notifications, audit sink
  storage/        SQLite (one database file, versioned migrations), atomic JSON, credential store
```

### How today's files map

| Today | Target |
|---|---|
| `voice_call_server.py` (43 routes) | `api/legacy.py` (kept, then shrunk route by route); `api/v1/*` (new); `voice/`; `devices/` |
| `assistant.py`, `jarvis_core/runtime.py` | `orchestrator/` (routing, privacy guard) + `models/` (engines) |
| `jarvis_core/broker.py`, `tooling.py`, `state.py` pause/audit | `permissions/` |
| `jarvis_core/tools_*.py` | `tools/` (moved later, after the permission engine is in front of them) |
| `jarvis_core/speech.py`, `wakeword.py`, `voiceprint.py` | `voice/` |
| `sessions.py`, `session_agent.py`, `remote_screen.py`, `app_devices.py`, `jarvis_push.py` | `devices/` + `platform/windows/` |
| `claude_code_hook.py`, `agent_prompts.py`, `claude_retry.py`, `codex_status.py` | `developer/` (product 3) on top of `tasks/` + `platform/windows/terminal_typing.py` (one implementation, one screen lock) |
| `reminders.py`, `personal_memory.py`, `conversation.py` | `memory/` + `tasks/` (reminders become scheduled tasks) |
| `dashboard.py`, `dashboard_classic.py` | Jarvis Desktop (Tauri); the HUD stays as a web client; the Tk app is retired after parity |
| `unlock_agent.py` | `platform/windows/unlock/`: an advanced opt-in only (see the security audit, H6) |

## Key designs

### Permission engine (Phase 2 → 3)
- **One entry point.** `authorize(actor, action, args, context) -> Decision` is the only gate.
  - `actor` is owner/device/hook/model with channel and device scopes.
  - `action` is a tool name or an API action such as `screen.input`, `claude.send` or `pc.unlock`.
- **Policy.** It combines today's mode × channel × risk matrix with **device scopes** (e.g. the phone may `approve` and `view`, but not `unlock` unless granted) and pause state.
- **Approvals.** Each approval is a record `{id, action, args_hash, actor, expires_at}`. It is consumed once, only for the same `args_hash`, and rejected after expiry. Phone, HUD and dashboard approvals all use it.
- **Audit.** Every decision goes to the audit log after a per-tool redaction schema is applied (fields marked `secret` / `content` are hashed or truncated).

### Task engine (Phase 4)
- **Storage.** SQLite tables `tasks`, `steps`, `events` and `approvals`. A task is `{id, owner, device, kind, plan, state, checkpoint, retry_policy, timeout, idempotency_key}`.
- **Lifecycle.**
  - States: queued → running → waiting_approval → paused → done / failed / cancelled.
  - On restart, running tasks are resumed from their last checkpoint or marked failed. They are never re-run blindly; idempotency keys guard against that.
- **Cancellation.** Each task has a `CancelToken`, passed to tools and checked between steps and inside long tools. A shell process tree is killed through a Job Object.
- **GPU scheduling.** A **resource scheduler** admits work by resource class (`gpu.llm`, `gpu.stt`, `gpu.tts`, `cpu`, `network`) with a VRAM budget. On the RTX 4070 8 GB: LLM 5.6 GB plus one speech model at a time.
- **Today's continuations.** The current "auto-continue" and "Claude auto-retry" become retry policies on tasks.

### Models (Phase 5)
- **Provider interface.** `ModelProvider.generate(messages, tools, budget) -> Result`, with adapters for Ollama (default), llama.cpp (optional) and cloud (optional, consent-gated).
- **Hardware probe.** RAM, CPU, GPU and VRAM via `nvidia-smi` / DXGI. The probe picks a profile:

| Profile | Hardware | Local model | Context | Voice |
|---|---|---|---|---|
| Lite | <16 GB RAM, no GPU | 1.7–4B Q4 on CPU | 4k | CPU STT (small), Windows TTS |
| Balanced | 16 GB + ≥6 GB VRAM | qwen3.5:4b–9b | 4k | GPU STT, local TTS |
| Performance | 32 GB + 8 GB VRAM (this PC) | qwen3.5:9b, 100% GPU | 4k / 8k | GPU STT + Kokoro, budgeted |
| Pro | ≥12 GB VRAM | larger local model / two loaded | 8k+ | all local |

- **Deterministic router.** It handles clock, timers, app launch, volume, media and status questions before any LLM. Today's `clock_answer` and the phone's `PhoneActions` show the pattern.

### API (Phase 3)
- **FastAPI app.** Mounted at `/api/v1` *inside* the existing Starlette app, so the current routes, cookies and Tailscale serving keep working.
- **Typed schemas.** Pydantic for requests and responses.
- **Event stream.** `/api/v1/events` (WebSocket) replaces `/live` polling.
- **Auth dependency.** A single `require(actor_scope)` dependency calls the permission engine.

### Devices and Connect (Phase 2 → 4)
- **Device registry** in SQLite: `{id, name, platform, scopes, key_hash, created, last_seen, revoked}`. Revoke takes effect immediately, and changing the PIN revokes everything.
- **Android.** `JarvisService` is split into `AudioCapture`, `WakeEngine`, `ConversationController`, `PcClient`, `Approvals`, `WakeTraining` and `ModelTasks`, sharing one coroutine scope; the full split is in the audit. The device key moves to the Keystore, and the WebView bridge is bound to the PC origin.

## Non-goals
- **No mandatory cloud.** No microservices, Kubernetes or mandatory cloud services. Core stays one local process plus small per-account helpers.
- **No big-bang rewrite.** Current features keep working throughout (see the rules in the roadmap).
