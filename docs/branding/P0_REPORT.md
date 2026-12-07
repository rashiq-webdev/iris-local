# P0 report: IRIS program audit and plan

Base commit `4864226` (branch `iris-p0`), 2026-12-07. Documents only; no code, renames, pushes or public actions.

## 1. Findings

**Name.** Bare IRIS is crowded. A direct competitor, IRIS X AI, is an India-based Windows and Android voice assistant
with local mode and a "hey iris" wake phrase, announcing a December 2026 release. Iris AI (iOS and Android assistant),
Iris Desktop AI (Microsoft Store) and others use the name. Every short IRIS domain checked is registered; `irislocal`
`.app`, `.ai` and `.in` showed no record. Official trademark databases (USPTO, WIPO, IP India) could not be queried, so
trademark risk is **unknown, treated as high**. Not legal clearance (`NAME_AVAILABILITY.md`).

**Rename inventory.** 6,430 line hits in 853 files; 4,025 outside tests and docs; 550 distinct identifier tokens; 359
file names. 25 compatibility rows must stay (Python modules, Rust crates, `com.jarvis.local`, signing key, Tauri
identifier, credential prefix, data folder, task names, deep link, wire headers, Keystore aliases). Display and prompt
strings centralise into one constant per platform (`REBRANDING_PLAN.md`).

**Biggest rename trap.** Desktop onboarding flags live in WebView `localStorage`, whose location follows the Tauri
identifier; changing it would re-show onboarding to every user. Verified in Tauri's NSIS template: changing `productName` changes the uninstall key, install folder and shortcuts, so it would
install a second copy; keep it. The identifier-to-WebView-data-folder link is documented by Tauri; confirm the exact path in a sandbox.

**Wake word.** Only "Hey Jarvis" works. No "Hey Iris" model exists. The phone uses LiveKit's Apache-2.0 model in public
builds; openWakeWord's models are CC BY-NC-SA and only in the owner's debug builds, which is also the only place the
personal-training path runs. The PC wake word is transcript-based. `wakeword.py:3` wrongly says the pre-trained model is
Apache-2.0. Evaluation protocol with thresholds is in `WAKE_WORD_TEST_REPORT.md`.

**Onboarding.** Windows: of 10 steps, 0 fully exist, 7 partial, 3 missing (intent, first conversation, ready/tour); the welcome is
only a status checklist; no pause/resume, no mic test, a terminal command shown on failure. Android: of 11 steps, 2 exist
(welcome, floating companion), 5 partial, 4 missing (language, desired features, first action, tour); no no-PC path.
State is client-side only. A separate Easy/Standard/Advanced level is proposed, distinct from the permission mode.

**Help.** Nothing exists except pieces to reuse: Android `FeatureRegistry` (40 features), desktop nav (13 sections, plus
5 Settings, 6 AI Hub and 3 Devices tabs), a redacted diagnostics bundle, the permission broker, 135 routes, 156 error
return sites with no codes (the paused message alone appears 21 times). No SQLite FTS5 use yet.

**Contradictions found** (`docs/help/KNOWLEDGE_BASE.md` section 8): README and onboarding point to a "Models" section that
is AI Hub > Brains; `setup.ts:37` says the user installs Python, the installer does it; `wakeword.py:3` licence claim;
"81 tools" unverified; `docs/product/DESIGN_SYSTEM.md` default theme and font are wrong; four light-theme
tokens fail WCAG AA small text.

## 2. Risks

| Risk | Level | Note |
|---|---|---|
| Name collision, legal or confusion | High | Owner decision; attorney search |
| Identifier changed by accident | High impact, low likelihood | Guard tests |
| Installer duplicates install if `productName` is changed | Medium | Keep `productName` (verified from the NSIS template) |
| Tamil text errors | Medium | Native review |
| Wake-word over-claim | Medium | Wording rule |
| Onboarding repeats for existing users | Medium | Server-side flag plus evidence rule |
| Help giving wrong or unsafe advice | Medium | Allow-lists, no tools, tests |

## 3. Decisions needed from the owner

1. Is the name IRIS, IRIS Local, or another name, after seeing the IRIS X AI collision? "Iris AI" and "IRIS X AI" are rejected outright (exact names of live products). Commission an attorney search in the markets you will sell in (the competitor trades in India), classes 9, 38, 42.
2. Wake phrase: keep Hey Jarvis for now, or fund a new model (and a different phrase if "hey iris" is avoided)?
3. Primary colour: keep `#38BDF8` or move to `#22D3EE`?
4. Domains and website host; repository rename timing.
5. Store listing names; whether to keep the Android application ID and signing key (recommended: yes, no change).
6. Easy/Standard/Advanced naming (it must not clash with Safe/Assistant/Advanced permission modes).
7. Tamil reviewers and the priority list of Tamil articles.
8. Whether Help may rewrite answers with the local model in v1 (recommended: no).
9. Whether to approve a sandboxed installer upgrade test and a live tool-count dump in P1.

## 4. Work packages P1 to P6 (dependency order)

| # | Package | Risk | Tests |
|---|---|---|---|
| P1a | Branding constants, current name, all platforms | Low | Guard tests, touched view tests, `SetupGuideTest` |
| P1b | Fix stale claims (README, `setup.ts`, `wakeword.py` docstring, design doc); live tool count | Low | Doc checks, `scripts/check_site_claims.py` |
| P1c | Sandbox confirmation of the WebView data path and installer upgrade behaviour | Low (read-only research) | Script output recorded |
| P2a | Prompts and spoken text via constant, Tamil spelling | Medium | Prompt tests, TTS check |
| P2b | Backup step M0 and wake-phrase setting M2 | Medium | Settings tests, U3-U6 |
| P2c | Display rename, light-theme contrast fixes, assets with provenance (after G1) | Medium | U7-U10, contrast test |
| P3a | Server-side onboarding state (M1) and Windows onboarding steps | Medium | Vitest, route tests, U1-U2, sandbox |
| P3b | Android onboarding, no-PC path | Medium | JVM, emulator |
| P4a | KB compiler, validator, FTS5 index, registry export | Low | KB unit tests |
| P4b | Help panels, diagnostics view, error codes | Medium | Security and retrieval tests |
| P5 | Articles, website, README, screenshots, repository rename (gates) | Low | Link and claim checks, privacy scan |
| P6 | Store assets, release candidate, publication (gates) | High | Release checklists, scans |
Wake model work (new phrase) is an independent track with its own gate G2.

## 5. Not done in P0

No test suite run, no code touched, nothing pushed. The owner's installed folder, server, devices and data folder were
read only (the live folder's git status was read once); no private-list values were read.
