# Screen stream and visual grounding (experimental, lane R4)

Two flags, both **off by default** (`state.DEFAULTS`). With a flag off its tool is not offered to the model and its handler refuses.

| Flag | Adds | Tier |
|---|---|---|
| `screen_stream` | `screen_look(question)` | consequential, grant `screen_capture`, local vision engine only |
| `visual_grounding` (needs `screen_stream`) | `screen_point_click(x, y, label)` | consequential, no grant: always asks |

Other settings: `screen_stream_private_app` (program name; Private mode), `screen_stream_fps` (default 2, hard cap 5),
`screen_stream_max_minutes` (default 10, hard cap 30), `screen_stream_background` (default off: a capture thread; off means
frames are taken only when a tool asks).

## Frame source (`jarvis_core/frame_stream.py`)
grab (platform capture) -> downscale (long edge <= 1280) -> Private mask -> 96x60 grayscale change gate (mean difference or >= 2
changed cells; heartbeat every 2 s) -> ring of 4 frames with sequence numbers and times. Each frame carries its scale and the
virtual-screen origin, a changed-rectangle estimate (from the thumbnail, so coarse) and the monitor numbers the change touched.
Frames are held in memory only: nothing is written to disk or to a log, and `stop()` empties the ring. Limits: fps cap for every caller,
maximum minutes, idle stop, emergency stop.

**Private mode**: only the named program's visible window regions are shown; everything else is black, including another program's
window or toast on top of it. No window, minimized, or an unreadable window list gives a black frame or no frame, never the full screen.
Overlay windows of other programs black out the area they cover.

## Grounded click
`x, y` are pixels of the frame `screen_look` last showed. After approval, under the screen lock, it refuses: guide mode, pause or a stopped
request, a point outside the frame or the virtual screen, outside the Private-mode window, a protected or unidentified program, a
label asking for a password/code/card, a window that is not the one shown in the approval, a UI Automation password box under the
point, and a frame older than 1.5 s whose surroundings (a 96 px square) changed. The window under the point is read again right
before the click. When UI Automation cannot answer for that window (many browser pages), the click goes ahead and the result says
`password_check: unavailable`. Not supported while another Windows account's helper is the screen.

## Evidence
See the lane report: unit tests with fake capture and a measured gate cost; not run against a real vision model or a real multi-monitor PC.
