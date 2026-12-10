# Stitch QA pass 2 (2026-12-09)

Reviewers viewed screenshots after the fix pass and compared with FIX_LOG.md. IMPORTANT: most in-place (edit_screens) fixes did not appear in the screenshots. Either the edits did not persist or the screenshot export is stale after an in-place edit; unresolved. Safest path: regenerate as NEW screens rather than editing in place.

## Result 1

| screen | id | verdict | remaining defects |
|---|---|---|---|
| Voice Listening | b05d0f06 | FIX | Iris's reply ("You have a 10:00 AM team sync...") is still under the LISTENING label and there is no waveform, so the fix did not land. The top badge is kept and the 4 controls are unlabeled. |
| AI Hub (Android) | f7f2b25d | FIX | The nav still highlights Ask Iris, not Settings. There is no back arrow or breadcrumb, and the Advanced chip is clipped ("Adva"). The Advanced Install button is still grey, the legend is low contrast, and "about 6 minutes left" is an invented estimate. |
| Share files | 7155e428 | FIX | "Documents, photos, or any file over local Wi-Fi" is still there, so the fix did not land. Invented dates remain (PXL_20250514, May 12). The rest is clean and the Devices highlight is correct. |
| PC camera and audio | 019452af | FIX (minor) | The title is truncated to "PC camera a...". Everything else is clean and the Devices highlight is correct. |
| Clipboard sync | b3d8e9b8 | PASS | The "Private" badge on one note is odd, and the empty lower area is acceptable. |
| AI Models | 82bd57ee | FIX | "~4 min left" is invented, and the progress is shown twice (top card and Advanced card). The Advanced chip is clipped at the right edge. Settings highlight is correct. |
| PC keyboard | f52e73ad | FIX (minor) | The "PC Keyboard" title wraps to two lines and the status pill wraps. The bottom third of the screen is empty. |
| Approve high risk | 38268002 | FIX (minor) | Approve looks enabled while "I understand" is unchecked, and "Step 2 of 2" reads oddly on a one-step screen. "Always ask for this kind of action" is plain text, not a control. The bottom half is empty. Activity highlight is correct. |
| Trackpad | 40a1b878 | PASS | None. The Experimental chip is kept and the layout is clean. |
| Voice error | d3bd18c6 | PASS | None new. It shares the top badge with the other voice states, as expected. |
| Voice offline | 1ad73bab | FIX | "Use phone-only mode" wraps to two lines, and its button is taller than "Retry now". The button also needs a product check, since the mode may not exist. The Wi-Fi-off icon is fine. |
| Voice performing | 9b427d62 | PASS | None. |
| Voice completed | 053fe6ae | PASS | None. |
| Voice interrupted | 94f12bff | PASS | None. The badge still says "Private AI on your computer", which is acceptable. |
| Website Download | 036b6b43 | FIX | Both "Notify me when the first release is ready" lines are still there, and step 3 still says "over home Wi-Fi (optional)", so neither fix landed. The Windows and Android cards are near-identical, and the Download nav tab sits slightly high. |
| Website Privacy | 6f8a0ad3 | FIX | "Zero telemetry" and "No cloud accounts" chips, "No cloud accounts or telemetry required", "Connection ready" and "Settings > Delete my data" are all still present, and so is the "Make no claims..." bullet. The on-device voice claim also remains. None of the listed edits landed. |
| Website Community | 0a9d77c8 | FIX | It still shows "Example — May/April/March 2025" with Example chips, "opening with public beta", and "Public repository opens with the public beta", despite the repo already being public. Wi-Fi, Tamil and 16 GB RAM bullets also remain. None of the listed edits landed. |
| Website Connect | ed379425 | REGENERATE | The badge still says "Local Wi-Fi Direct". The copy still has "over your local Wi-Fi", "no cloud accounts, no external servers, and no internet required", "right on your network" and "over local Wi-Fi", and the hero diagram has a Wi-Fi icon. Privacy Mode toggle and "Sharing ready" were not checked. It needs a regeneration with corrected copy. |

