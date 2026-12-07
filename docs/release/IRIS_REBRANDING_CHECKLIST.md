# IRIS rebranding checklist (P0 to P6) with owner-approval gates

Base commit `4864226`, 2026-12-07. Each phase lists work and its exit tests. **Gates (G1 to G8)** are decisions only the
owner can make; no phase passes a gate by itself, and nothing public happens before its gate is signed.

| Gate | Decision | Needed before |
|---|---|---|
| G1 | Permanent product name (after an attorney search, `docs/branding/NAME_AVAILABILITY.md`) | any user-visible name change shipped (P2 end) |
| G2 | Wake phrase policy (keep Hey Jarvis, or train a new phrase and pass evaluation) | any "Hey <new name>" text |
| G3 | Domains and website host | website text goes live; update source URL changes |
| G4 | Repository rename | rename, and README links |
| G5 | Store listings (Google Play, Microsoft Store) and their titles | any submission |
| G6 | Android application ID and signing key: **default is "no change"** | only if the owner explicitly wants a new app identity (separate project) |
| G7 | Trademark filings and brand mark approval | any filing or use of the mark in public |
| G8 | Publication: first public release, announcement | release |

## P0 audit and plan (this work)

- [x] Name research, rebranding inventory, migration design, wake word audit, onboarding audit, Help design, brand docs
- [x] No code, no renames, no public actions
- [ ] Owner reads `docs/branding/P0_REPORT.md` and answers the decision list

## P1 foundations (done on branch iris-p1; the owner chose to flip the displayed name in the same step)

- [x] Branding constants per platform (`jarvis_core/branding.py`, `desktop/src/branding.ts`, `desktop/src-tauri/src/branding.rs`, Android `Branding.kt` + `branding.xml`). Two names: assistant "Iris" (everyday) and product "IRIS Local" (formal). Website `brand.json` is P5
- [x] Guard tests: `tests/test_branding_guard.py` (ratchet + identifiers), `desktop/src/branding.test.ts`, Android `BrandingTest`
- [x] Live tool count: 120 (`scripts/count_tools.py`, output in `docs/branding/TOOL_COUNT_2026-12-07.txt`); stale claims 1 to 5 of `docs/help/KNOWLEDGE_BASE.md` section 8 fixed (README, onboarding, setup.ts, wakeword.py, DESIGN_SYSTEM)
- [x] Sandbox confirmation of the WebView data folder path (`docs/branding/SANDBOX_FINDINGS.md`); `productName` and `identifier` kept
- Exit: targeted tests for touched modules green; no diff in shipped behaviour

## P2 identity and visible rename (after G1)

- [ ] Display strings, prompts, Tamil spelling (reviewed), notification channel names
- [ ] Palette tokens and light-theme contrast fixes (`DESIGN_SYSTEM.md`); original assets with provenance register
- [ ] Wake: UI keeps "Hey Jarvis" unless G2 allows more
- [ ] Migration steps M0, M2, M3, M4 and tests U3 to U10 (`MIGRATION_GUIDE.md`) in a clean VM (M1, onboarding state, ships in P3 with U1 and U2)
- Gates: G1, G7 for the mark
- Exit: upgrade tests pass; owner's installed environment untouched until the owner chooses to upgrade

## P3 onboarding

- [ ] Server-side onboarding state, welcome, intent, labels, download controls, restart button, mic test, first conversation, tour
- [ ] Android: language, feature selection, per-feature permissions, no-PC path, first action
- Exit: Vitest, route tests, SetupGuide tests; manual sandbox runs; no repeat onboarding on upgrade

## P4 Help engine

- [ ] KB compiler and validator, FTS5 index, registry export, diagnostics view, error codes
- [ ] Windows panel, Android sheet (no overlay permission)
- Exit: `docs/help/TEST_PLAN.md` unit, security and retrieval tests

## P5 content and website

- [ ] Articles (English, then Tamil), FAQ rebuilt from the KB, README and docs rename, screenshots regenerated
- Gates: G3 before the domain, G4 before README repository links
- Exit: link check, `scripts/check_site_claims.py`, privacy scan on touched files

## P6 release

- [ ] Store assets and listings (G5), release notes, signed installer and APK from the unchanged signing key (G6 default)
- [ ] `scripts/release_privacy_scan.py` and `scripts/check_release_privacy.py` on the artifacts; checksums
- [ ] Publication (G8)
- Exit: `docs/release/RELEASE_CHECKLIST.md` and `RELEASE_CANDIDATE_CHECKLIST.md` complete

## Standing rules

Never touch the owner's installed folder, running server, phone or data folder from automated work; use sandboxes and
worktrees. Never push or publish without a gate. Every compatibility identifier stays unless its row in
`REBRANDING_PLAN.md` section 4 is approved for change.
