# Brain roles (Intelligence 2.0, M4)

Code: `jarvis_core/agent/orchestrator.py`. Flag: `brain_roles` in `state.DEFAULTS`, default **off**. While it is off nothing
calls the orchestrator and no runtime module imports it (a test checks this in a fresh interpreter); `maybe_route()`
returns `None`. `route()` is pure: it returns a `Selection` and never builds an engine, loads a model or calls a provider.

`route(task_kind, prompt, settings, hardware, installed_models, *, loaded=(), needs_tools=False, tools=(), private_context=False)`

| Role | Job | How the model is picked (official models only, unless you pinned or set a profile) |
|---|---|---|
| fast | instant local brain, voice | your Voice profile model, else the largest installed model small enough to stay resident (<= 3.6 GB) |
| chat | general conversation | your everyday model, else the best installed model that fits |
| deep | planning, reasoning | your Deep profile model, the Colibri deep brain when set up and ready, else the largest reasoning model that fits; `think` on |
| coder | code | your Coding profile model, else a coding model, else the best general one; may go to Claude Code or Codex (below) |
| vision | images, screen | the best installed model that reports vision; none installed means no selection |
| verifier | check a result | deterministic checks first (`verify_output`: JSON, keys, regex, exact, length, Python syntax); a small model only for checks no rule can decide |

## Privacy and consent
- Local first; no paid API is ever required.
- Claude Code or Codex are used **only** for the coder role and only when all hold: `brain_external` names one (default
  off), strict local-only mode is off, no pinned local model (`model_choice.local_choice_pinned`), the request does not
  match `runtime.PRIVATE_HINTS`, every tool in play is in `runtime.CLOUD_SAFE_TOOLS`, the context is not marked private,
  and `brain_external_consent` names that provider with a date (written only by the owner's confirmation, never by the
  router). Any doubt, error or odd setting stays local. The reason says why.
- `PRIVATE_HINTS` and `CLOUD_SAFE_TOOLS` are imported, not copied. `runtime.cloud_ready` concerns the Groq/Claude API
  brain, which this router never selects.
- A model that is not official is chat-only (`model_trust.level`), is never chosen automatically, and is never given tools.

## Context budget
All sizes in MiB. `avail = VRAM - 700`; `fixed = weights + 300 + 6% of weights`;
`kv_token = ceil(layers / full_attention_interval) * kv_heads * (key_len + value_len) * bytes` (f16 2, q8_0 1.0625,
q4_0 0.5625); unknown architecture: 20 KiB per billion parameters per token. `num_ctx = (avail - fixed) * 0.85 /
kv_token`, snapped down to 1024..32768 (the same choices as `brain_profiles.CONTEXT_CHOICES`) and capped by the model's own
limit. If the weights do not fit, or under 2048 tokens fit, the model is partially offloaded (`num_gpu` = GPU share of
the layers) at 2048 tokens, and only if the CPU share fits in free RAM minus 3 GB. The architecture numbers come from
`/api/show`; these are **estimates, not measurements** (the hybrid Qwen3.5 layout in particular is untested against
real VRAM use; the benchmark records the real peak next to it).

`num_ctx`, `keep_alive` and `think` are applied through `models.make_engine`; `num_gpu` and the KV-cache type are
advisory (Ollama reads the KV type and flash attention from `OLLAMA_KV_CACHE_TYPE` / `OLLAMA_FLASH_ATTENTION`, server
environment, not per request).

## Loading
One big model (weights > 45% of VRAM) resident at a time; a different big model is preceded by an unload of the current
one; a small model stays resident only if it still fits next to the target (`Selection.unload`, `loading_plan`).

## Not done
The M9 chooser (`jarvis_core/agent/chooser.py`) resolves its model through the router when `brain_roles` is on, and the verifier
falls back to `orchestrator.verify_output` as a judge. Vision and the verifier's model fallback have no benchmark probe. See `BRAIN_BENCH.md` for measured numbers.
