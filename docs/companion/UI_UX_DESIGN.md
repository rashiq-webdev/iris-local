# Jarvis Companion: UI and UX design

Status: draft, 2026-12-06 (companion-docs lane). Tokens below were read from `android/app/src/main/java/com/jarvis/local/JarvisDesign.kt` and `Overlay.kt` today. Anything not in those files is marked **proposal**. Android behaviour cited with [R] is sourced in ANDROID_PERMISSIONS.md.

## 1. Design tokens actually in the code

`JColors` ("Obsidian Cyan Precision", Stitch redesign 2026-12-01):

| Token | Value | Use |
|---|---|---|
| Ground | `0xFF0B1220` | canvas |
| Card | `0xFF121A2B` | cards |
| CardHigh | `0xFF19202E` | card in card, inputs |
| CardHighest | `0xFF232A39` | pressed / selected |
| Line | `0xFF1F2A40` | 1 px hairline |
| LineStrong | `0xFF2D3B59` | overlays, focused fields |
| Text / TextMuted / TextFaint | `0xFFDCE2F6` / `0xFFBDC8D1` / `0xFF87929A` | text |
| Cyan / CyanSoft / OnCyan / CyanTint | `0xFF38BDF8` / `0xFF8ED5FF` / `0xFF04202F` / `0x1F38BDF8` | the one accent |
| Green / GreenTint | `0xFF52E87C` / `0x1F52E87C` | ok |
| Amber / AmberTint | `0xFFF5B942` / `0x1FF5B942` | warning |
| Red / RedFill / RedTint | `0xFFFFB4AB` / `0xFFE11D48` / `0x1FFF6B6B` | danger text / destructive fill / tint |

`JType` (Inter regular/medium/semibold): HeadlineXl 28/36 sp, HeadlineLg 24/32, HeadlineMd 18/26, BodyLg 15/24, BodyMd 14/20, BodySm 13/18, Label 13/16 (medium), Section 11/16 (medium, +0.04 em).
Components available: `JarvisCore(size = 28.dp, active)` (cyan ring around a dot, the logo and voice state), `StatusChip(text, Tone.Ok|Warn|Danger|Info|Neutral)`, `JCard`, `PrimaryButton`, `SecondaryButton`, `ActionTile`, `SectionLabel`, `ScreenHeader`.
`Overlay.kt` (the existing card) builds with Android `View`s, not Compose, uses `dp(8f)` corner radius and a 1 dp stroke in the `CARD_HIGH`/`LINE` colours, and runs infinite `ValueAnimator`s (rotating glow, breathing orb, sound bars) while visible. The orb must not copy the always-running animators in its collapsed state.

Fact that affects the brief: **`JarvisTheme` is dark only** ("The app is dark by design", `darkColorScheme`, and `themes.xml` hard-codes `#0B1220`). There are no light or AMOLED tokens today.

## 2. Light, dark, AMOLED

