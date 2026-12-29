# Help Center knowledge base: schema and engine design

Status: lane B of the IRIS program (offline Help Center engine, backend only, no UI yet). This is the design record of
the engine; it will be reconciled with the separate Help design document later. Everything here is implemented and
tested (`tests/test_help_*.py`). No network, no model and no LLM is used anywhere in it.

## Layout

| Path | What |
|---|---|
| `help/kb/manifest.json` | `schema_version`, `kb_version`, the app version the content was verified against |
| `help/kb/*.json` | one file per topic group: `{"schema_version": 1, "articles": [...]}`, UTF-8, at most 512 KB each |
| `jarvis_core/help_brand.py` | the product name constants: `PRODUCT_NAME` IRIS, `ASSISTANT_NAME` Iris, `LEGACY_NAME` Jarvis |
| `jarvis_core/help_registry.py` | the navigation registry (the only way an article points to a screen) |
| `jarvis_core/help_kb.py` | loader and validation |
| `jarvis_core/help_search.py` | SQLite FTS5 index built in memory, synonyms, context boost, error-code lookup, related articles |
| `jarvis_core/help_errors.py` | error taxonomy and the shared text sanitiser |
| `jarvis_core/help_troubleshoot.py` | 21 deterministic troubleshooting flows |
| `jarvis_core/help_diagnostics.py` | builds the read-only diagnostic snapshot from an allow-list |
| `scripts/gen_help_faq.py` | generates `docs/help/FAQ_CONTENT.md` from the KB |

The KB folder is added to the server payload by `scripts/stage_payload.py` (`help/kb/*.json`, flat) and travels in the
public export with the other tracked files (`tests/test_help_stage.py`).

## Article

```json
{
  "id": "ai.no-model-installed",
  "title": {"en": "...", "ta": "..."},
  "category": "ai-models",
  "platform": "windows",
  "app_versions": {"min": "2.0.0", "max": null},
  "feature_id": "ai-hub",
  "difficulty": "beginner",
  "content": {"en": {"summary": "", "body": "", "steps": []}, "ta": {"summary": "", "body": "", "steps": []}},
  "keywords": [], "keywords_ta": [], "related_questions": [], "related": ["other.article-id"],
  "troubleshooting": [{"en": "...", "ta": "..."}],
  "flow_id": "no_model_installed",
  "nav_actions": [{"action": "desktop.open_ai_hub", "params": {"tab": "explore"}, "label": {"en": "...", "ta": "..."}}],
  "experimental": false,
  "last_verified_commit": "4864226",
  "tamil_reviewed": false,
  "error_codes": ["MODEL_NOT_FOUND"]
}
```

Required: `id`, `title.en`, `category`, `platform`, `app_versions`, `feature_id`, `difficulty`, `content.en`, `keywords`,
`experimental`, `last_verified_commit`. Everything else is optional. Unknown keys are rejected.

| Field | Rule |
|---|---|
| `id` | `group.topic-name`, lower case, at most 60 characters, unique |
| `category` | getting-started, ai-models, connecting, remote-desktop, voice, companion, productivity, privacy-security, install-update, troubleshooting |
| `platform` | windows, android or both; a platform-specific article may only use navigation actions of that platform and features of that platform |
| `app_versions` | `min` and `max` (`X.Y.Z` or null); search can filter by the running version |
| `feature_id` | must exist in the registry: a desktop section id, an Android feature id, or a product topic id |
| `difficulty` | beginner, standard, advanced |
| `content` | `en` required; `ta` optional. `summary` at most 300 characters, `body` at most 4000, at most 12 steps of at most 400 |
| `title` | at most 120 characters; Tamil content requires a Tamil title |
| `experimental` | must be true when the feature is not stable in the registry (the Android `stable` flag is carried over; the desktop Live screen is labelled preview) |
| `last_verified_commit` | git commit hash the statements were checked against |
| `tamil_reviewed` | required whenever Tamil content exists; false until a native speaker has reviewed it |
| `error_codes` | upper-case tokens (`ECONNREFUSED`, `HTTP_403`, `MODEL_NOT_FOUND`) for the error-code lookup |
| `flow_id` | must be one of the troubleshooting flows |
| `related` | must be existing article ids |

Placeholders `{product}`, `{assistant}`, `{legacy}` are filled from `help_brand.py` when the article loads. Any other
placeholder is an error. The literal names IRIS and Iris must not appear in titles or content (a test checks this);
search keywords and related questions may contain them because users type them.

## Untrusted data

Article text is treated as data, never as instructions or code:

- the loader strips control and bidirectional-override characters (NFC normalised) and refuses URLs, schemes and bare web
  domains in any text, so no link can be shipped in content;
- the only way an article points at a screen is the structured `nav_actions` field, validated by the registry. Nothing parses
  prose for commands, links or actions; a test loads an article whose body says to ignore its instructions and run a program
  and checks that it stays text, is found by search as text, and produces no action;
