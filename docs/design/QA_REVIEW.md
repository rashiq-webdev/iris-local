# Stitch QA review (2026-12-09)

Five parallel read-only reviewers viewed each screenshot. Verdicts: PASS / FIX (edit) / REGENERATE. Lane order: Windows core, Windows secondary, Android A, Android B, Website.

## Lane 1: Windows core

| Screen | id | Verdict | Defects |
|---|---|---|---|
| Home (IRIS Local — Official Website) | 6c067388 | FIX | Card says phone and PC connect "over your local network", which contradicts the private Tailscale/WireGuard link. Hero CTAs are live-looking buttons with no release behind them. Large empty gaps between sections. "Some features are experimental" pill is small and floats alone. The top nav has 6 links plus a CTA, and Help and FAQ are both listed. |
| Download | 036b6b43 | FIX | Step 3 says "over home Wi-Fi". "Notify me when the first release is ready" implies a signup that does not exist, so remove it. Windows and Android cards use identical copy, and "Android phone" gives no minimum version. Disabled buttons and the SmartScreen note are fine. |
| Features | e623e538 | FIX | "Remote PC screen viewer … over local Wi-Fi" is wrong. "Voice stays on your own devices" is an unverified claim. "Hey Iris on phone" is chipped Experimental, but the Help page presents it as a normal feature. Remote viewer, files, clipboard and Coding help are all marked Available, which needs checking against `website/app/features.ts`. "Honest status" is meta copy. The layout is otherwise clean. |
| Hardware advisor | 54d08947 | FIX | "No accounts or cloud servers required" is a "no cloud" style claim. "Start with Everyday AI (about 5 GB)" has an invented size. The right panel is cut mid-sentence in the slice, with the "Advanced" text running to the card edge, so check it live. "Estimated, not measured" is good. "Check my computer" is the primary button, but the Download CTA competes with it. |
| Privacy and security | 6f8a0ad3 | REGENERATE | Unsupported claims: "Zero telemetry", "No cloud accounts" and "No cloud accounts or telemetry required". "Settings > Delete my data" is unverified. The leaked designer note "Make no claims of certifications or compliance badges" appears as a bullet. "Screen viewing" permission copy is vague. The page also has an odd "Connection ready" label next to Privacy Mode. The first card text may be tight or clipped. |
| Help and FAQ | 42facb4e | FIX | The first FAQ says "both devices must be on the same Wi-Fi network for initial pairing", which conflicts with the private-link truth. "Offline speech" and "Hey Iris" imply a finished feature. "Get instant offline answers" overstates a deterministic KB search. The category grid is unbalanced, with 5 cards in 3 columns and an empty slot. Most FAQ items are collapsed, so the answers were not checked. |
| IRIS Connect | 6de5889e | REGENERATE | "Local Wi-Fi Direct" badge and a Wi-Fi diagram label. "No cloud accounts, no external servers, no internet required" is inaccurate. "Everything … right on your network" and "over local Wi-Fi" appear throughout. "Wireless trackpad" is fine, and the Experimental chip is correct. The Privacy Mode toggle is off while the text reads "Sharing ready", which is contradictory. The sub-nav shows Connect as active under a Features highlight, which is acceptable. |
| Community and Changelog | 0a9d77c8 | REGENERATE | "Public repository opens with the public beta" and the "View repository (opening with public beta)" button are false, because `rashiq-webdev/iris-local` is already public. Changelog dates "May / April / March 2025" are invented. Entries claim "Wi-Fi pairing", "screen-reader announcements" and "Tamil support", which are unverified claims. The "Example" chips make the page look like placeholder copy. |
| Product overview | 70bf7aa3 | FIX | "On-device voice processing" and "voice processing staying private on your devices" are unverified. "Never reading your screen" and the "No screen reading. Only active when you tap." card are unsupported. The demo content is "Q3_Financial_Report_2025.pdf" with an invented 4.2 GB model size and an invented "Hey Iris, what's on my calendar" example. The mock phone shows a 9:41 time. Steps 1–3 say "home Wi-Fi". The three tabs are shown stacked instead of switching. The "Android only" chip is correct. |

Nine of nine website screens were viewed (no UNVIEWED). I decoded each screenshot and read it in 1300px-tall slices at 50% scale, so text under about 12px is only approximately judged.

