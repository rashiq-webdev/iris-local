# Jarvis Companion: implementation status

Created 2026-12-06 by the companion-docs lane. Every row is **Not started**: nothing was implemented or verified when this table was written. The integrator updates Status and Evidence (commit SHA, test id from TEST_PLAN.md, measurement file). Allowed statuses: Not started, In progress, Implemented (unverified), Verified (evidence linked), Blocked, Dropped. "Verified" needs evidence; code on a branch is at most "Implemented (unverified)".

Lane key: OV = companion-overlay, CO = companion-core, EV = companion-events, AC = companion-access, PE = companion-personal, DO = companion-docs, INT = integrator. Priorities are defined in PRODUCT_REQUIREMENTS.md.

| ID | Feature | Lane | Prio | Status | Evidence | Tests |
|---|---|---|---|---|---|---|
| F01 | Master switch, default off, unreachable when off | CO | P0 | Not started | | T01, T02 |
| F02 | Overlay permission flow and revocation handling | OV | P0 | Not started | | T03, T05 |
| F03 | Collapsed orb (small, non-focusable, orb-sized window) | OV | P1 | Not started | | T04, T06, T07 |
| F04 | Expanded command center | OV | P1 | Not started | | T08 |
| F05 | Compact chat | OV | P1 | Not started | | T15, T16 |
| F06 | Voice panel via `JarvisService` (no own mic) | OV | P1 | Not started | | T09, T53, T54, T55 |
| F07 | Personalised update panel | OV | P2 | Not started | | T33 |
| F08 | Approval panel (broker and phone confirm) | OV | P0 | Not started | | T13, T14, T24 |
| F09 | Task indicator | OV | P1 | Not started | | T08 |
| F10 | Unread count | OV | P1 | Not started | | T33 |
| F11 | Offline state | OV | P1 | Not started | | T16 |
| F12 | Emergency stop (works offline) | OV | P0 | Not started | | T61 |
| F13 | Gestures: tap, double-tap voice, long-press customise, drag/snap/dismiss, swipe minimise | OV | P1 | Not started | | T09-T12 |
| F14 | Accessibility alternatives for every gesture | OV | P1 | Not started | | T20, T21 |
| F15 | Customisation: name, appearance, accent, size, opacity, position, personality, language, voice, animation, notification style | PE/OV | P2 | Not started | | T10, T19 |
| F16 | Universal feature registry with real availability (Intelligence, Remote PC, Connect, Productivity, Safety) | CO | P1 | Not started | | T26 |
| F17 | Placement label: phone / PC / authorised cloud, never auto-cloud | CO/OV | P0 | Not started | | T17 |
| F18 | Event model and deterministic templates, no LLM per event | EV | P1 | Not started | | T27, T28 |
| F19 | Event sources: Claude/Codex done, task failed, approvals, reminders | EV | P1 | Not started | | T28 |
| F20 | Event sources: PC battery/storage/temperature, connect/disconnect, model download/benchmark, transfers, pairing, security | EV | P3 | Not started | | T28 |
| F21 | Notification policy: priority, dedupe, expiry, grouping, rate limit | CO | P1 | Not started | | T29-T32 |
| F22 | Read, snooze, dismiss | CO | P1 | Not started | | T33 |
| F23 | Quiet hours and system DND respect | CO | P1 | Not started | | T34, T35 |
| F24 | Event sync: ids, priority, expiry, read state, retry, offline queue, reconnect | CO | P2 | Not started | | T36, T38, T39 |
| F25 | Sync under Doze and standby (WorkManager decision) | CO | P2 | Not started | | T37 |
| F26 | Personal memory: inspect, edit, export, delete | PE | P2 | Not started | | T40 |
| F27 | Briefings | PE | P2 | Not started | | T41 |
| F28 | Quick Settings tile | AC | P2 | Not started | | T42 |
| F29 | Widget | AC | P2 | Not started | | T43 |
| F30 | Shortcuts | AC | P2 | Not started | | T44 |
| F31 | Share Sheet context action (untrusted content, confirm first) | AC | P2 | Not started | | T45, T46 |
| F32 | Wake-word hand-off | AC/OV | P3 | Not started | | T48 |
| F33 | Optional conversation bubbles | AC | P4 | Not started | | T49 |
| F34 | Assistant role evaluation (`ROLE_ASSISTANT`) | DO/INT | P4 | Not started | | none (decision memo only) |
| F35 | Permission broker routing for every companion action | CO | P0 | Not started | | T50 |
| F36 | Never self-enable permissions | OV/CO | P0 | Not started | | T52 |
| F37 | Redaction and no lock-screen leaks | CO/AC | P0 | Not started | | T47, T51 |
| F38 | Notification channels and POST_NOTIFICATIONS handling | CO | P1 | Not started | | T57, T58 |
| F39 | Lifecycle: FGS types unchanged, reuse microphone service, process-death behaviour | CO | P0 | Not started | | T55, T56 |
| F40 | Battery: event-driven, static idle, no new wake lock | CO/OV | P0 | Not started | | T22, T59 |
| F41 | Release-build benchmarks (B1-B12) | DO/INT | P0 | Not started | | T62 |
| F42 | Windows dashboard Companion section | INT (PC) | P2 | Not started | | T60 |
| F43 | Opt-in and feature gating until acceptance passes | CO/INT | P0 | Not started | | T01, T02, A1-A10 |
| F44 | Overlay audit (existing `Overlay.kt` vs orb) | OV | P1 | Not started | docs/companion/OVERLAY_AUDIT.md (written by OV) | |
| F45 | Threat model review | INT/reviewer | P0 | Not started | SECURITY_REVIEW.md section 5 | S01-S17 |
