# Jarvis Companion: Android permissions, services, channels

Status: research + requirements, 2026-12-06. Lane: companion-docs. No product code was written for this document.
Convention: **[R]** = stated on an official page read for this document (URL and date in section 1). **[U]** = unverified
(my background knowledge, a page I could not fetch, or an inference). **[Repo]** = read from this repository today.
Nothing marked [U] may be treated as fact in a design review; verify on a device or against the page.

## 1. Sources

All pages read 2026-12-06 with WebFetch (the tool summarises the page; quotes below come from that output).

| Page | Result |
|---|---|
| developer.android.com/develop/background-work/services/fgs/restrictions-bg-start | Read |
| developer.android.com/develop/background-work/services/fgs/service-types | Read |
| developer.android.com/about/versions/14/behavior-changes-14 | Read |
| developer.android.com/about/versions/15/behavior-changes-15 | Read (long; the FGS and `SYSTEM_ALERT_WINDOW` section was read in full, the rest only skimmed) |
| developer.android.com/about/versions/16/behavior-changes-16 | Read |
| developer.android.com/about/versions/16/behavior-changes-all | Read |
| developer.android.com/guide/components/activities/background-starts | Read |
| developer.android.com/privacy-and-security/risks/tapjacking | Read |
| developer.android.com/reference/android/view/WindowManager.LayoutParams | Read first 100,000 of 115,090 characters (covers `TYPE_APPLICATION_OVERLAY`, `FLAG_NOT_TOUCHABLE`, `FLAG_NOT_FOCUSABLE`, `FLAG_SECURE`, `alpha`). Last 15,090 characters not read. |
| developer.android.com/reference/android/view/Window | Read the `setHideOverlayWindows` entry (second chunk, offset 100,000) |
| developer.android.com/develop/ui/views/notifications/notification-permission | Read |
| developer.android.com/develop/ui/views/notifications/channels | Read |
| developer.android.com/develop/background-work/background-tasks/persistent/getting-started/define-work | Read |
| developer.android.com/develop/background-work/background-tasks/bg-work-restrictions | Read |
| developer.android.com/topic/performance/appstandby | Read |
| developer.android.com/training/monitoring-device-state/doze-standby | Read |
| developer.android.com/develop/ui/views/quicksettings-tiles | Read |
| developer.android.com/develop/ui/views/appwidgets/overview | Read (design page; manifest/`updatePeriodMillis` details are on a sub-page not read) |
| developer.android.com/develop/ui/views/launch/shortcuts | Read |
| developer.android.com/develop/ui/views/notifications/bubbles | Read |
| developer.android.com/reference/android/app/role/RoleManager | Read |
| developer.android.com/reference/android/service/voice/VoiceInteractionService | Read first 100,000 of 105,006 characters; the hotword-detector APIs (`createAlwaysOnHotwordDetector`) were NOT covered |
| developer.android.com/training/sharing/receive | Read |
| dontkillmyapp.com | Read (home page only: third-party, vendor scores, no technical detail) |
| source.android.com/docs/core/display/untrusted-touch | **Could not read: HTTP 404.** The untrusted-touch rules below come from the `FLAG_NOT_TOUCHABLE` reference text and the tapjacking page instead. |
| WebSearch for the untrusted-touch rules | Returned only titles and URLs, none opened. Nothing taken from it. |
| `ShortcutManager` API reference, `TileService` API reference, `setBypassDnd`/DND documentation, power-management limits page (`topic/performance/power/power-details`), Android 12 behavior-changes page, perfetto and batterystats docs | **Not fetched.** Statements about them are [U]. |

## 2. What Jarvis declares today [Repo]

From `android/app/build.gradle.kts`: `compileSdk = 35`, `minSdk = 26`, `targetSdk = 35`, `abiFilters arm64-v8a`.
There is **no WorkManager dependency** (dependencies: Compose BOM 2024.10.01, activity-compose, material3, core-ktx 1.13.1,
coroutines, onnxruntime-android, anthropic-java, okhttp). Adding WorkManager is a new dependency decision for companion-core.

