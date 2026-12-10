# Screen inventory

## Status 2026-12-09 (read this first)

Design phase is NOT ready for approval. About 120 screens exist in Stitch project 4347056259629351903 (including orphans from timed-out calls). Per-screen defects are in QA_REVIEW.md (pass 1) and QA_REVIEW_2.md (pass 2); the fix history is in FIX_LOG.md. In-place edit_screens fixes did not persist, so flagged screens must be REGENERATED as new screens.

### Best current version per screen (use these ids; full ids in STITCH_PROJECT.md)
| Area | Screen | Id (first 8) | State |
|---|---|---|---|
| Windows | Home | ff91ad09 | regenerated, HTML read clean, image not viewed |
| Windows | Ask Iris (approval first) | df9afc1b | regenerated, HTML read clean, not viewed |
| Windows | Onboarding 3, 6, 8, 9 | d6eb3515, db5b3f46, 325ab222, 532574c0 | regenerated, not viewed |
| Windows | Setup recovery | 18679870 | regenerated, not viewed |
| Windows | Remote viewer | 33cc2554 | regenerated, not viewed |
| Windows | Updates and About | 37c0637f | regenerated, not viewed |
| Windows | Notifications | 45e49865 | passed QA 2 (nits) |
| Windows | Community models + Security Lab, AI and models | 667e8cd5, d3470e2f | viewed, good; claims/sizes to verify |
| Windows | Voice conversation, Devices, Activity, Settings, Help Center, AI Hub, Privacy, Camera/audio, Personalization, Companion, File manager, Coding assistants | various | FLAGGED: need regeneration or targeted fix (see QA_REVIEW_2.md) |
| Android | Voice Thinking, Speaking, Reconnecting | 65f47d80, 2c476f21, e5272f9b | PASS (QA 1) |
| Android | Trackpad, Share files, Approve (low + high risk), Keyboard, Camera/audio, Clipboard (b3d8e9b8), AI Models, voice Error/Offline/Performing/Completed/Interrupted | see STITCH_PROJECT.md | generated, agent-checked, QA 2 results in QA_REVIEW_2.md |
| Android | Voice Listening, AI Hub, Companion, Help sheet, pairing recovery, tablet Home, landscape voice | - | need regeneration |
| Website | Home, Features, Hardware, Help/FAQ, Product overview | - | generated; copy to verify |
| Website | Download, Privacy, Connect, Community | - | need regeneration (copy inaccuracies) |

### Best picks after QA pass 3 (2026-12-09; full ids in QA_REVIEW_3.md)
Rated USE by a reviewer who viewed the screenshot (HTML not checked for most): Windows Home 72168eba and affd59c7; Ask Iris approval-first 7a5e0925; Devices 408abdd1 and 8c3582cb; Activity ad735ce8; immersive voice Listening 1075d9a6; Remote PC viewer 655cec3f; Android voice Listening de71bc9a and 59e80471; Android AI Hub 6ca35439; Android Companion settings 993e790c.
Need FIX (mostly: 5-item nav instead of six): Settings pages (Personalization, Companion 213b1dd9, Privacy db1dcf6b, Appearance), PC camera and audio bbccfdf0, Ask Iris new conversation 8a8f4660, Onboarding step 3 f1436407, AI Hub model details 2a447f07 (truncated header). Rejected: Privacy 49ef9ce8 and 4fc4ee45 (banned claims), Android tablet 682263df. Tablet/landscape variants still weak. Many duplicates exist; ignore all not named here.
Still not seen on the canvas: Community + Security Lab on the real suites, Windows Companion (proposed), Appearance/Voice/Storage/Remote access settings, Android Help/FAQ/privacy/troubleshooting, 360x800 variants, light variants, website Download/Privacy/Community rewrites, component sheet.

