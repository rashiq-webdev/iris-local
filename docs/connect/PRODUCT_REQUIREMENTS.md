# Jarvis Connect: product requirements

## Goal

Inside Jarvis Desktop and the Jarvis Android app, the owner's devices work as one system:
- see and control the PC from the phone, privately;
- move files both ways;
- share clipboard and notifications;
- mirror the phone on the PC;
- let the Jarvis assistant act across devices under the same approval rules.

It must be local-first:
- no vendor account, no cloud service, no paid API;
- Tailscale (already used) for away-from-home access.

Reference for parity: OPPO O+ Connect (FEATURE_PARITY_MATRIX).

## Users and devices

- **Primary:** the owner, with one Windows PC and one or more Android phones or tablets.
- **Later:** more PCs (PC ↔ PC), other people's devices with restricted grants, macOS/Linux/iOS adapters (interfaces designed now, not built).

## Requirements (P0 first)

| ID | Requirement | Acceptance (verified on real devices where marked HW) |
|---|---|---|
| R1 | Pair devices securely: single-use code or QR, pinned keys, LAN or Tailscale, auto-reconnect | Pair, reconnect after a network change, revoke instantly (HW) |
| R2 | Per-device permissions for every capability, least privilege by default; rename, trust, prefer, revoke | A device without a grant is refused, with a test per capability |
| R3 | Remote desktop: smooth video, full input (touch/trackpad/keys/shortcuts/drag/zoom), monitor choice, quality profiles, fallback | Measured fps and latency on LAN and Tailscale (HW); no claims beyond measurements |
| R4 | Privacy Mode: physical screens show nothing private while the owner works remotely; lock when the session ends; local exit always available | Physical screen observed dark/off while remote control works; lock on disconnect, crash and network loss (HW). Unsupported configurations say so. |
| R5 | Files: shared folders on the PC; phone files via the system picker; resumable verified transfers of any size; conflicts; history | 1 KB to multi-GB transfer, interrupted and resumed, SHA-256 match (HW) |
| R6 | Emergency stop ends every Connect stream, input path and automation | Test plus a live check |
| R7 | Notifications from phone to PC, with redaction of codes and banking alerts by default | HW, after the owner grants access |
| R8 | Clipboard sync without loops, sensitive filter, per-device | HW |
| R9 | Phone mirroring (standard MediaProjection; ADB developer mode) | HW |
| R10 | Assistant tools for each capability, behind the broker, with risk tiers and capability checks | Agent evaluation cases |
| R11 | Continuity, calls/SMS, input sharing, extension, audio, webcam | Per milestone (P1/P2) |

## Non-goals

- Storing Windows passwords or PINs for Connect.
- Bypassing Android or Windows security.
- Root.
- OEM-only features on generic phones (reported as unavailable).
- Mandatory cloud.
- Copying OPPO branding or code.

## Targets (only claimed once measured; see PERFORMANCE_REPORT)

| Area | Target |
|---|---|
| Remote desktop | 1080p up to 60 fps on LAN where the hardware and network allow; adaptive on Tailscale |
| Input latency on LAN | under 100 ms |
| File transfer on LAN | limited by Wi-Fi, not by Jarvis |
| Running alongside the assistant | Streaming must not starve the local model or speech (GPU budget) |
