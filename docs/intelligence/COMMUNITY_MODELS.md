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
  tensor table are parsed with hard limits (nesting depth, total values, aligned tensor extents); nothing is
  executed. The raw file may carry its own chat template, which Ollama may use: Jarvis cannot see or change it (the
  import warns about it). The inspected size, tensor count, architecture, size and modification time must stay the
  same through hashing and upload. Only one inspection runs at a time. The file is hashed and handed to Ollama as a raw blob, and the model is created from it with no Modelfile text from
  Jarvis (no TEMPLATE, SYSTEM, PARAMETER or ADAPTER). It is stored as `imported/<name>:<12 hash characters>`; its record id derives from the full tag, so the same bytes
  imported under another name get their own record. The name and licence taken from the file are reduced to
  `[A-Za-z0-9 ._()+-]` and truncated (60 and 40 characters) before they are stored or shown.
- **A model already in Ollama**: adopted by name, with a warning if it carries its own built-in instructions. The
  model's own text is never stored or shown as trusted.
- **Local endpoint**: http on this PC only (127.0.0.1, localhost or ::1; `localhost` is stored as 127.0.0.1; no
  credentials, no redirects; the probe reads at most 1 MiB within a few seconds). It is stored
  and checked (it answers) but is not wired in as a brain yet: it is chat-only and cannot be the everyday model.
- Records keep the file name, size and hash, never the file path. Removing an import also revokes its tools and can
  delete its weights from Ollama, only for a GGUF import under the `imported/` namespace. The weights are deleted
  first; the record is forgotten only after Ollama confirms (or the model is already gone), so a failure can be retried.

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

## Known exceptions

- **Colibri deep brain** keeps its tools because the owner configures that engine explicitly (`jarvis-settings`);
  the permission broker still checks every call.
- **Official tags are trusted by name.** A model in the bundled catalog is treated as official by its Ollama tag, not
  by a digest, because the owner installs those from the Ollama library. The community catalog may not reuse an
  official id or tag (validation rejects it).
- A **llama.cpp** model has no verifiable identity, so it is always chat-only (`llamacpp:<model>` can neither be
  tested by the lab nor granted tools).

## Owner confirmation is for one build

The Community view shows each installed model's `digest`. Allowing tools sends the digest the owner reviewed, and the
route refuses with "The model changed since you looked at it; review it again." if the installed digest differs. A
phone or browser (not this PC) gets only a minimal imports list (id, kind, name, installed, active, level).

## Independent review 2026-12-04

Reviewed by Codex gpt-6.2-astra: 15 findings. 14 were fixed (F2, F3, F5 and F8 in the part the owner chose, listed
below), 1 was deferred (F9), and 3 parts of fixed findings were deliberately left (see the next section). No finding
was wrong.

Regression tests: `tests/test_review_fixes_trust.py` (F1 llama.cpp gate, F3 digest binding, F4 trust lock, F6 phone
list, F15 trust store shapes), `tests/test_review_fixes_import.py` (F4 registry lock, F5 and F14 removal, F7 and F11
GGUF binding and limits, F12 endpoints and worker exit, F13 sanitising, F15 registry shapes),
`tests/test_security_lab.py` (F8 audit privacy, F10 validity, F15 lab store, suite de-duplication, speed cancel),
`tests/test_community_catalog.py` (F2 collision), `desktop/src/views/Community.test.tsx` (digest sent on Allow tools).

## Review findings not changed

- **F5, writable state as authority** (beyond the removal check): the stores live in the Windows user's profile like
  every Jarvis setting, and no tool, skill or phone action can write them (an existing AST test enforces it).
- **F9, stored broker approvals**: pre-existing core broker behaviour. Reviewed and tested in the phase 6 closure (two gaps fixed; `docs/security/PHASE6_CLOSURE.md` section 7f).
- **F3, revoking an active agent's tools**: agents are built per request, so a revoke applies from the next request.
- **F2, binding official status to digests**: official tags stay trusted by name (see Known exceptions); evaluated again in the phase 6 closure and not needed for the beta (section 7c).
