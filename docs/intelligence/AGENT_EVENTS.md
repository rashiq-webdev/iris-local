# Agent loop events (Intelligence 2.0, M2)

`jarvis_core/agent/loop.py` reports through `ctx.emit`, so every event is stored in `task_events` (`tasks.events(task_id)`)
and pushed to `Engine.listeners` (HUD, phone, Companion feed). Kinds are prefixed `agent.` so they never collide with the
engine's own `step_started` / `step_done` events. Payloads are short summaries: never model reasoning, tool arguments are
masked with `state.mask` and cut to 200 characters, results to 160.

| kind | data | when |
|---|---|---|
| `agent.plan` | `summary` (one line per step, `[ ]`/`[x]`...), `steps` (count), `revision` | once, after planning |
| `agent.resumed` | `progress` | the task restarted from its checkpoint |
| `agent.step_started` | `step`, `title`, `attempt` | a step begins |
| `agent.tool_call` | `step`, `tool`, `args`, `n` (call sequence number) | just before a call goes to the executor (the broker) |
| `agent.tool_result` | `step`, `tool`, `ok`, `denied`, `text`, `duplicate` (true: stored result of an identical side effect, not run again) | after each call |
| `agent.approval_needed` | `step`, `tool`, `summary` | a call flagged `approve` waits for the user (task state `waiting_approval`; answer with `Engine.answer`) |
| `agent.step_done` | verified: `step`, `title`, `evidence`; otherwise `step`, `title`, `status` (`blocked` or `failed`), `reason` | a step ends |
| `agent.replanned` | `step`, `why`, `revision`, `change` (`retry` or `replace`; `replace` adds `new_step`, `summary`) | a recoverable failure asks for another try, or a repeating cycle swaps the step |
| `agent.paused` | `progress` | the loop reached a safe point while paused (see `loop.pause`) |
| `agent.progress` | `progress` (0..1), `budget` (`actions`, `tokens`, `retries`, `elapsed`, `budget`) | after every step |
| `agent.final` | `completed` (titles), `unresolved` (`step`, `title`, `why`, `status`), `status`, `reason` | once, at the end |

`status` in `agent.final` and in the checkpoint (`checkpoint["final"]`): `completed`, `blocked` (a broker denial or a
declined approval, final), `stopped` (budget used up: `reason` says which), `incomplete` (stuck, failed or unverified).
Only `completed` ends the task as `done`; the others end it as `failed` with the unmet list in `error`, and cancel ends it
as `cancelled`. Completion is decided only by `verifier.verify` on real observations; a model saying "done" is recorded
as `claimed_done` and flagged as `contradiction` when the evidence disagrees. Code work has two more rules
(`jarvis_core/agent/coding.py`): the task cannot complete while its newest test or build run is red (an unrelated green command
does not count), nor when a code file was changed after that run (`reason` names the file and the command to run again).

Checkpoint (`checkpoint["agent"]`): `plan`, `observations`, `meter`, `guard`, `seq`, `replans`, `claimed_done`, saved after
every call and step. Each call runs in a task step named `c<seq>:<tool>:<hash of args>`; a side-effecting call is not
repeatable, so after a crash it is never run twice.

Production wiring (M9, behind the `agent_loop` flag, off by default): `jarvis_core/agent/wiring.py` registers the loop on the
server's task engine with a per-task Broker, a confirmer that emits `agent.approval_needed` and waits on `ctx.approve`, and the
production chooser (`chooser.py`). See `ENABLE_INTELLIGENCE_2.md`. The pieces are `loop.configure(engine, session=..., ...)`
and `loop.broker_executor(broker, tools)`; `loop.stream_chooser` adapts a model that writes one `tool {json}` line per call to
`stream_actions` (offsets, dedup, strict validation).

AI workspace routes (M7): `/api/v1/agent/` (jarvis_server/agent_api.py, views in jarvis_core/agent/view.py) serve these events to the desktop app per kind with only the fields in the table above, drop the engine's own per-call `step_started`/`step_done`, and strip any reasoning-like key at any depth. Poll with `GET /api/v1/agent/tasks/{id}/events?after=<cursor>`. Everything except `status` and `enabled` answers "Autonomous mode is off. Turn it on in Settings." while `agent_loop` is off.
