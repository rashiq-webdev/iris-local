# Acting modes (Drive, Background, Guide, Dry run)

One setting, `act_mode` (`drive` default, `background`, `guide`, `dry_run`), chosen in Settings > General > Acting mode
(this PC only). Code: `jarvis_core/act_modes.py`; the Broker enforces it on every call. Idea from Freefall's four modes
(MIT), written for Iris.

| Mode | What Iris does |
|---|---|
| Drive | Real mouse and keyboard (today's behaviour). Needs the standing grant `drive_mode` once the install is migrated. |
| Background | Acts through UI Automation patterns (Invoke, Value, Toggle, SelectionItem, ExpandCollapse): no pointer move, no focus change, and the user's own typing does not stop the request. No pattern: the call is refused with "needs Drive mode". |
| Guide | Shows where to look, never acts (`GUIDE_MODE.md`). |
| Dry run | Plans and checks, does nothing (`docs/security/DRY_RUN.md`). |

## Compatibility

The older settings `dry_run` and `guide_mode` still work. The strictest of `act_mode`, `guide_mode` and `dry_run` wins
(guide > dry_run > background > drive). Choosing a mode in Settings writes all three so they agree. Defaults are
unchanged: Drive, both flags off.

## Drive consent and migration

`act_modes.migrate()` runs once at server start and stores `drive_consent = "required"`.
- Existing install (stored settings or an audit log exist): also adds the grant `drive_mode`. Nothing changes for the
  owner. The grant is listed under Standing approvals and revoking it applies to the very next call, even in a running
  request (Drive then behaves as Background).
- New install: marker only. Drive behaves as Background until the owner picks Drive in Settings and confirms, which adds the grant.
- Before migration runs (older store, tests) the marker is empty and Drive needs no grant.
The disk check can call a fresh install "existing" if an installer saved settings first; the installer should call
`act_modes.migrate(existing=False)` before the server starts.

## Background details

- `screen_act` click: Invoke, Toggle, SelectionItem or ExpandCollapse, in the order that suits the control type.
- `screen_act` type: ValuePattern `SetValue` with the current value plus the text (appended; Drive mode inserts at the caret).
  The result says so and reads the value back. Read-only fields and password boxes are refused.
- `click_element` the same. `type_text` works only when the window has exactly one writable field.
- Refused (need Drive): double-click, right-click, Enter after typing, `press_shortcut`, `scroll_window`, `window_action` focus / move_resize.
- Not covered: launching apps or sites (`open_app`, `open_website`) still bring a new window forward.
- The mode is carried to the Windows session helper with each call, so another account's helper acts in the mode the server decided.

## Confirmation pill (event model)

`jarvis_core/pill.py`: a non-modal countdown (summary up to 160 characters, 1 to 30 seconds, Cancel / Now). Outcomes `now`,
`cancelled`, `expired` are distinct and final. Routes (signed in, this PC only): `GET /api/v1/guide/pill?since=N`,
`POST /api/v1/guide/pill/result {"id", "result": "now"|"cancel"}`. The modal approval box stays the default (see below).

## Not verified

Real UI Automation against real apps (tests use fakes); pywinauto pattern behaviour in Chromium and Electron apps varies.

### Wired to the Broker (setting `confirm_pill`, default off; `confirm_pill_seconds` 3 to 15, default 5)

`jarvis_core/confirm_pill.py` is the adapter the Broker uses at its approval step. A pill replaces the modal box only when
ALL hold: the setting is on; the request was typed in the Iris desktop app on this PC (`CancelToken.desktop_pc`, set in
`jarvis_server/voice.py` from the signed-in this-PC desktop caller; voice, phone, mcp, terminal, unattended and Jarvis Live
requests never have it); the tier is routine or consequential; the Broker did not mark the call must-ask (untrusted-content
gate, read-only-granted model, risk-model signal); and the pill window read the feed in the last 6 seconds. Advanced tier
and everything else keeps the existing modal. Outcomes: Now approves, Cancel denies, running out of time denies, except a
routine pill, which goes ahead (its sentence says so). Stop, emergency stop and pause cancel an open pill ("cancelled").
Taps only arrive through the this-PC-only route.

Note: today the permission rules never ask for a routine call (routine is allowed outright), so in practice only
consequential approvals become pills; the routine "goes ahead after the countdown" path is implemented and tested in the
adapter but no Broker path reaches it yet.

Desktop: `desktop/src-tauri/src/pill.rs` opens a small transparent always-on-top window (`#pill`, drawn by
`desktop/src/views/ConfirmPill.tsx`) at the bottom centre of the main monitor while `confirm_pill` is on. It is click-through
while nothing is pending and never takes keyboard focus by itself: click it or switch to it, then Enter = Now, Esc = Cancel
(Enter is ignored for the first half second after focus). Reduced-motion setting: no slide-in, plain bar. Evidence: unit and
component tests plus `cargo check`; the window has not been looked at on a real screen.