From `android/app/src/main/AndroidManifest.xml`:

| Declared | Notes |
|---|---|
| `INTERNET`, `ACCESS_NETWORK_STATE`, `MODIFY_AUDIO_SETTINGS` | normal permissions |
| `RECORD_AUDIO` | runtime; used by `JarvisService` (wake word, Live calls) |
| `BLUETOOTH` (max SDK 30), `BLUETOOTH_CONNECT` | headset mic for Live calls |
| `POST_NOTIFICATIONS` | runtime on API 33+ |
| `FOREGROUND_SERVICE`, `FOREGROUND_SERVICE_MICROPHONE`, `FOREGROUND_SERVICE_MEDIA_PROJECTION` | matches the two FGS below |
| `ANSWER_PHONE_CALLS`, `READ_PHONE_STATE`, `READ_CONTACTS`, `CALL_PHONE`, `com.android.alarm.permission.SET_ALARM` | Connect C10 and PhoneActions |
| `WAKE_LOCK` | `JarvisService` holds `PARTIAL_WAKE_LOCK "Jarvis::listening"` while running and not asleep (`ListenPolicy.holdAwake`) |
| `SYSTEM_ALERT_WINDOW` | the existing Gemini-style card (`Overlay.kt`); the app asks once (`asked_overlay` pref, `MainActivity.kt`) |
| Services | `JarvisService` (`:listener` process, `foregroundServiceType="microphone"`, `stopWithTask="false"`), `MirrorService` (`:listener`, `mediaProjection`), `JarvisNotifications` (NotificationListenerService, `:listener`), `PhoneControl` (AccessibilityService, `:listener`) |
| Receivers / activities | `ContinuityReceiver`, `ActionReceiver` (not exported); `ShareActivity` exports `SEND` and `SEND_MULTIPLE` for MIME `*/*` |
| Channels (`Notifier.createChannels`, `MirrorService`) | `listening` IMPORTANCE_LOW, `alerts` IMPORTANCE_HIGH, `mirror` IMPORTANCE_LOW |
| Existing overlay window (`Overlay.kt` ~line 252) | `TYPE_APPLICATION_OVERLAY`, flags `FLAG_NOT_FOCUSABLE | FLAG_LAYOUT_IN_SCREEN`, `PixelFormat.TRANSLUCENT`, `lp.alpha` left at default, gravity bottom, full width |
| `JarvisService` FGS start | `ServiceCompat.startForeground(..., FOREGROUND_SERVICE_TYPE_MICROPHONE)` only `if (Build.VERSION.SDK_INT >= 30)`, else type 0 (`JarvisService.kt` ~line 618). Started with `ContextCompat.startForegroundService` from `MainActivity` (several call sites). |

Not declared today: `TileService`, app widget provider, `shortcuts.xml`, `FOREGROUND_SERVICE_SPECIAL_USE`, `USE_FULL_SCREEN_INTENT`,
`HIDE_OVERLAY_WINDOWS`, `REQUEST_IGNORE_BATTERY_OPTIMIZATIONS`, `VoiceInteractionService`, bubble metadata, `NEARBY_WIFI_DEVICES`.

## 3. Constraints that change the design

1. **The overlay is not a licence to start the microphone.** [R] With `targetSdk >= 35`, the `SYSTEM_ALERT_WINDOW` background-start exemption
   needs the permission *and* a currently visible `TYPE_APPLICATION_OVERLAY` window. [R] The separate rule for *while-in-use* permissions (microphone)
   lists its own exemptions (system component; interaction with an app widget; interaction with a notification; a `PendingIntent` sent from a
   different, visible app; device-owner DPC; an app that provides the `VoiceInteractionService`; `START_ACTIVITIES_FROM_BACKGROUND`) and
   `SYSTEM_ALERT_WINDOW` is **not** in that list. Consequence: a tap on the orb must not call `startForegroundService(JarvisService)` for microphone work on
   the assumption that the visible orb makes it legal. The design uses the already-running `JarvisService` (reuse, never start a second microphone FGS) and, if the
   service is not running, brings an activity to the foreground first (background activity launch is allowed with `SYSTEM_ALERT_WINDOW`, see 3.5) and starts it from there.
   Whether a tap on an overlay window counts as "interaction with UI element" for this rule is **[U]**: test on API 34/35/36 (T55).
