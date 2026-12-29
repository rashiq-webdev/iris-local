# Iris Connect: compatibility matrix

What each feature needs, and where it has actually been checked. **"Hardware verified"** means it was tried on a real device and the result was observed. Unit tests alone never count.

## Test devices

| Device | Details | Notes |
|---|---|---|
| PC (reference) | Windows 11 **Home** 26200; i9; RTX 4070 Laptop 8 GB + Intel UHD; 32 GB RAM; internal 1920×1080 panel. A Dell U2723QE is sometimes connected over USB-C. | No RDP host (Home edition). No virtual display driver installed. |
| Phone | an Android 16 phone | Android and ColorOS versions to be recorded on the next ADB connection. It isn't an OPPO-branded phone, so OPPO-only APIs aren't available. |
| Android tablet | none available | Extension and tablet layouts can't be hardware-verified until one is available. |
| Second PC | none available | PC to PC (PC_TO_PC.md) is tested only with two stand-in PCs on one machine; it can't be hardware-verified until one is available. |

## Platform requirements by feature

| Feature | Windows | Android | Notes |
|---|---|---|---|
| Pairing and discovery (LAN, QR, Tailscale) | 10/11 any edition | 8+ (app) | mDNS on some routers and guest networks may be blocked; manual IP and QR are the fallbacks. |
| Remote desktop | 10/11 | WebView with WebCodecs (Chrome 94+) for H.264 decode | Tile streaming remains the fallback. |
| Privacy Mode | 10 (1607+) / 11, **needs a signed Indirect Display Driver** on Home | — | Without the driver: **unsupported** (reported, never simulated). Pro+ could also use RDP; not available on this PC. |
| Screen extension | Same driver as Privacy Mode | Any (display client) | Unsupported without the driver. |
| Phone mirroring, standard | — | 5+ MediaProjection (user consent every session on 14+) | `FLAG_SECURE` apps show black, by design. |
| Phone mirroring, developer | ADB | USB debugging | scrcpy or our own ADB path. |
| Phone files | — | SAF/MediaStore, user grant | No access outside what is granted (scoped storage). |
| Clipboard | 10/11 | Foreground or user-action only (Android 10+ restricts background reads) | Phone→PC is never automatic in the background. |
| Notifications | — | NotificationListenerService, user grant | OTP and banking redaction. |
| Calls | — | Dial intents; answering needs `ANSWER_PHONE_CALLS` (Android 9+) | Call audio routing is restricted on Android; reported per device. |
| Phone as webcam or microphone | Needs a virtual camera or audio driver | Camera2, microphone | Driver signing applies, as for Privacy Mode. |

## Verification log

| Date | Feature | Device | Result |
|---|---|---|---|
| 2026-11-27 | Encoders (NVENC H.264/HEVC/AV1, QSV, x264) open and encode | PC | yes (black frames only) |
