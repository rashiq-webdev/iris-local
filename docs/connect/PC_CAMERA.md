# Seeing the PC's camera on the phone: design (2026-12-05)

Status: stages 1-3 built on branch pc-camera (worker, server, phone page, desktop switch, tests with a fake camera); stage 4 (real test with the owner at the PC) not done. Asked by the owner on 2026-12-05 ("like pc mic ... I want pc cam, need to see the pc cam from phone").
The PC has one camera ("Integrated Camera", DirectShow). PyAV 18 in the venv has the `dshow` demuxer and an MJPEG encoder; OpenCV is not
installed and is not needed.

## Principle: the same rules as the PC microphone, because a camera is at least as private
The PC microphone feature (`jarvis_server/mic.py`, `jarvis_core/mic_worker.py`) is the template. Its rules carry over unchanged:
- **Off by default, two switches:** a setting on the PC ("Allow PC camera", turned on at the PC with a confirmation) AND a per-phone grant
  (`pc_cam`, "See this PC's camera", off by default). Neither alone is enough.
- **Never silent:** a notice window on the PC must be on screen, in front and not covered while the camera is open (the mic worker's
  notice check, exit code 21 when it cannot be shown). It says which phone is watching and has a Stop button.
- **One viewer at a time,** a hard limit of 30 minutes per session (then the phone must ask again), and the PC's emergency stop,
  pause, safe mode and Privacy Mode all end it at once.
- **Audit** records start and stop with the phone's name and the duration, never a picture.
- **Nothing is stored:** frames are encoded and sent, never written to disk or kept after the connection ends.

## How it works
- **Worker:** a child process (like `mic_worker`) opens the camera with PyAV (`format="dshow"`), encodes small JPEG frames (640x480, about
  8 per second, quality 60) and writes length-prefixed frames to its stdout. The server relays them over a WebSocket to the phone.
  The worker exits when its parent dies, when stdin closes, or at the time limit (the same pattern as the other workers).
- **Phone:** a **PC camera** button next to the PC microphone control opens a viewer (an `<img>` fed from blob URLs, like the lock-screen
  viewer) with a Stop button and a note that the PC shows a notice. It works over the fast home route and over the VPN. JPEG at
  640x480 and 8 fps is roughly 250 KB/s, which a phone can take; the quality drops automatically if the link is slow.
- **Route:** `GET` WebSocket `/api/v1/connect/camera` with sign-in, the `pc_cam` grant, the setting, not paused, not in safe mode;
  `POST /api/v1/connect/camera/settings` for the on-PC switch (this PC only, confirmed); a Settings card in Jarvis Desktop next to the
  PC microphone.

## Open questions with the proposed answer
- **While the PC is locked or asleep?** Windows may refuse the camera in a locked session, and a sleeping PC serves nothing. Proposed:
  say so plainly ("the PC is locked; the camera can't be used") and test on this PC before promising it.
- **Microphone with it?** Not in this version (video only). The PC microphone feature already exists and can be started separately.
- **Recording or snapshots?** No. A "save a photo to the phone" button could come later, with its own consent.
- **The camera's own light:** the hardware light is the final signal; the notice window is the second.

## Stages (each ends with tests and an independent review)
1. Worker: open the camera, JPEG frames, limits, exit codes, with a fake camera in tests.
2. Server: setting, grant, WebSocket route, notice check, audit, Desktop switch.
3. Phone page: the viewer, errors, Stop; then a tile in the native app if wanted.
4. Real-camera test on this PC (the owner at the PC: the notice shows, the light comes on, Stop works), then install.