2. **Full-screen touch-catcher scrims are forbidden.** [R] From Android 12, touches that pass through a window with `FLAG_NOT_TOUCHABLE` reach another UID's window only if the
   overlay is invisible, has `alpha == 0`, or is a single `TYPE_APPLICATION_OVERLAY` with `LayoutParams.alpha <= 0.8` (max obscuring opacity 0.8; combined
   opacity of several overlays from one UID is `1 - (1-a)(1-b)...`). [R] The tapjacking page says the same: "only touches from layers with opacity >= 0.8 are blocked" for SAW windows.
   So the collapsed orb window must be exactly the orb's bounds (not a full-screen window); dismissing the expanded panel on outside-tap uses
   `FLAG_NOT_TOUCH_MODAL | FLAG_WATCH_OUTSIDE_TOUCH` (`ACTION_OUTSIDE` carries only the first-down location [R]) rather than a scrim. The user "opacity" setting for the orb is the
   orb's own drawing alpha, not a reason to make the window pass touches.
3. **Our overlay can be hidden.** [R] `Window.setHideOverlayWindows(true)` ("Prevent non-system overlay windows from being drawn on top of this window", requires `HIDE_OVERLAY_WINDOWS`) exists, and the tapjacking page lists it
   as the Android 12+ mitigation. Another app (or a system sensitive screen) may therefore render over the orb's absence. Which system screens use it is **[U]**. The orb must treat "not drawn" as
   normal: no error toast, no restart loop; state is re-shown when the window becomes visible again (`View.getWindowVisibility`, as the Android 15 page suggests for checking overlay visibility [R]).
4. **The system may move or hide the overlay at any time.** [R] `TYPE_APPLICATION_OVERLAY`: "The system may change the position, size, or visibility of these windows at anytime". Position must be re-clamped on every config change.
   [R] It also "will adjust the importance of processes with this window type to reduce the chance of the low-memory-killer killing them": a visible orb helps process survival, which is a battery/RAM cost to measure (see BATTERY_BENCHMARKS.md), not a licence for wake locks.
5. **Background activity launch (BAL).** [R] Allowed when the app has a visible window, when started from a `PendingIntent` sent by the system (e.g. a notification tap), or when the app has `SYSTEM_ALERT_WINDOW` granted by the user. [R] Targeting 14: the app that *sends* a `PendingIntent` must opt in
   (`setPendingIntentBackgroundActivityStartMode`); targeting 15: the app that *creates* it must opt in too. [R] Android 16 adds `StrictMode.VmPolicy.detectBlockedBackgroundActivityLaunch()` for logging. [R] "Starting with Android 17 (API 37+)" `IntentSender.sendIntent()` also needs a sender opt-in. Jarvis targets 35, so Tile/widget/shortcut `PendingIntent`s created by Jarvis must set the creator mode explicitly.
6. **Foreground service types.** [R] Targeting 14+: every FGS declares a type and the matching `FOREGROUND_SERVICE_*` permission. [R] `microphone` needs the `RECORD_AUDIO` runtime permission at the time the FGS is created; a SecurityException follows if the app is in the background without an exemption.
   Jarvis already complies for `JarvisService` and `MirrorService`. The companion adds **no new FGS** (reuse). If a new one were ever needed, `specialUse` is the catch-all and is reviewed in Play Console [R]; `shortService` is limited to about 3 minutes and cannot start other FGS [R]; `dataSync` is the wrong tool for event sync and its Android 15 timeout would apply [R]. Android 15's `BOOT_COMPLETED` restriction applies to dataSync, mediaPlayback, phoneCall, mediaProjection and (per the service-types page) microphone is also not allowed to start from a `BOOT_COMPLETED` receiver [R]: the companion cannot rely on a boot receiver to restart voice.
