# Jarvis Companion: access from outside the app

Status: built on branch `companion-access`. Everything here is opt-in: the share target, tile and widgets are declared
`android:enabled="false"` and are switched on by `CompanionAccess.sync(context, true)` when the user turns the companion
on. Each entry point also checks the saved opt-in itself, because static shortcuts stay visible while the companion is off.
Nothing here enables a permission or runs anything by itself. Every request goes through the same PC permission broker.

Code: `android/app/src/main/java/com/jarvis/local/companion/access/`.

## What was built

| Entry point | Behaviour | Where it is handled |
|---|---|---|
| Share sheet "Ask Jarvis" (text, images) | Summarize, Translate (English/Tamil), Explain this error, Ask a question, Create reminder, Save link (local list), Send file to PC (existing `ShareActivity`) | Windows PC through `/text`; cloud assistant on the phone only after a separate tap, never automatic |
| Quick Settings tile | Show/hide the orb through `CompanionController`; opens the enable screen when off or when overlay permission is missing | Phone |
| Widgets (small, wide) | Unread count and 3 or 4 shortcut buttons; redrawn only on unread/favorites/opt-in change; `updatePeriodMillis=0` | Phone |
| App shortcuts | Static: Ask Jarvis, Voice, Remote desktop, Approvals, Pause Jarvis (emergency stop). Dynamic: mirror favorites, max 4, rate limited | Phone, Pause goes to the PC's own `/control` pause route |

### Share content is untrusted data
`ShareRequestBuilder` (pure Kotlin, JVM tested) caps and cleans the shared text, strips control characters, quotes every
line with `| `, wraps it between `[SHARED-<random>-BEGIN]` / `[SHARED-<random>-END]`, neutralises any look-alike marker inside
the content, puts a system line first saying the block is untrusted and must not be obeyed, and keeps the user's typed
question outside the block. Total length stays under 1900 characters because the PC's `/text` accepts at most 2000.
Links are only extracted as text; no code path opens or fetches them.

### Routing, handler shown, no silent cloud
The dialog says "Handled by: your Windows PC" before sending. If the connection fails (detected from the exception, not by
reading reply text), the user is offered a separate "Use cloud assistant" button that says the text goes to the cloud model
they set up. That path runs `PhoneBrain(isolated = true)`: no phone-control tools, no shared history. Strict local-only mode
shows its sentence instead and offers nothing. Reminders need the PC's tools, so they have no cloud fallback.

### Images
No existing PC route takes an image for analysis, so none was invented. Images offer only "Send file to PC" (the existing,
confirming `ShareActivity`). Image analysis with per-use consent is an open item that needs a new PC route.

### Ongoing notification actions: evaluated, deferred
The existing foreground notification already uses two of Android's three action slots (Mute/Unmute, Stop), and "Pause"
would duplicate Mute. It is built in `:listener`, a different process from the overlay/companion state, so a gated
"Open panel" would need cross-process state. Deferred until the overlay lane exposes a process-safe flag.

