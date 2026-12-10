# UI/UX audit

Two parts: the product as it exists, and the generated designs.

## Existing product (from the repository inventory)
- Desktop has about 15 views in four groups. A new user meets Intelligence, Connect, Productivity and System before finding the one thing they want. Technical terms appear early (AI Hub shows GPU, RAM, disk; brain profiles named reflex, lite, deep).
- Android already has five tabs and a setup flow of up to 14 steps. Docs for onboarding are stale against the code (they say not started; the code has it). Tamil resources are not present on Android.
- The Help assistant is deterministic search over a guide, which is honest and works offline. The UI should not present it as a chat model.
- Naming is mid-rename: some tabs and strings still say the old name.
- Single-device testing only (one PC, one phone), per KNOWN_LIMITATIONS.md.

## Generated designs, what I viewed
- Home: strong hierarchy; the eye as hero works. First draft had a tiny eye and an empty lower third; the Help button overlapped a card. Fixed in the next version.
- Ask Iris: clear layout; first draft showed an answer before the permission it asked for, and the Help button covered Send. Fixed.
- Devices: plain and easy; first draft leaked a designer note into the UI, truncated the nav header and showed Help twice. Fixed.
- Android Home: clear single primary action (Start voice conversation), good approval card with Approve / Not now, five-tab bar. The eye is a small corner mark here, not the hero as on desktop; the page is long (about 2.4 screens tall) with six stacked blocks, so on a real phone the approval and reminder sit below the fold. Decide whether the mobile Home should lead with the eye or stay action-first, and cut or collapse blocks.
- Voice Listening: calm and legible; showed Iris's reply under a "Listening" label. Other states generated to separate this.

## Not checked
Contrast values were not measured; screens claim AA but I did not run a contrast tool. Tamil and long-string layouts, larger system fonts, TalkBack order, keyboard navigation and reduced-motion behaviour were not tested on any design. Many generated screens were not viewed pixel by pixel (see SCREEN_INVENTORY.md).

## Design QA findings, 2026-12-09

Two QA passes over ~110 Stitch screens (QA_REVIEW.md, QA_REVIEW_2.md). Recurring problems the production UI must also avoid:
- Help appearing twice (floating plus docked) or inside the nav list; one docked Help item only.
- Truncated nav subtitle 'Private AI on your computer'; nav needs enough width and the eye logo.
- Six primary nav items (AI Hub); keep five, move AI Hub under Settings.
- Unsupported copy: Wi-Fi/LAN/nearby, 'nothing leaves your device', 'zero telemetry', 'no cloud', wake-word, invented shortcuts, versions, dates, sizes. Replace with verified product facts.
- Inconsistent pairing code (482 913 vs 482 917) and device names (Living-room PC vs Pixel 8).
- Voice screens showing a reply under a Listening label; unlabeled icon-only controls.
- Settings lists differing between screens; settings entries for Windows Companion although Companion is Android-only.
- Tooling lesson: edit_screens in place did not persist; regenerate as new screens and verify via the screen HTML.
- CORRECTION 2026-12-09: the 'keep five items' and 'no Wi-Fi/wake word/shortcuts' points above are superseded by COPY_RULES.md and the owner's AI Hub top-level decision (six Windows items).
