# Help knowledge base: format, inventories, sources and corrections

Base commit `4864226`, 2026-12-07. Design and inventory only. Every inventory item below was read in the code; counts
are stated with the command that produced them. Companion: `HELP_AI_ARCHITECTURE.md`, `SECURITY_REVIEW.md`.

## 1. Article format

One article per file in `docs/help/kb/<platform>/<id>.md`: a JSON front matter block and Markdown bodies. A compiler
(P4) validates and emits one `help-kb.json`.

```json
{
  "id": "pair-phone-code",
  "title": {"en": "Pair your phone with a code", "ta": "..."},
  "category": "connect",
  "platform": ["windows", "android"],
  "appVersion": {"min": "2.0.0", "max": null},
  "featureId": "paired_devices",
  "difficulty": "easy",
  "keywords": {"en": ["pair", "code", "qr", "phone"], "ta": ["..."]},
  "relatedQuestions": ["How do I unpair a phone?", "The code expired"],
  "experimental": false,
  "lastVerifiedCommit": "4864226",
  "navigation": [{"type": "screen", "id": "devices", "tab": "pair", "label": "Open My devices"}],
  "errorCodes": ["IRIS-PAIR-010"]
}
```

Body sections (English required, Tamil where available): `## Answer` (one short paragraph), `## Steps` (numbered),
`## Troubleshooting` (symptom, cause, step), `## Notes` (limits, privacy). Field rules:

| Field | Rule |
|---|---|
| `id` | lowercase kebab, unique, never reused |
| `category` | one of: start, models, voice, connect, files, phone, security, settings, troubleshooting, about |
| `platform` | `windows`, `android` or both |
| `appVersion` | semantic version range the article is valid for |
| `featureId` | an id from the registry (section 4), or null for general articles |
| `difficulty` | `easy`, `standard`, `advanced` (aligns with the onboarding level) |
| `experimental` | must be true if the registry says the feature is not stable; the UI shows the label |
| `lastVerifiedCommit` | a commit at which an author followed the steps; a CI warning fires when the feature's files changed after it |
| `navigation` | only registry ids; at most three per article |
| Tamil | optional per article, never machine-translated without native review |

## 2. Where existing documents feed the KB

| Source | Location | Feeds | Notes |
|---|---|---|---|
| Website FAQ (10 questions) | `website/app/faq/page.mdx` | general, privacy, models, pairing, phones | Rewrite as KB articles; the website can then render from the KB |
| Windows and Android docs | `website/app/docs/windows`, `android`, `ai-hub`, `privacy-mode`, `building/page.mdx` | how-to articles | `building` is developer-only; exclude |
| Hardware page | `website/app/hardware` | model fit | Data comes from `website/data/model_catalog.json` |
| README "First steps" | `README.md:13-18` | start | Contains a stale item, see section 8 |
| Security and privacy | `SECURITY.md`, `PRIVACY.md`, `website/app/security`, `website/app/privacy` | security category | Quote only verified statements |
| Android permissions | `docs/companion/ANDROID_PERMISSIONS.md` | permission explanations | Reconcile with `SetupGuide.kt` text |
| Pairing and Connect | `docs/connect/*` (LAN, lock screen control, Privacy Mode, PC camera) | connect, files, phone | Product docs; need user-level rewrites |
| Companion | `docs/companion/PERSONALIZATION.md`, `OUTSIDE_APP_ACCESS.md` | companion | |
| Voice | `docs/voice/WINDOWS_SETUP.md`, `LIVE_SETUP.md`, `TAMIL_MANUAL_TEST.md` | voice, Tamil terms | |
| Models | `docs/intelligence/MODEL_LICENSES.md`, `HARDWARE_RECOMMENDATIONS.md`, `COMMUNITY_MODELS.md` | models | |
| Release notes and known issues | `docs/release/RELEASE_NOTES_2.0.0-beta.1.md`, `COMPATIBILITY.md` | about, troubleshooting | |
| In-code error text | section 7 | troubleshooting | one article per error code |
| Tamil | none (Tamil appears only in voice test docs and sample phrases) | | write from scratch with review |

## 3. Desktop screen registry (real)

Source: `desktop/src/nav.tsx:15-40` (`GROUPS`, `SECTIONS`). 13 sections in 5 groups (`git grep` for `id:` entries):