### QA pass 4 (see QA_REVIEW_4.md)
USE: AI Hub Overview 6ed12092, Activity 7eafc4b4, Settings Voice 658985b0. FIX (common: logo is a dot/ring not the eye, truncated tagline, invented model names/sizes, encryption/blanket claims): Community & Security Lab d5ee0c8e (real nine suites, but invented models), Explore models 674c00f6, Brains 4e642f2e (invented model assignments), Model details 2a447f07, Remote access 5a6174d9, Storage and data 7c11ea7f (wrong data path, invented sizes), Companion 550f7ebe, Personalization 1652ec24, Updates 30b7c08e, Appearance c92acbfb/7fe4bf53.

### Still missing
Windows: Ask Iris new conversation (regen), model details, brain profiles detail, Storage and data, Voice, Appearance, Remote access, onboarding step 2 and 4, light variants, 1920x1080 and small-window layouts. Android: Help Center/FAQ, privacy, troubleshooting, 360x800 and 412x915 variants, light variants. Shared: component specimen sheet, prototypes (Stitch has no linking tool; journeys are specs).

### Owner decisions received 2026-12-09 (see DESIGN_DECISIONS.md, COPY_RULES.md)
AI Hub top-level (six Windows nav items; regenerated screens need the six-item shell); pairing = QR + comparison code; Windows Companion in scope (proposed); real values from the repo (COPY_RULES.md). Earlier copy rules were partly wrong (home Wi-Fi opt-in, Hey Iris, Ctrl+K / Ctrl+Alt+J are real); QA verdicts that cited them are overstated.

### Decisions previously needed
AI Hub: top-level nav item or under Settings (current direction: under Settings, five-item nav). Pairing: QR-only or QR-or-compare code. Whether Companion for Windows is in scope (Android-only today). Real values needed for model sizes, Security Lab checks, release notes and version.

---

(Original inventory below; its Review column predates the QA passes.)

All IDs are in STITCH_PROJECT.md (project 4347056259629351903). Review column: "viewed" means I looked at the rendered image; "generated" means Stitch returned it and its description matched the brief, but I have not looked at the pixels.

## Windows desktop
| Screen | Review |
|---|---|
| Home (refined, fit to 1440x900) | first version viewed; fixed version generated |
| Ask Iris | first version viewed; fixed version generated |
| Devices | first version viewed; fixed version generated |
| AI Hub | generated |
| Activity | generated |
| Settings (Appearance) | generated |
| Help Center + Help panel | generated |
| Onboarding step 5, Checking your computer | generated |
| Setup recovery, download paused | generated |

## Android
| Screen | Review |
|---|---|
| Home | viewed |
| Ask Iris chat | generated |
| Voice: Listening | viewed |
| Voice: Thinking, Speaking, Waiting for your OK, Reconnecting | generated |
| Devices | generated |
| Remote PC screen viewer | generated |
| AI Hub | generated |
| Activity | generated |
| Settings | generated |
| Help bottom sheet | generated |
| Companion expanded, collapsed | generated |
| Onboarding step 4, Connect your computer | generated |
| Pairing failure recovery | generated |
| Offline and microphone permission states | generated |

## Website
| Screen | Review |
|---|---|
| Home | generated |

## Concept comparison
Concept A, B, C Home screens: generated (see DESIGN_CONCEPTS.md).

## Not designed yet (from the brief)
Windows: new conversation empty state, model details, community models and Security Lab, brain profiles, phone pairing QR modal, remote desktop viewer, file manager, PC camera, audio controls, Claude Code and Codex monitoring, Companion management, notifications, personalization, privacy and security, updates, About, onboarding steps 1-4 and 6-10, light-mode variants. Desktop sizes 1920x1080 and small-window adaptive layouts.
Android: splash, welcome, language, personalized onboarding steps other than 4, trackpad and keyboard overlays, file sharing, PC camera, PC audio, clipboard, model selection details, downloads, approvals and developer monitoring screens, Companion settings, Help Center and FAQ pages, privacy, troubleshooting, tablet and landscape layouts, 360x800 and 412x915 checks.
Website: Features, Download, Getting started, Hardware advisor, product pages, Help, FAQ, Privacy and security, Open source, Changelog.
Voice: Interrupted, Performing a task, Completed, Error, Offline states.
Companion over apps on Windows (the Companion exists on Android today).