7. **Doze defers WorkManager.** [R] In Doze the system "Ignores wake locks", suspends network access and does not let `JobScheduler` run, and "`WorkManager` tasks don't run". Maintenance windows run pending jobs. So "WorkManager respecting Doze" means: event delivery to the phone while the screen is off is **not** guaranteed by WorkManager; it is best-effort at maintenance windows. Real-time delivery today is the long-poll in `PcClient.events` inside `JarvisService` (FGS); whether that connection survives Doze is **[U]**; measure (T37).
8. **WorkManager quotas.** [R] Expedited work is quota-limited by standby bucket and process importance; `OutOfQuotaPolicy.RUN_AS_NON_EXPEDITED_WORK_REQUEST` or `DROP_WORK_REQUEST`; on Android < 12 expedited work runs through a foreground service and needs `getForegroundInfo` (a notification), and `setForeground` can throw when launch is restricted. [R] Minimum periodic interval is 15 minutes. [R] **Android 16, all apps:** jobs executing concurrently with a foreground service adhere to the job runtime quota, and jobs started while the app is visible and continuing afterwards do too. Jarvis runs a long-lived FGS, so companion sync jobs fall under this on Android 16. Use `WorkInfo.getStopReason()` in logs.
9. **Standby buckets.** [R] Five buckets plus `never`; throttling applies on battery; restricted bucket (Android 12+) allows one job session per day, fewer expedited jobs, one alarm per day. [R] Exempt from restricted: companion-device apps, apps with active widgets, apps with `USE_EXACT_ALARM`/`ACCESS_BACKGROUND_LOCATION`, user-designated "unrestricted". [R] A notification tap or running a long FGS moves the app to the active bucket. Design notes: an App Widget is a documented way to avoid the restricted bucket (also useful as an outside-app access surface); never spam notifications to stay active ([R] Android warns the user after repeated dismissals).
10. **POST_NOTIFICATIONS.** [R] Android 13+: notifications off by default for new installs; the app controls when the prompt shows when targeting 13+; swiping the dialog away leaves the state unchanged; FGS notifications still start without the permission but then appear only in Task Manager, not the drawer. Companion rule: request in context (when the user turns on "Notify me") and handle denial as a feature state ("notifications blocked"), never as an error.
11. **Channels.** [R] After creation importance and sound cannot be changed by the app; the user has final control; recreating with the same values is a no-op. Changing a channel's importance means a **new channel id**. [R] Deleted channels are counted in system settings as a spam signal: do not churn channels.
12. **Tile.** [R] Targeting 14+, `startActivityAndCollapse(Intent)` throws; use the `PendingIntent` overload. Label up to 18 characters. `ACTIVE_TILE` meta-data recommended. `requestAddTileService` exists from Android 13. Use `isSecure()`/`unlockAndRun()` for actions that are unsafe when locked. Google recommends at most two tiles per app and not using a tile merely to launch an app. A tile exists only after the user adds it.
13. **Shortcuts.** [R] Only activities with `ACTION_MAIN` + `CATEGORY_LAUNCHER` can have shortcuts; most launchers show about four; use `getMaxShortcutCountPerActivity()`; the launcher can read shortcut metadata, so no sensitive text in labels.
14. **Bubbles.** [R] Enabled by the user per conversation or per app; the bubble activity must be resizeable and embeddable or it shows as a plain notification; targeting 11+ needs a sharing shortcut and conversation requirements; cancelling the notification removes the bubble; when collapsed/dismissed the activity is destroyed. [R] "As of Android 17, bubbles has been formalized as a proper windowing mode". Bubbles are an optional extra, not a replacement for the orb.
15. **Assistant role.** [R] `RoleManager.ROLE_ASSISTANT` exists; apps must check `isRoleAvailable`; the user consents via `createRequestRoleIntent`; qualifying needs manifest components defined in AndroidX Role docs (not read). [R] A `VoiceInteractionService` must require `BIND_VOICE_INTERACTION`, the system keeps the selected one running, it "should be kept as lightweight as possible", UI belongs in a session service in a separate process; the user selects it, the app cannot self-select. Out of scope for the first build (see PRODUCT_REQUIREMENTS.md).
16. **Share target.** [R] Let the user confirm and edit shared content before the app uses it; avoid `*/*` unless the app handles anything; check the MIME type and size; use `IntentCompat.getParcelableExtra` with the class. Jarvis's existing `ShareActivity` uses `*/*` and "always asks before sending" [Repo].
17. **Android 16 changes in the pages read.** [R] All apps: JobScheduler quota changes (above); ordered-broadcast priority no longer global across processes (Jarvis runs `:listener` and main process: do not depend on cross-process receiver order); `announceForAccessibility` deprecated, use live regions / pane titles for orb state changes. Targeting 36 only: edge-to-edge opt-out removed, predictive back default, orientation/resizability/aspect-ratio restrictions ignored on `sw >= 600dp` (the tablet rule in UI_UX_DESIGN.md applies when the project targets 36). **No Android 16 foreground-service-type changes were found in the pages read**; that is not a proof there are none.
18. **Local network permission (Android 16, opt-in phase).** [R] Gated by a new runtime permission (`NEARBY_WIFI_DEVICES` during the opt-in phase) for traffic to local-network addresses; the page's list of local ranges includes `100.64.0.0/10` while also saying local networks "exclude cellular (WWAN) or VPN connections". Whether Tailscale traffic to the PC counts is **[U]**; `LanClient`/`LanProxy` home-network features are the likelier impact. Test on an Android 16 device with the compat flag before enabling event sync over the home network.
19. **OEM background kill.** Third-party only: dontkillmyapp.com (home page) rates Huawei, Xiaomi, OnePlus, Samsung 5/5 and Oppo 4/5 and says details are on per-vendor pages (not read). First-party evidence in this repository: the `JarvisService` manifest comment records that ColorOS kills the app's process when its window is swiped from recents, and that Android 14+ then will not give a background-restarted service the microphone (2026-11-25); hence the `:listener` process and `stopWithTask="false"`. The orb must live where it survives or must come back without needing the microphone FGS.

