# Turning Intelligence 2.0 on (M9)

Everything is behind four settings flags, all **off by default**. Nothing below is applied for you.

| flag | what it switches on | off means |
|---|---|---|
| `agent_loop` | a complex request starts as a persistent agent task (plan, steps, verifier, approvals in the AI workspace). The server registers the loop handler on its task engine only while this is true (`jarvis_core/agent/wiring.py`) | no handler is registered, `GET /api/v1/agent/status` says `wired: false`, requests take today's path |
| `tool_index` | rules plus capability retrieval choose the tools offered (also used per step by the loop's chooser) | today's keyword router |
| `memory_v2` | budgeted context, rolling summary, scoped memory (the loop's chooser gets the same context text inside its budget) | today's conversation context |
| `brain_roles` | `orchestrator.route` picks the local model for the task (coder for code, chat otherwise) and fits `num_ctx` to the GPU | the model your assistant uses today |

## The preset

`jarvis_core/agent/preset.py` holds the one preset (`PRESET`, the four flags set to `true`) and `apply()`. Nothing imports it.
To use it, either set the four keys in the Iris settings yourself, or from the venv python:

```
python -c "from jarvis_core import state; from jarvis_core.agent import preset; preset.apply(save=state.save_settings)"
```

The `agent_loop` switch is also `POST /api/v1/agent/enabled {"on": true}` (Settings > General in the app); that route registers
the loop on the running server immediately. A flag turned on by editing the settings file while the server runs is picked up the
next time a complex request arrives (`loop.maybe_start` asks the server's engine provider to register), but the AI workspace's
`wired` field reads `false` until then. To undo: set the four keys back to `false`; the handler stays registered until the server
restarts but nothing starts new tasks while `agent_loop` is false.

## What a request does with the flag on

1. `assistant._run_request`: simple commands still use the fast router; a **complex** request (`planner.classify`) is queued as an
   `agent_loop` task and the reply says so. Chat, instant and simple requests are unchanged.
2. The task runs `loop.py` with, per task (`wiring.make_session`): its own Broker (the request's channel, the task's cancel
   token, the user's own words as `request_text`), the model chosen by `chooser.resolve_brain` (never a paid API; never Claude
   Code or Codex from the loop; strict local mode and pinned community models respected), the chooser, the model planner
   (`planner.outline` when the model's plan is invalid), the executor `loop.broker_executor`, and a judge for `judge` criteria.
3. A Broker confirmation becomes the task's `agent.approval_needed` event and `ctx.approve`; the AI workspace answers with
   `POST /api/v1/agent/tasks/{id}/answer`. No answer in 10 minutes, a "no", a Stop, or the task's time limit is a refusal. A
   refusal is final for that call: no other tool is tried to get around it.
4. When the task ends a short reply is written from what the observations show (`checkpoint["answer"]`; the AI workspace does
   not display it yet) together with the model's token counts.

## Limits you should know

- The chooser and planner have been run against a real model only as far as `eval/results/` shows (see `EVAL_LAB.md`); the
  default stays off until that evaluation is read by you.
- Tokens spent by the planner, chooser and judge are charged to the task's budget; the budgets are the ones in `budget.py`.
- Approvals use the task engine's own waiting state; the desktop confirmation pill is not used for loop tasks.
- The `mcp` and `unattended` channels have no one to ask, so the Broker refuses anything that needs approval there.
