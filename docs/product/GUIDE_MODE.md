# Guide mode and the overlay (experimental, off by default)

Guide mode makes Iris show where to look instead of acting. The design is original to Iris; no Freefall code,
branding or art is used.

## Settings (both default to off)

- `guide_mode`: only guide drawings and read-only tools run. The broker refuses every tool whose risk tier is above
  `read` (other than the guide tools) with "guide mode is on ...". Dry run and the usual approvals still apply.
- `overlay_companion`: the desktop app opens a transparent, click-through, always-on-top overlay window over all
  monitors and draws the events; a small companion dot shows idle, listening, working or done. The app checks the
  setting every few seconds, so no restart is needed.

## Verbs (`jarvis_core/guide.py`)

`guide_point` (x, y or a `screen_elements` number, label), `guide_circle`, `guide_arrow`, `guide_highlight`,
`guide_clear`. Limits: coordinates inside the virtual screen, label 60 characters on one line, 12 shapes on screen,
a shape lasts at most 120 s (20 s default). Refused: a drawing over a password box (UI Automation `IsPassword`), a
label asking for a password, PIN, code or card number.

## Feed

`GET /api/v1/guide/events?since=N` (signed in, this PC only) returns `{overlay, cursor, state, events}`; the overlay
polls it every 400 ms. `POST /api/v1/guide/state` and `/clear` set the dot and empty the screen. Drawings are
published only by the guide tools inside the server.

## Known limits

- Password-box detection needs UI Automation in the same Windows session as the screen; a control that does not
  expose `IsPassword` (some web and custom-drawn fields) is not detected. Treat guide labels as untrusted by the app
  underneath.
- Screen pixels are converted to the overlay's pixels with the overlay window's own scale factor; monitors with
  different scaling are not verified.
- Visual rendering of the overlay has not been run or screenshotted.
