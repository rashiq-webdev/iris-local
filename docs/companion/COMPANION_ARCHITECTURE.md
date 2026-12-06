# Jarvis Companion: architecture

Status: draft, 2026-12-06 (companion-docs lane). Class and file names for **new** code are proposals owned by the lane that writes them; names of **existing** code were read from this repository today. Where a lane's real design differs, that lane's file (OUTSIDE_APP_ACCESS.md, EVENT_SYSTEM.md, PERSONALIZATION.md, OVERLAY_AUDIT.md) wins and this file should be corrected by the integrator.

## 1. Layers and lanes

| Layer | Lane | Owns | Does not own |
|---|---|---|---|
| Overlay UI | companion-overlay | orb window, panels, gestures, animation, accessibility actions | event decisions, storage, permissions |
| Core | companion-core | feature registry, preferences, event store, sync, notification policy | drawing, voice capture |
| Events | companion-events | event sources, templates, de-dupe keys, `EVENT_SYSTEM.md` | delivery policy (core), UI |
| Personalization | companion-personal | name/personality/language/voice settings, personal memory, briefings, `PERSONALIZATION.md` | event delivery |
| Access surfaces | companion-access | Quick Settings tile, widget, shortcuts, Share Sheet action, optional bubbles, `OUTSIDE_APP_ACCESS.md` | the orb window |
| Docs | companion-docs | requirements, tests, threat model skeleton, measurement method | code |

Reused existing code (do not fork it):

