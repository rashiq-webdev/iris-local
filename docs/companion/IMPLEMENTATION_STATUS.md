# Jarvis Companion: implementation status

Created 2026-12-06 by the companion-docs lane. Updated 2026-12-07: statuses reflect the code on main and the evidence in EMULATOR_TEST_REPORT.md and DEVICE_TEST_REPORT.md. Rows marked "real phone" were exercised on the owner's phone in the Phase 1 device run (DEVICE_TEST_REPORT.md); unmarked "emulator only" rows were not covered on the phone. The integrator updates Status and Evidence (commit SHA, test id from TEST_PLAN.md, measurement file). Allowed statuses: Not started, In progress, Implemented (unverified), Verified (evidence linked), Blocked, Dropped. "Verified" needs evidence; code on a branch is at most "Implemented (unverified)".

Lane key: OV = companion-overlay, CO = companion-core, EV = companion-events, AC = companion-access, PE = companion-personal, DO = companion-docs, INT = integrator. Priorities are defined in PRODUCT_REQUIREMENTS.md.

| ID | Feature | Lane | Prio | Status | Evidence | Tests |
|---|---|---|---|---|---|---|
| F01 | Master switch, default off, unreachable when off | CO | P0 | Verified on the real phone, 2026-12-07: enabled and disabled through the PC feature route | | T01, T02 |
| F02 | Overlay permission flow and revocation handling | OV | P0 | Overlay grant verified on the phone; revoke-while-shown NOT TESTED (appops set is denied to adb on this ROM) | | T03, T05 |
| F03 | Collapsed orb (small, non-focusable, orb-sized window) | OV | P1 | Verified on the real phone, 2026-12-07: orb outside the app, drag, snap, dismiss and re-enable on the phone | | T04, T06, T07 |
| F04 | Expanded command center | OV | P1 | Verified on the real phone, 2026-12-07: panel tiles run against the real PC | | T08 |
| F05 | Compact chat | OV | P1 | Verified on the real phone, 2026-12-07: typed chat answered on the phone ("Two plus two is four."), Stop works | | T15, T16 |
| F06 | Voice panel via `JarvisService` (no own mic) | OV | P1 | Verified on emulator only (not on the real phone) | | T09, T53, T54, T55 |
| F07 | Personalised update panel | OV | P2 | Implemented; unit tests only, not verified on a device | | T33 |
| F08 | Approval panel (broker and phone confirm) | OV | P0 | Verified on emulator only (not on the real phone) | | T13, T14, T24 |
| F09 | Task indicator | OV | P1 | Verified on emulator only (not on the real phone) | | T08 |
| F10 | Unread count | OV | P1 | Verified on emulator only (not on the real phone) | | T33 |
| F11 | Offline state | OV | P1 | Verified on emulator only (not on the real phone) | | T16 |
| F12 | Emergency stop (works offline) | OV | P0 | Verified on emulator only (not on the real phone) | | T61 |
| F13 | Gestures: tap, double-tap voice, long-press customise, drag/snap/dismiss, swipe minimise | OV | P1 | Partly verified on the real phone (drag, snap, dismiss, long-press customise, Back closes panel); double-tap voice and swipe minimise are owner steps | | T09-T12 |
| F14 | Accessibility alternatives for every gesture | OV | P1 | Implemented; unit tests only, not verified on a device | | T20, T21 |
| F15 | Customisation: name, appearance, accent, size, opacity, position, personality, language, voice, animation, notification style | PE/OV | P2 | Implemented; unit tests only, not verified on a device | | T10, T19 |
| F16 | Universal feature registry with real availability (Intelligence, Remote PC, Connect, Productivity, Safety) | CO | P1 | Verified on the real phone, 2026-12-07: tile deep link and grants greying (F-4) on the phone | | T26 |
| F17 | Placement label: phone / PC / authorised cloud, never auto-cloud | CO/OV | P0 | Verified on the real phone, 2026-12-07: placement hint in the panel and "Thinking on the phone" card | | T17 |
| F18 | Event model and deterministic templates, no LLM per event | EV | P1 | Implemented; unit tests only, not verified on a device | | T27, T28 |
| F19 | Event sources: Claude/Codex done, task failed, approvals, reminders | EV | P1 | Implemented; unit tests only, not verified on a device | | T28 |
| F20 | Event sources: PC battery/storage/temperature, connect/disconnect, model download/benchmark, transfers, pairing, security | EV | P3 | Implemented on the PC (`jarvis_core/companion_sources.py`; the old "Not done" was stale); unit tests only, not verified on a device | `tests/test_companion_events.py` | T28 |
| F21 | Notification policy: priority, dedupe, expiry, grouping, rate limit | CO | P1 | Verified on the real phone, 2026-12-07: dedupe, DND hold and release, grouping on the phone | | T29-T32 |
| F22 | Read, snooze, dismiss | CO | P1 | Verified on emulator only (not on the real phone). 2026-12-22: a snoozed update now plans its own return on the phone and comes back with the PC off (`NotifyWake`, `CompanionWakeWorker`); the timing rule has unit tests, the WorkManager scheduling itself is only compiled, and neither is verified on a device (timing is inexact: Doze may delay it) | `NotifyWakeTest`, `EventSyncTest` | T33 |
| F23 | Quiet hours and system DND respect | CO | P1 | Implemented; unit tests only, not verified on a device. 2026-12-22: held updates also plan a pass at the end of quiet hours (unit tests only). Gap: the app has no control to set quiet hours, so they are off for everyone | | T34, T35 |
| F24 | Event sync: ids, priority, expiry, read state, retry, offline queue, reconnect | CO | P2 | Implemented; unit tests only, not verified on a device | | T36, T38, T39 |
| F25 | Sync under Doze and standby (WorkManager decision) | CO | P2 | Implemented; unit tests only, not verified on a device | | T37 |
| F26 | Personal memory: inspect, edit, export, delete | PE | P2 | Implemented; unit tests only, not verified on a device | | T40 |
| F27 | Briefings | PE | P2 | Implemented; unit tests only, not verified on a device | | T41 |
| F28 | Quick Settings tile | AC | P2 | Verified on emulator only (not on the real phone) | | T42 |
| F29 | Widget | AC | P2 | Verified on emulator only (not on the real phone) | | T43 |
| F30 | Shortcuts | AC | P2 | Verified on emulator only (not on the real phone) | | T44 |
| F31 | Share Sheet context action (untrusted content, confirm first) | AC | P2 | Verified on the real phone, 2026-12-07: hostile text summarised, stopped at the confirm screen | | T45, T46 |
| F32 | Wake-word hand-off | AC/OV | P3 | Implemented; unit tests only, not verified on a device | | T48 |
| F33 | Optional conversation bubbles | AC | P4 | Not done | | T49 |
| F34 | Assistant role evaluation (`ROLE_ASSISTANT`) | DO/INT | P4 | Not done | | none (decision memo only) |
| F35 | Permission broker routing for every companion action | CO | P0 | Verified on emulator only (not on the real phone) | | T50 |
| F36 | Never self-enable permissions | OV/CO | P0 | Verified on emulator only (not on the real phone) | | T52 |
| F37 | Redaction and no lock-screen leaks | CO/AC | P0 | Verified on the real phone, 2026-12-07: private notifications show a redacted public version | | T47, T51 |
| F38 | Notification channels and POST_NOTIFICATIONS handling | CO | P1 | Verified on emulator only (not on the real phone) | | T57, T58 |
| F39 | Lifecycle: FGS types unchanged, reuse microphone service, process-death behaviour | CO | P0 | Verified on the real phone, 2026-12-07: update in place keeps config; force-stop and OEM kill recover on app open | | T55, T56 |
| F40 | Battery: event-driven, static idle, no new wake lock | CO/OV | P0 | Partly measured on the real phone (single A/B run, USB powered): one mic client, no new wake lock, listener reused; real drain needs the owner 24 h run (BATTERY_BENCHMARKS.md section 7) | | T22, T59 |
| F41 | Release-build benchmarks (B1-B12) | DO/INT | P0 | Implemented; unit tests only, not verified on a device | | T62 |
| F42 | Windows dashboard Companion section | INT (PC) | P2 | Implemented; unit tests only, not verified on a device | | T60 |
| F43 | Opt-in and feature gating until acceptance passes | CO/INT | P0 | Verified on emulator only (not on the real phone) | | T01, T02, A1-A10 |
| F44 | Overlay audit (existing `Overlay.kt` vs orb) | OV | P1 | Verified on emulator only (not on the real phone) | docs/companion/OVERLAY_AUDIT.md (written by OV) | |
| F45 | Threat model review | INT/reviewer | P0 | Verified on emulator only (not on the real phone) | SECURITY_REVIEW.md section 5 | S01-S17 |
