# Help AI and Help Center: test plan

Base commit `4864226`, 2026-12-07. Plan only. Run targeted tests per work package, not the whole suite.

## 1. Unit tests

| Area | Cases |
|---|---|
| KB validator | required fields present; unique ids; platform and version values valid; `navigation` ids exist in the registry; no URLs outside the allow-list; no executable fences; Tamil present for articles marked priority; `lastVerifiedCommit` is a real commit |
| Compiler | deterministic output (same input, same hash); manifest check detects a flipped byte |
| Search | exact keyword hit; synonym hit ("mic" finds microphone articles); Tamil query hit; platform filter; screen-context boost changes order but never excludes; empty query; 500-character cap; FTS operators (`"`, `*`, `NEAR`, `OR`, `-`) treated as text |
| Answer builder | deterministic answer lists steps in order and shows date; experimental articles carry the label; no model needed |
| Navigation | only registry ids pass; unknown id dropped; deep-link-like text ignored |
| Diagnostics view | only allow-listed fields; secrets absent when the fixture contains them; this-PC-only |

## 2. Registry consistency (CI guards)

- Desktop: every `SECTIONS` id appears in the registry; every Help screen id resolves to a `SECTIONS` id or a tab id.
- Android: every Help feature id exists in `FeatureRegistry.ALL`; `FeatureIntents.intentFor` returns non-null for each
  navigable target.
- Strings: every error code in the producers has an article.

## 3. Security tests (from `SECURITY_REVIEW.md`)

T1 and T2 fixtures with injection text; T3 refusal list; T5 validator; T7 fuzz; T8 SQL injection corpus; T11 route access
from a paired-phone token; a test that the Help model call, if enabled, is constructed with an empty tool list.

## 4. Retrieval quality

A fixed set of at least 100 questions (English and Tamil, typos, paraphrases) with the expected article id. Pass: correct
article in the top 3 for at least 90 percent of English and 80 percent of Tamil questions, and no wrong top-1 for the
refusal list. Re-run when articles change.

## 5. Offline and resource tests

- Airplane mode, no model installed: Help answers.
- No resident process added (process list before and after).
- Query latency under 50 ms at 500 articles; index build under 5 seconds.
- Android: no overlay permission granted, Help opens; memory delta small; screen rotation preserves state.

## 6. UI and accessibility

Desktop: keyboard-only path, focus returns to the opener, `aria-live` for results, reduced-motion respected. Android: TalkBack
labels, font scale 200 percent, 48 dp targets, dark and light themes.

## 7. Manual

Pick 20 real error situations (server stopped, disk full, offline download, pairing expired, mic blocked, port in use) and confirm
the Help answer matches reality on a clean VM.