| Group | Section id | Label | Sub-tabs found in code |
|---|---|---|---|
| Home | `overview` | Overview | |
| Intelligence | `chat` | Chat | |
| Intelligence | `jarvis-live` | Jarvis Live (preview) | |
| Intelligence | `ai-hub` | AI Hub | overview, explore, installed, downloads, brains, community (`AiHub.tsx:549-556`) |
| Intelligence | `memory` | Memory | |
| Connect | `devices` | My devices | devices, pair, privacy (`Devices.tsx:9-14`) |
| Connect | `files` | Files | |
| Connect | `phone` | Phone screen | |
| Connect | `companion` | Companion | |
| Connect | `notifications` | Notifications | |
| Productivity | `tasks` | Tasks | |
| Productivity | `developer` | Developer | |
| System | `security` | Security | |
| System | `settings` | Settings | general, brain, voice, startup, about (`Settings.tsx:16-22`) |

Not in the nav but reachable: first-run screens (`Onboarding.tsx`, `ModelStep.tsx`, `LiveSetup.tsx`), the compact
window (`#compact`), the tray menu (`main.rs:153-190`), the command palette (Ctrl+K, `nav.tsx:145-230`). No Help section exists.

## 4. Android feature and screen registry (real)

Shell tabs (`AppShellActivity.kt:63-69`): Home, AI, Devices, Activity, Settings. Native screens
(`FeatureIntents.intentFor`, `CompanionNotifier.kt:26-45`): `ai_hub` (AiHubActivity), `this_phone` (ThisPhoneActivity),
`lock_control` (LockControlActivity). Classic web tabs (`MainActivity` `internalTab`): `live`, `screen`, `pc`, `home`.
Other activities: `SetupActivity`, `CompanionSetupActivity`, `ShareActivity`, `ConnectPickerActivity`,
`CompanionActionActivity`, `AccessLaunchActivity`, `ShareAskActivity`.

Feature ids (`companion/core/FeatureRegistry.kt`, 40 entries; `grep -c '^\s*f("'` = 40), by category:

| Category | Ids |
|---|---|
| Intelligence | `ask_jarvis`, `voice_assistant`, `jarvis_live`, `chat_history`, `ai_hub`, `model_selection`, `brain_profiles`, `ai_security_lab` |
| Remote PC | `remote_desktop`, `privacy_mode`, `pc_files`, `pc_camera`, `pc_microphone`, `pc_system_sound`, `talk_through_pc`, `pc_keyboard_trackpad`, `pc_status`, `power_controls` |
| Jarvis Connect | `paired_devices`, `phone_mirroring`, `file_transfer`, `clipboard_sharing`, `keyboard_mouse_sharing`, `notification_sync`, `media_controls`, `network_status` |
| Productivity | `claude_activity`, `codex_activity`, `developer_approvals`, `running_tasks`, `scheduled_tasks`, `reminders`, `download_progress`, `personal_updates` |
| Safety | `pause_jarvis`, `emergency_stop`, `mute_assistant`, `stop_request`, `device_revocation`, `privacy_settings` |

Each carries `stable` (not stable = experimental label in Help: `brain_profiles`, `ai_security_lab`, `pc_camera`,
`pc_microphone`, `pc_system_sound`, `talk_through_pc`, `scheduled_tasks`, `reminders`, `personal_updates`,
`device_revocation`) and an availability computed from real device state (`Availability`: AVAILABLE, NEEDS_PC, NEEDS_GRANT,
NEEDS_PERMISSION, EXPERIMENTAL, UNAVAILABLE). Local actions: `pause_jarvis`, `emergency_stop`, `mute_assistant`,
`stop_request`, `talk` (`LocalActions`).

Gap: the two platforms use different id spaces (desktop section ids vs Android feature ids). The Help registry adds a
small mapping table `featureId -> {desktop: sectionId[/tab], android: featureTarget}` generated and checked by a test.

## 5. Routes available as read-only sources

135 literal route patterns are declared under `jarvis_server` (`git grep -hoE 'Route\("/[^"]*"' -- jarvis_server | sort -u`): 132 under `/api/v1` and 3 under `/app`. Groups seen: `connect/*` (devices, pair, files, mirror, input, notifications, privacy, lan), `ai-hub/*` (hub, downloads, brains, community, import, lab, benchmark), `companion/*`, `live/setup`, `voice/*`, `health`, `status`. Only the GET routes named in section 6 are candidates for Help; the rest are never called by Help.

## 6. Diagnostic interface: what can be supplied and what must be redacted

**Partial inventory.** The `status` row is built from the visible part of `jarvis_server/live.py:35-60` only: the base `snapshot` dictionary spread into the payload (`**snapshot`) and the full `voice/status` and `ai-hub` payloads were not read field by field. The allow-list below is therefore a starting proposal; P4 must read each payload and keep only fields on a reviewed allow-list, dropping everything else by default.

