# Feature parity matrix

Source: an inventory of the repository on 2026-12-08 (code over docs where they disagree). "Designed" means a Stitch screen exists; it says nothing about whether the feature is implemented.

| Feature (reality) | Where in new IA | Designed |
|---|---|---|
| Chat with sessions, stop (implemented) | Ask Iris | yes |
| Live voice call (preview) | Ask Iris, voice | yes (Android states) |
| AI Hub: models, downloads, brains | Settings > AI and models | yes |
| Community models, Security Lab (experimental) | Settings > AI and models | tab only |
| Memory | Settings > Your assistant | no |
| Devices, pairing (QR and 6-digit), permissions | Devices | yes |
| Files, phone screen, PC camera | Devices | partly |
| Remote screen, trackpad (experimental), keyboard | Devices | viewer only |
| Keyboard/mouse sharing, extended display (roadmap) | Devices | no, not built |
| Companion (Android) | Settings > Companion | collapsed/expanded |
| Tasks, reminders | Activity | yes |
| Claude Code / Codex monitoring | Activity > Developer | row only |
| Approvals | Activity, inline in chat | yes |
| Security: permissions, audit, lock | Settings > Privacy and security | no |
| Help: KB search, FAQ, troubleshoot, tours, quick check | Help | yes |
| Onboarding (Windows and Android) | first run | partly |
| Appearance, language (English, Tamil draft) | Settings | desktop only |
| Voice wake "Hey Iris" (phone, needs a build with the wake model) | Settings > Voice | no |
| Offline mode (Android) | system state | yes |
| Website | website | home only |

Features that must not be implied as available: keyboard/mouse sharing, extended display, Companion on Windows, conversation bubbles, PC event notifications from the Companion, public downloads, store listings.

Windows Companion floating assistant: proposed, not implemented (Android only today). Owner wants both sides designed (2026-12-09).
