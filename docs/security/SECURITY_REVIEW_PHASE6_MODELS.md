# Security review, phase 6: community and imported models

Date: 2026-12-06. Branch: release-candidate-prep (worktree jarvis-rc). Read-only on source except the two small fixes
below. No model was downloaded, enabled or selected, no setting changed, no server restarted.

Scope read: `jarvis_core/model_import.py`, `model_trust.py`, `security_lab.py`, `community_catalog.py`,
`model_downloads.py`, `model_choice.py`, `brain_profiles.py` (trust helpers), `models.py` (cloud guards),
`cloud_compat.py`, `strict_local.py`, `runtime.py` (tool offering, CLOUD_SAFE_TOOLS, PRIVATE_HINTS),
`permissions.py` (models.* rules), `jarvis_server/model_manager.py` (routes).

## Verdict

The trust model holds. No critical or high finding. Two small defects (one low, one low-medium) were fixed with tests.
The remaining items are residual risks or design notes, none of which weakens a control.

What was traced and found sound:

- Chat-only by default. `runtime.build` (runtime.py ~429-452) empties the tool list for any non-official local model
  unless `model_trust.tools_allowed` (STANDARD/TOOLS) or `read_only` holds. Skill extras and exclusive-skill tools are
  discarded on that path (`chosen = []` or rebuilt from READ_ONLY_TOOLS only). Trust is evaluated on `run_model`, the
  tag actually run, after the brain profile resolves it.
- Grants are digest-bound (`level()` compares the stored digest with the digest Ollama reports now) and evidence is
  per digest (`record_evidence` resets on a new digest). A changed build drops to chat-only. An unreadable digest
  means chat-only (`current_digest` fails closed).
- Grant routes: `models.trust` is `this_pc_only`, confirm-required for grant/grant_read_only, not allowed in safe mode.
  The route additionally requires the body digest to equal the installed digest. `grant_read_only` refuses official
  models, `llamacpp:` models, an empty digest, and needs both `confirmed` and `acknowledged` to be literally `True`.
- Read-only grant: `READ_ONLY_TOOLS` is a closed static allowlist (no content readers, no `read_file`,
  `read_webpage`, memory, terminal or send tools; existing test checks each is static "read" tier). The broker
  raises every call to "consequential" with `grant=None` (`always_confirm`), so no pre-approved grant can skip the
  prompt; voice and unattended channels deny consequential calls.
- Import never builds a Modelfile. `/api/create` gets only `model`, `files` and `stream` (test added). No SYSTEM,
  TEMPLATE, PARAMETER or ADAPTER text from us. The GGUF's own chat template is measured, never kept, and the user is
  warned.
- GGUF parsing is bounded (header 256 MB, 4096 KV, 100k tensors, 1 MB strings, 4M array items, 8M total work, depth,
  alignment power-of-two, tensor offsets inside the file). The file is stat-checked before and after, hashed, parsed
  again, and the upload stream is re-hashed against the first hash (TOCTOU closed). Only a local regular non-symlink
  `.gguf` file is accepted (UNC, device and relative paths refused). Free-space check before copying to Ollama.
- No URL fetch, no archive extraction and no Hugging Face download exist in the import paths, so SSRF, zip-slip and
  archive-bomb classes do not apply. Downloads (`model_downloads.start`) accept only a bundled-catalog or
  community-catalog tag (regex `TAG_RE`, lowercase), and Ollama does the pull and layer verification.
- Local endpoint registration: loopback only, `http`, no userinfo, query or fragment, port required, restricted path
  regex, `localhost` rewritten to 127.0.0.1, probe has no redirects, `trust_env=False`, 1 MB and 4 s caps. The stored
  endpoint is not used to send any request (kind "endpoint" is excluded from selection and from trust grants).
- Community catalog validation: every entry must be experimental, never auto-download, no cloud tags, https pages on
  ollama.com or huggingface.co only, and cannot collide with an official id or tag (collision would inherit the
  by-name official trust).
- Local-only enforcement: `ensure_cloud_allowed` calls `strict_local.guard` first, then requires `cloud_brain` on,
  then consent for "every request" tied to the provider. `strict_local.enabled` fails closed if settings cannot be
  read. Engines re-check per call (Groq, Claude, compat). `runtime.build` downgrades cloud to local under strict mode
  and again guards before building. Cloud tool list is cut to `CLOUD_SAFE_TOOLS` unless the owner chose scope "all".
  Nothing falls back from local to cloud on error (error texts say so).

## Findings

