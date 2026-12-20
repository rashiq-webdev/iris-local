# Intelligence 2.0: audit, causes and roadmap

Status: Phase 1 (audit) done 2026-12-18 on main `28918e8`. Branch `feat/intelligence-2`. Measured facts are marked
**measured**; everything else is read from the code. Nothing here is a benchmark result: the evaluation lab (Phase 9)
produces those.

## How a request runs today

`assistant._run_request` -> `runtime.build()` -> an OpenJarvis `OrchestratorAgent` with `max_turns=MAX_TURNS` (12) and
up to `MAX_TOOLS` (18) tools. Every tool call passes `Broker.before_tool_call` (risk tier, approval, dry run, emergency
stop, audit). The task engine (`tasks.py`) is separate: persistent, resumable, with steps and leases, used for retries,
reminders and background jobs, **not** for chat requests.

## Causes behind the symptoms

| Symptom | Cause (file) | Evidence |
|---|---|---|
| Long jobs stop half way | One fixed `MAX_TURNS = 12` for every request (`runtime.py:122`). No budget for actions, time, tokens or retries. | measured: constant is 12 for chat and for a multi-step job alike |
| Task "done" without being done | Completion = the model stopped calling tools. No plan, no completion criteria, no verifier. `tasks.py` marks `done` when the handler returns. | code |
| Wrong tools offered | Keyword regex groups (`KEYWORDS`), regex is English-only; Tamil script matches only the few Latin words in the sentence. Unmatched requests fall to `DEFAULT_GROUPS` (desktop, system, web), which has no file or dev tools. | **measured** 3 of 17 probe prompts: Tamil "open a file" -> `files` only; "deploy the site" and "compress last month's invoices into one archive" -> desktop/system/web only |
| Hallucinated tool results | When the needed tool is not offered the model answers from imagination ("42%", seen 2026-12-04). Prompt text asks it not to; nothing enforces it. | `runtime.py:291` comment, audit log |
| Context loss | History is passed as text (`context`, `prior`); follow-ups reuse the previous tool groups only (`followup_groups`). No summary, no checkpoint of what a task already did, no semantic recall of earlier work. | code |
| Streaming actions unused | `stream_actions.py` and `decision.py` are libraries; the runtime does not call them (`stream_actions.py` docstring says so). | **measured** baseline test |
| Premature or repeated actions | No idempotency key on tool calls in the chat path, no repeated-failure detector, no loop guard besides the turn cap. The task engine has `ctx.step` idempotency, chat does not use it. | code |
| One brain for everything | `brain_profiles` picks a model by profile and prompt shape; there is no coding or vision or verifier role, no VRAM/context budgeting beyond `PROFILES`. | code |
| No progress for long work | The observer emits tool events, but there is no plan, checklist or percent for the UI to show. | code |

What already works and must not regress: the broker (tiers, approval, emergency stop, Guide, Dry-run, taint,
`REAL_INPUT_ONLY`), strict local mode, the cloud consent and `CLOUD_SAFE_TOOLS` guard, model trust (chat-only for
unknown models), skills never adding permissions, the persistent task engine and its leases.

## Design (new package `jarvis_core/agent/`)

```
planner.py   classify(prompt) -> chat | instant | simple | complex ; Plan / Step / Criterion ; replan(plan, observation)
budget.py    Budget(actions, wall_seconds, tokens, retries) per complexity, configurable in settings, always bounded
verifier.py  verify(plan, observations, claimed_done) -> Verdict(complete, unmet, evidence)  (deterministic criteria first)
loop.py      Understand -> Plan -> Select tools -> Execute -> Observe -> Verify -> Replan -> Complete, on the task engine
guard.py     idempotency keys, repeat-failure and loop detection, side-effect ledger
```
Later lanes add: `tool_index.py` (capability retrieval + typed schemas + alternatives after failure), `orchestrator.py`
(brain roles), `memory/` additions, the AI workspace screen, and `eval/` (Phase 9).

Rules that hold for every lane:
- The broker stays the only gate. A denied call is never retried through another tool (the loop records the denial as
  final for that step and asks the user or stops).
- Plans shown to the user are short summaries, never model reasoning.
- Local-first: no paid API needed; Claude Code or Codex only when the user picked them; private context never leaves
  without the existing consent path.
- Everything new is behind settings flags (default off until its evaluation passes), like earlier programs.

## Milestones

| # | Milestone | Done when |
|---|---|---|
| M0 | Audit, baseline tests, contracts (this commit) | baseline tests exist and fail for the stated reasons |
| M1 | Planner, budgets, verifier, guard | baseline tests for budget, planner, completion pass; unit tests for each |
| M2 | Loop on the task engine, streaming actions wired, checkpoints, pause/resume | a scripted multi-step task completes, resumes after a simulated crash, never repeats a side effect |
| M3 | Hybrid tool selection, typed args, alternatives | the 3 measured routing misses fixed; held-out routing set measured |
| M4 | Brain roles and model benchmark on the RTX 4070 (8 GB) | real measurements: tokens/s, peak VRAM, RAM, per model |
| M5 | Memory and context | summaries, project/app memory, inspect/edit/delete UI |
| M6 | Response quality, Tamil/mixed language | held-out language set |
| M7 | AI workspace UI | plan, checklist, approvals, pause/stop/retry, history |
| M8 | Evaluation lab, baseline vs upgraded | real tool outcomes, held-out tasks, no fabricated numbers |
| M9 | Integration: production chooser, Broker executor with approvals, task-engine registration behind `agent_loop`, real `upgraded` adapter, real runs | Done: code, 366 tests across 13 modules. Real dev run with qwen3.5:2b (45 tasks): baseline 20/45, upgraded 26/45, McNemar p=0.18 (not significant). Held-out NOT run (GPU start rail refused). See EVAL_LAB.md "Real runs (M9)" |

Parallel programs (Linux, Connect, extended display, Freefall parity, Android, Beta 2) continue on their own branches.
