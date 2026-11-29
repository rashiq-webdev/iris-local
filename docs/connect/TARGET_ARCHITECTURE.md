# Jarvis Connect: target architecture

Connect is a module inside the existing Jarvis: the same Starlette server, SQLite storage, permission engine, task
engine, desktop app and Android app. No new services. Native code is added only where Python can't do the job
efficiently or safely; for example a signed display driver, if the owner chooses one.

```text
            Android app (Kotlin)                        Jarvis Desktop (Tauri + React)
  pairing · files · clipboard · notifications      devices · remote desktop · files · transfers
  MediaProjection mirroring · NSD discovery         clipboard · notifications · privacy toolbar
                 │  TLS (LAN) / Tailscale / USB(ADB)          │ 127.0.0.1 bearer
                 ▼                                            ▼
  ┌──────────────────────────── voice_call_server (Starlette) ──────────────────────────────┐
  │ jarvis_server/api_v1.py + jarvis_server/connect/*.py (routes)                             │
  │   every route: web.authorized → web.check(action) → permissions.authorize                 │
  │                                     + connect capability check for the calling device    │
  └───────────────────────────────────────────────────────────────────────────────────────────┘
                 │
  jarvis_core/connect/
    devices.py        device registry (SQLite): identity, type, OS, model, capabilities, per-device grants,
                      trust, preferred, last seen, keys; replaces the hard-coded limits in app_devices.py
    pairing.py        short-lived single-use pairing codes, QR payload, key pinning
    transport.py      LAN TLS listener (off by default), Tailscale (existing), ADB; heartbeats, versioning
    discovery.py      mDNS / DNS-SD advertisement (zeroconf); manual IP; Android NSD on the phone
    desktop/          capture (DXGI duplication, GDI fallback) → encode (NVENC/QSV/x264 via PyAV)
                      → H.264 over WebSocket; input; monitors; existing tile stream kept as the fallback
    privacy/          Privacy Mode: virtual display (IDD) + display topology (SetDisplayConfig),
                      watchdog, recovery journal, lock on end, local indicator and exit
    files/            shared folders, browse/search, chunked resumable transfers (task engine), SHA-256
    clipboard.py, notifications.py, continuity.py, input_sharing.py   (later milestones)
  jarvis_core/permissions.py   existing rules plus the device capability check
  jarvis_core/tasks.py         transfers and workflows as persistent tasks
  jarvis_core/gpu.py           encoder sessions counted in the VRAM budget
```

## Key decisions

| Decision | Choice | Why |
|---|---|---|
| API server | Keep Starlette and api_v1; add `jarvis_server/connect/` routes | Already secured and tested (permissions inventory). No new framework. |
| Device identity | A per-device EC P-256 key pair made in the Android Keystore (non-exportable, every Android version the app supports; Ed25519 isn't in the Keystore before Android 13); the public key is pinned at pairing; a device key as today. Requests on the local network are signed (ECDSA-SHA256 over method, path, time, nonce) | Replay protection and authentication on the local network without passwords; a copied device key alone isn't enough there |
| LAN transport | HTTPS/WSS with a per-install self-signed certificate whose fingerprint the phone gets over its authenticated connection (`/app/connect-info`) and pins | Standard TLS, no custom crypto, works without the internet. Off by default. |
| Remote video | H.264 (NVENC → QSV → x264) in framed WebSocket messages, decoded with WebCodecs | WebCodecs is available in WebView2 and Android's WebView; no WebRTC stack needed on the PC. WebRTC (aiortc) is benchmarked before any switch. |
| Capture | DXGI Desktop Duplication (per monitor), GDI fallback | 26 ms GDI capture caps out below 40 fps (PERFORMANCE_REPORT) |
| Privacy Mode on Windows Home | A virtual display (IDD) becomes the only active display while physical outputs are detached through SetDisplayConfig; the virtual display is streamed | No RDP host on Home. A black overlay is not privacy (brief §7). Needs a signed driver, which is the **owner's decision**. |
| Files | Shared folders only, chunked HTTP ranges with SHA-256, resumable through the task engine | Stays within existing path rules; large files never load into memory |
| Android | Keep the native Kotlin app; add features as services and activities; Compose only where a screen is new | Brief §18; no rewrite |
| Optional cloud | None in Connect v1 | Local-first. A relay or accounts would be a separate, opt-in design (brief §25). |

## Channels (brief §20)

Control (REST + events WebSocket, as today), video (its own WebSocket), files (HTTP range requests, separate from
video), clipboard, notifications and events (on the events stream), audio (its own WebSocket, later). A transfer
can never block input or video: separate connections, plus backpressure on the video channel (the ack pacing the
tile stream already uses).
