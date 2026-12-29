# Iris Connect: implementation roadmap

Milestones are listed in dependency order. Each one runs: research → plan → implement → test → security review →
performance review → document → commit. The P-level is from brief §26.

| ID | Milestone | P | Depends on | Needs the owner or hardware |
|---|---|---|---|---|
| C0 | Repository and product audit, baseline, parity matrix (this phase) | P0 | — | — |
| C1 | Device registry: identity, types, capabilities, **per-device permission grants**, rename / trust / preferred / revoke, configurable limits; My Devices view | P0 | C0 | — |
| C2 | Secure pairing (single-use code + QR with key pinning), LAN TLS listener (off by default), mDNS discovery, heartbeats, reconnect, connection audit | P0 | C1 | Phone on the same Wi-Fi for hardware verification |
| C3 | Remote desktop v2: DXGI capture, NVENC/QSV/x264 H.264, WebCodecs decode, per-monitor, quality profiles, adaptive bitrate, drag/zoom/keys toolbar; tile stream kept as fallback; benchmarks | P0 | C1 (C2 for LAN speed) | Phone for hardware verification |
| C4 | Privacy Mode: display-topology module, recovery journal, watchdog, lock-on-end, local indicator and exit; unsupported without a driver | P0 | C3 | **The owner chooses and approves a signed IDD driver**; physical-screen test at the PC |
| C5 | File manager + Transfer Center: shared folders, browse/search/preview, chunked resumable SHA-256 transfers as tasks, conflicts, history; Android SAF picker and share-sheet target | P0/P1 | C1 | Phone for hardware verification |
| C6 | Notification sync (NotificationListener, redaction, per-app filters, actions), notification center | P1 | C1, C2 | The owner grants notification access on the phone |
| C7 | Clipboard sync (text, URL, image; loop prevention; sensitive filter; history; per-device) | P1 | C1, C2 | Phone |
| C8 | Phone mirroring: MediaProjection + MediaCodec → PC (standard); ADB path (developer); input over ADB | P1 | C2, C3 | Phone; per-session screen-capture consent on the phone |
| C9 | Continuity: send link/text/file, open on device, ring device, battery alerts, media controls | P1 | C5, C7 | Phone |
| C10 | Calls and SMS from the PC (dial, answer/decline where permitted, SMS reply via notification actions) | P2 | C6 | Phone permissions |
| C11 | Keyboard and mouse sharing (PC → phone via ADB or accessibility; PC → PC: screen, control, files and text built 2026-12-29, see PC_TO_PC.md) | P1/P2 | C2, C8 | Phone; a second PC for PC↔PC |
| C12 | Screen extension (virtual display streamed to a tablet or phone) | P2 | C3, C4 driver | Driver; a tablet |
| C13 | Cross-device audio (PC → phone, phone mic → PC) | P2 | C3 | — (virtual audio device: driver decision) |
| C14 | Phone as webcam / microphone | P2 | C8 | Virtual camera/audio driver: owner decision |
| C15 | AI tools and workflows for every Connect capability (risk tiers, capability checks, task-engine workflows) | P0→P3 (alongside each milestone) | each feature | — |
| C16 | Connect UI: navigation, dashboard, remote toolbar, Android screens | alongside | each feature | — |
| C17 | Release work carried over from v2: CI startup failure, clean install from locks, signed installer, Android release build, license clearance | P0 for release | — | GitHub account check; signing certificates |

**Order of work now:** C1 → C2 → C3 → C4 (as far as possible without the driver, then the owner's decision) → C5 → C6/C7 → C8 → the rest. Each milestone is deployed only after the full regression suites pass.
