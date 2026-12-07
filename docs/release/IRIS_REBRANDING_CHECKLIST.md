# IRIS rebranding checklist (P0 to P6) with owner-approval gates

Base commit `4864226`, 2026-12-07. Statuses updated 2026-12-07 on branch iris-site-docs; other lanes are described by branch, not by outcome. Each phase lists work and its exit tests. **Gates (G1 to G8)** are decisions only the
owner can make; no phase passes a gate by itself, and nothing public happens before its gate is signed.

| Gate | Decision | Needed before |
|---|---|---|
| G1 | Permanent product name (after an attorney search, `docs/branding/NAME_AVAILABILITY.md`) | any user-visible name change shipped (P2 end) |
| G2 | Wake phrase policy (keep Hey Jarvis, or train a new phrase and pass evaluation) | any "Hey <new name>" text |
| G3 | Domains and website host | website text goes live; update source URL changes |
| G4 | Repository rename | rename, and README links. **Done**: the repo is `rashiq-webdev/iris-local`, the old URL redirects |
| G5 | Store listings (Google Play, Microsoft Store) and their titles | any submission |
| G6 | Android application ID and signing key: **default is "no change"** | only if the owner explicitly wants a new app identity (separate project) |
| G7 | Trademark filings and brand mark approval | any filing or use of the mark in public |
| G8 | Publication: first public release, announcement | release |

## P0 audit and plan (done)

- [x] Name research, rebranding inventory, migration design, wake word audit, onboarding audit, Help design, brand docs
- [x] No code, no renames, no public actions
- [ ] Owner reads `docs/branding/P0_REPORT.md` and answers the decision list (G1 name clearance, G2, G3, G5, G7, G8 are still open; the owner chose to proceed with working names)

## P1 foundations (done on branch iris-p1; the owner chose to flip the displayed name in the same step)

- [x] Branding constants per platform (`jarvis_core/branding.py`, `desktop/src/branding.ts`, `desktop/src-tauri/src/branding.rs`, Android `Branding.kt` + `branding.xml`). Two names: assistant "Iris" (everyday) and product "IRIS Local" (formal). Website `brand.json` is P5
- [x] Guard tests: `tests/test_branding_guard.py` (ratchet + identifiers), `desktop/src/branding.test.ts`, Android `BrandingTest`
- [x] Live tool count: 120 (`scripts/count_tools.py`, output in `docs/branding/TOOL_COUNT_2026-12-07.txt`); stale claims 1 to 5 of `docs/help/KNOWLEDGE_BASE.md` section 8 fixed (README, onboarding, setup.ts, wakeword.py, DESIGN_SYSTEM)
- [x] Sandbox confirmation of the WebView data folder path (`docs/branding/SANDBOX_FINDINGS.md`); `productName` and `identifier` kept
- Exit: targeted tests for touched modules green; no diff in shipped behaviour

## P2 identity and visible rename (after G1; in progress, name not legally cleared)

- [x] Prompts, spoken lines, server messages and the call page take the name from the constants (P2a, `tests/test_branding_prompts.py`; ratchet lowered 435 -> 31); the old name stays only in identifiers, paths and the wake phrase
- [ ] Tamil spelling of the name reviewed by a native speaker (`docs/branding/TAMIL_NAME_REVIEW.md`: every string listed, all unreviewed)
- [ ] Notification channel names, display strings outside prompts (model catalog text still says Jarvis)
- [x] Light-theme contrast fixes and accent #22D3EE (branch iris-help-complete, `tests/test_theme_contrast.py`)
- [x] Logo set and wiring into desktop, Android, phone page and website icons (branch iris-logo; Stitch-generated, provenance in `ASSET_PROVENANCE.md`); not yet seen on a device
- [ ] Wake: UI keeps "Hey Jarvis". Branch iris-wake holds training tools and a default-off setting; no "Hey Iris" model has passed evaluation
- [x] M0 backup and the versioned runner (`jarvis_core/migrations.py`, `jarvis-settings migrate`): upgrade-from-old-state, crash-halfway and rollback fixtures in `tests/test_migrations.py`; first migration is the Companion assistant name. Still a VM check: U4, U5, U6 on a real install
- [ ] Migration steps M2, M3, M4 and tests U3 to U10 (`MIGRATION_GUIDE.md`) in a clean VM
- Gates: G1 (open), G7 for the mark (open)
- Exit: upgrade tests pass; owner's installed environment untouched until the owner chooses to upgrade

## P3 onboarding (not started in code)

- [ ] Server-side onboarding state, welcome, intent, labels, download controls, restart button, mic test, first conversation, tour: no branch work yet (design in `docs/onboarding/`)
- [ ] Android: language, feature selection, per-feature permissions, no-PC path, first action: branch iris-onboard-android has no commits yet
- Exit: Vitest, route tests, SetupGuide tests; manual sandbox runs; no repeat onboarding on upgrade

## P4 Help engine (Windows merged on main, unreleased; Android in progress)

- [x] KB loader, search, navigation registry, errors, troubleshooting, diagnostics, 64 articles, `/api/v1/help` routes: on main (`docs/help/IMPLEMENTATION_STATUS.md` still describes the P0 state and is stale)
- [ ] Remaining gaps (Tamil articles, error codes everywhere): iris-help-complete
- [x] Windows Help view and panel (desktop): on main
- [ ] Android sheet without overlay permission: iris-help-android has no commits yet
- Exit: `docs/help/TEST_PLAN.md` unit, security and retrieval tests

## P5 content and website (branch iris-site-docs, 2026-12-07)

- [x] Update checker (Windows and Android) uses `rashiq-webdev/iris-local`, follows the rename redirect to api.github.com only, trusts release links under both names; tests added (Python 14 tests; Android `AndroidUpdatesTest` run with Gradle, 0 failures; the Android redirect test covers the redirect predicate only, not a real request). Already-installed Jarvis builds cannot follow the redirect
- [x] README rewritten for IRIS Local; SUPPORT.md, CODE_OF_CONDUCT.md, docs index (`docs/README.md`), `BRAND_GUIDELINES.md`, release notes draft, upgrade guide and known limitations written
- [x] Website: `website/brand.json` drives names and tagline, accent #22D3EE, Help and upgrade pages, honest download wording (no store listing, unsigned installer); `next build` passes; `check_site_claims.py` passes
- [ ] Website uses the final logo files: waits for iris-logo (the site draws a CSS ring; `brand.json` records the reference)
- [ ] Articles (English, then Tamil), FAQ rebuilt from the KB (waits for the Help knowledge base), screenshots regenerated (screenshots still show the old name)
- [ ] Link check against the live site; website deployment (G3: domain and host decision; not deployed)
- Gates: G3 before the domain, G4 done
- Exit: link check, `scripts/check_site_claims.py`, privacy scan on touched files

## P6 release

- [ ] Store assets and listings (G5), release notes (draft: `RELEASE_NOTES_IRIS.md`), signed installer and APK from the unchanged signing key (G6 default)
- [ ] `scripts/release_privacy_scan.py` and `scripts/check_release_privacy.py` on the artifacts; checksums
- [ ] Publication (G8)
- Exit: `docs/release/RELEASE_CHECKLIST.md` and `RELEASE_CANDIDATE_CHECKLIST.md` complete

## Standing rules

Never touch the owner's installed folder, running server, phone or data folder from automated work; use sandboxes and
worktrees. Never push or publish without a gate. Every compatibility identifier stays unless its row in
`REBRANDING_PLAN.md` section 4 is approved for change.
