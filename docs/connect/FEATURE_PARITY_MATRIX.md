# Jarvis Connect: feature-parity matrix

> **Snapshot from 2026-11-27 (before Connect was built).** The Jarvis status column shows where things stood then; many rows marked Missing are now built. Current status: docs/connect/IMPLEMENTATION_STATUS.md and docs/product/IMPLEMENTATION_STATUS.md.

Reference: OPPO **O+ Connect**, researched 2026-11-27. "Official" means the strings in OPPO's own site bundle or other OPPO pages; "3P" means press or forum reports. Jarvis status uses the brief's classes:
- **Implemented**
- **Partial** (partly implemented)
- **Improve** (requires improvement)
- **Missing**
- **Platform-restricted**
- **Needs driver** (requires a native driver)
- **Needs device** (requires real-device verification)

**O+ Connect scope (official):**
- **Devices:** OPPO, OnePlus and realme phones and tablets on ColorOS / OxygenOS 15.0.1+ or realme UI 6.0+, connecting to Windows 10+ and macOS 10.14+.
- **Connection:** discovery and authentication go through the brand account plus same-Wi-Fi discovery; remote control goes through OPPO's servers.
- **Regions:** in the EU, US, India and UK, only connection, remote control and file management are offered.

**Jarvis Connect scope:**
- any Android 8+ phone;
- local-first: no account, no cloud;
- Tailscale for away-from-home use.

| # | Feature | O+ Connect (source) | Jarvis today | Status | Milestone |
|---|---|---|---|---|---|
| 1 | Discover and pair devices | Account + same Wi-Fi auto-connect; manual QR (official/3P) | Device key after PIN sign-in over Tailscale; no LAN discovery, QR or capabilities | Partial | C1, C2 |
| 2 | Device list with battery and status | Not documented | Name, created, expiry, last seen | Partial | C1 |
| 3 | Per-device permissions, trust, revoke | Account-level; remote control opt-in on the PC (3P) | Revoke only; every device has the same rights | Partial | C1 |
| 4 | Remote PC control from the phone (view + input) | Yes, through OPPO servers; touch, virtual mouse and keyboard, shortcuts (official/3P) | Tile stream (7–9 fps over the relay), click/scroll/type/keys, cross-account | Improve | C3 |
| 5 | Remote control from anywhere | Yes (official) | Yes, through Tailscale (no vendor server) | Implemented | — |
| 6 | Privacy Mode (screen off while controlled, lock after disconnect) | Yes, mechanism undocumented (OPPO exec quote via IT Home, 3P) | none | Missing; **Needs driver** on Windows Home | C4 |
| 7 | Auto-unlock the PC for remote sessions | Saves the PC password (3P, Nov 2026) | Personal unlock agent (DPAPI PIN) exists | Out of scope for Connect: the brief forbids storing Windows credentials. The personal feature stays separate and off by default. | — |
| 8 | Browse and manage phone files from the PC | Yes (official) | ADB pull/push only | Missing (standard); Partial (ADB) | C5 |
| 9 | Browse and download PC files from the phone, also remotely | Yes (official) | none for the phone (PC file tools are for the agent) | Missing | C5 |
| 10 | File transfer, drag and drop | Yes (official) | ADB push/pull | Missing | C5 |
| 11 | Phone screen mirroring on the PC | Yes (official) | scrcpy launcher tool (scrcpy not installed) | Partial; **Needs device** | C8 |
| 12 | Phone app windows on the PC (up to 3–5) | Yes (official / 3P) | none | Platform-restricted: OEM-only APIs; generic Android gets full-screen mirroring | C8 |
| 13 | Control the phone from the PC (mouse/keyboard on the mirror) | Yes (official) | ADB tap/swipe/type tools | Partial | C8, C11 |
| 14 | PC screen extend/mirror to a tablet | Yes, tablets, with stylus handwriting (official) | none | Missing; **Needs driver** | C12 |
| 15 | Keyboard and mouse sharing, drag across devices | Yes, tablets and foldables (official) | none | Missing | C11 |
| 16 | Clipboard sync | Yes (official) | Text and links both ways (C7: on request from the phone; the PC's copies by themselves when switched on) | Partial: images go as files (C5), not through the clipboard; Platform-restricted (Android reads the clipboard only while the app is in front) | C7 |
| 17 | Phone notifications on the PC | Yes, incl. verification codes (official) | none (PC → phone alerts exist) | Missing | C6 |
| 18 | Calls on the PC (answer, audio switching) | Legacy app: make/receive calls, switch audio, no recording (official-other) | C10: dial, answer, decline and hang up from Jarvis Desktop (with the phone's switch); ringing shown on the PC | Partial: call audio stays on the phone (C13); Platform-restricted (call audio) | C10 |
| 19 | SMS from the PC | Unconfirmed | C10: reply from the PC through any notification's own reply action (SMS, WhatsApp...) | Partial: no new SMS (Android and Play restrict sending SMS) | C10 |
| 20 | Audio routing (PC ↔ phone) | Only call audio documented | Phone voice → PC (requests); PC speech → phone (replies) | Partial | C13 |
| 21 | Phone as webcam or microphone | Not documented | none | Missing; **Needs driver** (virtual camera/audio) | C14 |
| 22 | Continuity / handoff (app relay, open on the other device) | App Relay mainly phone ↔ tablet (official-other) | none | Missing | C9 |
| 23 | Notes and calendar sync, vendor assistant on the PC | Notes/Calendar, Breeno (China build) (official) | Jarvis assistant on both devices; memory and notes | Jarvis-native equivalent (different scope) | — |
| 24 | AI-driven device automation | not described | The agent already has Android, desktop, screen and file tools behind the broker | Partial (Jarvis differentiator) | C15 |

**Main differences by design:**
- Jarvis needs no vendor account or vendor servers. Remote access goes over the user's own Tailscale.
- It works with any Android phone, not just one brand.
- The assistant can act on every capability, subject to approvals.
- Credentials for auto-unlock are never stored for Connect.