## Android 14 / 15 / 16 constraints that matter (from the official docs)
- Background activity launches ([doc](https://developer.android.com/guide/components/activities/background-starts)): a
  launch from the launcher (widget tap, shortcut) or from a PendingIntent sent by the system (notification tap, Quick
  Settings tile) is allowed. Targeting 34+, a sender must opt in to share its privileges when it sends a PendingIntent;
  targeting 35+, a creator must opt in too. Our PendingIntents are sent by the system or launcher, so they work, but the
  app must never expect to start an activity from a background service. Android 16 adds a StrictMode
  `detectBlockedBackgroundActivityLaunch()`. Target SDK 37 adds task-hijack protection (`allowCrossUidActivitySwitchFromBelow`).
- TileService ([doc](https://developer.android.com/develop/ui/views/quicksettings-tiles)): label up to 18 characters; icon
  must be a white 24dp vector; use an active tile (`ACTIVE_TILE`) and `TileService.requestListeningState()`; in active mode
  update the tile once per listening window; starting an activity needs a `PendingIntent` with `FLAG_ACTIVITY_NEW_TASK`
  (API 28+) and, from API 34, the `startActivityAndCollapse(PendingIntent)` overload (the Intent overload is for API < 34).
  `requestAddTileService()` (API 33) can prompt the user to add the tile. Docs advise at most two tiles per app and not
  using a tile only to launch an app, so ours toggles the orb and only opens the app for setup.
- Widgets ([doc](https://developer.android.com/develop/ui/views/appwidgets/overview)): only touch and vertical swipe;
  RemoteViews layouts only. `updatePeriodMillis` is a floor-limited periodic update, so we set 0 and push updates only on
  events with `updateAppWidget`. Android 12+ supports target cell sizes and responsive layouts (we set `targetCellWidth/Height`).
- Shortcuts ([doc](https://developer.android.com/develop/ui/compose/system/shortcuts)): most launchers show only four
  shortcuts total (static plus dynamic); the device limit is `getMaxShortcutCountPerActivity()`; only activities with
  `MAIN`/`LAUNCHER` carry shortcuts; shortcut metadata is visible to the launcher, so keep it free of private data.
  Dynamic updates from a background app are rate limited; we also limit ourselves to one publish per 10 seconds.
- Foreground service from background (Android 12+, mic type on 14+): a tile, widget or shortcut must never start the
  microphone `JarvisService` from the background. That is why Pause goes to the PC route and no entry point calls
  `startForegroundService`.
- Android 16 broadcast priority across processes is not guaranteed ([doc](https://developer.android.com/develop/background-work/background-tasks/broadcasts));
  we use no ordered broadcasts.

## Later optional features (documented, not implemented)

### Conversation bubbles
Docs: [Bubbles](https://developer.android.com/develop/ui/compose/notifications/bubbles),
[Conversations](https://developer.android.com/guide/topics/ui/conversations).
- Feasibility: possible as a way to chat with Jarvis in a floating window without our own overlay. Needs a notification
  with `BubbleMetadata`, a resizable, embeddable activity (`allowEmbedded`, `resizeableActivity`), and (target 30+) a
  long-lived sharing shortcut plus conversation (MessagingStyle/Person) requirements.
- Permissions: none beyond notifications (`POST_NOTIFICATIONS`, already requested); the user opts in per conversation or
  per app in system settings and can block bubbles.
- Risks: the bubble is a notification, so it disappears if the notification is cancelled; content shows on a lock screen
  as a normal notification; Android 17 makes bubbles a windowing mode so behaviour may shift; it must not auto-open
  (`setAutoExpandBubble` only after an explicit user action). Fits well as a no-overlay-permission alternative to the orb.

### Android assistant role (VoiceInteractionService / ROLE_ASSISTANT)
Docs: [VoiceInteractionService](https://developer.android.com/reference/android/service/voice/VoiceInteractionService),
[RoleManager](https://developer.android.com/reference/android/app/role/RoleManager).
- Feasibility: possible; makes Jarvis the digital assistant (power-button/corner-swipe launch, assist screenshot and
  context via `onHandleAssist`). The user chooses it in Settings > Default apps; an app cannot grant itself the role.
- Permissions: the service requires `BIND_VOICE_INTERACTION` (held by the system, not requested). Always-on hotword
  detection by third parties is restricted to privileged/system paths, so "Hey Jarvis" would stay in our existing
  foreground listener rather than moving here.
- Risks: while selected, the system keeps the service running and hands it screen text/screenshots on assist, which is a
  large privacy step; requires an opt-in screen, per-invocation consent for screen context, and replaces the user's
  current assistant. Heavy UI must live in a separate session service process. Do this last, if at all.

## Integrator checklist
1. Call `CompanionAccess.sync(context, enabled)` when the user toggles the companion; it flips the manifest components.
2. Call `CompanionAccess.setUnread(context, n)` on EventStore change and `CompanionAccess.setFavorites(context, ids)` on
   favorites change (ids: `ask`, `voice`, `remote`, `approvals`).
3. Overlay lane: implement `CompanionController` and assign `CompanionAccess.controller` in `Application`/early in the main process.
4. Optionally call `StatusBarManager.requestAddTileService` and `ShortcutManager.requestPinShortcut` from the enable screen.
