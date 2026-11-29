# Jarvis Desktop parity checklist (Jarvis 2.0 milestone 6.6)

Checked on 2026-11-27 against the three PC front ends Jarvis had:
- **Tk.** The classic Tk dashboard `dashboard_classic.py`, now retired.
- **HUD window.** `dashboard.py` shows the web HUD in WebView2, with a tray icon and the emergency hotkey.
- **Web HUD.** `voice_call.html`, which the phone also uses.

Legend:
- **App**: in Jarvis Desktop (`desktop/`).
- **HUD**: stays in the web HUD (a phone feature, or not needed on the PC itself).
- **[O]**: checked live on this PC.

## From the classic Tk dashboard (retired)

| Feature | Where now | Notes |
|---|---|---|
| Emergency stop / Resume buttons | App: Overview Stop, Settings Pause/Resume, tray | |
| Hide to tray | App: closing the window hides it to the tray | |
| Ask: text request | App: Chat [O] | |
| Ask: voice request | App: Chat microphone [O] (recording) | Recording starts; a spoken request is for the owner to try |
| Arm wake word | App: Settings > Wake word | The Tk "arm once" became the HUD/phone wake setting |
| Cancel the running request | App: Overview Stop; the approval card's Deny | |
| Reminders: add (when, message, repeat) | App: Tasks > Reminders | Same `reminders.add` rules (tested) |
| Reminders: pause / resume / delete | App: Tasks > Reminders | |
| Background watches: list / delete | App: Tasks > Watches | Adding a watch: ask in Chat (the tool asks first) |
| Processes Jarvis started: list / stop | App: Developer > Processes | Output view added (secrets scrubbed) |
| Notification history | App: Tasks > Recent notifications | |
| Preferences: list / save / forget | App: Memory > Preferences | Credentials refused (tested) |
| Preferences: on/off | App: Memory > Preferences toggle | |
| Preferences: export | Not carried over | `python personal_memory.py export`; the list is visible in full |
| Permission mode (advanced asks first) | App: Settings > Permission mode | Advanced needs a confirm; while paused only down to safe (tested) |
| Extra approved folders | App: Settings > Folders | Stricter than Tk: must exist; not Program Files or Jarvis's data (tested) |
| Standing approvals (grants) | App: Settings > Standing approvals | While paused they can only be removed (tested) |
| Start at login | App: Settings > Open at sign-in | Starts in the tray, so the hotkey always works |
| Audit log | App: Security > Recent activity | Re-redacted |
| Emergency hotkey Ctrl+Alt+Shift+J | App (global) [O] | Pressed live: paused at once, running work stopped, resumed |

## From the HUD window (`dashboard.py`)

| Feature | Where now | Notes |
|---|---|---|
| Native window with the HUD | App (its own UI); the web HUD still opens in a browser at http://127.0.0.1:8765 | |
| Tray: open / microphone on-off / pause / resume / exit | App tray | Microphone and pause use the same flag files, so they work even before sign-in |
| Tray: "Settings" (opened the Tk app) | Now opens Jarvis Desktop when it's installed | |
| Global emergency hotkey | App [O] | If the old HUD window also runs, whichever started first owns the hotkey; the app still starts |
| One instance; bring to front | App (single-instance plugin) | |
| Local sign-in with the account-only token | App (`/api/v1/session`, bearer refused off this PC; tested) | |

## From the web HUD (`voice_call.html`)

| Feature | Where now | Notes |
|---|---|---|
| Live status, steps, last reply | App: Overview (pushed over `/api/v1/events`) [O] | |
| Approval card (Allow once / Deny) | App: Overview; sidebar shows "Approval waiting" | |
| Brain (local / Groq / Claude models) | App: Settings > Brain [O] | |
| Cloud scope (privacy guard / everything, with consent) | App: Settings | Consent confirm kept (tested) |
| Wake word, keep PC awake | App: Settings | |
| Claude Code card (sessions, send, prompts, plans, questions) | App: Developer [O] | |
| Codex card | App: Developer | |
| Paired devices card | App: Devices & models [O] | |
| PC metrics | App: Overview [O] | |
| Voice lock enrolment (record your voice) | App: Settings > Voice lock | The PC microphone gets its own voiceprint (the phone's / call page's stays untouched); Jarvis Desktop's voice requests are checked against it, falling back to the main one; lock on/off; forget only this PC's print (tested) |
| Live call mode (continuous conversation) | App: Chat > Live call | Hands-free like the HUD's call (same numbers: room level learnt, 400 ms pre-roll, ends after 1 s of pause, 12 s cap, coughs dropped; unit tested); the mic is ignored while Jarvis thinks or speaks; noise is dropped quietly; the voice lock and noise gate run on the PC |
| PC screen view and remote control | HUD | For the phone; on the PC itself it isn't needed |
| Unlock PC, switch account | HUD | Phone features (the PC is in front of you) |
| Push notification settings, phone mode | HUD | Phone features |
| Full screen | HUD | |

## Result

- **Every Tk feature has a place in Jarvis Desktop**, except one: exporting preferences, which is still available from the command line.
- **The Tk dashboard is retired:**
  - `dashboard_classic.py` is removed;
  - the old HUD window's tray "Settings" item now opens Jarvis Desktop when it's installed.
- **Not in the app yet, kept in the web HUD:**
  - phone-only features.
