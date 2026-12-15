# Known limitations (IRIS Local, formerly Jarvis)

State of 2026-12-15. Beta 1 is published as a GitHub pre-release (`v2.0.0-beta.1`); Beta 2 is not released yet. This list is the honest short version; the long one with test evidence is
`RELEASE_NOTES_2.0.0-beta.1.md` ("Known issues and limits") and `docs/product/IMPLEMENTATION_STATUS.md`.

## Name and brand

- "IRIS Local" and "Iris" are working names and have **not been legally cleared** (`docs/branding/NAME_AVAILABILITY.md`).
  No trademark claim is made anywhere.
- **Hey Iris is the only wake phrase.** "Hey Jarvis" no longer wakes anything. The "Hey Iris" wake model is built from the owner's own voice and is not part of public downloads, so a build without it has no phone wake word and you tap Talk instead. It was measured on one phone with one speaker only; a real-room test with other voices is still open.
- The rename is mostly done. Some internal names are unchanged on purpose so installed copies and paired phones keep working: the data folder `OpenJarvisLocal`, the Android application ID `com.jarvis.local`, and a few internal file and setting names. The Beta 1 installer as published is named `Jarvis_2.0.0_x64-setup.exe`; Beta 2 builds are named `Iris_2.0.0_x64-setup.exe`.
- The website domain (`jarvis-local-ai.duckdns.org`) and host are unchanged until the owner decides (gate G3).

## Distribution

- Only the Beta 1 pre-release is published; there is no store listing (Microsoft Store, Google Play) and no automatic updates. Linux is source-only (see `docs/linux/LINUX_SUPPORT.md`).
- The Windows installer is **not code-signed**; SmartScreen will likely warn. Check the SHA-256 listed with the release.
- Update checks look at `rashiq-webdev/iris-local` and follow GitHub's redirect from the old `jarvis` name; they run only
  when you press **Check for updates** and never install anything. **Builds installed before this change cannot follow the
  redirect** and report "Couldn't reach GitHub"; those users check the Releases page by hand. Only the redirect rule
  is unit tested on Android (not a real request); the Python fetch is tested against a fake API.

## Platforms and hardware

- Verified on one Windows 11 PC (8 GB RTX 4070 laptop) and one Android 16 phone. Windows 10, other GPUs, CPU-only PCs,
  other phones are untested. English speech is verified; Tamil speech is not.
- Clean-machine installs: the installer, set-up script, update, Ollama install, model download and a first answer were run on a hosted
  Windows Server 2019 VM (2 vCPUs, 5.9 GB RAM, no GPU) on 2026-12-12 and pass for the Beta 2 candidate (`docs/testing/WINDOWS_SANDBOX_REPORT.md`).
  That is not a real PC: the on-screen wizard, the offline Help Center display, a GPU and a microphone were not tested on a clean machine.
- **CPU-only PCs are slow.** On that VM the first answer from the recommended small model (qwen3.5:4b) took about 5.6 minutes (cold start),
  and installing Ollama plus the model took about 7 minutes with a fast link. Expect a long wait the first time on a PC without a graphics card.
- Beta 1 as published has four install defects (model catalogs missing from the installer, so no model can be downloaded; uninstall leaves the
  start-up task; slow Ollama download; unreliable server update). They are fixed in Beta 2 code, not in the published Beta 1 installer.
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