| Source (existing) | Fields Help may show | Must be removed or never requested |
|---|---|---|
| `GET /api/v1/health` (`api_v1.py:70`) | `ok`, `api`, `build` | none |
| `GET /api/v1/status` (`jarvis_server/live.py:35-60`) | `paused`, `mode`, `build`, `microphone_muted`, `locked`, `wake_word`, `local_only_mode`, `keep_awake`, cloud on/off, `pc_age_seconds` | `claude_code` (folders and session ids), `notifications` (recent notices text), `claude_approvals`, `codex` rows, `screen_account` and `switch` (Windows account names), `auto_sign_in`, `pc` metrics detail beyond coarse CPU/RAM |
| `GET /api/v1/voice/status` (`api_v1.py:1652`) | whether speech and voice engines are ready | voiceprint data |
| `GET /api/v1/ai-hub` (`model_manager.py:610`) | graphics card name class, memory totals, free disk, installed model names, download state, `ollama_ok`, selected model | model file paths, custom endpoints, API key presence per provider beyond yes/no |
| Setup status (new, proposed) | step states, last error code | none |
| `jarvis_core/diagnostics.py` bundle (zip, on request) | versions, health checks, redacted settings, last log lines | Already excludes conversations, recordings, screenshots, wake samples, device keys; scrub removes keys, PINs, e-mails and the Windows user name (`diagnostics.py:33-47`). Help does **not** embed this bundle; it offers "Save a report" |
| Android | permission and access state (`SetupActivity.refreshPermissions`), paired yes/no, PC reachable (`HomeModel.UNREACHABLE`), Android version, app version | device key, pairing secret, PC address text, notification contents |

General redaction rule: pass through `state.redact` / `state.mask`, cap each value at 200 characters, drop any key
matching `key|token|secret|pin|password|cookie|auth`, replace the Windows user name and host names with placeholders.

## 7. Error-message taxonomy (inventory)

Counting: `git grep -nE "status_code=4|status_code=5"` over `jarvis_server` gives 156 lines; `_error(` or `"error":`
responses concentrate in `api_v1.py` (104 matching lines), `phone_app.py` (34), `model_manager.py` (29), `voice.py` (27),
`live_voice.py` (26), `companion_personal.py` (25), `input_share.py` (21), `files.py` (20). Messages are free text with no code.
Proposed code families and the major real messages that map to them:

| Proposed code | Area | Real message (file:line) | Produced by |
|---|---|---|---|
| IRIS-SYS-001 | Paused | "Jarvis is paused. Tap Resume first." appears **21 times in 8 files** (for example `model_manager.py:83`, `voice.py:57`, `agents.py:22`, `permissions.py:358`) with HTTP 409 | server |
| IRIS-SYS-010 | Server not answering | "Jarvis isn't answering on ... Start the Jarvis server on this PC" (`desktop/src/App.tsx:97-98`) | desktop |
| IRIS-SYS-020 | Desktop sign-in | "Jarvis isn't set up for desktop sign-in yet." (`api_v1.py:97`), "Invalid local token." (`api_v1.py:100`, `pages.py:65`) | server |
| IRIS-SYS-030 | Update check | "Updates can only be checked from Jarvis Desktop on this PC." (`api_v1.py:78`) | server |
| IRIS-MDL-001 | Not enough disk | "Not enough disk space: ... needs about X GB free" (`model_downloads.py:312`) | server |
| IRIS-MDL-002 | Confirmation missing | "Confirm the download first: ..." (`model_downloads.py:298`) | server |
| IRIS-MDL-003 | Already downloading | "Already downloading ..." (`model_downloads.py:306,468`) | server |
| IRIS-MDL-004 | Not in catalog | "Jarvis downloads only models from its catalog." (`model_downloads.py:294`) | server |
| IRIS-MDL-005 | Interrupted download | "This download was interrupted ... Press Retry" (`model_downloads.py:162-165`) | server |
| IRIS-MDL-010 | Switch failed | "Jarvis couldn't switch to ...: ..." (`ModelStep.tsx` `useInstalled`) | desktop |
| IRIS-MDL-020 | Reflex-only | `ReflexOnly` exception (`brain_profiles.py:70`), "Jarvis couldn't check which models suit this PC right now" (`ModelStep.tsx`) | server, desktop |
| IRIS-PAIR-001 | Too many wrong codes | "Too many wrong pairing codes. Wait 10 minutes..." (`connect_pairing.py:93`) | server |
| IRIS-PAIR-002 | No open pairing | "No pairing is open. Start one in Jarvis Desktop > My devices." (`:96`) | server |
| IRIS-PAIR-003 | Wrong code | "That pairing code isn't right." (`:101`) | server |
| IRIS-NET-001 | PC unreachable (phone) | `HomeState.Failed.UNREACHABLE` "PC unreachable" (`HomeModel.kt:8`, `HomeScreen.kt:69`); "the PC did not answer" (`LanProxy.kt:116,130`) | Android |
| IRIS-AND-001 | Bad PC address | "That isn't an https address Jarvis can use." (`SetupActivity.kt:247`) | Android |
| IRIS-AND-002 | No file picker | "This phone has no file picker." (`ConnectPickerActivity.kt`) | Android |
| IRIS-SEC-001 | Action denied by broker | denial reason strings from `jarvis_core/broker.py` and `permissions.py` (the system prompt tells the model to relay the reason, `runtime.py:240`) | server |
| IRIS-INS-001 | Installer failure | last output of `scripts/install.ps1` through `setup.rs` | desktop |

