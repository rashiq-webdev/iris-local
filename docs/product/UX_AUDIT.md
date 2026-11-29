# UX audit — Jarvis Desktop (Windows)

2026-11-28, Jarvis Desktop 2.0.0 (Tauri 2 + React 19), 1240×820 window, dark system theme. "Before" screenshots of every
section are kept on the owner's PC (`%LOCALAPPDATA%\OpenJarvisLocal\ux-audit\before\`), not in the repository: they show
the owner's devices, sessions and notifications. The Android app is audited separately (milestone C5).

## What works

- A real backend behind every screen; nothing is mocked.
- Colours already come from CSS variables (dark and light follow Windows), with focus outlines on buttons.
- Plain, honest copy: each card says what it does and its limits (e.g. Privacy Mode: "It needs the signed Virtual Display
  Driver"; local network "Off by default").
- Chat stays mounted while other sections are open, so a Live call survives navigation.
- The "Approval waiting" / "Coding agent asking" shortcuts in the sidebar.

## Findings (most important first)

| # | Finding | Where | Fix (milestone) |
|---|---|---|---|
| U1 | **Done 2026-11-28** (grouped nav, icons, collapsible groups, favourites, Ctrl+K). Was: **eleven flat sections, no grouping, icons or search.** Connect features (devices, files, notifications, phone screen) sit between AI and system items; nothing tells a new user where things are. | sidebar | Groups Home / Intelligence / Connect / Productivity / System, icons, collapsible groups, favourites, Ctrl+K search (C2) |
| U2 | **Done 2026-11-28** (ui/ask.tsx). Was: **browser pop-ups for decisions.** `window.confirm` / `window.prompt` for Privacy Mode, local network, calls and replies: unstyled, not themed, can't explain consequences well. | Devices, Notifications | Accessible dialog component (native `<dialog>`: focus trap, Esc, labelled) (C1) |
| U3 | **Done 2026-11-28** (devices strip, quick actions, no empty band, repeated steps merged). Was: **Overview wastes its top half and hides what matters.** A large empty band under "Ready"; activity is a bare numbered list; no connected-device summary or quick actions. | Overview | Status hero with state, quick actions, devices strip (C2/C3) |
| U4 | **Done 2026-11-28** (Settings > Appearance). Was: **no in-app theme choice.** Only the Windows light/dark preference; no AMOLED, no reduced-motion setting. | Settings | `data-theme` tokens: System / Light / Dark / AMOLED (+ optional cinematic), saved per user (C1) |
| U5 | **Partly done 2026-11-28** (card titles are real titles). Was: **weak hierarchy inside pages.** Every card title is the same small uppercase grey label; important states (Privacy Mode on, device online) look like the rest. | all | Type scale and status colours as tokens; state chips (C1) |
| U6 | **Done 2026-11-28** (tabs on My devices and Settings). Was: **long single-column pages.** My devices stacks pairing, Privacy Mode, LAN and every device card; Settings is one long list of radio rows. | Devices, Settings | Sub-navigation / tabs per page, compact device cards (C2) |
| U7 | **Done 2026-11-28** (switches, themed selects). Was: **native form controls** (checkboxes, select) don't match the theme. | Chat, Devices, Settings | Styled switch / select components (C1) |
| U8 | **Done 2026-11-28** (status pill + banner while disconnected). Was: **connection state is a tiny word at the bottom** ("Live" / "Reconnecting…"). | sidebar | Status in the header, with what is affected (C2) |
| U9 | **Partly done 2026-11-28** (tool cards). Was: **Chat lacks the brief's AI experience:** no streaming, tool cards, inline approvals were only added today; no history list. | Chat | Streaming + tool cards + history (C3, needs B5) |
| U10 | **Personal labels leak into the UI** (e.g. session names from folder names). Fine for the owner, but screenshots for the website need demo data. | Overview | Screenshot mode with sample data (E) |

## Accessibility checks to keep

Keyboard: every action reachable with Tab, visible focus, Esc closes dialogs. Screen reader: landmarks (`nav`,
`main`), `aria-current` on the open section (added), live regions for chat and status. Contrast: AA for body text
in every theme. Motion: honour `prefers-reduced-motion` and an in-app switch.
