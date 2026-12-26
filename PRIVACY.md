# Privacy

Iris is built to keep your data on your own devices. There is no Iris account, no Iris server and no telemetry:
the project does not collect anything from you.

## Where your data lives

On your PC, in `%LOCALAPPDATA%\OpenJarvisLocal` (settings, conversation history, memory, the audit log of actions,
paired devices, downloaded models). API keys you add are kept in Windows Credential Manager, never in files or logs.
On the phone, in the Iris app's private storage (its device key is protected by the Android Keystore).

Optional, off by default: **voice debug** keeps your last few voice requests (audio and text) on the PC to tune
recognition (the newest 30, each deleted after 7 days); **Voice lock** keeps a voiceprint (numbers, not audio) on the PC.

## What can leave your devices

Only these, and only when you use or turn on the feature:

| Feature | Goes to | When |
|---|---|---|
| Cloud brain (optional) | Groq or Anthropic (or a proxy you configure) | Only when you turn the cloud brain on. By default the privacy guard keeps personal requests (files, screen, phone, memory) on the local brain; sending everything needs your recorded consent. |
| Web search, reading a web page | Public search engines (keyless, via the `ddgs` package) and the page's site | When you ask for it |
| Gemini voice (optional) | Google | Only if you choose Gemini for spoken replies |
| Claude status card | status.claude.com | When the Claude Code card is shown |
| Phone notifications ("Iris calls you") | Your browser's push service | Only if you enable them |
| Remote access between your devices | Your own Tailscale network (end-to-end encrypted), your home Wi-Fi (off by default) or your own WireGuard VPN (experimental, off by default) | When you pair and connect devices |
| Other ways to connect (optional, advanced) | DuckDNS (your public IP address and your own name and token, every 5 minutes while the updater is on), plain DNS questions to DuckDNS, 1.1.1.1, 8.8.8.8 and OpenDNS (to find your public address), and a connection test to an address you add | Only after you set up the guided WireGuard + DuckDNS option and turn the updater on, or press Check. The token stays in Windows Credential Manager. |
| Check for updates | GitHub Releases (release metadata request with a generic `Jarvis-Desktop` User-Agent) | When you press Check for updates in Iris Desktop |
| Downloads | Model and engine sites (Hugging Face, Ollama, GitHub) | When you install a model or engine |
| YouTube, apps, sites you ask to open | That site | When you ask |

Between your own devices (PC ↔ phone), Iris Connect only sends what each paired device is allowed in My devices;
notification text is redacted for one-time codes and bank alerts by default and kept in memory only.

## Your control

- Pause or stop everything at once: the Stop button, the tray, or Ctrl+Alt+Shift+J.
- Revoke a device in My devices: it stops working at once.
- Delete your data and saved API keys: run the line under "Stop or remove" on the website's
  [Windows page](https://openiris.in/docs/windows/) (it saves a backup in Documents first), then uninstall Iris.

Third-party services above have their own privacy policies; Iris sends them only what the feature needs.