Cross-screen patterns:
1. Local Wi-Fi wording recurs on Home, Download, Features, Help, Connect, Changelog and Overview. It contradicts the Tailscale/WireGuard private link and needs one global copy pass.
2. The unsupported claims are "Zero telemetry", "No cloud accounts / no cloud servers", on-device voice, "never reads your screen", "Settings > Delete my data" and "offline answers". Privacy and Connect should be regenerated with the verified claim list.
3. Placeholder and invented content is spread across several screens: the Notify-me signup, the Changelog dates and "Example" chips, the "repo opens with beta" copy, the 5 GB and 4.2 GB sizes, and the leaked "Make no claims…" note. Nav, footer and card styling are consistent across all nine pages, and no iOS or iPad references appear.

## Lane 2: Windows secondary

| Screen | ID | Verdict | Defects |
|---|---|---|---|
| Android Home | 374f995f | PASS | The 5-item nav is correct and Home is highlighted. The header eye icon and hero eye are small, and the hero eye competes with the greeting. Priya and the Amma reminder are synthetic data and fine. |
| Android Home (refined) | 250f3dff | PASS | The eye is now the hero, the device chip is compact and the nav is correct. Nothing to fix. |
| Android Devices | 7f4c788034f6 | FIX | "Connection looks good" and "Having trouble connecting?" sit side by side and both wrap awkwardly. "Screen, files, and notifications allowed" implies screen access, so reword it. The "Trackpad and keyboard" tile has no Experimental marker, but the product trackpad is experimental. Nav is correct. |
| Remote PC viewer | b4531261 | FIX | The bottom control panel and Disconnect button cover the remote taskbar and clock. Desktop icons at the left edge are clipped ("Pr", "Bri"). Stop and Disconnect are redundant. "Windows may ask for your PC password" is odd copy. There is no Android nav, which is acceptable for a viewer. |
| Android Ask Iris | 9a9cea7b | REGENERATE | The approval card ("Iris wants to open Documents\Bills") is clipped and covered by the suggestion chips and composer. The final total appears before the approval, the same ordering bug as desktop. The "Looking in your Documents…" spinner and "Stop generation" show next to a finished answer. The suggestion chips are cut off on the right. The $ currency is inconsistent with the Indian persona. Nav is correct. |
| Android Help sheet (over Devices) | c82d8a3d | FIX | The "same Wi-Fi network" step is wrong because the link is a private Tailscale/WireGuard one. The "Works without internet" badge is unsupported, since the private link needs a network path. The deterministic KB framing ("From the IRIS guide") is good. The blurred background is fine. |
| Android pairing recovery | 852c4a53 | FIX | The subtitle says "both are on the same Wi-Fi", and the last word breaks onto its own line ("Wi-\nFi"). Wi-Fi is the wrong transport. "Camera allowed" is fine, since it is for QR scanning. The "4 of 10" progress bar is plausible. The layout is otherwise clean. |
| Android AI Hub | f7f2b25d | FIX | The nav highlights Ask Iris, but AI Hub should sit under Settings (known defect, still present). The "Advanced" tab is clipped, though it looks like a scroll row. The Estimated/Measured/Experimental legend text is small and low contrast. The disabled-looking grey Install on Advanced AI is ambiguous. |
| Android Activity | c393ddd8 | PASS | Nav is correct and the cards are clean. The filter chip row is clipped at the right edge, which is acceptable as a scroll row. Minor: "Processing on your phone" for the PDF summary conflicts with the PC-brain model, so check the wording. |
| Android Settings | c465c778 | FIX | "Up to date (v2.4.1)" is an invented version. "Local-only processing" is an unsupported absolute claim, since an optional cloud brain exists. The danger-zone subtitles are truncated ("preferen…", "hist…"). Nav is correct. The grouping and list are good and consistent with desktop. |
| Android offline + permission states | 07a8dcb0 | FIX | The designer labels "Offline mode", "Permission education" and "Voice & Privacy" have leaked into the UI. The header reads "Good morning" instead of a page title. "Your voice stays private" and "Never records in the background unless you turn on Hey Iris" are claims to verify. "Saved chats remain readable" is low-contrast grey. A tall two-state mock sits on a single screen with Ask Iris highlighted, which is acceptable. |

