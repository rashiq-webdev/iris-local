# Jarvis Companion: product requirements

Status: draft, 2026-12-06 (companion-docs lane). Facts about Android are in ANDROID_PERMISSIONS.md; this file says what we build and what counts as done.

## 1. What it is

An optional floating orb on the phone (Android overlay window) that gives one-tap access to Jarvis from any app, shows proactive updates that Jarvis already knows about
(Claude/Codex finished, a task failed, an approval is waiting, a reminder, PC battery/storage/temperature, a device connected or disconnected, model download done,
file transfer done, pairing, security), and lets the user talk, type, approve or stop. It is a front end to what Jarvis already does: the PC permission broker
(`permissions.py`, `run_request()` channels), `PcClient`, `PhoneBrain`, `JarvisService` and `Overlay.kt`. It is **off by default** and **not part of the public beta unless it passes the acceptance tests**.

## 2. Goals

1. One small, optional entry point to Jarvis that works over other apps and also without any overlay permission (tile, widget, shortcuts, notifications, Share Sheet).
2. Local-first, deterministic updates: events come from state Jarvis already has; text comes from fixed templates; **no LLM call per event**.
3. The user is always told where an action runs: on the phone, on the PC, or on an explicitly authorised cloud model. Nothing moves to the cloud automatically.
4. The same security rules as everywhere else: one permission broker, confirmation for consequential actions, redaction, no lock-screen leaks, and the orb can never turn on a permission by itself.
5. Static when idle: no polling loop, no wake lock, no running animation while collapsed. Measured on a release build before it is allowed on.
6. Personal and inspectable: name, look, personality and what Jarvis remembers are editable, exportable and deletable by the user.

## 3. Non-goals

- Continuous screen reading, accessibility-based context gathering, or watching other apps (explicitly excluded). Context comes only from an explicit Share Sheet action or an explicit user request.
- Replacing the Google/Gemini assistant or holding the assistant role in the first build (evaluated later, P4).
- Reading other apps' notifications for the orb (the Connect C6 listener stays a separate, off-by-default feature).
- A new foreground service or a second microphone owner.
- Cloud sync of personal memory or events through any server other than the user's own PC.
- iOS, Wear OS, or a new account system.
- Marketing surfaces, onboarding videos, or telemetry.

## 4. Personas

| Persona | Needs | Constraint |
|---|---|---|
| Owner, hands-free (phone plus smart glasses plus a Windows PC) | start voice from anywhere, see "Codex finished", approve or stop remotely | will not accept battery drain or surprise permission prompts |
| Public beta user | install, pair, use Jarvis; never enables the companion | the companion must be invisible and cost nothing when off |
| User who relies on TalkBack or reduced motion | every orb action available without drag/long-press gestures | gestures need equivalents; no required animation |
| Reviewer / security tester | can inspect what is stored and sent, and can prove it stops | stop works with no network; threat model in SECURITY_REVIEW.md |

## 5. Acceptance criteria

The brief given to this lane contained the sentence "the final acceptance criteria 1-10" but the abridged text did not list them. The ten below are **derived by the docs lane from the brief's requirement list**; the integrator must reconcile them with the original numbering before sign-off.

| # | Criterion (all must be demonstrated with evidence, see TEST_PLAN.md) |
|---|---|
| A1 | The companion is off by default; with it off, a release build has no overlay window, no extra service, no extra wake lock and no measurable idle cost vs. the baseline |
| A2 | The orb appears only with the user's switch on and "Display over other apps" granted; denial or revocation degrades to tile/widget/notifications without a crash |
| A3 | Collapsed orb is non-focusable and does not block touches outside its bounds; expanded states (command center, chat, voice, update panel, approval panel) work; unread count, task indicator, offline state and emergency stop work |
| A4 | Tap, double-tap, long-press, drag/snap/dismiss and swipe-minimise work, and every gesture has a non-gesture alternative |
| A5 | Proactive events are generated from local state with deterministic templates (no LLM call), de-duplicated, expiring, grouped and rate-limited, with read/snooze/dismiss and quiet hours, and they sync with ids, priority, expiry, read state, retry, offline queue and reconnect |
| A6 | Every consequential action goes through the same PC permission broker or the phone confirmation, shows where it runs (phone, PC, authorised cloud), and is never silently sent to the cloud |
| A7 | The orb cannot enable any Android permission or accessibility service itself; redaction applies; nothing sensitive shows on the lock screen |
| A8 | The microphone has one owner (`JarvisService`); a visible orb never keeps it on; a Live call, wake listening and orb voice never conflict |
| A9 | Outside-app access works: Quick Settings tile, widget, shortcuts, Share Sheet context action (external content treated as untrusted); optional bubbles; wake word where already supported |
| A10 | Release-build measurements exist for idle CPU, memory, screen-off drain, overlay start, shortcut and notification latency, animation smoothness and service reliability, with no regression vs. the recorded baseline; the Windows dashboard has a Companion section; personal memory can be inspected, edited, exported and deleted |

## 6. Priorities

| P | Meaning | Contents |
|---|---|---|
| P0 | Safety and gating; nothing ships without it | feature flag default off; emergency stop; permission-broker routing; redaction; no second mic owner; no lock-screen leak; denial/revocation handling; release-build idle check |
| P1 | Core usable slice | collapsed/expanded orb, tap/long-press/drag/dismiss, feature registry with real availability, event store, deterministic templates, notification policy (priority, dedupe, expiry, rate limit, read/snooze/dismiss, quiet hours), offline state, approval panel, task indicator, unread count, accessibility alternatives |
| P2 | Reach and sync | event sync with retry/offline/reconnect, tile, widget, shortcuts, Share Sheet context action, customization (name, appearance, size, opacity, personality, language, voice), update panel, briefings, Windows dashboard Companion section |
| P3 | Nice to have | double-tap voice polish, grouping, personal memory export, wake-word hand-off, PC battery/storage/temperature events, model-download/benchmark events |
| P4 | Evaluate later | conversation bubbles, assistant role (`ROLE_ASSISTANT`/`VoiceInteractionService`), tablet-specific layouts, any cloud-assisted summarisation (only ever explicit) |

## 7. Opt-in and feature gating

- A single master switch "Jarvis Companion" in the Android app, **default off**, plus a build/runtime flag so the code path is unreachable when off. Sub-switches: orb, proactive notifications, briefings, tile/widget (these are Android-side opt-ins by the user adding them), Share Sheet action.
- Everything stays gated until the A1-A10 evidence exists. The integrator turns the default on only with the product owner's decision (not part of this lane).
- Cloud: never a default. Any cloud step is a visible, per-action authorisation (A6).
- Personal memory and events are off until the user starts them; the first screen explains what is stored and where (the user's PC and phone only).

## 8. What must not delay the public beta

- The companion merges dark: default off, no new install-time permission prompt, no new `uses-permission` entries beyond what the manifest already has (`SYSTEM_ALERT_WINDOW`, `POST_NOTIFICATIONS` are already declared), no change to the `JarvisService` start path, no change to the existing `Overlay.kt` card behaviour.
- New manifest components (tile service, widget receiver, shortcuts) are inert until the user adds them; they must not change the first-run flow.
- A new dependency (for example WorkManager, not present today) is a separate decision: measure APK size and method count first. The public beta does not wait for it; event sync can start with the existing `PcClient.events` long-poll inside `JarvisService`.
- No work in this feature may touch the phone or the owner's data during development; device tests are listed in TEST_PLAN.md for the integrator to run.
- If any P0 item slips, the companion stays off in the beta; the beta ships without it.