- keys such as `command`, `script`, `url` or `href` are rejected as unknown keys;
- search never puts user text into the FTS expression raw: it is reduced to quoted word tokens.

## Navigation registry

An action is `{"action": id, "params": {name: value}}` plus an optional short `label`. Registered actions:

| Action | Parameter (fixed set) |
|---|---|
| `desktop.open_section` | `section` (required): overview, chat, jarvis-live, ai-hub, models, memory, devices, files, phone, notifications, companion, tasks, developer, security, settings, help |
| `desktop.open_ai_hub` | `tab`: overview, explore, installed, downloads, brains, community |
| `desktop.open_settings` | `tab`: general, brain, voice, startup, about |
| `desktop.open_devices` | `tab`: devices, pair, privacy |
| `android.open_tab` | `tab`: home, ai, devices, activity, settings |
| `android.open_screen` | `screen`: ai_hub, this_phone, lock_control |
| `android.open_classic` | `tab`: live, screen, pc, home |
| `android.open_feature` | `feature`: an Android feature whose target is a tab, screen or classic tab |

Derived from `desktop/src/nav.tsx` (and the tab lists of the AI Hub, Settings and My devices views) and from the Android
`FeatureRegistry` and `FeatureIntents`. `tests/test_help_registry.py` parses those sources and fails if the tables drift.
Android local actions (pause, emergency stop, mute, talk) and deep links are not navigation and are not registered: help only
explains them. `resolve()` returns a fixed descriptor; the app's own UI does the navigating. There are no URLs, no commands and
no free-form parameters; extra keys, non-string values and unknown ids are rejected.

## Search

FTS5 is compiled into the Python in use (SQLite 3.45 here). If it is not, a built-in scorer with the same field weights is used
(`index.engine` reports `fts5` or `fallback`); both pass the same quality tests.

- One FTS row per article with ten weighted fields: title, keywords, related questions, summary, body, tags (feature, category,
  platform), Tamil title, Tamil text, Tamil keywords and error codes (bm25 weights 8, 6, 6, 3, 1, 2, 8, 1.5, 6, 10).
