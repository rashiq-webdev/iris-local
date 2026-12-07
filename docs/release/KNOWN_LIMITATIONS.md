# Known limitations (IRIS Local, formerly Jarvis)

State of 2026-12-07. Nothing is published. This list is the honest short version; the long one with test evidence is
`RELEASE_NOTES_2.0.0-beta.1.md` ("Known issues and limits") and `docs/product/IMPLEMENTATION_STATUS.md`.

## Name and brand

- "IRIS Local" and "Iris" are working names and have **not been legally cleared** (`docs/branding/NAME_AVAILABILITY.md`).
  No trademark claim is made anywhere.
- **"Hey Iris" does not exist.** Only the phrase the models were trained on, "Hey Jarvis", works. A "Hey Iris" model is
  being explored on branch iris-wake (training tools only; no model has passed evaluation, and the setting stays off).
- The rename is partial. Prompts and spoken text, onboarding and Help are being migrated on branches (see below), so
  some screens, spoken replies and the installer file name (`Jarvis_2.0.0_x64-setup.exe`) may still say Jarvis.
- The website domain (`jarvis-local-ai.duckdns.org`) and host are unchanged until the owner decides (gate G3).

## Distribution

- No public release, no store listing (Microsoft Store, Google Play) and no automatic updates.
- The Windows installer is **not code-signed**; SmartScreen will likely warn. Check the SHA-256 listed with the release.
- Update checks look at `rashiq-webdev/iris-local` and follow GitHub's redirect from the old `jarvis` name; they run only
  when you press **Check for updates** and never install anything. **Builds installed before this change cannot follow the
  redirect** and report "Couldn't reach GitHub"; those users check the Releases page by hand. Only the redirect rule
  is unit tested on Android (not a real request); the Python fetch is tested against a fake API.

## Platforms and hardware

- Verified on one Windows 11 PC (8 GB RTX 4070 laptop) and one Android 16 phone. Windows 10, other GPUs, CPU-only PCs,
  other phones and clean-machine installs are untested. English speech is verified; Tamil speech is not.
- Privacy Mode needs a virtual display driver you install yourself; multi-monitor setups are not verified.
- Remote desktop reaches about 30 fps on the tested phone; 60 fps is not claimed.

## Experimental features

Community models and the AI Security Lab, free AI provider keys (only Gemini checked on a phone), WireGuard as the private
connection, the deep brain (Colibri), clipboard and calls, developer tools and trackpad mode are experimental.
Keyboard and mouse sharing and extended display are listed as planned on the website.

## State of the Iris work (checked against main, 2026-12-07)

| Work | State |
|---|---|
| Display-name constants on every platform (P1) | on main |
| Windows Help Center: engine, `/api/v1/help` routes, 64 articles, desktop Help view and panel | on main, unreleased |
| Android Help | not on main; branch iris-help-android has no commits yet |
| New Windows first-run setup | not started in code (no branch); design in `docs/onboarding/` |
| New Android first-run setup | not started in code (branch iris-onboard-android has no commits) |
| Prompts and spoken text moved to Iris | not started in code (branch iris-prompts-migrate has no commits) |
| Wake phrase work | branch iris-wake: training tools and a default-off setting; no model has passed evaluation |
| Logo, favicon, PWA icons | draft artwork in `brand/iris` on main; final set and wiring in progress (iris-logo) |