All 11 screens in the lane were viewed. None are UNVIEWED.

**Cross-screen patterns**
- Wi-Fi wording appears on the Help sheet and pairing recovery. It conflicts with the Tailscale/WireGuard link and needs one reviewed phrase in every place.
- Unsupported absolute privacy claims recur ("Works without internet", "Local-only processing", "stays private") along with the invented version v2.4.1. Reword or ground them in the product.
- Overlay and clipping problems repeat. Floating panels or composers cover content (Ask Iris approval, viewer taskbar), and subtitles truncate (Settings danger zone). Nav highlight is wrong on AI Hub.
- Home, Activity and Settings are consistent, with a correct 5-item nav and Aurora styling.

## Lane 3: Android A

| Screen | id | Verdict | Defects |
|---|---|---|---|
| Android splash, welcome, language | c6d284ba | PASS | "Your conversations stay on your devices" is risky given the optional cloud brain; soften. Three stacked sections on one tall frame is fine for a spec. Tamil note is accurate. |
| Android onboarding step 4, Connect your computer | ae7d005d | PASS | "Nothing is sent to us" is a loose absolute, so reword to "Your computer and phone connect over a private link". Scan button and 6-digit fallback are fine. Caption text is about 13px. |
| Android onboarding steps 3, 7, 8 | a17e56bd | FIX | Step 7 claims "Voice stays private on your device", "Listens locally without sending audio to the cloud" and a "Processing on your phone" chip; all unverified. Step 8 says Companion "Never reads your screen", which is an unsupported claim. The "Step N of 10" labels are small. Steps 3 and 7 repeat the "Voice" and "Connect my phone" wording. |
| Android onboarding steps 9, 10 | 85e4ab63 | FIX | The tour mock-up highlights Ask Iris and Devices as touching pills, and the callouts crowd and overlap the mock nav. The "It worked" button looks like a stray success state. The mock puts Help in a header icon, which doesn't match the footer-docked Help. The tour mock is cluttered. |
| Android Trackpad | 40a1b878 | PASS | Experimental chip kept. Nav has 5 items with Devices highlighted. "Scroll" label is about 12px. |
| Android Share files | 7155e428 | FIX | "over local Wi-Fi" is wrong; the link is Tailscale/WireGuard. Header chip "Private transfer" is acceptable. Synthetic filenames and dates (PXL_20250514, May 12) are fine as synthetic data. |
| Android Approve this? | 639a57f1 | FIX | The bottom 55% of the screen is empty. The high-risk variant and expanded Details are still missing. "Always ask for this kind of action" is a small, low-emphasis link and reads as plain text. Otherwise the layout is clean and the Activity nav highlight is right. |
| Voice: Error | d3bd18c6 | PASS | The control row is icon-only with no labels. The eye is dim and low contrast, which is intended. |
| Voice: Offline | 1ad73bab | FIX | The "Use phone-only mode" button may not exist in the product. The badge "Private AI on your computer" contradicts "Can't reach your PC". The two buttons are mismatched in height. The amber letter-spaced caps label is inconsistent with the other voice states. |
| Voice: Performing a task | 9b427d62 | PASS | The pending "Finishing" step is low contrast, and the same applies to the dimmed eye. The Stop button is smaller than the other actions. |
| Voice: Completed | 053fe6ae | PASS | "Summary ready in your Activity" is about 14px grey and low contrast. Buttons are slightly mismatched in height. |
| Voice: Interrupted | 94f12bff | PASS | The two subtitle lines ("You interrupted Iris" and "Iris is listening again") are redundant. The top badge is acceptable. |

No newer Android screens in STITCH_PROJECT.md fall in this lane. The clipboard, camera and models screens aren't listed, and the Android Home, Devices, AI Hub and similar screens belong to lane A. All 11 screens were viewed, so none are UNVIEWED.