| Existing | Path under `android/app/src/main/java/com/jarvis/local/` | What the companion uses it for |
|---|---|---|
| `JarvisService` | `JarvisService.kt` (process `:listener`, FGS type `microphone`) | the one owner of the microphone; the in-process home of the PC event long-poll; the place that already knows "busy" |
| `Overlay` | `Overlay.kt` | the existing Gemini-style answer card shown after "Hey Jarvis". The orb is a **separate** window with its own lifecycle; the two must not fight over the same screen area (see OVERLAY_AUDIT.md for the overlay lane's findings) |
| `PcClient` | `PcClient.kt` | `ask`, `live`, `approve(id, allow)`, `cancel()`, `events(since)` (long-poll `/app/events`, returns `Feed.REVOKED` on 401). All PC traffic goes through it |
| `PhoneBrain` | `PhoneBrain.kt` | on-phone brain with a `confirm` callback and a `RISKY` regex that forces confirmation for send/pay/delete/call etc. |
| `ListenPolicy` | `ListenPolicy.kt` | when listening pauses (muted, battery saver, screen off and not charging and not busy). The orb's "microphone on" state is derived from it, never the other way round |
| `JarvisNotifications` | `JarvisNotifications.kt` | phone-notifications-to-PC (off by default). **Not** an input to the companion |
| `Notifier`, `NotifyRedact` | `Notifier.kt`, `NotifyRedact.kt` | channels (`listening`, `alerts`) and one-time-code redaction shared with the PC (`tests/fixtures/redaction.json`) |
| Design | `JarvisDesign.kt` | `JColors`, `JType`, `JarvisCore` (see UI_UX_DESIGN.md) |
| PC side | `permissions.py`, `run_request()` channels, `jarvis_server/`, `reminders.py`, `notify.py` | the permission broker and the sources of most events |

## 2. Component diagram

```mermaid
flowchart LR
  subgraph PC["Windows PC (Jarvis server, the source of truth)"]
    BRK["Permission broker\npermissions.py + run_request(channel)"]
    SRC["Event sources\nClaude/Codex monitor, reminders,\nsystem metrics, transfers, pairing"]
    FEED["/app/events feed\n(ids, priority, expiry)"]
    DASH["Dashboard: Companion section"]
  end
  subgraph PH["Phone, process :listener"]
    SVC["JarvisService\n(FGS microphone, single mic owner)"]
    PCC["PcClient"]
    PB["PhoneBrain\n(confirm for risky)"]
    LP["ListenPolicy"]
    CORE["Companion core\nregistry, prefs, event store,\nnotification policy, sync"]
    PERS["Personalization\nname, personality, memory, briefings"]
    OV["Overlay UI\norb + panels"]
    OLD["Overlay.kt answer card"]
  end
  subgraph ACC["Outside-app access (Android system surfaces)"]
    TILE["Quick Settings tile"]
    WID["Widget"]
    SHORT["Shortcuts"]
    SHARE["Share Sheet action"]
    NOTIF["System notifications"]
  end
  SRC --> FEED --> PCC --> SVC --> CORE
  CORE --> OV
  CORE --> NOTIF
  PERS --> CORE
  OV -- "user intents" --> CORE
  TILE & WID & SHORT & SHARE --> CORE
  CORE -- "approve / cancel / ask" --> PCC --> BRK
  PB -- "confirm()" --> OV
  LP --> SVC
  OV -- "voice request (no own mic)" --> SVC
  DASH <--> BRK
```

Key rules the diagram encodes:

1. **The orb never opens its own microphone and never starts a microphone FGS.** It asks `JarvisService` (ANDROID_PERMISSIONS.md 3.1: a visible overlay does not make a microphone FGS start legal).
2. **Events flow one way in:** PC sources -> feed -> `PcClient` -> core -> UI/notifications. UI actions flow back as explicit requests (`approve`, `cancel`, `ask`) that the PC broker or the phone confirmation decides.
3. **Access surfaces talk to core, not to the orb window.** The orb being absent (no overlay permission) must not disable them.
4. **Companion code lives in the `:listener` process next to `Overlay.kt`** unless the core lane decides otherwise. Shared state between the app process and `:listener`: the repository's own precedent is a file written by one process and read by the other (`PhoneBrain.model/setModel` uses `brain-model.txt` in `filesDir`: "the app's window sets it, the listener's process reads it"). Whether `SharedPreferences` is safe across the two processes is **unverified**; core should follow the file/ContentProvider pattern and test it (T18).

## 3. Event data flow

```mermaid
sequenceDiagram
  participant S as PC event source
  participant F as /app/events feed
  participant P as PcClient (JarvisService)
  participant C as Core: store + policy
  participant U as Orb / notification
  S->>F: event {id, kind, priority, expires, payload ids}
  P->>F: long-poll since=N
  F-->>P: events
  P->>C: ingest(event)
  C->>C: dedupe by id/key, check expiry, quiet hours, rate limit
  C->>C: render deterministic template (no LLM)
  C->>U: show in orb / post notification (channel by priority)
  U->>C: read / snooze / dismiss / act
  C->>F: read-state + action (retry queue when offline)
  Note over C,F: offline: queue locally, replay by id on reconnect; PC ignores ids it has already applied
```

Open items for the events and core lanes (not decided here): the exact event schema, whether read state is merged by "latest timestamp wins", how long the offline queue keeps items, and whether WorkManager is adopted at all (ANDROID_PERMISSIONS.md 3.7: it will not deliver in Doze; the FGS long-poll is the real-time path).

## 4. Ownership of data

```mermaid
flowchart TB
  subgraph PCdata["PC owns"]
    A1["Events as generated + audit trail"]
    A2["Permission decisions and grants"]
    A3["Reminders, watches, scheduler"]
    A4["Personal memory (personal_memory.py)"]
  end
  subgraph PHdata["Phone owns"]
    B1["Orb preferences: position, size, opacity, name, accent"]
    B2["Local event cache: read/snooze/dismiss state, unread count"]
    B3["Offline queue of user actions"]
  end
  subgraph Shared["Both (reconciled by id)"]
    C1["Read / dismissed state per event id"]
    C2["Quiet-hours setting"]
  end
  A4 -. "inspect / edit / export / delete from the phone through PcClient" .-> B1
```

Provisional: whether personal memory is stored on the PC (the repository already has `personal_memory.py`) or on the phone is the personalization lane's call; either way the user must be able to inspect, edit, export and delete it and see which device holds it. Mark the decision in PERSONALIZATION.md.

## 5. Where each decision is enforced

| Decision | Enforced on | By | Notes |
|---|---|---|---|
| May this PC action run (file, shell, screen, browser, etc.) | **PC** | permission broker (`permissions.py`, `run_request(channel)`) | The orb sends a request on the phone channel; the PC decides. Same rules as voice calls and dashboard. Never reimplemented on the phone |
| Approve / deny a waiting PC approval | PC executes; phone sends | `PcClient.approve(id, allow)` | The orb only relays the user's explicit tap; a notification action does the same and must require unlock (to be tested, T13/T51) |
| Is a phone action risky (send, pay, delete, call...) | **Phone** | `PhoneBrain.confirm` + `RISKY` | The orb must surface `confirm` as the approval panel; it must not auto-answer |
| Where does a request run: phone, PC, authorised cloud | Phone UI shows; routing in `PcRouting`, `LocalOnly`, `PhoneBrain` | label is always visible in the panel | Cloud only with explicit authorisation per request; "Local only" mode (`LocalOnly.kt`) blocks it |
| Stop everything now | Phone and PC | `PcClient.cancel()` + service `cancelGen` bump + stop TTS; works offline for the phone side | The emergency stop must work when the PC is unreachable (it then stops the phone side and queues the PC cancel) |
| Redaction of one-time codes and sensitive text | Source before it leaves the PC; again on the phone before display | `connect_notifications.redact` (PC), `NotifyRedact` (phone) | Event templates must not interpolate raw notification text |
| Quiet hours, rate limit, dedupe, expiry | Phone core | notification policy | PC may pre-filter but the phone is the last gate. Quiet hours never suppress emergency/security events silently: they go to the orb feed (policy decision to confirm) |
| Overlay permission, notification permission, microphone permission | **Android** | system dialogs/settings | Orb can only open the relevant settings page and explain; it cannot grant or enable (accessibility included) |
| Mic ownership and pause rules | Phone | `JarvisService` + `ListenPolicy` | The orb is a client |
| Lock screen visibility | Android + notification builder | `VISIBILITY_PRIVATE`/secret public version (to be implemented), `TileService.isSecure()` | T51 |
| Feature availability shown in the registry | Phone core, from live checks | PC reachability, permission state, local model present | The registry must read real state, not a static list |

## 6. Failure and lifecycle rules

- Overlay window may be hidden or removed by the system at any time (ANDROID_PERMISSIONS.md 3.3-3.4): the UI state lives in core, the window is a view.
- Process kill (ColorOS swipe from recents is documented in the `JarvisService` manifest comment): on restart the orb restores from stored preferences only if the overlay permission and the master switch are still on; it never starts the microphone FGS from the background.
- Idle: no handler loops, no animators on the collapsed orb, no timers except those tied to a visible state change (BATTERY_BENCHMARKS.md).
- Offline: the orb shows the offline state and keeps phone-only features available; PC-dependent features show "needs your PC" rather than hiding.
