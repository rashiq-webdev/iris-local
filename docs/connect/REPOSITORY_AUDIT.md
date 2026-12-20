# Jarvis Connect: repository audit (Phase 0)

Audited on 2026-11-27 on branch `jarvis-connect-v1`, created from `cb02ec3` (Jarvis 2.0 complete, see
`docs/v2/IMPLEMENTATION_STATUS.md`). Both the worktree and the live install (`main`) were clean.

Labels:
- **[V]**: verified in code or on this PC today.
- **[D]**: taken from the v2 docs and not re-run.

## What already exists that Jarvis Connect builds on

| Area | What exists | Where | Notes |
|---|---|---|---|
| Device pairing | Paired phone app: a device key issued after PIN sign-in. Keys are stored hashed, expire after 180 days, can be revoked, and end their web sessions on revocation. Android keeps its key in the Keystore. | `jarvis_core/app_devices.py`, `/app/register`, `/app/devices/revoke`, `android/.../Jarvis.kt` [V] | `MAX_DEVICES = 5` is hard-coded. There is one device type (phone), no capabilities and no per-device permissions [V]. |
| Desktop sign-in | A local token (this Windows account only) is traded for a `desktop` bearer session. It works only from 127.0.0.1. | `jarvis_server/api_v1.py`, `web.bearer` [V] | |
| Transport | HTTPS through `tailscale serve`, plus 127.0.0.1 for the desktop app. | `voice_call_server.py` [V] | No LAN-direct listener, no mDNS/DNS-SD, no QR pairing, no USB transport for the API [V]. |
| Permissions | One `authorize()` for every direct action, and all 54+ POST routes classified with an inventory test. | `jarvis_core/permissions.py`, `tests/test_permissions.py` [V] | Rules are per action. There are no per-device capability grants yet [V]. |
| Remote PC screen | A WebSocket tile stream (64 px JPEG tiles, ack-paced, 7 quality levels, sharpening at rest). MJPEG is the fallback. The pointer is drawn into the picture. The picture covers the whole Windows virtual screen (all monitors as one). | `jarvis_core/remote_screen.py`, `jarvis_server/screen.py` [V] | Measured 7–9 fps on the phone over the Tailscale relay [D]. No video codec, no per-monitor selection, no audio [V]. |
| Remote input | click / double / right / move / scroll / type / key (key list allow-listed), audited, and refused in safe mode and while paused (`screen.input`). | `remote_screen.do_input`, `/screen/input` [V] | No drag, no pinch-zoom mapping, no modifier combos beyond the allow-list, no function-key row [V]. |
| Two Windows accounts | A per-account session helper runs screen, input and tools in whichever account is on screen. | `jarvis_core/sessions.py`, `session_agent.py` [V] | |
| Unlock / switch account | A SYSTEM helper types a saved PIN (DPAPI) on the lock screen; sign-in at power-on is optional. | `unlock_agent.py`, `jarvis_core/unlock.py` [V] | **Personal-use only.** It stores a Windows PIN, which the Connect brief forbids for connectivity features. It must stay isolated and off by default in any distributed build (see SECURITY_REVIEW). |
| Android control (ADB) | Tap, swipe, type, key, screenshot, list/launch apps, open page, install APK, push/pull file, and mirror (scrcpy). | `jarvis_core/tools_android.py` (18 tools) [V] | ADB only: the developer mode, needs USB debugging. scrcpy is **not installed** on this PC [V]. |
| Calls and messages | `android_call` / `prepare_call` (dial intent), SMS and WhatsApp drafts, WhatsApp calls from the PC, joining meetings. | `tools_android.py`, `tools_calls.py` [V] | Consequential, so they need approval. No incoming-call or SMS sync to the PC [V]. |
| Phone app | Native Kotlin: wake word, voice, overlay, notifier, phone brain, PcClient, one coroutine scope, 33 JVM tests. | `android/` [V] | No file browser, clipboard, NotificationListener, MediaProjection, or camera streaming [V]. |
| Desktop app | Tauri 2 + React. Overview, Chat (voice, live call), Tasks, Developer, Memory, Devices & models, Security, Settings; tray; global emergency hotkey. | `desktop/` [V] | No Connect views yet. |
| Files | PC file tools inside approved roots (protected folders, no junctions). Backup and restore. | `jarvis_core/tools_files.py`, `maintenance.py` [V] | No cross-device browser or transfer jobs. Push/pull exists only over ADB [V]. |
| Task engine | Persistent tasks with steps, leases, retries, approvals and events. | `jarvis_core/tasks.py` [V] | Suitable for resumable transfers and workflows. |
| GPU scheduler | VRAM budget for the LLM and speech models. | `jarvis_core/gpu.py` [V] | Doesn't account for video encoding yet. |
| Emergency stop | Pause flag, tray, Ctrl+Alt+Shift+J, `/stop`; stops managed processes. | `assistant.emergency_stop`, `desktop/src-tauri` [V] | Must also end remote streams and input (planned). |
| Clipboard sync | none | — [V] | |
| Notification sync (phone to PC) | none (PC to phone alerts exist through Web Push and the app's event feed) | — [V] | |
| Keyboard/mouse sharing | none | — [V] | |
| Screen extension / virtual display | none; **no virtual display driver installed** | — [V] | |
| Privacy Mode | none | — [V] | |

## This PC (the development machine)

Everything in this table is verified [V].

| Item | Value |
|---|---|
| OS | Windows 11 **Home** Single Language, build 26200. **No Remote Desktop host** (RDP hosting needs Pro or higher). |
| Displays | 1 active: the internal panel, 1920×1080, primary. A Dell U2723QE (USB-C) is known to Windows but not connected. |
| GPUs | Intel UHD Graphics (32.0.101.6790) plus NVIDIA RTX 4070 Laptop (32.0.16.1656), a hybrid setup. |
| Virtual display drivers | none installed (no spacedesk, Parsec VDD, IddSample or Virtual Display Driver). |
| Video encoders (PyAV 18.1.1 / bundled FFmpeg) | Usable: `h264_nvenc`, `hevc_nvenc`, `av1_nvenc`, `h264_qsv`, `libx264`, `h264_mf`. Each opened and encoded 1080p test frames. |
| Capture | GDI (PIL ImageGrab) only. No Desktop Duplication or Windows Graphics Capture binding is installed. |
| Python libraries already present | `av`, `cryptography`, `websockets`, `numpy`, `pillow`, `comtypes`, `psutil`, `sounddevice`. **Missing:** `zeroconf`, `aiortc`, `dxcam`/`mss`, `qrcode`. |
| Tools | ADB (`~/sdk/android/platform-tools`, Jarvis's server on port 5038), JDK 17, Android SDK 35, Rust 1.100, Node 26. Not installed: ffmpeg CLI, scrcpy. |

## Phone used for testing

Paired under its model name [V, from the device list]. It was disconnected from ADB during this audit, so its Android
version and ColorOS details are still to be recorded (see COMPATIBILITY_MATRIX).

## Undocumented or easy-to-miss behaviour found

These were all checked in code [V].

- The remote picture covers all monitors as one virtual screen. Clicks are fractions of that. Picking a single monitor isn't possible yet.
- `/hangup` changes nothing on the server (classified as "read" in 3.3).
- Emergency stop already ends the live view: the `/screen/ws` loop checks pause and lock on every frame and closes with "Jarvis is paused" or "The PC got locked". It has no time limit (owner decision 2026-12-20: it ends when the viewer leaves, on pause, on lock, or when viewing is switched off). Input is refused while paused. New Connect streams (video, audio, files, input sharing) must keep this behaviour.
- `MAX_DEVICES = 5` and the device-type assumption ("the phone") are hard-coded. Both must become configurable (brief §5).

## Architectural dependencies for Connect

1. **Device identity and capabilities** extend `app_devices` (device types, capabilities, per-device permission grants) and `permissions.authorize` (a capability check per device). Everything else depends on this.
2. **A transport for LAN**, beside Tailscale: a LAN listener with TLS and device-bound auth, discovery (mDNS), and QR pairing.
3. **Media pipeline:** Desktop Duplication capture → NVENC/QSV/x264 → H.264 over the existing WebSocket, with browser decode through WebCodecs (Chromium in WebView2 and in Android's WebView). WebRTC (`aiortc`) is an option, benchmarked later. Tile streaming stays as the fallback.
4. **Privacy Mode** on Windows Home needs a **virtual display (Indirect Display Driver)**, because there's no RDP host. Physical outputs are detached through the display configuration APIs and the virtual display is streamed. Installing a signed third-party IDD needs the owner's explicit approval (brief §7, §28). Screen extension (§10) reuses the same driver.
5. **Android side:** a NotificationListener, a clipboard bridge, MediaProjection + MediaCodec for mirroring without ADB, and SAF/MediaStore for files. Each needs the user's grant on the phone.
