# Jarvis Connect: license audit

This extends `docs/v2/LICENSE_AUDIT.md`, whose four open items still apply: the openWakeWord `hey_jarvis` classifier
(CC BY-NC-SA), MMS Tamil TTS (CC BY-NC), GPL phonemizer/espeak-ng, and redistributing the NVIDIA CUDA wheels. This is
an engineering inventory, not legal advice.

## Components Connect uses or evaluates

| Component | License | Use | Status |
|---|---|---|---|
| PyAV 18.1.1 (already installed) | BSD-3 for PyAV. Its **bundled FFmpeg build includes libx264 and libx265 (GPL)**, so the bundle as shipped is GPL. | Video encoding (NVENC, QSV, x264) | Fine for personal use. **Before distributing:** use an LGPL FFmpeg build (no x264/x265; NVENC and QSV only) or accept the GPL. |
| segno 1.6.6 (C2) | BSD-3-Clause | Pairing QR code (SVG) | Fine to ship. |
| zeroconf 0.154.0 (C2) | LGPL-2.1-or-later | mDNS / DNS-SD advertisement of the local-network listener | Used unmodified as an imported library, which the LGPL allows in closed or open programs; keep its license text and allow replacing it (it is a normal pip package in the venv). |
| ifaddr 0.2.0 (zeroconf dependency) | MIT | Network interface list | Fine to ship. |
| OkHttp 4.12.0 (C8, Android) | Apache-2.0 | WebSocket for mirroring the phone's screen (already pulled in by anthropic-java; now declared) | Fine to ship. |
| NVIDIA NVENC (through FFmpeg) | Uses the installed NVIDIA driver; the NVENC API headers are MIT. | Hardware encoding | Nothing is redistributed from NVIDIA for this. |
| Windows APIs (DXGI Desktop Duplication, SetDisplayConfig, IddCx) | Part of Windows | Capture, display topology, virtual display | — |
| A virtual display driver (Indirect Display Driver) for Privacy Mode and screen extension | **Depends on the choice.** The open-source MIT candidates must be signed for normal Windows. Shipping our own needs an EV certificate and Microsoft attestation signing. | Privacy Mode, extended display | **Owner decision needed** before any install (see the roadmap, milestone C5). |
| `zeroconf` (to add: mDNS discovery) | LGPL-2.1 | LAN discovery | Fine as an unmodified separate library. |
| `qrcode` (to add) | BSD | Pairing QR code | — |
| `cryptography` (installed) | Apache-2.0 / BSD | TLS, keys, AES-GCM | — |
| scrcpy (optional, not installed) | Apache-2.0 | ADB developer-mode mirroring | Run as a separate program, never bundled without its notice. |
| Android Jetpack libraries (planned) | Apache-2.0 | Android UI and media | — |

No OPPO, Microsoft Phone Link, Apple, Samsung or AnyDesk code or assets are used. They are functional references only.