## 4. What the companion needs

| Item | Why | When requested | If denied or revoked |
|---|---|---|---|
| `SYSTEM_ALERT_WINDOW` (special access, already declared) | draw the orb | when the user turns the orb on, not at install; existing code asks once at first run (`asked_overlay`), the companion must not rely on that prompt | orb switch shows "needs Display over other apps" with a button to the settings page; no orb; outside-app access (tile, widget, shortcuts, notifications) keeps working. If revoked while shown: `windows.addView` throws or the window is removed; catch, remove, set state "unavailable" (as `Overlay.show` already catches). `Settings.canDrawOverlays` re-checked on resume and before each add. |
| `POST_NOTIFICATIONS` (already declared) | proactive updates, approvals, reminders | in context when the user enables notifications for the companion | updates stay in the in-app/orb feed; unread count still works; a banner explains "system notifications are off". FGS notification is unaffected. |
| `RECORD_AUDIO` (already declared) | voice | existing flow | voice buttons disabled with reason; chat still works |
| FGS `microphone` (existing `JarvisService`) | voice | existing | no new FGS; orb voice asks `JarvisService`; see 3.1 |
| Notification channels (new ids, proposed) | grouping and user control | created lazily when the feature is first enabled, not at install | user can mute per channel; policy engine must check `NotificationManager.areNotificationsEnabled()` and channel importance before posting |
| Notification listener access (existing, off by default) | Connect C6 phone-to-PC | unchanged | The companion does not read other apps' notifications. Do not reuse this grant to feed the orb. |
| Accessibility (`PhoneControl`, existing, off by default) | phone control by the brain | unchanged | The companion never uses it for context; "no accessibility surveillance" is a requirement. The orb must not enable it. |
| `REQUEST_IGNORE_BATTERY_OPTIMIZATIONS` | not requested | never by default | [R] Play policy prohibits requesting direct exemption unless the core function breaks; Jarvis may point the user to the settings list, but the orb never asks. |
| `HIDE_OVERLAY_WINDOWS` | not requested | never | none; Jarvis does not hide other apps' overlays |
| `USE_FULL_SCREEN_INTENT` | not requested | never | [R] restricted to calling and alarm apps targeting 14+ |
| Exact alarm permissions | reminders on the phone | not in the first build; reminders live on the PC scheduler (`reminders.py`) and arrive as events | reminder events arrive late in Doze; show "delivered late" |
| Quick Settings tile (no permission; user adds it) | outside-app access | `requestAddTileService` from the Companion settings, in context | the tile simply does not exist |
| Widget, shortcuts, share target | outside-app access | no permission | n/a |
| `NEARBY_WIFI_DEVICES` | maybe, Android 16 local network | decide after the test in 3.18 | event sync falls back to the Tailscale route (`PcRouting`/`NETWORK_ROUTES.md`) |

