# Upgrading from Jarvis to IRIS Local

Jarvis 2.0.0 became IRIS Local (the assistant is called Iris). This is a rename of what people see and read; the design
(`docs/branding/MIGRATION_GUIDE.md`) keeps every identifier that holds data, keys or pairings. **No Iris release exists
yet**, so this guide describes what the upgrade is designed to do, not something you can run today.

## What stays the same

- The data folder `%LOCALAPPDATA%\OpenJarvisLocal`, your settings, memories, reminders and audit log.
- Stored API keys (Windows Credential Manager entries under `local-jarvis/`).
- Paired phones and their keys. The Android application ID stays `com.jarvis.local`, so the app updates in place.
- The `Jarvis-Server` scheduled task and the `jarvis-connect` pairing link.
- The wake phrase **Hey Jarvis** (there is no "Hey Iris").

## What changes

- Window titles, headers, notifications, onboarding, Help and (in progress) prompts and spoken text say Iris.
- The formal name IRIS Local appears in About, the installer text, the repository and the website.
- The GitHub repository is `rashiq-webdev/iris-local`. The old `rashiq-webdev/jarvis` address redirects in a browser. Builds
  that include the new update checker follow the redirect and trust release links under both names. **Already-installed
  Jarvis 2.0.0 builds do not**: their check treats the redirect as a failure ("Couldn't reach GitHub"), so those users
  must look at the Releases page by hand.
- The accent colour is cyan `#22D3EE` and the logo is new (in progress).

## Before you upgrade

1. Optional: copy `%LOCALAPPDATA%\OpenJarvisLocal` somewhere safe.
2. Quit Jarvis Desktop. Install the new build over the old one (per-user installer, no administrator access needed).
3. Open the app. Paired phones should still be paired; if not, pair again under **My devices > Pair**.

## If something goes wrong

Restore the folder you copied, reinstall the previous build you installed from (no release has been published yet, so keep the old installer if you built one) and report the problem in an issue
(without keys or pairing codes). The upgrade tests U1 to U10 listed in `docs/branding/MIGRATION_GUIDE.md` section 7 have
**not** all been run on a clean machine.
