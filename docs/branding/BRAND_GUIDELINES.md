# IRIS brand guidelines (working names, not legally cleared)

Short rules for anyone writing text or building screens. The deeper documents are `BRAND_IDENTITY.md` (principles and
voice), `DESIGN_SYSTEM.md` (tokens and contrast) and `ASSET_LOG.md` (artwork and provenance).

## Names

| Name | Use for |
|---|---|
| **Iris** | The assistant people talk to: window titles, headers, notifications, onboarding, help, spoken text |
| **IRIS Local** | The formal product name: About, installer text, repository and website titles |
| Iris Desktop, Iris Mobile for Android, Iris Live, Iris Setup, Iris Help | Parts of the product |
| Jarvis | The previous name. Never used as the display name in new text, but kept in internal identifiers |

Constants live in `jarvis_core/branding.py`, `desktop/src/branding.ts`, `desktop/src-tauri/src/branding.rs`, Android
`Branding.kt` and `website/brand.json`. Change a name there, not in running text.

**Never rename** the identifiers in `COMPAT` (`jarvis_core/branding.py`): data folder `OpenJarvisLocal`, Android
application ID `com.jarvis.local`, Tauri identifier, credential prefix, scheduled task `Jarvis-Server`, the
`jarvis-connect` link scheme and the `JARVIS_*` environment variables.

## Taglines

- Primary: **Your devices. Your intelligence. Your control.**
- Secondary: **Personal intelligence, beautifully connected.**

## Claims we do not make

- No trademark or legal-clearance claim for "IRIS" or "Iris" (`NAME_AVAILABILITY.md`). Do not use the (R), TM or "registered".
- "Hey Iris" is the only wake phrase (owner decision 2026-12-08), but make no claim beyond the measured numbers in `HEY_IRIS_STATUS.md`:
  18 of 20 in a normal room, 8 of 20 with TV or music, false-trigger rate not known. Not "supported", not "reliable".
- No store listing (Microsoft Store, Google Play) and no code-signed Windows installer.
- No feature marked as working unless `scripts/check_site_claims.py` and `docs/product/IMPLEMENTATION_STATUS.md` agree.
  Experimental features are labelled experimental. The tool count is 120 (`scripts/count_tools.py`).

## Colour and type

Obsidian Cyan: primary accent **#22D3EE**, obsidian surfaces `#080F1D` and `#142133` (dark). On light backgrounds use
the darkened accent `#0E7490` to keep 3:1 contrast against white (`ASSET_LOG.md`). One accent colour; no idle animation, except the Companion eye's blink (owner request 2026-12-08, `COMPANION_EYE.md`).
Type: Inter where bundled, Segoe UI Variable as the system fallback.

## Voice

Direct, warm, plain. Say what happened and what to do next. No exclamation marks in errors, no blame, no claims that the
assistant has feelings. English first, Tamil reviewed by a native speaker before it ships.

## Artwork

Original artwork is in `brand/iris/` (logo, favicon, PWA, Android, installer, help). Each file's provenance is in
`ASSET_LOG.md`. The logo set is being finalised on branch iris-logo; the website still draws a CSS ring and will switch
to the final files when they are merged (`website/brand.json`, `logo.mark`). Do not use third-party marks.