| Mode | Status | Rule |
|---|---|---|
| Dark (default) | exists | use `JColors` as is |
| AMOLED | **proposal**: Ground `0xFF000000`, Card/CardHigh kept at least one step above so hairlines still read; keep `Cyan` | reduces emitted light on OLED [U: measure on the owner's panel type before claiming savings] |
| Light | **proposal**: needs a full token set that does not exist; do not ship a light orb by tinting the dark palette | follow system setting only if companion-overlay defines the tokens; otherwise the orb stays dark and says so |
| Contrast | contrast ratios of `Text`, `TextMuted`, `TextFaint` on each ground are **not computed here**; compute and record in OVERLAY_AUDIT.md or here before release | 4.5:1 text, 3:1 icons/controls are the commonly cited WCAG targets [U: not read in this lane] |

The orb floats over arbitrary app content, so it must carry its own edge (1 px `LineStrong` ring plus a soft background) and not rely on the colour behind it.

## 3. States

```mermaid
stateDiagram-v2
  [*] --> Off
  Off --> Collapsed: master switch on + overlay allowed
  Collapsed --> Expanded: tap
  Collapsed --> Voice: double-tap / voice shortcut
  Collapsed --> Minimised: swipe to edge
  Minimised --> Collapsed: tap edge handle
  Expanded --> Chat: open chat
  Expanded --> Updates: open updates
  Expanded --> Approval: approval arrives or tapped
  Expanded --> Collapsed: outside tap / back / swipe
  Chat --> Expanded
  Voice --> Collapsed: done / stop
  Collapsed --> Customize: long-press
  Customize --> Collapsed
  Collapsed --> Dismissed: drag to dismiss target
  Dismissed --> Collapsed: re-enabled from tile / notification / settings
  Collapsed --> Off: permission revoked or switch off
```

| State | Content | Window |
|---|---|---|
| Collapsed | small orb (`JarvisCore` style), optional unread count badge, task indicator ring when a task runs, offline mark when PC unreachable, error mark when stopped | non-focusable (`FLAG_NOT_FOCUSABLE`), window sized to the orb only (ANDROID_PERMISSIONS.md 3.2) |
| Expanded (command center) | grid of feature registry entries with real availability (Available / Needs PC / Needs permission / Disabled), placement label (Phone / PC / Authorised cloud), emergency stop always visible | may need focus only for the chat input |
| Compact chat | short thread, input, voice button, placement label, Stop | focusable only while typing |
| Voice | listening / thinking / speaking states, Stop; reuses `JarvisService`, does not hold the mic when closed | non-focusable |
| Update panel | personalised list: unread first, grouped, snooze / dismiss / open | |
| Approval panel | the action in plain words, where it runs, Allow / Deny, timeout shows "expired", never auto-allows | must resist tapjacking: see 6 |
| Task indicator | progress ring or label on the orb; tap expands to the task | |
| Offline | orb dimmed with a mark; panels say "Your PC can't be reached" and list what still works on the phone | |
| Emergency stop | one large control in the expanded view and a long-press action on the orb; stops speech, drops the request, sends `cancel`, works offline (phone side) | |

## 4. Gestures and non-gesture alternatives

| Gesture | Action | Alternative without that gesture |
|---|---|---|
| Tap | expand / collapse | accessibility action "Open Jarvis"; tile; shortcut |
| Double-tap | start voice | accessibility action "Talk to Jarvis"; voice button in expanded view; tile; wake word |
| Long-press | customise | accessibility action "Customize orb"; Companion settings in the app |
| Drag, snap to edge, drag to dismiss | move / hide | "Move to left/right/top/bottom" accessibility actions; position picker in settings; "Hide orb" action and a switch |
| Swipe to edge | minimise | "Minimise" accessibility action |
| Emergency stop | stop | button in expanded view; notification action; tile; `Stop` voice command (existing `STOP`) |

Rules: expose each gesture as an `AccessibilityNodeInfo` custom action (Compose: `customActions`); the double-tap timing must not conflict with TalkBack's own double-tap activation (the orb should be a single "button" node whose actions are the list above) **[U: verify with TalkBack on device, T20]**. Minimum touch target 48 dp is the commonly cited Android guideline [U: not read in this lane]; collapsed orb visual size can be smaller if the hit area is 48 dp, but then the window grows and 3.2 in ANDROID_PERMISSIONS.md applies. Android 16 deprecates `announceForAccessibility` [R]: state changes ("new update", "task done") use live regions or pane titles, never announcements.

## 5. Reduced motion and idle

- Read the system animation scale; when animations are off, drop spring/overshoot entrances (the existing card uses `OvershootInterpolator`) and show state with shape/colour/text only. **[U]** exact setting to read (`Settings.Global.ANIMATOR_DURATION_SCALE` or the newer remove-animations setting) must be checked on API 26-36.
- Collapsed orb has **no running animator**. State changes animate once and stop. Any "breathing" is limited to the Voice state and stops on exit (static idle requirement, BATTERY_BENCHMARKS.md).
- Never convey state by colour alone: `StatusChip` already pairs a dot with text; the orb badge needs a glyph or number, not just a colour change.

## 6. Safety in the UI

- Approval and emergency-stop controls must not be tappable through another app's overlay: set `filterTouchesWhenObscured` on those views [R tapjacking page] and ignore events with `FLAG_WINDOW_IS_PARTIALLY_OBSCURED` where it does not break benign use [R]. Android 12+ already blocks full-occlusion touches from untrusted overlays [R], but partial occlusion has no default protection [R].
- The orb never shows message bodies, one-time codes or file names on a locked device; a public version of text is used until unlock (T51).
- Every panel that starts something states where it runs: `Phone`, `PC`, or `Cloud (authorised)`. Cloud is never a default and never a silent fallback.
- No `FLAG_SECURE` is required by the platform for the orb; whether to set it on the approval panel (to keep it out of screenshots and screen mirroring, which `MirrorService` does) is a decision for the overlay lane **[U]**; the `FLAG_SECURE` semantics were read in the `WindowManager.LayoutParams` reference [R].

## 7. Layout rules: tablets, split-screen, cutouts, rotation

- Store position as an edge plus a fraction along it, not pixels, and re-clamp on every configuration change, because the system can change an overlay's position, size or visibility at any time [R].
- Keep out of display cutouts and system gesture areas: query window insets (cutout, system gestures) on every layout; keep the orb at least one orb-width away from the bottom gesture bar and the status-bar cutout **[U]** The exact API (`WindowMetrics`, `getDisplayCutout`, `setSystemGestureExclusionRects`) is for the overlay lane to choose; the exclusion-rects method exists on `Window` [R, Window reference].
- Split-screen and freeform: the overlay is a window over the display, not over one app, so it can overlap both panes; the orb snaps to the nearest display edge, not to a pane.
- Foldables/tablets (`sw >= 600dp`): same orb size in dp; expanded panels use a max width (proposal: 360-420 dp) rather than full width. The project targets 35; once it targets 36 these displays ignore orientation locks [R], so panels must work in landscape.
- The existing card is full-width with `FLAG_LAYOUT_IN_SCREEN`; the orb panels must not reuse that assumption on wide screens.

## 8. Customisation surface (settings)

Name, appearance, accent, size, opacity, position, personality, language, voice, animation (on / reduced / off), notification style. Opacity is the orb's drawing alpha; the window `LayoutParams.alpha` stays 1.0 so the orb remains a normal touch target [R: the 0.8 rule concerns overlays that let touches pass through to other apps]. Defaults come from the tokens above; the cyan accent stays the default.

## Overlay implementation notes

_Written by the overlay lane (branch `companion-overlay`). Sizes below are code constants, not measurements: nothing here was run on a device._

**Windows and flags** (`CompanionOverlayController`)
- Three windows, all `TYPE_APPLICATION_OVERLAY`, gravity top-start, `FLAG_LAYOUT_IN_SCREEN | FLAG_NOT_TOUCH_MODAL`, window alpha left at 1.0 (opacity is the view's alpha), no full-screen scrim.
  1. Orb: exactly orb-sized (40-80 dp, default 56), `FLAG_NOT_FOCUSABLE | FLAG_ALT_FOCUSABLE_IM`. It never takes key focus and receives no touches outside its bounds. `ALT_FOCUSABLE_IM` keeps it behind another app's keyboard.
  2. Panel: sized to the panel (max 340 dp wide; 380 / 400 chat / 420 updates / 340 approval / 480 customize dp tall, capped to the usable area), placed beside the orb on its side. Same flags plus `FLAG_WATCH_OUTSIDE_TOUCH` for the shortcut, updates and customize modes (outside tap = back). Approval mode does not watch outside touches, so a stray tap cannot dismiss a question. `FLAG_SECURE` is set in the approval and updates modes (the PC can mirror this phone). `filterTouchesWhenObscured` is on the whole panel.
  3. Dismiss target: a 1-orb-size circle at the bottom centre, `FLAG_NOT_TOUCHABLE`, added when a drag starts and removed when it ends.
- Only the chat panel with its text field active clears `FLAG_NOT_FOCUSABLE | FLAG_ALT_FOCUSABLE_IM` (so the keyboard can type into it); back from the keyboard, an outside tap or leaving chat restores them. `softInputMode = ADJUST_NOTHING`; the chat window is positioned by hand: above the keyboard when an IME inset arrives, otherwise at the top of the usable area (at most 42% of its height).

**Layout and insets**
- Position is an edge plus a fraction of the free vertical range, stored separately for portrait and landscape; re-clamped on every configuration change (`ComponentCallbacks`), and the minimized orb hangs 55% off the edge. Usable area = display bounds minus system-bar and cutout insets (`WindowMetrics` on API 30+, status/nav bar resources before) minus an 8 dp margin. Panels on wide screens are capped at 340 dp.

**Accessibility**
- The orb has a live-region content description ("Jarvis, Listening. 2 unread updates...") that changes with the real state, `performClick` opens the shortcut menu, and the screen-reader actions menu offers: Open shortcuts, Talk, Open chat, Open updates, Customize, Minimize. Every panel control is at least 44-48 dp with a content description. Status messages use a polite live region. There is no `announceForAccessibility`.

**Motion**
- No animator runs while idle, done, error, offline, silent, hidden or when the system animator scale is 0 or "Reduce motion" is on. The orb animates only while listening (level-driven), thinking (breathe), executing (arc) or waiting for approval, scaled by the animation intensity; it stops on visibility loss and on detach.

**Deviations from this document**
- Light and AMOLED are not offered (the design system is dark-only today). `OrbConfig.surface` exists and is persisted but has no UI; AMOLED is a proposal only.
- Customization and the opt-in live in `filesDir/companion-overlay.json`, not in core's `CompanionPrefs`: the orb runs in the `:listener` process and SharedPreferences do not cross processes reliably. Core's `enabled` (update sync and notifications) is a separate switch on the orb's setup screen.
- Position drag, snap, drag-to-dismiss and the badge are fixed gestures; tap, double tap, long press, swipe-to-edge and badge tap are reassignable (`GestureAssignments`; a way to open the shortcut panel is always kept). Core's `CompanionSettings.gestures` (feature id per gesture) is not used by the orb.
- Where a typed request goes is shown under the text field (`DestinationRouter`, the same rule as `JarvisService.answer`). It is only a label.