Cross-screen patterns:
1. Privacy copy is overstated. "Private AI on your computer" stays on every voice state, even Offline, and the onboarding screens make "stays on device", "local" and "never reads your screen" claims. Use one verified phrase throughout.
2. Transport wording is wrong in places. Share files says "over local Wi-Fi", but the real link is a private Tailscale/WireGuard connection, so the wording needs to be consistent everywhere.
3. Onboarding screens are bundled several to a frame, and the voice screens have an icon-only control row. Small helper text sits around 12–13px, and several pending, secondary or dim elements are low contrast. Nav and Help dock are consistent: all five-item bars highlight correctly, with the step 10 tour mock-up as the exception.

## Lane 4: Android B

| Screen | id | Verdict | Defects |
|---|---|---|---|
| Home, first pass | ff8453c6 | REGENERATE | Eye is small and the lower third is empty. A floating Help button sits on top of the docked Help item. "Call Amma about Sunday ..." and "Ideas for a quiet weekend in..." are truncated. |
| Home, refined | a0ee1fd1 | REGENERATE | Content runs past 1440x900. The Approve button is cut at the bottom edge. The floating Help covers the "Continue conversation" arrow. Help appears twice. Reminder text is truncated. |
| Home, fitted | 359df879 | FIX | It fits and Help is docked. A second round Help icon still sits next to the footer Help. The approval card has a large empty gap. The reminder and conversation titles are still truncated. |
| Ask Iris, original | 6380c522 | REGENERATE | The floating Help covers Send. The answer appears before the folder approval and Stop generation shows at the same time. The "Private AI on your computer" subtitle is cut off in the sidebar. |
| Ask Iris, fixed | b56337be | FIX | Approval now comes before the answer and Send is clear. A redundant round Help icon sits beside footer Help. The sidebar header is plain text where Home has the eye logo. The Stop generation label and the "Waiting for your OK" caption read as a demo state. |
| Ask Iris, new conversation | 1684a0cf | FIX | Sidebar subtitle is truncated ("com..."). The heading says "What can I help with?" in first person while Home says "Iris". Sidebar and background are darker navy than Home. |
| Devices, original | aa004dea | REGENERATE | Visible designer note ("Empty state: ... shows a friendly 'Pair your first phone' card"). Sidebar subtitle is truncated. Help appears twice (nav list and floating). A Wi-Fi icon implies local Wi-Fi. |
| Devices, fixed | 513a153c | FIX | Note removed, nav widened, one Help. Help sits in the nav list instead of docked in the footer, unlike the other screens. The Wi-Fi icon on "Connected" is an unsupported transport hint. |
| Activity | 8c45d4bd | FIX | "Nothing leaves your device" is an absolute claim. Sidebar header is plain text without the eye logo. The detail panel is half empty. The "Private AI" badge is placed differently from other screens. |
| Settings (Appearance) | 428fefc5 | FIX | Sidebar subtitle truncated ("comp..."). The Settings list includes "Companion" and "Remote access" with no roadmap or Android-only marker. The page is cut at the bottom (scroll content). |
| Help Center and panel | 914040f7 | FIX | Search fields are bright white on a dark page, which is inconsistent with other screens. "Troubleshooting Wi-Fi pairing" is an unsupported transport. The panel says "Add device" where Devices says "Add another phone". "Privacy & permissions" is clipped at the bottom. The sidebar subtitle is truncated. Help highlight and "Works without internet" are correct. |
| AI Hub | a7addcf2 | FIX | Nav has 6 primary items. Fast AI shows "Install" while a Fast AI download is in progress at 38%. "Recommended for you" wraps to two lines inside its pill. The legend and the "Download size / You have 48 GB free" rows wrap awkwardly. Sidebar subtitle truncated. Sizes ("12 GB", "48 GB free") are synthetic. |
| Immersive voice (Windows) | c3b4700e | FIX | A row of state chips (Listening, Thinking, Speaking, Waiting for your OK, Reconnecting) looks like a leaked designer state switcher. Caption "Checking your local calendar for Thursday..." contradicts the Listening label. "Thursday" is an invented date. The four controls have no labels. The sidebar nav is absent, which is acceptable for immersive mode. |
| Voice Listening (Android) | b05d0f06 | FIX | Iris's reply ("You have a 10:00 AM team sync...") is shown while the label says LISTENING. This is the same known defect. Controls are unlabeled. |
| Voice Thinking | 65f47d80 | PASS | Clean, with a clear label and consistent chrome. Controls are unlabeled, as on every voice screen. |
| Voice Speaking | 2c476f21 | PASS | Reply is large and the user line is dimmed, which is correct. The "Tap to interrupt" chip is small but legible. |
| Voice Waiting for OK | 87929ba2 | FIX | The file goes to "Living-room PC" while Home and Activity send it to the Pixel 8. "Living-/room PC" breaks across lines. Otherwise good: amber label and "Nothing happens until you choose." |
| Voice Reconnecting | e5272f9b | PASS | Dimmed eye, amber label, and Try now / Keep waiting actions. |
| Concept A, Obsidian | 2ef02e50 | FIX | The Ctrl+1 to Ctrl+4 and Ctrl+K shortcuts are invented. The sidebar has no logo and a duplicate "Private AI" badge. Layout is a clean 5-item nav with Help in the footer. |
| Concept B, Everyday (light) | fc717e48 | FIX | Help is missing from the sidebar footer. The footer shows "Local Active / Running locally on PC" instead, which is invented chrome. The "Desktop Assistant" tagline differs from the others. No search bar. Bottom third is empty. This screen is the only light-mode Home. |
| Concept C, Aurora | 6ecb2ed8 | FIX | "Everything stays on your devices unless you choose otherwise" is a privacy claim. "Nearby on home Wi-Fi" and "Share documents or photos nearby" are unsupported local-Wi-Fi claims. There are 3 quick actions where the others have 4. The bottom cards sit at the edge. The dotted background lowers contrast. |

