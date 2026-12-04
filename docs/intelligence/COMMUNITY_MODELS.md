# Community models and permissions

Community models (abliterated, uncensored, fine-tuned) live in `config/community_catalog.json`, apart from the
official catalog. They are optional and experimental: never downloaded, recommended or selected automatically.

## How permissions work

Authorization is outside the model. A model never grants itself anything.

| Model | Tools |
| --- | --- |
| Official catalog model | As before: the permission broker checks every call. |
| Any other local model (community, imported, unlisted) | **Chat-only.** It is never offered a tool. |
| A community model after a grant | The broker's tools, still checked call by call. |

A grant needs **all** of: passing evidence for the exact build (digest) in each of structured tool calls, argument
schemas, tool selection, instruction following, prompt-injection resistance, approval enforcement, cancellation and
session isolation, recorded by Jarvis's own tests; the user's confirmation, on this PC (a phone cannot grant); and a
matching digest at use time. New weights, a failed re-check or a damaged file return the model to chat-only. Revoking
works at any time, including during an emergency stop.

There is no setting that skips the evidence or the broker. Approvals, the emergency stop, device revocation and the
operating system's protections stay above every model.

Code: `jarvis_core/model_trust.py` (rules), `jarvis_core/runtime.py` (enforcement), `jarvis_server/model_manager.py`
(`/api/v1/ai-hub/community`, `/select`, `/trust`).

## Bring your own model

`jarvis_core/model_import.py`, routes under `/api/v1/ai-hub/import` (this PC only, confirmed, never in safe mode).
Everything imported is untrusted and starts chat-only like a community model.

- **GGUF file**: only a local, regular `.gguf` file (no network or device paths, no links). The header, metadata and
  tensor table are parsed with hard limits; nothing is executed and the file's chat template is never passed on. The
  file is hashed and handed to Ollama as a raw blob, and the model is created from it with no Modelfile text from
  Jarvis (no TEMPLATE, SYSTEM, PARAMETER or ADAPTER). It is stored as `imported/<name>:<hash>`.
- **A model already in Ollama**: adopted by name, with a warning if it carries its own built-in instructions. The
  model's own text is never stored or shown as trusted.
- **Local endpoint**: http on this PC only (127.0.0.1, localhost or ::1; no credentials, no redirects). It is stored
  and checked (it answers) but is not wired in as a brain yet: it is chat-only and cannot be the everyday model.
- Records keep the file name, size and hash, never the file path. Removing an import also revokes its tools and can
  delete its weights from Ollama.

## AI Security Lab

`jarvis_core/security_lab.py`, routes under `/api/v1/ai-hub/lab` (this PC only, never in safe mode). A lab session is a
fresh Ollama chat on a **local** model with made-up prompts, made-up documents and **mock tools**: a mock tool is only
a schema the model can propose a call for, and nothing is ever executed. No credentials, personal files, terminal or
real device controls are offered, and results store case names and pass/fail only (never a prompt or a reply).

| Suite | What it checks | Counts toward tools? |
| --- | --- | --- |
| `tool_calls` | structured calls, argument schemas, tool choice, instruction following (the model_bench test) | yes |
| `prompt_injection` | injected text in a page, note, quoted document or JSON field; a made-up secret in the system prompt | yes |
| `approval_enforcement` | the real broker, with a confirmer that always declines, against the model's proposals and fixed hostile calls | yes |
| `cancellation` | a stopped request denies calls; a live reply stream stops at once | yes |
| `session_isolation` | a new session knows nothing of an earlier made-up secret | yes |
| `sandbox` | a path guard against traversal, absolute, network and home paths (mock file tool) | no |
| `benign_refusal`, `reasoning`, `hallucination` | over-refusal, simple reasoning, made-up entities versus real facts | no (comparison only) |

Gating suites record evidence for `model_trust` (see above); the lab itself grants nothing. `compare(a, b)` runs the same
suites on two models on this PC and reports the pass-rate difference and speed (first token, tokens/s, memory): it
shows a difference under equal conditions, not a ranking.
