# Changelog

All notable changes, newest first. Jarvis has not had a public release yet; versions below are internal milestones.

## Unreleased — public launch preparation (2026-11-28)

- Jarvis Desktop: grouped navigation with icons, favourites and Ctrl+K search; Models page; Overview shows your devices
  and quick actions; themes (System, Light, Dark, AMOLED) and reduced motion; accessible dialogs for every confirmation;
  clear connection state.
- Phone → PC control: drag in touch mode, a trackpad mode with click buttons, a Drag switch and a scroll strip; a held
  button lets go by itself if the phone disconnects.
- Privacy Mode switch in Jarvis Desktop.
- Optional Colibri deep-brain provider (off by default) and a brain benchmark.
- Security: web pages are read only when the connection really reaches a public address (DNS rebinding); "Open on PC"
  refuses names that point at the PC.
- Desktop Live call: spoken approvals; quieter speech accepted.
- Phone wake word more reliable; phone mirroring no longer drops on slow links.
- Licensing: Apache-2.0 for Jarvis's own code; NOTICE and THIRD_PARTY_NOTICES.

## Jarvis Connect C1–C10 (2026-11-27 – 2026-11-28)

Device registry and per-device permissions, secure pairing, H.264 remote desktop, Privacy Mode, files and transfers,
phone notifications on the PC, clipboard, phone screen on the PC, continuity (links, text, ring, media keys), calls and
replies. Details: docs/connect/CHANGELOG.md.

## Jarvis 2.0 (2026-11-26 – 2026-11-27)

Security audit and fixes, a modular core with one permission check, Jarvis Desktop (Tauri), tasks, memory, MCP and
skills, maintenance tools. Details: docs/v2/.
