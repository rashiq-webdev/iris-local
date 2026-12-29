# IRIS Local release notes (DRAFT, NOT PUBLISHED)

Draft for the first release under the new name. Nothing in this file is shipped until the owner publishes a release
(gate G8), and a version number has not been chosen (`VERSION` is 2.0.0). The feature facts come from
`RELEASE_NOTES_2.0.0-beta.1.md`, `docs/product/IMPLEMENTATION_STATUS.md` and `website/app/features.ts`; verify them again
before publishing.

## Headline

Jarvis is now **IRIS Local**. You talk to **Iris**. The assistant, its 120 tools and its permission broker are the same
local-first software; the name, the look and the first-run experience are what change.

## Naming notes

- "IRIS Local" and "Iris" are working names, **not legally cleared**. No trademark is claimed.
- The wake phrase is **Hey Iris** (experimental; public phone builds have no wake model). "Hey Jarvis" no longer works.
- Internal names are unchanged: data folder `OpenJarvisLocal`, Android application ID and link scheme.
  See `UPGRADE_FROM_JARVIS.md`.
- The repository is `github.com/rashiq-webdev/iris-local` (the old URL redirects).

## Included only if merged before release (check each against main)

- [ ] New first-run setup on Windows (iris-onboard-win) and Android (iris-onboard-android)
- [x] Windows Help Center (engine, API, 64 articles, desktop UI) is on main; [ ] Android Help (iris-help-android) is not
- [ ] Prompts and spoken text say Iris (iris-prompts-migrate)
- [ ] New logo, favicon and icons: draft artwork is in `brand/iris` on main; wiring into the apps and site is not done
- [ ] A "Hey Iris" wake model in public phone builds: **not planned for this release**

## Works today, experimental, not included

Unchanged from `RELEASE_NOTES_2.0.0-beta.1.md`: copy that list here when the release is cut, and keep every
experimental label. Not included: code-signed Windows installer, store listings, automatic updates, extended display.

## Updates

Update checks use `rashiq-webdev/iris-local` and follow GitHub's redirect from the old repository name. They run only
when you press **Check for updates**. Builds installed before this change do not follow the redirect and show an error; say so in the final notes.

## Known limitations

See `KNOWN_LIMITATIONS.md`.