Rules: the code is added to the response next to the existing text (`{"error": "...", "code": "IRIS-SYS-001"}`), so clients
that read `error` keep working; one KB article per code; the 21 duplicated paused messages become one constant.

## 8. Outdated or contradictory claims found (with the verified truth)

| # | Claim | Where | Verified truth |
|---|---|---|---|
| 1 | "Open **Models** and select **Install**" | `README.md:16`; "choose a model in Models after setup" `desktop/src/views/Onboarding.tsx:117-118` | There is no top-level Models section (`nav.tsx`). Models live in **AI Hub**, tab "Brains" (`AiHub.tsx:554`, which imports `./Models` as `Brains`) and "Explore models" |
| 2 | "Python 3.11, only if this PC doesn't have it, from python.org, installed by you first for now" | `desktop/src/setup.ts:37` | `scripts/install.ps1:6-11,43-47` downloads Python 3.11.9 from nuget.org, verifies SHA-256 and the Python Software Foundation signature, or uses an existing one; the user installs nothing. (`README.md:15` is right) |
| 3 | openWakeWord pre-trained model "(Apache-2.0 ...)" | `jarvis_core/wakeword.py:3` | The pre-trained models are CC BY-NC-SA 4.0, non-commercial (`NOTICE:13-18`, `THIRD_PARTY_NOTICES.md:716`, `README.md:79`); only the code is Apache-2.0 |
| 4 | "81 structured tools" | `ARCHITECTURE.md:31,46`, `docs/release/RELEASE_NOTES_2.0.0-beta.1.md:20`, `docs/v2/REPOSITORY_AUDIT.md:97` ("~111 `ToolDef(` lines") | **Unverified.** `git grep -c "ToolDef("` over `jarvis_core` returns 125 lines. Some are not product tools: `security_lab.py:281-288` defines fake tools for the Security Lab, and `mcp_client.py:517` builds tools dynamically from approved MCP servers, so neither 81 nor 111 can be confirmed by grep. Settle by dumping the live tool registry in P1 and citing the result |
| 5 | Default theme is "System"; type is "Segoe UI Variable" | `docs/product/DESIGN_SYSTEM.md:21,25` | Default is **dark** (`desktop/src/theme.ts:31`), font is **Inter**, bundled (`desktop/src/styles.css:1-4`, `--font`) |
**Status (P1b, branch iris-p1):** items 1, 2, 3 and 5 are fixed in the source (README step 2 and the onboarding text now say AI Hub > Brains; `setup.ts` says the installer fetches Python from nuget.org; the `wakeword.py` docstring states the CC BY-NC-SA licence of the pre-trained models; `docs/product/DESIGN_SYSTEM.md` says dark default and Inter). Item 4 is settled: the runtime count is 120 (`docs/branding/TOOL_COUNT_2026-12-07.txt`); ARCHITECTURE.md, IMPLEMENTATION_STATUS.md and the website evidence line now say 120. The beta.1 release notes and `docs/v2/REPOSITORY_AUDIT.md` are historical and keep their original wording.
Item 4 is flagged for verification, not asserted as wrong. Also stale by measurement: four light-theme tokens fail WCAG AA small text (`docs/branding/DESIGN_SYSTEM.md` section 3) while `docs/product/DESIGN_SYSTEM.md` says text meets AA (true for body text only). Checked and found consistent (not contradictions): the "no public release yet" wording, "Jarvis Live (preview)", and "Android 16 tested" with "Android 8 or later" (minSdk 26, `build.gradle.kts:47`).

## 9. Build and review checklist for each article

Written by following the steps on a clean machine; screen names copied from the registry; every number or limit from code
with file reference in a review comment; Tamil reviewed; `experimental` set from the registry; `lastVerifiedCommit` updated.
