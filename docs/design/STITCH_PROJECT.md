# IRIS Stitch project

Design phase only. Nothing here changes production UI. Designs use synthetic data (a made-up user, device and files).

- Project: IRIS Local — Complete Consumer Product Experience
- Stitch project ID: 4347056259629351903 (private)
- Older project, untouched: IRIS, 13663376062958508468

## Design systems

| Name | Asset ID | Mode |
|---|---|---|
| IRIS Aurora Design System | assets/2102153233631203870 | Dark |
| IRIS Aurora — Light | assets/16787503215577243694 | Light |

## Screens (real IDs, generated 2026-12-08)

| Screen | Screen ID | Notes |
|---|---|---|
| Home, desktop (first pass) | ff8453c675a3409cbebe833c7a3f35ae | Eye too small, empty lower third |
| Home, desktop (refined) | a0ee1fd1fe924bfd8f9902227d0315b9 | Eye is the hero. Help button overlaps the last card at 1440x900: fix |
| Concept A, Obsidian Intelligence, Home | 2ef02e505bdd4a55ae7f1d09b88acf4d | List rows, command bar |
| Concept B, Everyday Intelligence, Home (light) | fc717e48a3814beda30c29cd092a3f98 | Large type, friendly |
| Concept C, Iris Aurora, Home | 6ecb2ed82dd8461e9d1e481a30253eb5 | Luminous central eye |
| Android Home | 374f995f1f6e40898b6e2480815817a7 | 5-item bottom navigation |
| Ask Iris, desktop | 6380c522b89b4bd7a6c9f22268fa7c01 | Reviewed. Help button covers the Send button; the answer appears before the folder approval: fix |
| Devices, desktop | aa004deadacc4d7a97835b0bc9233d86 | Reviewed. Remove the visible empty-state design note; nav header text is truncated; Help appears twice |
| Voice conversation, Android (Listening) | b05d0f0606fb47729e17116934ed43cc | Reviewed. Shows Iris's reply while the label says Listening: fix |
| Ask Iris, desktop (fixed: Help docked, approval before answer) | b56337be67244e0d89820efd9d8646d5 | Edit of 6380c522...; not yet re-reviewed |
| Home, desktop (fit to 1440x900, Help docked) | 359df8790d9349178dad8c8e7fadbf3a | Edit of a0ee1fd1...; not yet re-reviewed |
| Voice, Thinking | 65f47d8050184951b3b11839714f9629 | Not yet reviewed |
| Voice, Speaking | 2c476f216f8e44f4873df006719c1f19 | Not yet reviewed |
| Voice, Waiting for your OK | 87929ba20e9141198fb904e552aea07a | Not yet reviewed |
| Voice, Reconnecting | e5272f9b04cd476cad22a61ada52ea45 | Not yet reviewed |

## Notes
- Stitch limits seen so far: a generation can time out (check before retrying); Concept A and C came out in the dark system because it was attached by default.
- Prototype linking has not been tried yet. If Stitch cannot do it, journeys are written as interaction specs.

## Known edits are new screens
Stitch edits create a new screen ID instead of changing the old one. The older IDs remain in the project.

## Added overnight 2026-12-08/09