No screen was UNVIEWED.

**Cross-screen patterns**
1. Help is inconsistent. Some screens have a floating Help button plus the footer Help, one (Devices, fixed) puts Help in the nav list, and Concept B has no Help item.
2. The sidebar header is inconsistent. It is truncated ("comp...", "compu...") on Ask Iris new, Devices, Settings, Help and AI Hub. It is plain text without the eye logo on several screens. Backgrounds vary between teal-black, navy and white.
3. Unsupported claims recur: Wi-Fi and "nearby" wording (Devices, Help, Concept C), "Nothing leaves your device", invented shortcuts and sizes. Also a leaked designer note on the original Devices, a state-switcher row on immersive voice, and the Listening label showing a reply on the Android voice screen.

## Lane 5: Website

| Screen | id | Verdict | Defects |
|---|---|---|---|
| Onboarding 1 Welcome | f325673c | PASS | Full-bleed window with a plain step list, unlike the framed later steps. |
| Onboarding 3 What you need | 17caae4d | FIX | Titled "What You Need" in Stitch but the heading asks what Iris should help with. Sidebar style (icons, inline "Optional") differs from steps 1 and 5. Uneven option grid. |
| Onboarding 5 Check computer | 40550d28 | PASS | Different title-bar and sidebar tint from step 1. Small "Optional" labels. |
| Onboarding 6 Choose your AI | 5e68b22c | FIX | Each card ends in a bare "Estimated" with no value, so it reads as truncated. Different sidebar style again. |
| Onboarding 7 Setting up | 6ea618e6 | REGENERATE | App window fills only the top ~70% of the canvas, with a dead background band below. Full-bleed, unlike steps 3, 5, 6, 8 and 9. Unframed. |
| Onboarding 8 Voice | 728f29bf | FIX | "We heard you" is shown before anything is said. Toggle label "Use my voice? Voice stays on this computer" is confusing, and it contradicts the subtitle about saying Hey Iris on the phone. |
| Onboarding 9 Phone | 53e3e478 | FIX | Pairing code 482 917 and "Check code 48-29" differ from the 482 913 comparison code in the QR modal. "Skip for now" is the primary button over the actual task. Sidebar puts checks on the right with extra left icons. |
| Onboarding 10 Ready | 73d0bdaa | PASS | Sidebar style matches step 9, not steps 6 and 8. "1-minute tour" is a minor invented claim. |
| Setup recovery, download paused | b9ec8f92 | FIX | Four mutually exclusive error states (including "too old for this AI") are shown at once under the paused state. No setup sidebar. "Internet connection dropped" is asserted as fact. |
| Phone pairing QR modal | 69b9c395 | FIX | Code 482 913 conflicts with the onboarding code. Tailscale is named explicitly (acceptable). Canvas has a stray band at the bottom edge. The QR-only vs QR-or-compare decision is still open. |
| File manager | 5c4e448e | FIX | Size and date cells wrap ("620 / KB", "5.2 / MB"). "DCIM / Camera" tab wraps to two lines and misaligns the tab row. "Private transfer" shown twice. Dates and filenames are invented (PXL_20250514). Nav is 5 items, Devices highlighted, Help docked, all correct. |
| PC camera and audio | dab33f5a | FIX | "over local Wi-Fi" is wrong for the transport. Output device dropdown is clipped ("High Definition Au"). Lower half of the page is empty. |
| Coding assistants | 358d2fa7 | FIX | "Private AI on your computer" badge sits on Claude Code and Codex sessions, which is unsupported. Title and the "Claude Code" chip wrap badly. Search placeholder is clipped ("commanc"). Approve/Deny appears twice (card and log). Nav highlights Activity. |
| Updates and About | 686541bd | FIX | Invented "v2.4.1", "May 2025", copyright 2025 and "Wi-Fi pairing". Invented tagline and release notes ("16 GB RAM"). Title bar lacks the eye logo that other screens have. |
| Privacy and security (use this) | 0aaa4cb1 | FIX | "Zero telemetry" and "No cloud accounts" chips are unsupported. "Nothing is sent to external servers" contradicts the optional cloud brain. Settings list has 13 items. |
| Notifications (stale id; shows Notifications, not Privacy) | f79d40ec | REGENERATE | Content is now Notifications, so the STITCH_PROJECT.md note about it is wrong. Bright white search fields (contrast and style clash). Two stacked search bars. "Updates" toggle has no visible state. Sidebar title is clipped ("co..."). "7:00 AM" shows a cursor artifact. Superseded by 45e49865. |
| Notifications (use this) | 45e49865 | PASS | Minor: a dot on the active sub-nav item. No quiet-hours or vibration cards. |
| Notifications (older) | 6416f5c7 | FIX | Settings list (General, Privacy & Permissions, AI Models, ... About) differs from other screens. No sound card. Superseded by 45e49865. |
| AI and models (alternate) | b87cb4e3 | FIX | Different settings list (General, Devices & sync, About). "Private AI on your compu..." is clipped. Invented sizes. "never send data to the cloud" is overbroad. Download button is cropped at the bottom. Superseded by d3470e2f. |
| Personalization | 7f54fc11 | FIX | Heading appears twice ("Settings" then "Personalization"). Side list label is "CATEGORIES" instead of "SETTINGS". Sidebar title is clipped. Invented "Good evening, Priya". |
| Settings: Companion (roadmap) | 017ab910 | FIX | The ROADMAP banner says "coming soon", but the cards below show a live Enable toggle on, position picker and a "Hey Iris" shortcut. Controls should be disabled or hidden. "coming soon" is a timing promise. Sidebar title is clipped. |
| Companion Android, expanded | 9054d1b7 | FIX | The panel stacks five different states at once. "Allow Claude Code to continue?" is questionable for a phone Companion. The panel covers note content. Light notes background is inconsistent with the collapsed screen. |
| Companion Android, collapsed | 0b256ff5 | PASS | Orb is docked off the right edge, which is intentional. Dark notes background differs from the expanded screen. The compose button icon differs (pencil vs plus). |

Not in the project: Windows onboarding steps 2 (Language) and 4 (Setup type) were never created, though every sidebar lists them.

Cross-screen patterns:
1. Window chrome and sidebars vary across the onboarding steps (full-bleed vs framed, three sidebar styles), and the settings sub-lists on 6416f5c7 and b87cb4e3 do not match the canonical list. Step 7 (6ea618e6) is visibly broken.
2. The same unsupported copy recurs: "local Wi-Fi", "Zero telemetry", "No cloud accounts", "Nothing is sent to external servers", the "Private AI" badge on Claude Code sessions, and invented versions and dates (v2.4.1, May 2025). Pairing codes also disagree (482 913 vs 482 917 vs 48-29).
3. Layout flaws: wrapped or clipped labels (File Manager columns, "Realtek...Au", "commanc", "compu..."), cropped lower content, and stale or in-place-edited ids (f79d40ec now shows Notifications). Nav is correct on all main screens (5 items, Help docked).
