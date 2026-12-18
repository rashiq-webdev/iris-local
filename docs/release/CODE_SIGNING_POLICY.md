# Code signing policy (text to publish)

> **Note (2026-12-17):** the GitHub Actions workflows were removed. AppVeyor (`appveyor.yml`) is the only CI. Wherever this document says the release is built by `release-windows.yml`, that workflow no longer exists: a signed release build has to be re-created on AppVeyor before any release.

Status: DRAFT, not yet published anywhere. The wording below follows https://signpath.org/terms.html (fetched
2026-12-07). Publish it on **both** the README (a "Code signing policy" heading) and the website download page
(a "Code signing policy" heading or link). SignPath requires the term "Code signing policy" on the home page and the
download page. This lane did not edit README or website; the owner (or the README/website lane) pastes it in.

---

## Code signing policy

Free code signing provided by [SignPath.io](https://about.signpath.io/), certificate by
[SignPath Foundation](https://signpath.org/).

This applies to the IRIS Local Windows installer (`*-setup.exe`) built from this repository by the GitHub Actions
workflow `.github/workflows/release-windows.yml` on GitHub-hosted runners. The Android app is signed separately with
the project's own Android release key and is not covered by the SignPath certificate.

### Team roles

| Role | What they do | Member |
|---|---|---|
| Authors (committers) | Change the code | [OWNER NAME] ([OWNER GITHUB ACCOUNT]) |
| Reviewers | Review changes that come from anyone who is not a committer | [OWNER NAME] |
| Approvers | Approve every signing request before a release is signed | [OWNER NAME] |

Owner to fill in the placeholders (names as they should appear publicly) before publishing. At the moment the
project has one maintainer, so all three roles are held by one person; that is allowed to be stated honestly, and
SignPath decides whether it accepts that. Contributions from other people are reviewed by the maintainer before merging.

### Privacy policy

This program will not transfer any information to other networked systems unless specifically requested by the
user or the person installing or operating it.

In IRIS Local's case (see `PRIVACY.md` in the repository): there is no account, no project server and no telemetry.
Data stays on your own devices. Only features you use or switch on contact other services: an optional cloud AI
(Groq or Anthropic) when you turn it on, web search and page reading when you ask, optional Gemini voice, the
Claude status card, browser push notifications if you enable them, your own Tailscale or Wi-Fi network between your
devices, the update check (a request to GitHub Releases when you press "Check for updates"), and model and engine
downloads (Hugging Face, Ollama, GitHub) when you install one. Those third-party services have their own privacy
policies.

### Third-party components

The installer contains no GPL code and no model weights. Some optional pieces the setup downloads on your own PC
(for example the English voice packages phonemizer and espeak-ng, GPL-3.0) are obtained from their own sources and
are not part of the signed installer. See `docs/release/LICENSES_AND_NOTICES.md`.

---

## Notes for the owner (not for publication)

- The sentence "Free code signing provided by SignPath.io, certificate by SignPath Foundation" must appear exactly.
- The privacy sentence may be replaced by a link to a privacy policy. IRIS Local does contact some services on user
  request, so the statement above keeps "unless specifically requested" and the real list. Check that the update check
  and the optional cloud features really are only user-triggered before publishing (verified only against
  `PRIVACY.md`, not by network capture).
- SignPath's terms say the signing team must be listed with roles and members. Use the same names here and in the
  SignPath project.
- The installer must offer uninstallation (the NSIS installer does; unverified on a clean VM) and must not change
  system settings without warning (it installs per user, `installMode: currentUser`).