| Screen | Screen ID | Notes |
|---|---|---|
| Devices, desktop (fixed: note removed, nav widened, one Help) | 513a153c5a9e4461b3cdc2e132ef1c80 | Edit of aa004dea...; not yet re-reviewed |
| Companion, Android, expanded panel | 9054d1b7083b49c7bd82c4c683ff9ed9 | Over a synthetic notes app. Not yet reviewed |
| Companion, Android, collapsed orb with badge | 0b256ff55def4b44a18de919878eef79 | Not yet reviewed |
| AI Hub, desktop | a7addcf22a364fee89e91fe48e0e62fc | Not yet reviewed |
| Windows onboarding, step 5 Checking your computer | 40550d28c014466290079a820afb6d32 | Not yet reviewed |
| Android onboarding, step 4 Connect your computer | ae7d005d95994e95a74d9b6b969d2b65 | Not yet reviewed |
| Activity, desktop | 8c45d4bd58db451a85cc3cf00b6b1386 | Timeline, approval, detail panel. Not yet reviewed |
| Settings, desktop (Appearance open) | 428fefc5c7544a848674e22a0b126c0d | Not yet reviewed |
| Help Center + Help panel, desktop | 914040f74508487fa4e28fa1d75fa6e4 | Not yet reviewed |
| Android Devices | 7f4c788034f64c36907bfa555ff9a026 | Not yet reviewed |
| Android remote PC screen viewer | b4531261e5684e4fbca851913583b05f | Not yet reviewed |
| Android Ask Iris chat | 9a9cea7ba650407bbf371baeba8be886 | Approval card appears next to a final total here too: fix order like desktop |
| Android Help bottom sheet over Devices | c82d8a3d906a41b3bcabd2f7917eedf3 | Not yet reviewed |
| Android pairing failure recovery | 852c4a53e35b45f18eb0c0cd1b1402ad | Not yet reviewed |
| Windows setup recovery, download paused | b9ec8f9249e04ff5968ae9e9eeb6f1be | Not yet reviewed |
| Android AI Hub | f7f2b25d11bb4c51aedd9058b0d07ed7 | Bottom nav highlights Ask Iris; per IA it belongs under Settings: fix |
| Android Activity | c393ddd815914e49902eebdaad7a5432 | Not yet reviewed |
| Android Settings | c465c7783e1e4612bf88713ba5291fc9 | Uses a made-up version string (synthetic); not yet reviewed |
| Website home, desktop | 6c0673882a1d4cd5be410788c48e0593 | Buttons are placeholders: no public release or store listing exists (docs/release/KNOWN_LIMITATIONS.md) |
| Android offline and microphone permission states | 07a8dcb0d3bb4627ad9de5718c1d7dbb | Two states on one tall screen; not yet reviewed |
| Android Home (refined: eye hero, compact device chip) | 250f3dff2ada4fdfbb64f59e5f0669e2 | Edit of 374f995f...; generated, not viewed |
| Windows onboarding step 1, Welcome | f325673c126441fb8e9bee986999cddb | generated |
| Windows onboarding step 3, What would you like Iris to help with | 17caae4d8f34476dbff909fbf6cecbb2 | generated |
| Windows onboarding step 6, Choose your AI | 5e68b22c52a34aabb162d2cbe165b59e | generated |
| Windows onboarding step 7, Setting up | 6ea618e6f1724db1aea52da4f0c8ef25 | generated |
| Windows onboarding step 8, Voice (optional) | 728f29bf979143bbae87149c9bf271ca | generated |
| Windows onboarding step 9, Connect your phone (optional) | 53e3e47846174f7abe099b3ba881e85c | generated |
| Windows onboarding step 10, Iris is ready | 73d0bdaa4c7344bdbc709f0e390de33d | generated |
| Android splash, welcome, language | c6d284ba89f34ef49e8c55155602bcce | Tamil note says text is under review (true per docs/help/TAMIL_GLOSSARY.md); generated |
| Android onboarding steps 3, 7, 8 (goals, voice, Companion) | a17e56bde1af4a10855836773cec7564 | Copy claims (voice private on device, Companion never reads the screen) must be checked against the product before use |
| Android onboarding steps 9, 10 (first action, tour) | 85e4ab632bdb4cca800e928d8a3cb286 | generated |
| Website Download | 036b6b4331a44728a91310ac70cf8d52 | Disabled buttons, no invented links. A "Notify me" note implies a signup that does not exist: remove or build |
| Website Features | e623e5383ed94fb1a56afeb06d5e6ee0 | Status chips came from my prompt; must be checked against website/app/features.ts before use |
| Website Hardware advisor | 54d08947a9414709a9ecf6b591e7bd3b | generated |
| Website Privacy and security | 6f8a0ad373864b1caea4ca5894f01a06 | Claims (no telemetry, Settings > Delete my data) must be checked against the product before use |
| Website Help and FAQ | 42facb4e48774cd9aac8bf78ec3f40d8 | generated |
| Website IRIS Connect product page | 6de5889e459b4762929373885c9ceb3a | Says "Local Wi-Fi Direct" and "no internet required": inaccurate wording (Wi-Fi Direct is a different technology; the product also has an optional private connection away from home). Fix copy before use |
| Website Open-source community and Changelog | 0a9d77c8079f438d8aab03b58ac25781 | Changelog entries are labelled Example. The page says the repository opens with the public beta, but a public repository (rashiq-webdev/iris-local) already exists: update copy |
| Website product overview (Intelligence, Live, Companion) | 70bf7aa34baa4e88a998de2d69a6f790 | Copy says voice "stays private on your devices" and Companion "never reads your screen": verify before use |
| Windows Ask Iris (new conversation) | 1684a0cfa00b43b389d854325302e546 | Empty state: starter cards, history sidebar, composer with Fast/Everyday/Advanced selector. Not yet viewed pixel-wise. |
| Windows voice conversation (immersive) | c3b4700ed6ff4ef193197c5e69e71372 | Listening state, captions, collapsible transcript, mute/speaker/stop/end controls. Not yet viewed pixel-wise. |
| Windows phone pairing QR modal | 69b9c39568dd4ab0af245fa9d56fdc87 | QR + 3 steps + comparison code 482 913 + waiting status. Open owner decision: QR-only vs QR-or-compare. Not yet viewed. |
| Windows file manager (two-pane) | 5c4e448ec2ca4d3cbaf12b2d55a85cf6 | This PC / Phone panes, transfer progress. Not yet viewed. |
| Windows remote desktop viewer | (not created) | Two generation calls timed out; retry. |
| Windows PC camera and audio | dab33f5a0f0e416e9752013e22e39b6e | Camera preview + audio card. Copy issue: helper text says 'over local Wi-Fi'; verify transport (Tailscale/WireGuard) before use. Not yet viewed. |
| Windows Coding assistants | 358d2fa7787548868323b874cb0e3f87 | Claude Code/Codex session list, approve/deny, activity log. Not yet viewed. |
| Windows Privacy and security | (not created) | Two generation calls timed out; retry. |
| Windows Settings: Updates and About | 686541bd3c104f1581173dd74f62ecef | Placeholder version 'v2.4.1', 'May 2025', 'Wi-Fi pairing' and copyright text are invented; replace with real values and verify claims. Not yet viewed. |
| Windows Settings: Notifications (earlier 'OVERWRITTEN' note was WRONG, see row below) | f79d40ece4ac4a9a84893f48701f4531 | WARNING: this id was edited IN PLACE into Privacy and security (see next row); the Notifications design no longer exists and must be regenerated. Original contents: quiet hours, alert types, sound, 'vibrate on paired phone'. Verify each setting exists in product before implementing. Not yet viewed. |
| Windows Settings: Companion | (not created) | Timed out. Companion is Android-only today; a Windows Companion would be a new-feature proposal, so mark as roadmap. |
| Android Trackpad (experimental) | 40a1b8783ea3453ab0ff44b4b1698717 | Touchpad, scroll strip, clicks, keyboard. Keeps Experimental chip (trackpad is experimental in product). Not yet viewed. |
| Android Share files | 7155e42865764b82b75b00ca5d7f864c | Phone to PC / PC to phone tabs, transfers. Stitch summary says 'over local Wi-Fi'; verify transport copy. Not yet viewed. |
| Android Approve this? | 639a57f1a80d49cc99fe2f8592e91268 | Low-risk approval card, Approve/Deny. Need High-risk variant and expanded Details. Not yet viewed. |
| Android voice: Error | d3bd18c689b348af91f42384adb65900 | 'I couldn't hear that', Try again / Type instead. Not yet viewed. |
| Android voice: Offline | 1ad73bab64a7403e85b4928646151976 | 'Can't reach your PC', Retry now / Use phone-only mode. Verify a phone-only mode exists in product before shipping that button. Not yet viewed. |
| Android voice: Performing a task | 9b427d6277254a8b8a34fcb217c6efe0 | Built by edit_screens from the Error screen; checklist Opening/Summarizing/Finishing + Stop. Not yet viewed. |
| Android voice: Completed | 053fe6aecc3e474884f2b95eba719446 | 'All done', View result / Ask something else. Not yet viewed. |
| Android voice: Interrupted | 94f12bff81384a53a1fed52546b213b5 | 'Stopped. Go ahead.' Top badge still says 'Private AI on your computer'. Not yet viewed. |
| Note | - | edit_screens works when generate_screen_from_text times out; use it to derive variants from an existing screen. |
| Windows Settings: Privacy and security | f79d40ece4ac4a9a84893f48701f4531 | Same id as the old Notifications screen (in-place edit). Defects: invents 'Studio iPad Pro' (IRIS has no iOS/iPad client; use Android devices only); 'Screen sharing lets Iris view your active window' is an unsupported claim; no 'Everything stays on your computer' summary or approval rules yet. Not yet viewed. |
| Note | - | edit_screens sometimes edits in place (same screen id) instead of creating a new screen; pass a copy or check the returned screen_id before relying on the original. |
| Windows Settings: Notifications (regenerated) | 6416f5c7242041faadb7b252d02fed46 | Replaces the overwritten one. Defect: settings sidebar lists General / Privacy & Permissions / AI Models / Appearance / About, which differs from the other Settings screens (Your assistant ... Advanced); no sound/vibration card. Fix via an edit that creates a new screen. Not yet viewed. |
| Windows Remote desktop viewer | c1b7929b808343a8ba69d4265f242bd5 | VIEWED 2026-12-09: toolbar is correct (Connected privately, Monitor 1/2, Quality Auto, Keyboard, Clipboard, Full screen, red Stop viewing). Defects: the synthetic PC window text says 'encrypted LAN channels / No cloud relay' (inaccurate, remove; it is just wallpaper content); an IRIS 'Private AI on your computer' badge sits inside the remote PC's window, confusing (the remote content should not carry IRIS chrome); fake taskbar date 10/24/2025. Fix by regenerating with plain neutral desktop content. |
| Windows Settings: Privacy and security (use this) | 0aaa4cb10d9e43c38c4de2ce9ee8fa53 | Clean return. Defect: 'Zero telemetry' and 'No cloud accounts' badges are unsupported claims; remove. Android phones only. Supersedes f79d40ec. |
| Windows Settings: Notifications (use this) | 45e49865205e453c95bc10594736a9f1 | Full Settings list, alert types, sound card. Supersedes 6416f5c7 (inconsistent sidebar). |
| Windows Settings: AI and models | d3470e2f79a0467bb918607f41eba077 | VIEWED 2026-12-09: good. Correct Settings list, storage bar, Fast/Everyday/Advanced cards, local model rows with Installed/Download. Placeholder: model names and sizes (2.2/5.2/12.4 GB, 7.4 GB used) are invented; use real values from the model catalog. 'never leave your device' is acceptable for local models. Alternate attempt b87cb4e37113438298e17f52e91d19b6. |
| Windows Community models + Security Lab | 667e8cd599e24a12804e0f4f06db1637 | VIEWED 2026-12-09: strong layout (Experimental chip, trust gate card, model list, Security Lab side panel). Claims to verify against product Security Lab before use: 'Publisher signature verified', 'Prompt-injection & weight anomaly check', 'Sandbox isolation policy', 'Sandbox mode' and 'Auto-verify hashes' toggles, 'Re-run scan'. Model names/sizes/hashes are synthetic. Nav is the 5-item list plus AI Hub (6 items); decide whether AI Hub is top-level or under Settings. |
| Windows Settings: Personalization | 7f54fc1153ac4399950db416ed3e00ff | Content UNVERIFIED. |
| Windows Settings: Companion (roadmap) | 017ab9104f0948ac9e28d94ab7691db9 | ROADMAP badge, says Android-only today. Check cards below banner do not imply working Windows features. |
| Stray duplicates (ignore) | 9c1182c48c604d49b36d5208ffb93e7b, 4230ac0942404c39a2c328f5c34bf4ea, b8ab1f2fc9ef4d888fa4245fb913ac58 | Left by timed-out calls. |
| Android PC camera and audio | 019452af9a5c46888d8761f94fd86760 | Clean per agent (screenshot not viewed). Verify 'Video stays on your computer unless you share it'. |
| Android Clipboard sync (use) | b3d8e9b887fc412ab6965b15c8c1a477 | Clean per agent. Minor: 'Private' badge on a meeting note is odd. |
| Clipboard sync REJECTED | 45f8d865b75547ada25c325f0159db97, ad9c7500d67c42408a5363f9e1d4c205 | 'Local Wi-Fi' wording; secret-looking text. Do not use. |
| Clipboard sync unreviewed duplicates | 043660efe33c41bbaefe75c3a66b9d0a, 16152e71258e439a904d8568efba8040, 688dee4ce7864d87ae1f7d63c23996fc | Content unknown; treat as untrusted/ignore. |
| Android AI Models | 82bd57eefaf44c9ab5a5eb3d554351b0 | Filter, download progress, Pause/Cancel. Invented '~4 min left', placeholder sizes, progress shown twice. |
| Android Settings: Companion | ab132003d1274dcfaa959461bcadae5b | REJECT/redo: prompt claimed wake-word ('Hey Iris') hide/show; Hey Iris failed real-voice test. |
| Android PC Keyboard | f52e73ad94fb49f9bd49310d8b0fd229 | Clean per agent; includes mini trackpad clicks. |
| Android Tablet Home (landscape) | 3b15348b56a745c0974050c9d2ffcc2e | Redo: says 'Ready on your local network'; rendered as DESKTOP 2560x2048, not 1280x800 tablet. |
| Android Voice landscape | 899851da1d464c369f3dfb0580ac61e7 | Redo: rendered as DESKTOP size, not phone landscape. |
| Android Approve this? High risk | 38268002a01445c6920d431013be2b87 | High-risk badge, I understand checkbox, step 2 of 2. New id; original 639a57f1 untouched. |

