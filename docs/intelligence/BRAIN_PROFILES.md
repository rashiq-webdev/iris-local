# Brain profiles

A brain profile says which local model, context size, answer length and thinking setting Jarvis uses for one kind of
request. They apply to the local (Ollama) brain only. The optional cloud brain and the llama.cpp provider are unchanged.

Code: `jarvis_core/brain_profiles.py`. Screen: AI Hub, Brains tab, "Profiles". Routes: `/api/v1/ai-hub/brains`.

## Profiles

| Profile | Purpose | Default model |
| --- | --- | --- |
| reflex | No language model. Only the fixed, instant commands run. Anything else answers "Reflex mode only does fixed commands." | none |
| lite | A small model for PCs that cannot run the everyday one comfortably | the catalog's first `lite` recommendation for this PC, else `qwen3.5:2b` |
| voice | Spoken conversation and Jarvis Live | the everyday model (see below) |
| balanced | Everyday requests | the everyday model you chose in Models |
| coding | Programming requests | the catalog's first `coding` recommendation, else `qwen3.5:9b` |
| deep | Hard problems | the Colibri deep brain when it is set up; otherwise the catalog's first `deep` recommendation, else `qwen3.5:9b` |
| community | Experimental: the community model you chose (`community_ollama_model`) | none until you choose one |
| custom | Experimental: a model you imported | none until you choose one |
| auto | A router, not a model (below) | - |

A profile is `{model, num_ctx, max_tokens, think, keep_alive, purpose}`. An empty model means the default above. An empty
`num_ctx` or `max_tokens` follows the Performance preset (eco, balanced, performance) exactly as before. Presets for
lite, coding and deep (context 2048/8192/8192, answer length 512/2048/2048, thinking on for deep) are in `DEFAULTS`.

The Voice default is one constant, `VOICE_DEFAULT_MODEL` in `brain_profiles.py`: `qwen3.5:4b`, chosen by the 2026-12-04
benchmark (see VOICE_MODEL_BENCHMARKS.md: best tool-call reliability, equal accuracy, 2.3 GB less graphics memory than
the 9B, English reply about 2 s). If it is not installed, voice turns use the everyday model and say so. Change it there,
or per PC in the Profiles section.

## Settings

* `brain_profiles`: only what you changed, per profile. It is validated on every write and on every read; unknown keys
  are dropped.
* `active_brain_profile`: `auto` (default) or a profile name.

Nothing configured means `auto` -> `balanced` -> the everyday model, with the Performance preset: the same as before
profiles existed.

## Auto routing

Auto decides per request, in this order:

1. an explicit deep request -> deep
2. a fixed command -> reflex (these are answered by the existing command router before any model is built)
3. a spoken turn (voice conversation, Jarvis Live) -> voice
4. a coding request (keywords such as code, bug, function, python, refactor) -> coding
5. otherwise -> balanced

If the chosen profile is voice or balanced on its default model and this PC cannot run that model (the hardware
inventory plus the fit classification must report a usable fit; an unreadable inventory counts as "fits"), auto picks lite
instead. If the chosen profile's model is not installed, auto uses balanced and says so in the reason. Auto never
picks community or custom, and never uses a non-official model for lite, coding or deep.

The reason string ("Auto chooses X right now because Y") is shown in the Brains tab and recorded in the audit `brain`
entry (`profile`, `profile_reason`, `model`; never the prompt).

A profile you activate yourself applies to every request (spoken ones too). Activating Deep with Colibri set up runs
requests on Colibri; without it, deep uses its Ollama model. Activating Reflex stops all language-model requests, local
or cloud, with the Reflex answer.

## Which models a profile may use

A model must be installed locally. Lite, voice, balanced, coding and deep accept official catalog models only. Community
accepts models from the community catalog; custom accepts models you imported. Refusals are plain sentences.

Trust is unchanged. Non-official models stay chat-only through `model_trust` (tools need Jarvis's own tests and your
confirmation for that exact build); activating a profile never writes a grant. An official model the catalog marks as
not supporting tools also runs chat-only. The local engine allowlist now covers the two original models, the official
catalog, the community catalog and your imports.

## Context and answer length per turn

`models.make_engine(model, profile, num_ctx=, think=, keep_alive=)` returns a shared engine per distinct combination.
Values come from short validated lists, so only a handful ever exist, and none is closed after a turn. A turn with no
overrides uses the same engine as before. Answer length goes to the agent's `max_tokens`.

## Permissions and routes

* `GET /api/v1/ai-hub/brains`: needs a sign-in; a paired phone with the assistant grant may read.
* `POST /api/v1/ai-hub/brains` with `{action: "set", profile, config}`, `{action: "activate", profile}` or
  `{action: "reset", profile}`: permission action `models.brains` - this PC only, refused in safe mode. A phone cannot
  change profiles whatever its grants.

## Limits

Nothing here measures speed or quality. Which model is best for Voice, Lite or Coding is for the benchmark to decide.
