# Help AI and Help Center: implementation status

Base commit `4864226`, 2026-12-07.

| Component | Status | Evidence |
|---|---|---|
| Knowledge base format | Designed (`KNOWLEDGE_BASE.md`), not implemented | no `docs/help/kb` articles exist |
| Articles (English) | Not written | source documents exist (FAQ, docs, README), see inventory |
| Articles (Tamil) | Not written | no Tamil user documentation found in the repository (the website has no Tamil pages; Tamil appears only in voice docs and test data) |
| Index and search (FTS5) | Not implemented | `grep -i fts5` over `jarvis_core`, `jarvis_server` returns nothing |
| Windows Help panel | Not implemented | no Help section in `desktop/src/nav.tsx` |
| Android Help sheet | Not implemented | no Help screen in `AppShellActivity.kt` |
| Screen and feature registry | **Exists in part**: Android `FeatureRegistry` (40 features, targets, capability states) and desktop `SECTIONS` (13); no shared export | `FeatureRegistry.kt`, `nav.tsx` |
| Read-only diagnostics | **Exists in part**: `jarvis_core/diagnostics.py` bundle and status routes; no allow-listed Help view | `api_v1.py:70-111` |
| Error codes | Not implemented; messages exist as free text in 156 places in `jarvis_server` | `git grep "status_code=4\|status_code=5"` |
| Permission broker | **Exists and is reused** | `jarvis_core/broker.py` |
| Tests | Not written | see `TEST_PLAN.md` |

No behaviour changed in P0. Planned order: P4 builds the KB tooling and search, P5 writes content, P6 releases.


## Update, branch `iris-help-complete` (2026-12-07)

| Gap from the previous lane | Now |
|---|---|
| Guided tours | Done: 4 tours (Overview, First conversation, Phone pairing, Privacy Mode) as validated KB data; in-app coach marks (`desktop/src/ui/Tour.tsx`), keyboard reachable, Esc pauses, Skip ends, resume from Help; anchors only from a fixed registry |
| Export support report | Done: preview then save to a local file, allow-listed fields and sanitised error codes, never sent |
| Run quick check in the Help panel | Done: explicit click, preview first, then the checks run on the previewed values |
| Inner-tab navigation | Done for AI Hub, Settings and My devices via a `requestedTab` prop that only accepts the view's own tab ids |
| Tamil UI strings | Drafted, **not reviewed**: `docs/help/TAMIL_GLOSSARY.md`, visible notice in Tamil mode, flags stay false |
| Light-theme contrast | Fixed and tested (`tests/test_theme_contrast.py`); accent `#22D3EE` as fill with dark ink |

Limits: the support report's error codes come only from failed model downloads (the app keeps no wider error log); the tours
cover desktop screens only; tour anchors that are not on screen (for example the Privacy Mode switch on a PC where it is
unsupported) show the step without a highlight.