All 18 screens were viewed, with none UNVIEWED. I decoded the PNGs to `%TEMP%\stitchqa2\and\` and `%TEMP%\stitchqa2\web\`. I ran several downloads in parallel rather than strictly one at a time.

1. **Screenshots may be stale.** Every in-place FIX_LOG edit I could check (Listening, AI Hub, Share files, Download, Privacy, Community, Connect) is absent from the screenshot, so the edits either failed or the screenshots are cached. Re-fetch the HTML for these screens before regenerating them.
2. **Clean screens.** The new Android screens (camera, clipboard, trackpad, and the voice error, performing, completed and interrupted states) are clean or only minor. The faults across the batch are truncated titles, a clipped filter chip, invented timings, and empty lower thirds.
3. **Copy-rule violations that remain.** Wi-Fi wording is on Share files, Download, Community and Connect. Telemetry and cloud claims plus invented 2025 dates are on Privacy and Community.

## Result 2

Screen | id | verdict | remaining defects
---|---|---|---
Home fitted | 359df879 | FIX | The round Help icon is still beside the docked Help, so Help appears twice. The reminder ("Call Amma about Sunday l...") and the conversation ("Ideas for a quiet weekend in...") still truncate, and the text differs from the FIX_LOG wording. The eye logo is stacked in the nav header and the subtitle is intact. The Privacy & permissions area is not applicable.
Ask Iris fixed | b56337be | FIX | The round Help icon is still present next to Help. The nav header has no eye logo. The "Stop generation" label and "Waiting for your OK" caption are still there. The approval now comes before the answer, which is fixed. Large dead space in the thread.
Ask Iris new | 1684a0cf | FIX | The nav subtitle still truncates ("Private AI on your com..."). The heading reads "What can I help with?", not "What can Iris help with?". The logo is a dot orb, not the eye. One Help is docked, and the background matches.
Devices fixed | 513a153c | FIX | Help sits mid-sidebar under a divider instead of docked in the footer. A Wi-Fi icon is still on the "Connected" device row (only the detail-panel icon changed). The designer note is gone, the nav header is un-truncated, and there is only one Help.
Settings | 428fefc5 | FIX | The nav subtitle still truncates ("...comp..."). AI Hub was not added to the Settings list. The Companion item has no "Android only" badge. The page is cut off at the bottom (a card is clipped). Help is docked and the header has the eye logo.
AI Hub | a7addcf2 | REGENERATE | AI Hub is still a primary nav item, so the nav has 6 items and AI Hub is highlighted, not Settings. The nav subtitle truncates. The "Recommended for you" pill wraps to two lines. The legend wraps awkwardly, and "about 6 minutes left" is an invented estimate. Fast AI still shows Install, not "Downloading 38%". The edits did not land.
Immersive voice | c3b4700e | REGENERATE | None of the FIX_LOG changes landed. The state-chip row is still there. The controls have no labels. The caption is not "Listening...", and the separate "Listening" label remains. Text reading "Checking your local calendar for Thursday..." contradicts the Listening state. The title bar has a dot, not the eye logo. The transcript includes an invented Iris reply.
Activity | 8c45d4bd | FIX | "Nothing leaves your device" is still in the detail panel, and the FIX_LOG claims it was replaced. The nav header has no eye logo. The detail panel is half empty. The Stop button has dark red text on a dark fill, which is low contrast. Help is docked and the nav is correct.
Help Center | 914040f7 | FIX | "Troubleshooting Wi-Fi pairing" is still there. The pairing steps still say "Add device" and "6-digit security code" (the code is 482 913 elsewhere). The nav subtitle truncates. The search fields are still white. The Privacy & permissions card is clipped at the bottom. Help is docked, but it is highlighted as active. The "Works without internet" chip may overclaim.

Summary:
- No screen passes. Many claimed fixes did not land: Wi-Fi wording on Help Center, "Nothing leaves your device" on Activity, the eye logo on Ask Iris and Activity, the control labels on voice, and AI Hub's nav change. Ask Iris's "Stop generation"/"Waiting for your OK" removal is the only claim FIX_LOG itself flagged as unconfirmed.
- The nav subtitle truncation survives on Settings, AI Hub, Help Center and Ask Iris new. A duplicate or floating Help remains on Home, Ask Iris fixed and Devices.
- Regenerate AI Hub and immersive voice. The other seven need targeted edits; Settings and Help Center still need those edits.

## Result 3

Windows secondary lane, 17 screens, all viewed (none UNVIEWED). Most listed fixes did not land. Several in-place edits appear not to have persisted.

| screen | id (8) | verdict | remaining defects |
|---|---|---|---|
| Onboarding 3 | 17caae4d | FIX | Inline icons still in step list. 6th option not added, so the grid is uneven (5 cards). No optional note. Step 7 labelled "Download". |
| Onboarding 6 | 5e68b22c | FIX | Bare "Estimated" still on all 3 cards. Navy shell and green checks differ from step 3. |
| Onboarding 7 (new) | c4e80122 | FIX | "no data leaves your device" and invented "~6 minutes left". Step list still has icons. Window larger than steps 3 and 6, plus a search bar. |
| Onboarding 8 | 728f29bf | FIX | "We heard you" badge still there. "Say Hey Iris on your phone" is a wake-word claim. "Voice stays on this computer" is a privacy claim. Different sidebar header from the others. |
| Onboarding 9 | 53e3e478 | REGENERATE | Code is 482 917, not 482 913. "Check code 48-29" pill remains. Icons and checks remain. "Skip for now" is still the primary button. Nothing landed. |
| Setup recovery | b9ec8f92 | REGENERATE | The four extra error cards remain. No step list. "Save a report" link remains. "Internet connection dropped" wording remains. |
| Pairing modal | 69b9c395 | FIX | Code 482 913 is correct. A faint lighter strip is still visible at the bottom edge. Minor. |
| Privacy and security | 0aaa4cb1 | FIX | "Zero telemetry" and "No cloud accounts" badges remain. "Nothing is sent to external servers" copy. No eye logo in the nav header. Bottom of page cut off. |
| Notifications | 45e49865 | PASS | Nits only. No eye logo in the nav header. The top-right badge wraps to two lines. The volume slider track is faint. |
| Remote viewer | c1b7929b | REGENERATE | "IRIS Local Workspace" title and the "Private AI on your computer" badge remain. "encrypted LAN channels / No cloud relay" text remains. IRIS taskbar icon remains. Date 10/24/2025 remains. |
| File manager | 5c4e448e | FIX | Eye logo missing (green dot instead). DCIM / Camera chip wraps. File sizes and dates wrap ("620 KB", "5.2 MB"). Transfer filename truncated. |
| Camera and audio | dab33f5a | FIX | "over local Wi-Fi" copy. Output device name clipped ("...High Definition Au"). Nav subtitle wraps to two lines. Lower half of the page is empty. |
| Coding assistants | 358d2fa7 | FIX | Search placeholder clipped. Title, session name and Claude Code chip wrap. Activity is the highlighted nav item. Approve/Deny appears twice. Dangling bullet in the log header. No eye logo in the nav. |
| Updates | 686541bd | REGENERATE | Invented "v2.4.1", "May 2025", "Wi-Fi pairing", copyright 2025, "Last checked 9:41" and invented release notes. Tagline "Personal intelligence, beautifully connected." Two search bars. |
| AI and models | d3470e2f | FIX | Sizes are invented, and 5.2 GB differs from the onboarding "About 5 GB". "never leave your device" copy. No eye logo in the nav. Bottom of page cut off. |
| Personalization | 7f54fc11 | FIX | Nav subtitle truncated ("compu..."). Duplicate "Settings" and "Personalization" headings plus two search bars. Bottom of page cut off. |
| Companion | 017ab910 | FIX | "Hey Iris" wake-word claim in the "Show only when I call Iris" row. "Press the shortcut" implies a hotkey. Nav subtitle truncated. Bottom of page cut off. |

Summary:
- Only Notifications passes; no screen is clean on the shell rules. Most still lack the eye logo in the nav header or truncate the subtitle.
- Onboarding 9, setup recovery, remote viewer and Updates show no FIX_LOG fix and need regenerating. Onboarding 3, 6 and 8, Privacy and security, and Camera and audio need re-editing for the same reason.
- Copy violations still present: Wi-Fi, "no data leaves your device", "Zero telemetry", "No cloud accounts", Hey Iris, invented versions and dates, and the wrong code 482 917.
