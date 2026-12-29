# User journeys

Base commit `4864226`, 2026-12-07. Journeys describe the target experience built from existing parts. "Today" notes
what happens now. See WINDOWS_FLOW.md and ANDROID_FLOW.md for step-by-step mapping.

## Personas

| Persona | Goal | Level |
|---|---|---|
| Asha, first-time home user | Ask questions, set reminders, nothing technical | Easy |
| Ravi, power user | Pick models, pair phone, use tools | Standard or Advanced |
| Existing owner (upgrade) | Keep everything; learn what changed | none, no onboarding |
| Phone-first user | Phone installed, PC not yet | Easy, no-PC path |
| Offline user | No internet after install | Reflex mode, local only |

## J1. New Windows user, happy path

1. Installs; first launch shows Welcome (today: a status checklist).
2. Chooses what to use IRIS for; sees which choices need more download (voice, a bigger model).
3. Sees the real results of the computer check.
4. Accepts the recommended model after reading size and licence.
5. Watches real progress; can stop; closing the window and returning resumes.
6. Skips voice for now, or tests the microphone.
7. Optional: pairs the phone with the code or QR.
8. Sends a first message and reads a real answer from the chosen model.
9. Sees a short tour and where Help is. Total time dominated by the model download.

## J2. Recoverable problems

| Moment | What the user sees | How they recover without a terminal |
|---|---|---|
| Server not running | "IRIS is not running" | Restart button; if it fails, "Save a report" |
| Disk too small | needed vs free GB | Choose smaller label, or free space and Retry |
| Network drops | "Download paused: no connection" | Resume |
| Model too big for memory | label hidden or "Not recommended" with reason | Pick another |
| Mic silent | meter flat, device list | pick another device, Windows privacy setting link |
| Pairing code expired (300 s) | "Code expired" | new code (existing) |

## J3. Existing user upgrades

No onboarding. A single card "What's new" with the name change and one line saying the wake phrase is now Hey Iris and Hey Jarvis no longer works. Settings >
About > "Run setup again" is available.

## J4. Android, with a computer

Welcome, language, features, permissions only for chosen features, pair (camera app or 6-digit code), verify, optional
voice and companion, first action, tour.

## J5. Android, no computer yet

"Not yet" path: local command model and the features that need no PC are offered; anything needing a PC says so plainly
and offers "Connect a computer" later. No error screens for missing PC.

## J6. Offline or no-model user

Skipping the model step is allowed: IRIS runs Reflex mode (quick commands such as opening apps and setting reminders,
described in `ModelStep.tsx`) and says so. Help works offline from the local knowledge base (docs/help).

## Success measures (local, no telemetry)

Measured in manual and sandbox tests only: time to first real answer, number of taps to pair, number of steps skipped,
zero screens that need a terminal, zero repeated onboarding after upgrade.
