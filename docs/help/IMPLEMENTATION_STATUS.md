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
