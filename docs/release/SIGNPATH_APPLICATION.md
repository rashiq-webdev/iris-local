# SignPath Foundation application: IRIS Local (DRAFT, NOT SUBMITTED)

> **Note (2026-12-17):** the GitHub Actions workflows were removed. AppVeyor (`appveyor.yml`) is the only CI. The release workflow `release-windows.yml` and the tests workflow named below were removed; the claims about them describe the old plan, not the current repository.

Prepared 2026-12-07. Nothing has been submitted. Every line marked **[UNVERIFIED]** is a claim this lane could not
check; **[OWNER]** is something only the owner can supply or confirm. Fields below match what SignPath asks for on
https://signpath.org/apply (the form itself was not opened; field names are therefore approximate).

## 1. SignPath's current conditions (https://signpath.org/terms.html, read 2026-12-07) and our status

Page note: "The code of conduct is still in a draft version." SignPath may later offer hosted code signing policy
pages and may later require signed-only contents or SBOM files. Some build constraints are "not yet automatically enforced".

| Requirement (SignPath wording, shortened) | Status |
|---|---|
| "must not contain malware or potentially unwanted programs" | Meets, to our knowledge. No installer scan by an AV vendor has been done **[UNVERIFIED]**; run VirusTotal on the signed build before publishing. |
| "must use an OSI-approved Open Source license", no commercial dual-licensing | Meets: Apache-2.0 (`LICENSE`, GitHub reports `Apache-2.0`). |
| "may not contain any proprietary, non open-source component" (system libraries allowed) | Installer: meets as far as audited (see section 8); not a legal review. The artwork/icons have no recorded origin (open item) **[OWNER]**. |
| "must be actively maintained" | Repo last pushed 2026-12-07; created 2026-11-29 (GitHub API). Young project. |
| "must already be released in the form that should be signed" | **NOT MET YET.** GitHub shows 0 releases; the README says no public release exists. SignPath may want the first (unsigned) beta published first, or may accept the application as is: ask. |
| "must be described on its download page or in the app store entry" | **NOT MET YET.** Download page/website not final; see section 3. |
| Own project only; own binaries only (built from own source) | Meets: one repository, built by `.github/workflows/release-windows.yml`. Third-party binaries are not repackaged in the installer (the Python runtime and packages are downloaded by the setup on the user's PC). |
| No hacking tools (no features that find or exploit vulnerabilities / bypass security) | Meets, to our knowledge: it is an assistant that controls the user's own PC with permission prompts. It has an "AI Security Lab" that tests AI models, not systems **[OWNER: confirm this reads as acceptable]**. |
| Must not compromise privacy/security; data sent to unspecified systems needs a privacy policy shown at install and an off switch | Meets in design (`PRIVACY.md`: no telemetry, user-triggered network features). Privacy text is NOT yet shown during installation **[gap]**; the cloud brain is off by default. |
| No modifying system configuration without warnings | Per-user install (`installMode: currentUser`), autostart through a plugin; whether autostart is announced during setup is **[UNVERIFIED]**. |
| Software with installation also provides uninstallation | NSIS installer provides an uninstaller; `scripts/uninstall.ps1` also exists. Not tested on a clean VM **[UNVERIFIED]**. |
| MFA for all members on SignPath and the source repository | **[OWNER]** enable and confirm (checklist, section 6). |
| Roles: authors, reviewers, approvers | Section 5. One maintainer holds all roles. |
| Home and download pages use the term "Code signing policy" and the exact line "Free code signing provided by SignPath.io, certificate by SignPath Foundation", list team roles, include the privacy statement or link | Text ready in `CODE_SIGNING_POLICY.md`; NOT yet published **[gap]**. |
| Metadata attributes enforced; "All product name attributes must match the project name"; version identical across builds | **GAP:** `tauri.conf.json` has `productName` "Jarvis" (frozen on purpose as an internal identifier by the branding guard) while the project is called IRIS Local. The installer is `Jarvis_2.0.0_x64-setup.exe`. Either name the SignPath project to match what the installer says, or change productName (a branding-lane decision with update and data-folder consequences). Our artifact configuration enforces the match, so a mismatch is rejected. |
| "Binaries must be built from source in a verifiable way"; manual approval for every release | Workflow builds on GitHub-hosted runners and uploads with upload-artifact; signing needs your approval in SignPath. |
| Executables need "a certain verifiable reputation" | Weak today, see section 7. |
| Don't work around technical constraints; help investigate violations; acceptance at SignPath's discretion, no right to a certificate | Acknowledged. |

GitHub trusted-build-system conditions (https://docs.signpath.io/trusted-build-systems/github): artifact must be
stored as a GitHub workflow artifact (upload-artifact v4+); "for OSS projects, all jobs must have run on
GitHub-hosted agents" (the workflow uses `windows-latest`). Action: `SignPath/github-action-submit-signing-request@v3`,
required inputs `api-token`, `organization-id`, `project-slug`, `signing-policy-slug`, `github-artifact-id`.

## 2. Project name

IRIS Local. **The name is not legally cleared** (`docs/branding/NAME_AVAILABILITY.md`, `jarvis_core/branding.py`), and
the repository was renamed from `jarvis` to `iris-local`; old names (Jarvis, `local.jarvis.desktop`, the data folder
`OpenJarvisLocal`) remain as internal identifiers. If the name changes, the SignPath project and the installer product
name must change together.

## 3. URLs

- Repository: https://github.com/rashiq-webdev/iris-local (public, Apache-2.0)
- Homepage / download page: candidate https://openiris.duckdns.org **[OWNER: this is the free beta address; confirm,
  and confirm it will carry the download page and the Code signing policy section]**. Other addresses found in the
  repository and not matching it: GitHub homepage field `https://jarvis-sable-eight-33.vercel.app`; README
  `https://jarvis-local-ai.duckdns.org`. Make them agree before applying.
- Releases: https://github.com/rashiq-webdev/iris-local/releases (empty today).

## 4. Short description (paste)

IRIS Local is an open-source personal assistant for Windows with an Android companion app. It runs local AI models
on your own PC (through Ollama), asks permission before consequential actions, and keeps your data on your devices:
no account, no project server, no telemetry. Optional cloud AI services are off until you turn them on. The Windows
app installs per user without administrator rights. Licence: Apache-2.0.

How releases are built: a version tag or a manual run starts `.github/workflows/release-windows.yml` on a
GitHub-hosted Windows runner. It builds the native video worker (Rust), stages the server files, builds the web
layer with Vite and the NSIS installer with Tauri, scans the result for secrets, uploads it as a workflow artifact,
and submits it to SignPath. After signing, the workflow verifies the Authenticode signature and creates a draft
GitHub release; a person publishes it. Signing needs the approver's manual approval. **The workflow has not run on
GitHub yet [UNVERIFIED].**

## 5. Team roles (placeholders; do not invent)

| Role | Member |
|---|---|
| Authors | [OWNER NAME], GitHub [OWNER GITHUB ACCOUNT] |
| Reviewers | [OWNER NAME] (single maintainer; outside contributions are reviewed before merge) |
| Approvers | [OWNER NAME] |
| Contact e-mail for the application | [OWNER EMAIL] |

## 6. MFA confirmation checklist (owner ticks; all unverified until then)

- [ ] GitHub account for [OWNER GITHUB ACCOUNT] has MFA (authenticator or security key) **[OWNER]**
- [ ] No other account has write access to the repository (check Settings > Collaborators) **[OWNER]**
- [ ] SignPath account for the approver has MFA **[OWNER]** (after approval)
- [ ] Main branch protection: no force-push; optional require-PR **[OWNER]**

## 7. Reputation evidence (what really exists; GitHub API 2026-12-07)

- Public repository, created 2026-11-29, at least 30 commits in the public history (first API page; the public history is a fresh export;
  the older private history is not public), 1 contributor, 0 stars, 0 forks, 0 releases.
- Written documentation in the repo: README, `PRIVACY.md`, `SECURITY.md`, `CAPABILITIES.md`, `ARCHITECTURE.md`,
  `THIRD_PARTY_NOTICES.md`, release notes `docs/release/RELEASE_NOTES_2.0.0-beta.1.md`, licence audit, test report.
- Automated tests run on every push (`.github/workflows/tests.yml`; whether it is green on GitHub is **[UNVERIFIED]**).
- No download counts, users, press, or third-party reviews exist. None are claimed. SignPath states executables need a
  "certain verifiable reputation"; this application is weak on that point and should say so rather than pad it.

## 8. Third-party and GPL-related components (honest list)

From `docs/release/LICENSE_AUDIT.md` and `LICENSES_AND_NOTICES.md` (generated from declared metadata; no lawyer
reviewed it):

- In the installer: Rust crates (about 500; MIT/Apache-2.0/BSD/Zlib/Unicode, plus a few MPL-2.0 such as cssparser and
  selectors, unmodified), the npm production bundle, vendored three.js (MIT), livekit-client (Apache-2.0), Inter (OFL-1.1),
  the Jarvis server source. No Python packages and no model weights. No GPL in the installer.
- Downloaded by the setup on the user's PC from their own sources (not in the installer): Python 3.11.9 (nuget.org),
  PyPI packages. GPL-related: **phonemizer 3.6.0** (GPL-3.0+) and **espeakng-loader** (bundles espeak-ng, GPL-3.0+),
  needed for the English voice; the PyAV wheel's FFmpeg build includes x264/x265 (GPL-2.0+), an open question in the
  audit; LGPL packages (pystray, python-telegram-bot, zeroconf) and MPL-2.0 packages used unmodified. Whether setup
  pulling GPL packages counts as distribution is an open owner decision in the audit.
- Optional downloads with non-commercial or custom licences (never bundled): the Tamil voice (CC BY-NC 4.0), some
  models (Qwen research licence, Llama/Gemma community licences), NVIDIA CUDA wheels (proprietary), LiveKit Server
  (Apache-2.0, unsigned upstream) and `livekit-local-inference` (LiveKit Model License, not redistributed).
  SignPath's rule against proprietary components concerns the signed software; these are user-side downloads. Say
  so plainly and let SignPath judge.
- Not verified: artwork/icon origin (no licence recorded); the final installer contents were scanned for personal
  values but not licence-audited.

## 9. Malware / PUP statement (paste)

IRIS Local contains no malware and no potentially unwanted programs: no advertising, bundled third-party offers,
telemetry, crypto-mining or hidden persistence. It controls the user's own PC only with the user's permission
(permission modes, confirmation prompts, an audit log, an emergency-stop key) and can be uninstalled with the
standard uninstaller. The source is public.

## 10. Owner checklist before submitting

1. [ ] Decide product name / installer product name (section 1, metadata row) and the final project name.
2. [ ] Publish the first beta (unsigned is fine if SignPath asks for a released form) **or** ask SignPath whether an
       unreleased project is acceptable.
3. [ ] Put the `CODE_SIGNING_POLICY.md` text on the README and the website download page; confirm the homepage URL.
4. [ ] Add the privacy statement to the installer flow or confirm it is not needed (no data leaves unrequested).
5. [ ] Enable MFA everywhere (section 6); fill in names and e-mail (section 5).
6. [ ] Confirm icon/artwork licence; record it.
7. [ ] Open https://signpath.org/apply, paste sections 2 to 9, submit. (Not done.)
8. [ ] After approval: follow `SIGNING_RUNBOOK.md`.
