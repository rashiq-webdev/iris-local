# Fast decisions, streaming actions and instant click/type (lane R5)

Status: library and tests only, every experimental part off by default. Evidence is unit tests with fakes; no model
latency was measured (Ollama was not running; run `scripts/bench_decision.py` with it up).

## 1. Decision interface (`jarvis_core/decision.py`, flag `decision_model`)
Five questions: `addressed_to_agent`, `step_done`, `risk`, `needs_replan`, `pick_target`.
- `RuleDecider` (default, offline): regex and keyword rules; unsure means the conservative answer.
- `ModelDecider`: one strict-JSON call to Ollama at `127.0.0.1:11436` (setting `decision_model_name`, default
  `qwen3.5:4b`, already installed for voice so it adds no VRAM load), hard wall-clock timeout 1.5 s, `think` off,
  24 tokens. Timeout, error, wrong shape or out-of-range value gives `ask` / not done / risk 1.0 / replan / no target.
- Broker: `risk >= 0.7` raises a routine or consequential call to "ask" and ignores a standing grant for that call. It
  never lowers a tier and never touches read-only tools, fully specified brokers (AI Security Lab), or `advanced`.
  Final risk with the flag on is max(rules, model).
- Known cost: with the flag on and Ollama down, every routine call asks (fail closed). That is why it is off.

## 2. Streaming actions (`jarvis_core/stream_actions.py`, flag `stream_actions`)
Line format: `tool_name {json arguments}`; other lines are ignored as thinking aloud. `StreamGuard` (idea from
Freefall's StreamGuard, MIT, own code) orders chunks and drops repeats; a retry that disagrees with lines already run
stops the turn. `LineParser` validates with `tooling.validate` and caps (line 4000, reply 32000, 12 actions).
`StreamRunner` dispatches on a worker thread through `Broker.before_tool_call` and the normal tool adapter; a denial,
failure, invalid line, divergence, cancel or emergency stop ends the turn; cancel discards queued actions.

NOT wired into the runtime. What is missing: the runtime uses OpenJarvis's orchestrator with the engine's native
tool-calling, which delivers whole tool calls, not text lines. Streaming needs (a) an engine call that streams text
and a planner prompt that emits the line format for a model that follows it, (b) a way to feed the executed
observations back to the planner after the turn, (c) a measurement that it is actually faster on the 4B model.
Until then the runner is only reachable from tests.

## 3. Instant commands (`jarvis_core/router.py`)
`click`, `double click`, `right click` (optionally "here", "at the pointer") use the new tool `pointer_click`
(not offered to the model: group `pointer`). It is consequential with grant `desktop_input`: it asks every time unless
that grant is on, because the pointer may rest on a Send or Delete button; a protected window refuses. `type <text>`
(quoted anywhere, plain only when short and not task-like such as "type a message to Sam") uses `type_text` on the
front window with its existing approval rules. Voice can never approve either.
