# C11 keyboard and mouse sharing

The owner chooses a paired phone or tablet and one edge of a PC monitor. One session controls one target.

## Starting at the PC

1. In Devices, the owner enables **Share keyboard and mouse** for the selected device. Store the grant as
   `input_share`. Omit it from `DEFAULT_GRANTS` for both existing and newly paired devices.
2. The owner chooses **Start sharing** on this PC. Authorize the direct action with `this_pc_only=True`,
   reject device-scoped callers, and refuse while paused or in safe mode.
3. Separately check `app_devices.allowed(target_id, "input_share")`. The local caller has no device ID for
   `authorize` to check. Bind the session to the authenticated target. Pairing or trust alone grants no access.

## Windows

Show **Sharing with <device>** and **Take back input** throughout the armed and active session. Install low-level
mouse and keyboard hooks only within that session. While armed, pass input through locally. Sample the pointer
on the selected external monitor edge in physical pixels, subtracting the monitor origin, which can be negative.

Start a 250 ms dwell at that edge. Leaving cancels the dwell. Sample there even when the mouse is stationary.
Begin forwarding only with all physical keys and buttons up (reset the dwell while any are held). The cursor
enters the opposite edge of the target at the same fraction along the edge. Show a pointer on the target.

While forwarding, accumulate physical mouse deltas from the latest target position. Moving past the entry edge
brings input back to the corresponding PC edge. Merely touching the entry pixel is safe. Register **Ctrl+Alt+F12**
for take-back before arming. The existing emergency **Ctrl+Alt+Shift+J** takes input back and still pauses Jarvis.

Handle both chords locally before forwarding or suppressing their trigger. If either escape path or the indicator
is unavailable, refuse to arm. On release, restore local routing and remove hooks immediately, independently of
delivery to the target. Reconcile held modifiers/buttons and consume orphan key-ups from the finished session.
Require a new local start after release. A layout, DPI or orientation change ends the current session.

Capture only on the owner's unlocked interactive desktop. Stop on session switch, lock, UAC, secure desktop,
or uncertainty about the active desktop. Never capture there, replay buffered input there, elevate a helper,
or bypass a lock or consent prompt. Apply the same boundary to a future receiving PC.

## Android

Use the existing phone-control accessibility service. Require its Android permission and the owner's per-device
input-sharing switch. Keep existing phone-control checks on operations that use them. Recheck consent and lock
state before dispatch. Turning the switch off, losing the service or locking the phone cancels gestures and ends sharing.

| Wire kind | A | B |
| --- | --- | --- |
| 1 Move | Target pixel x | Target pixel y |
| 2 Key | USB HID keyboard-page usage, 4–115 or 224–231 | 1 down, 0 up |
| 3 Button | 1 primary, 2 secondary, 3 middle | 1 down, 0 up |
| 4 Wheel | 1–15 vertical detents | 1 up, 0 down |
| 5 Release | 0 | 0 |

Render motion as a cursor. Translate supported presses and drags into accessibility gestures, scrolling into
supported scroll actions, and supported editing keys into actions on the focused editable node. Accessibility
cannot inject arbitrary hardware keys into every app. Skip unsupported actions and refuse protected surfaces.

## Stream and latency

Negotiate C11 version 1 and both pixel sizes on a fresh authenticated, ordered channel for each local start.
Each frame is nine bytes in network order, `uint32 sequence, uint8 kind, uint16 A, uint16 B`. Start at 1 with a
move. A gap, duplicate or invalid frame closes the session. Discard the entire channel and its queue on close.

Poll on a monotonic clock. Coalesce motion to the latest point every 17 ms and flush it ahead of a discrete event.
Each end budgets 120 frames/s with a burst of 32. Overload ends sharing. Release bypasses that budget.
Sixty seconds without input ends forwarding (owner's choice 2026-11-30; was five seconds). A quiet link ends it
sooner: the phone stops after 1.5 s without a server ping and the PC capture exits after 500 ms without the server. The receiver runs its own timer and releases every held input on
close, including link loss. Propagate close in both directions. Never log key values, pointer trails or typed text.

On a LAN, target p50 ≤30 ms and p95 ≤60 ms from physical input to visible response, excluding the entry dwell.
Measure with high-speed video. Target local take-back within one display frame. End a stalled stream instead of queuing input.