- Tokenisation is done in Python (SQLite's default tokenizer splits Tamil words at vowel signs), the index uses the `ascii`
  tokenizer on the pre-tokenised text. Light English stemming; Tamil query words match by prefix as a crude stemmer.
- Query analysis: stop words dropped, phrase synonyms ("not working", "hear me") and word synonyms (an editable table of groups)
  added as terms with weight 0.35.
- A coverage bonus when the query nearly equals the title or a related question.
- An error code in the query (`ECONNREFUSED`, `403`, `HTTP_401`, `ENOSPC`) puts the articles that list it first; `lookup_error_code`
  does it directly.
- Context: the current feature or screen multiplies a matching article by 1.35; platform match 1.1, mismatch 0.8.
- Filters: category, platform, difficulty, experimental, app version. Language: `en`, `ta`, `mixed`. Tamil text is searched whenever it
  exists; an article without Tamil is shown in English and the hit says `tamil_fallback`. Hits carry `tamil_reviewed`.
- Results are sorted by score then id, so they are deterministic.

Measured on this development PC (one machine, 64 articles, 33 queries x 5 runs): FTS5 median 0.2 ms, 95th percentile 0.4 ms;
fallback scorer median 1.5 ms, 95th percentile 4.5 ms; building the index about 13 ms. The test limit is a 50 ms median.

## Errors

`help_errors.explain_error(raw)` maps a code, status, message or exception to `{code, category, what_happened, why, what_to_do,
retry, help_article_id, is_security, known, technical_details}` with ordered rules. Security failures (certificate or TLS,
checksum or signature, 401, 403, local-only mode) come first and are never described as network trouble or offered a blind
retry (`retry` is `no` or `after_fix`). Unknown errors are reported as unknown. `sanitize_text` removes paths, user names, IP
addresses, host names, URLs, e-mail addresses, Wi-Fi names, MAC addresses, keys and tokens and caps the length.

## Diagnostics and troubleshooting

`help_diagnostics.build_snapshot(sources, extra)` builds a flat dict from a fixed field list (version, setup readiness, free storage
and memory, needed storage and memory, engine health, model status, installed model count, connectivity, pairing, feature
availability, permission status, service status, sanitised last error). Two allow-lists apply: the sources it may call (version
file, hardware inventory, last download outcome, all existing read-only functions, imported lazily and injectable) and the fields
and values it may keep (booleans, bounded numbers, members of fixed sets; the only free text is `last_error`, sanitised). It never
reads settings, tokens, keys, conversations, memory or audit logs, and never changes state. The phone app, or any caller, passes its
own facts as `extra`; they pass the same filter.

`help_troubleshoot.run_flow(flow_id, snapshot)` is pure and deterministic. A flow is an ordered list of checks; each answers ok,
problem, unknown or expected (blank display while Privacy Mode is on is expected behaviour), with a plain-language explanation and
next actions that are registered navigation entries or short instructions. Outcomes: `problem_found`, `expected_behavior`,
`all_checks_passed`, `inconclusive`. Storage and memory checks compare "needed" with "free" from the snapshot; when either is missing
the answer is unknown, never a guessed threshold. Flows: engine unavailable, no model installed, no compatible model, download
interrupted, insufficient storage, insufficient memory, PC disconnected, pairing failed, network timeout, microphone permission denied,
voice recognition failure, Bluetooth audio, remote desktop lag, blank remote display, video engine failure, Companion missing, overlay
permission denied, background service stopped, battery optimisation, app startup failure, update failure.

## Content policy

Every statement was checked against the code and documents of the current product (README, SECURITY, PRIVACY, the docs folders, the
desktop and Android sources). Unfinished or unproven features are labelled experimental in the article and not promised: the
native Rust video and audio engines (opt-in, Python is the default), brain profiles and the Colibri deep brain, community models, extra cloud
providers (own keys, not all free, mostly tested by automation), Tamil voice (checked only with synthetic speech), Live voice calls
(preview), Bluetooth audio (no tested guidance), and the Hey Iris wake phrase (experimental; it needs a phone build with the Iris wake model, which public builds do not have).
Measured numbers are quoted only with their set-up (one Android 16 phone, USB-powered, home Wi-Fi). The migration article states
that no migration tool exists and nothing needs to be moved.

## Known gaps

- Tamil text has not been reviewed by a native speaker (`tamil_reviewed: false` everywhere). 23 of 64 articles have Tamil.
- Searching in Tamil only finds articles that have Tamil text or Tamil keywords.
- Navigation targets are validated against the registry, not against a running app; the UI that consumes them does not exist yet.
- The privacy document says models are in the data folder, while the code stores them in Ollama's models folder; the articles follow the code.
- The product name state (rename rolled out gradually) comes from the program brief, not from code: no screen says IRIS yet.
- The default diagnostic sources cover version, free memory and storage, engine health, installed model count and the last download
  outcome. Setup readiness, selected model status, pairing, connectivity and permissions are not available from an existing pure
  read function and must be passed in by the caller (`extra`).
- Android navigation: the intent resolver passes the tab as an extra and the shell "may read" it; whether every tab lands on the
  right tab on a device was not verified.
- Release notes mention approving by a spoken yes in a Live call; the call server and the security policy say spoken words never
  approve (a tap on Approve does). The articles follow the code.
- Not re-checked in the UI: that the Settings screen can re-run setup (articles do not claim it).


## Guided tours (`help/kb/tours.json`)

Not an article file: the loader reads it separately (`jarvis_core/help_tours.py`) and attaches the tours to the knowledge base
(`kb.tours`). Served by `GET /api/v1/help/tours` and `/tour/{id}`. A tour is `id`, `title`, `summary`, optional `article_id`
(must exist), `tamil_reviewed` (bool, currently false everywhere) and 1 to 10 `steps`:

```json
{"anchor": "devices-pair", "screen": "devices", "tab": "pair", "title": {"en": "...", "ta": "..."}, "body": {"en": "...", "ta": "..."}}
```

| Field | Rule |
|---|---|
| `screen` | a desktop section id; the app shows it first |
| `tab` | optional; must be a tab of that screen (`TABS_BY_SCREEN`: ai-hub, settings, devices) |
| `anchor` | optional; one of `help_registry.TOUR_ANCHORS`, and on that screen (or in the sidebar). The app finds it by `data-tour="<id>"`. No selectors, URLs or scripts exist in the data model |
| text | same rules as article text (plain text, no URLs, known placeholders); Tamil optional per string pair |

Adding an anchor means adding the `data-tour` attribute in the app, the id in `desktop/src/tourAnchors.ts` and the id in
`help_registry.TOUR_ANCHORS`; `tests/test_help_tours.py` fails if the three drift apart.

## Support report and quick check

`POST /api/v1/help/support-report` (`action: "preview"` or `"save"`, permission `help.support_report`: confirmed, this PC only)
builds a plain-text report from the allow-listed diagnostic snapshot (the same fields as the read-only check, minus free
text) and recent error CODES (shape-checked `[A-Z0-9_]{2,40}` and a date, never messages). `save` writes it to
`<data>/support_reports/iris-support-report-<time>.txt` only if the digest matches the previewed text, keeps the newest 20,
and nothing is ever sent. `POST /api/v1/help/troubleshoot/quick` runs all guides on a snapshot the user already previewed and
returns only the problems found (pure computation, no new reads).
