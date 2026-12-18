# Wayland design (implemented behind flags, unverified on a real compositor)

Status: portal backends exist behind the experimental flag `linux_wayland` (default off; see "Implemented" at the end). With
that flag off, on a Wayland
session every `linux_capture` / `linux_input` call raises `NotAvailableHere` saying the xdg-desktop-portal
ScreenCast / RemoteDesktop permission is needed and not implemented yet. XWayland is deliberately not used as a fallback:
it shows only X11 windows (the rest comes back empty) and XTest events do not reach native Wayland windows, so it would
look like it works and silently do the wrong thing.

## Detection
`XDG_SESSION_TYPE=wayland`, or `WAYLAND_DISPLAY` set while the type is not `x11`. Explicit `x11` wins. No `DISPLAY` and no
Wayland: "no display".

## Portal path (to build)
All over D-Bus (`org.freedesktop.portal.Desktop`), user-consented, per session:

1. **Capture: `org.freedesktop.portal.ScreenCast`.** `CreateSession` -> `SelectSources(types=MONITOR|WINDOW, multiple=true,
   cursor_mode=embedded, persist_mode=2)` -> `Start` (the compositor shows its own picker; Iris cannot skip it) -> `OpenPipeWireRemote`
   returns a PipeWire fd. Frames come from the node ids in the `Start` response. Keep the `restore_token` so the owner is asked
   once, not on every launch. Monitor list and positions come from the stream properties (`position`, `size`).
2. **Input: `org.freedesktop.portal.RemoteDesktop`.** Same session as ScreenCast (`SelectDevices(types=KEYBOARD|POINTER)`),
   then `NotifyPointerMotionAbsolute(stream, x, y)`, `NotifyPointerButton`, `NotifyPointerAxisDiscrete`, `NotifyKeyboardKeysym`
   (keysyms, so Unicode typing maps to the same keysym logic as X11) and `NotifyKeyboardKeycode`. No fake devices, no uinput.
3. **Permission model.** Nothing works until the owner approves in the compositor dialog. A revoked session or a closed portal
   must surface as `NotAvailableHere("permission withdrawn")`, never as a silent no-op. The existing guards still apply:
   `state.paused()` emergency stop, the user-activity refusal, and the approval prompts.
4. **User-activity detection** has no polling equivalent on Wayland (no global `XQueryPointer`). Options: the compositor's
   own idle/input notifications where offered; otherwise treat "the user touched input" as unknown and require Guide mode
   (confirm each step). Decide before enabling Drive mode on Wayland.
5. **Elements** stay on AT-SPI (D-Bus, works under Wayland); that is lane `linux_a11y`, separate from this design.

## Implementation notes
- D-Bus client: prefer `jeepney` (pure Python, small) or `dbus-fast`; both are new dependencies, so this is an owner decision.
  `gi`/`GLib` from the system python is the zero-dependency route but ties the feature to distro python packages.
- PipeWire frames: GStreamer (`pipewiresrc`) or `pw-cat`-style tooling; a small Rust helper is justified here (unlike X11,
  where the measured ctypes grab is ~6 ms per 1080p frame).
- Test plan: a mocked D-Bus portal for unit tests, a Weston headless or `mutter --headless --wayland` session in CI, and a
  real GNOME-on-Wayland Ubuntu desktop for the consent flow (owner needed).

## Acceptance
Honest error on Wayland today (done, unit-tested). Portal capture and input verified on Ubuntu 24.04 GNOME Wayland by a
person, with evidence labelled "manual", before the flag may be advertised as supported.

## Implemented (flag `linux_wayland`, with `linux_capture` / `linux_input`; all default off)
Files: `desktop_platform/portal.py` (jeepney transport, consent session, token store), `wayland.py` (capture, input).
- **jeepney** 0.9.0, licence MIT (read from its installed `dist-info`: `License-Expression: MIT`, LICENSE "Copyright (c) 2017 Thomas Kluyver").
  Optional, never in required dependencies; missing => `NotAvailableHere`.
- **Consent**: the compositor's dialog only. Iris sends CreateSession / SelectSources / SelectDevices / Start and waits up to 180 s;
  cancel or any error => fail closed. The first input action (not startup) opens the dialog.
- **Token**: only the portal `restore_token`, in `<data dir>/wayland_portal_token.json`, 0600, written atomically, shape-checked,
  never logged or put in an error. `portal.revoke_permission()` deletes it and closes live sessions (the owner can also revoke in
  the desktop's privacy settings; a revoked session makes the next Notify fail => "Permission withdrawn", then a new dialog).
- **Capture (smallest honest step)**: one-shot `org.freedesktop.portal.Screenshot` (non-interactive), file read then deleted.
  Whole desktop only; per-monitor `grab(n)` and `monitors()` refuse. The ScreenCast session and `open_pipewire_remote()` exist but
  no PipeWire frame is read: that is the documented next step (needs `pipewiresrc`/GStreamer or a small helper).
- **Input**: RemoteDesktop NotifyPointerMotion(Absolute) / Button / AxisDiscrete, NotifyKeyboardKeysym. Pause switch honoured.
- **Gaps**: no user-activity detection on Wayland (optional `activity` hook, none wired); treat Drive mode as Guide mode there.
  A `window` argument is refused (the focused window is not readable) unless an `active_title` hook is given.
  Keysym delivery of shifted/Unicode characters depends on the compositor: not checked.
- **Evidence**: unit tests with a fake portal (Windows, WSL). WSL (WSLg) has a session bus but no xdg-desktop-portal, no grim,
  pw-cat, GStreamer or PipeWire bindings: only "no portal running => NotAvailableHere" was seen on the real jeepney path.
  **Not verified on a real compositor.**