## 5. Behaviour by API level (what the companion must handle)

| API | Behaviour that matters | Source |
|---|---|---|
| 26 (min) | Channels required; `TYPE_APPLICATION_OVERLAY` is the only overlay type (`TYPE_PHONE` etc. unusable); background services restricted so use FGS | channels page [R]; the rest [U] |
| 29 | Background activity launch restrictions begin | [R] (background-starts page: "Since Android 10") |
| 30 | `FOREGROUND_SERVICE_TYPE_MICROPHONE` constant used by `JarvisService`; bubbles need conversation shortcut when targeting 30 | [Repo], [R] |
| 31 (12) | Foreground-service background-start restriction; untrusted-touch rules and 0.8 max opacity; `setHideOverlayWindows`; restricted standby bucket; expedited work no longer FGS-backed | [R] |
| 33 (13) | `POST_NOTIFICATIONS` runtime permission; `requestAddTileService`; Doze/standby unchanged | [R] |
| 34 (14) | FGS types required (targeting 14+); FGS start checks permissions for type (mic needs `RECORD_AUDIO` while in use); `startActivityAndCollapse(Intent)` throws; PendingIntent sender opt-in; JobScheduler ANR on slow callbacks; `ACCESS_NETWORK_STATE` required when scheduling network-constrained jobs (already declared) | [R] |
| 35 (15) | SAW FGS exemption requires a visible overlay window; creator PendingIntent opt-in; `BOOT_COMPLETED` cannot start several FGS types; edge-to-edge enforced for targeting 35 | [R] (edge-to-edge from the Android 16 page's statement about Android 15) |
| 36 (16) | Job quota changes (jobs concurrent with FGS); broadcast priority scope; announcements deprecated; targeting 36: predictive back, orientation restrictions ignored on large screens; Local Network Permission (opt-in) | [R] |
| 37 (17) | Bubbles as windowing mode; `IntentSender.sendIntent` BAL opt-in; task-hijack protection opt-in `allowCrossUidActivitySwitchFromBelow`. Only what the pages above say; Android 17 behaviour changes page not read | [R] (partial) |

## 6. Notification channels proposed for the companion

Ids and importance are **proposals for companion-core**; importance cannot be changed after creation, so settle them before the first release that creates them.

| Channel id | Importance | Used for |
|---|---|---|
| `companion_updates` | LOW | normal updates, briefings (no sound by default) |
| `companion_attention` | HIGH | approvals, task failed, security |
| `companion_task` | LOW | ongoing task indicator if a notification mirror of the orb is needed |

Existing `alerts` (HIGH) stays as is. DND: whether the companion may set `setBypassDnd` is **[U]** (page not read); the product rule is that it never requests DND bypass, and quiet hours are an in-app policy layered on top of the system's.