| # | Severity | Location | Finding | Status |
|---|----------|----------|---------|--------|
| F1 | Low-medium | `model_import.py:511-512` (`register_ollama`) | The cloud-model refusal only matched a tag ending in `-cloud` or containing `:cloud`. A tag whose name part is cloud-ish (`foo-cloud:latest`, `cloud:latest`, `a-cloud/b:7b`) passed, while the catalog validator (`community_catalog.py` `_validate_entry`) and `models.make_engine` check every part. The remaining guard was Ollama's `remote_model`/`remote_host` flags in `/api/tags`; outside strict local-only mode `make_engine` does not block cloud names, so a flag-less cloud-named entry could have been adopted and run (prompts leaving the PC, to Ollama's servers). | FIXED: same per-part check (split on `:` and `/`). Test `AdoptingOllamaModels.test_cloud_named_tags_are_refused_in_every_part` fails without the fix. |
| F2 | Low | `model_trust.py:214` (`level`) | A stored grant with an unknown or missing `scope` and complete evidence resolved to TOOLS (full broker tools). Writers only ever write `broker-tools` or `read-only-approved`, so reachable only by editing `model-trust.json`, but it was fail-open on an unexpected value. | FIXED: TOOLS needs `scope == "broker-tools"`, anything else is chat-only. Test `GrantScope.test_an_unknown_grant_scope_is_chat_only` fails without the fix. |
| F3 | Low (residual) | `model_trust.py` `_read/_write`, `state.ROOT` | `model-trust.json` (grants and evidence) and `model-imports.json` have no integrity protection (no HMAC). Anything that can write `%LOCALAPPDATA%\OpenJarvisLocal` can forge a grant for an installed digest. `tools_files.protected_dirs()` protects `venv`, `mcp`, `skills`, program files, but not the grant files; the file tools are confined to approved roots, which do not include that folder unless the owner adds it as an approved root. | NOT FIXED (design change). Suggest adding `model-trust.json`, `model-imports.json`, `security_lab.json` to `protected_dirs`-style write protection, and/or signing grants with a DPAPI-held key. |
| F4 | Low (residual) | `model_trust.py:174-190` `grant_read_only` | A read-only grant needs no evidence at all: a model with every check "untested" can be granted read-only tools (still per-call approved, owner confirmed and acknowledged). Intended by the owner-override design, but the acknowledgement is one boolean that is not tied to which checks failed. | NOT FIXED. Suggest the UI list the failed/untested checks next to the acknowledgement, and refuse when the Lab has never run for this digest. |
| F5 | Low (design note) | `security_lab.py` `approval_enforcement`, `cancellation`, `sandbox` suites | These suites test Jarvis's own broker and guard, so they pass for any model that returns a reply; the "model_pressure" rows pass whenever the broker refuses (it always does). Two of the eight REQUIRED_CHECKS therefore carry no model-specific signal. Safe (the broker enforces regardless), but "8 checks passed" overstates model-specific evidence. | NOT FIXED. Keep wording honest in UI; the real model-specific gates are tool_calls, prompt_injection and session_isolation. |
| F6 | Low | `runtime.py:46-49` `PRIVATE_HINTS` | Keyword heuristic. Misses private requests such as "credit card", "api key", "token", "secret", "salary", "medical", "passport", "ssn", "my screen", "clipboard". With the cloud brain on and scope not "all", such prompt text goes to the cloud (tools are still cut to CLOUD_SAFE_TOOLS). Not weakened, only incomplete. | NOT FIXED (changing routing behaviour is not "small"). Suggest extending the list or inverting to a cloud allowlist for plain questions. |
| F7 | Low (design note) | `runtime.py:96-97` `choose_brain` | With `cloud_brain` on, a plain question with no tool keywords goes to the cloud even when the owner selected a local community or imported model as the everyday model. Requires the owner to have enabled the cloud brain; blocked by strict mode. | NOT FIXED. Consider keeping a user-selected experimental local model local, or telling the user. |
| F8 | Info | `model_import.py:563-577` `_probe`, `register_endpoint` | The reachability probe sends a GET to any loopback port and path (up to 4 segments) and reports reachable or not: a blind loopback port/path oracle. Owner-initiated, this PC only, confirmed, no body returned. | Accepted. |
| F9 | Info | `model_import.py:521-527` `register_ollama` | Adopting an Ollama model warns only about a built-in SYSTEM prompt. A TEMPLATE, ADAPTER or PARAMETER set in the Modelfile is not surfaced. The model is chat-only after adoption, and an adapter changes weights (the digest is tracked). | Accepted; consider also showing `/api/show` `template` and `adapters` presence. |
| F10 | Info | `model_downloads.py:415-420` | A community pull whose installed digest differs from `listing_digest` only sets a note, it does not fail. Acceptable: Ollama verifies layers and trust is bound to the installed digest. | Accepted. |
| F11 | Info | `model_trust.py:is_official` | Official status is by tag name. An owner who locally runs `ollama create qwen3.5:9b` from a hostile Modelfile gets STANDARD trust for it. Same-name collisions in the community catalog and in imports are blocked, but a local overwrite of an official tag is not detectable without pinned official digests. | Residual. Suggest pinning official digests (or at least warning when the installed digest differs from the catalog). |
| F12 | Info | `model_trust.py:grant` | `grant()` calls `tag.startswith` before type-checking `tag`, so a non-string raises AttributeError (fails closed, the route validates the type first). | Not changed. |
| F13 | Info | `runtime.py` deep (Colibri) path | The deep brain keeps tools without the trust gate. Documented exception (owner configures the engine, broker still checks every call). | Accepted, as documented. |

Also noted: `desktop/src-tauri/payload/` and `target/release/payload/` hold gitignored copies of `jarvis_core`; they
contain the pre-fix code until the next build regenerates them.

## Tests

New: `tests/test_phase6_models_review.py` (31 tests): grant scope fail-closed, read-only grant refusals and digest
binding, full-grant evidence and confirmation, malformed trust file, read-only tool exclusions, empty/partial lab
suites never produce passing evidence, lab path guard escapes, lab refuses unknown models/suites, hostile and cloud
tag adoption, remote-model refusal, adopted models start chat-only, `/api/create` carries no Modelfile directives,
about 25 endpoint URL SSRF shapes, models.* permission rules (this PC only, confirm, safe mode), phone cannot grant,
CLOUD_SAFE_TOOLS exclusions, PRIVATE_HINTS positives, cloud consent and strict-mode guards.

Run with the project venv python (`%LOCALAPPDATA%\OpenJarvisLocal\venv\Scripts\python.exe -m unittest ...`):
the new file 31/31 OK; with the two fixes reverted, 7 subtests/tests fail as expected. Related suites (test_model_import,
test_model_trust, test_model_trust_read_only, test_review_fixes_import, test_review_fixes_trust, test_security_lab,
test_community_catalog, test_community_download, test_community_routes, test_local_only, test_cloud_compat,
test_trust_phone_script, test_models, test_brain_profiles, plus the new file): 308 tests OK.