| Finding | - | 2026-12-09: downloaded the HTML of Activity 8c45d4bd after the in-place fix pass: it still contains 'Nothing leaves your device' and the old nav header, so in-place edit_screens fixes do NOT persist even when the tool reports DOM operations. Android edits that returned a NEW screen id did persist. Verify any fix by download_file on the screen's htmlCode file name (returns the HTML text) and grep. Fix strategy: regenerate as new screens with full prompts. |
| REGEN 2026-12-09: Windows Home (use this) | ff91ad09fb344e7fbb0cf4d99a0d3ddf | Replaces 359df879/a0ee1fd1/ff8453c6. HTML read by agent: no banned strings, eye logo, one docked Help. Has tagline 'Personal intelligence, beautifully connected.' Not yet viewed as image. |
| REGEN: Windows Ask Iris, approval first (use this) | df9afc1b56704f06b450cb21752996a1 | Replaces b56337be/6380c522. HTML clean per agent. |
| REGEN: Onboarding step 3 | d6eb35154777474a85f9af0c4469c6c8 | Replaces 17caae4d. HTML clean per agent. |
| REGEN: Onboarding step 6 | db5b3f46aec0414f83640fcf3639ec45 | Replaces 5e68b22c. Sizes are placeholders. |
| REGEN: Onboarding step 8 | 325ab2221807459abd05bca92f0ba076 | Replaces 728f29bf. |
| REGEN: Onboarding step 9 | 532574c043bd4d75ba044daf037d7b03 | Replaces 53e3e478. Highlights Devices in nav while other steps highlight Home. |
| REGEN: Setup recovery (paused) | 18679870dbe14a49b4d4e8a30bad5bd4 | Replaces b9ec8f92. |
| REGEN: Remote viewer | 33cc25542dc847018d872e5ed1087d70 | Replaces c1b7929b. Neutral desktop, time-only clock. |
| REGEN: Updates and About | 37c0637f22074753beb260388f9caf32 | Replaces 686541bd. No version/date. |
| Do not use | 9c1182c48c604d49b36d5208ffb93e7b | Flash-Lite edit did not persist; still has 'Zero telemetry'. |
| Generation status | - | 2026-12-09 evening: generate_screen_from_text timing out repeatedly (about 12-20 failed calls per lane while 3 lanes ran in parallel). list_screens is stale (110 screens, missing new ones); confirm new ids via get_screen. Still ungenerated: Ask Iris new, Devices, Activity, Settings, Help Center, immersive voice, AI Hub-in-Settings, Privacy, Camera/audio, Personalization, Companion (Windows); Android Listening, AI Hub, Companion, Help sheet, pairing recovery, tablet, landscape; website Download/Privacy/Connect/Community. Retry with ONE sequential job, not 3 parallel lanes. |
| Correction 2026-12-09 | f79d40ece4ac4a9a84893f48701f4531 | get_screen still titles it 'Settings (Notifications)', and the in-place Privacy edit did not persist, so this id is still the original Notifications screen (superseded by 45e49865). |
| Windows Devices (six-item shell, use this) | ed87e501164a4802936ff680823d7213 | Generated 2026-12-09 with modelId GEMINI_3_8_FLASH, which succeeded immediately while the default model timed out repeatedly. Six nav items, Help docked, one phone card, Add another phone. Not yet viewed. |
| Tooling note | - | modelId GEMINI_3_8_FLASH worked once (Devices ed87e501) but later calls with it, including two solo Home attempts and two parallel agent lanes, timed out. Not a reliable fix; generation is flaky. |

## New Stitch account (2026-12-09)
Project projects/12880534351918845095 "IRIS Local — Complete Consumer Product Experience" holds the full agreed set (48 screens: A1-A4, B1, Windows C1-C10, onboarding 1-9, Android set). Node ids are in Documents\iris-stitch-backup-new-account-2026-12-09\README.md. The old account's project 4347056259629351903 is backed up in Documents\iris-stitch-backup-old-account-2026-12-09 (245 PNG + 246 HTML, design systems, settings). The new project is the candidate for owner approval; the old one is reference.
