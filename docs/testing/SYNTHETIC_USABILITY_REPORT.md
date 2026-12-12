# Synthetic usability report (Android app, five personas)

Date: 2026-12-11. Surface: native Android app on the emulator (emulator-5554, 1080x2400, 420 dpi), PC
deliberately unreachable. Windows app and website were not run through personas (Windows WebDriver is not
set up; the website got an automated audit instead, see `AUTOMATED_TESTING_LAB.md`).

## Evidence label

**AI-simulated, emulator.** Each persona was a separate AI agent that saw only the persona description, the
task wording, the visible-UI text and screenshots (no source, routes or docs). This is a screening tool for
finding defects cheaply. It is **not** human data: no human timing or satisfaction is claimed, a model is
more patient and more literate than a real beginner in some ways and less in others, and an AI cannot
judge Tamil naturalness. Real testers are still required (see `REMAINING_HUMAN_VALIDATION.md`).

Builds: Persona 1 and 5 ran on the build before 2444528 (no Stop control on Home, wrapped nav labels).
Personas 2, 3 and 4 ran on 2444528. Per-persona logs (`p<N>.jsonl`), screenshots and findings files are in
`%LOCALAPPDATA%\OpenJarvisLocal\lab-runs` (not committed).

| # | Persona | Tasks | Fully done | Partial | Gave up |
|---|---|---|---|---|---|
| 1 | Asha, 58, beginner | 10 | see p1_findings | | |
| 2 | Karthik, 24, phone-first | 11 | 1, 4, 5, 6, 8 | 2, 3, 7, 9 | 10, 11 |
| 3 | Meena, 41, computer user, no AI | 8 | 6 | 1-4, 7 | 5, 8 |
| 4 | Selvam, 52, Tamil, little English | 7 | | 3, 5, 6 (task 1 and 7 were observation tasks) | 2 (no app-wide Tamil setting), 4 |
| 5 | Accessibility (large text, screen reader) | 10 | see p5_findings | | |

Counts for personas 1 and 5 are in their findings files; I have not restated them here to avoid drift.

## Defects that several personas hit independently (highest confidence)

1. **Contradictory connection status.** Home "Not connected / Offline", Devices "Paired with your PC",
   Add PC "Connected / Everything you chose is set up", Help "The PC answered". (Personas 1, 2, 5.)
2. **No pairing flow.** "Connect PC" and "Add PC" do not start step-by-step pairing; Add PC opens a setup
   status page. (1, 2, 4.)
3. **Silent failure when the PC is offline.** Voice tile does nothing, Ask Send gives no bubble or queue
   state, "Test private link" and "Retry now" give no feedback, Devices and Files sit on "Loading...",
   Iris Live says "Ready". (1, 2, 3.)
4. **Help does not help.** No "how to connect the phone" article; "PC disconnected" and "Pairing failed"
   open the same diagnostic text; jargon (Tailscale, WireGuard, certificate, "My devices" that does not
   match the phone's "Devices" tab). (1, 2, 3, 4.)
5. **No history, no data deletion, no unpair/forget PC.** (2, 3.) A trust gap for privacy-worried users.
6. **Emergency stop.** Before 2444528 there was none when the PC was unreachable (1, 5). Now present and
   working, but low contrast, a pause icon, Home only, and no lasting "stopped" state (2, 3, 4).
7. **Language.** No app-wide Tamil. Native screens are English only; the Tamil toggle covers two help
   articles and shows English review notes beside them. Voice overlay feedback is English. (4.)
8. **Privacy wording is buried and has loopholes.** The clearest statements ("Your data folder is on your
   PC, not on this phone") are inside Help. Elsewhere: "unless you chose a cloud brain", and no screen
   shows whether cloud AI is on. (3.)
9. **Home does not say what Iris does**, and offers no example questions. (3, 1.)

## Smaller defects

- Touch targets under 48 dp: Help "EN" toggle (124x123 px), voice-overlay close X (~100 px), Activity
  filter chip (68 px wide), clipped "Try again" (80 px tall) and last status row (~93 px).
- Unlabeled controls found by the screen-reader persona: Help search field, "Show Companion updates from
  my PC" switch, some Home/Devices cards.
- Companion orb wording ("Orb: Paused", "On, but hidden") contradicts the "Show the orb" switch.
- "Hey Iris" listening is on by default and a green mic indicator appears at launch with no explanation.
- Android permission rows open system settings without warning; raw keys such as
  "permission: battery_optimization" leak into the status checker.
- Subtitles truncated with "..."; Settings nav pill touches the right screen edge.

## Fixed in this sprint

- Stop control reachable with the PC offline (Home, commit 2444528) and bottom-nav labels single-line at
  1.5x text (checked on the emulator).
- Permission explanations and a slow-load hint (commit 6824610).

## Not found (things that worked)

Voice tile starts listening and is easy to find; microphone permission text is plain ("Lets Iris hear you
when you talk to it."); touch targets are mostly 126 px or larger; Settings permission rows explain why.

## Suggested order for fixes (owner to confirm)

1. One status vocabulary used on Home, Devices, Setup and Help (single source of truth in the UI code).
2. A real pairing screen behind Connect PC / Add PC.
3. Visible result for every offline action (queued, failed with a reason, or disabled with an explanation).
4. A "Connect your phone" Help article in plain words; split "pairing failed" from "PC disconnected".
5. Privacy and data screen: what stays on the PC, whether cloud AI is on, clear history, forget PC.
6. Stop control contrast and persistence.
7. Tamil native screens: needs your go-ahead and a native reviewer (about 280 strings).

## Round 2: before and after (personas 2 and 3 re-run)

Evidence label: AI-simulated personas, emulator, paired to a switched-off mock PC, build 6071e9a
(later fixes verified separately by screen checks). One pass each, so treat as hypotheses.

| Persona | Round 1 | Round 2 |
|---|---|---|
| 2 | see round-1 findings | completed 7 of 11 tasks (1, 2, 4, 5, 6, 7, 8); partial 3, 9, 10; gave up 11 |
| 3 | see round-1 findings | completed 3 (1, 2, 5); partial 3, 4, 6, 8; gave up 7 |

Fixed after round 2 (local commits 2f148fa, a68516b):
- Mic denied: Voice now opens a dialog with "Open settings" instead of a toast.
- Companion screen wording ("Android permission: allowed", "Hidden by you").
- Settings Voice row explains when the microphone is not allowed.
- Files screen says how to send a file to the PC (Share, then Iris).
- Settings has a "Your data and privacy" row that opens the real privacy screen; the old row is labelled "Android permissions".
- Home Wi-Fi wording: optional, works only if switched on at the PC.
- Ask tab empty state offers three example prompts.

Still open: "Test private link" and "Retry now" give no visible result; "Could not load" cards give no
reason; the connect article opens with jargon (Tailscale); no PC-side permissions explanation;
no history screen; small touch targets (Help language chip, Back/Close/Send/Talk about 63 px,
Devices "PC status" row 37 px); Settings keeps its scroll position.

Screen-checked on the emulator: Settings privacy row opens the privacy screen; Ask examples are
shown. Not yet re-checked on screen: mic dialog, Companion heading, Files hint.

## Limits

Five personas, one pass each, one emulator, PC offline throughout. Online behaviour (successful pairing,
real replies, Iris Live) was not exercised in these runs. Findings are hypotheses about real users until
confirmed with people.
