# IRIS Local

**Your devices. Your intelligence. Your control.**

IRIS Local is an open-source, local-first AI assistant for your Windows PC with an Android companion app. You talk to
**Iris**, the assistant: it runs a local model through Ollama, uses 120 tools behind a permission broker and asks before
anything consequential. Optional Claude and Groq cloud brains are off by default. The code is licensed under Apache-2.0.

> **Renamed.** The project had an earlier name (version 2.0.0). "IRIS Local" and "Iris" are working names that
> have **not been legally cleared**: nothing here claims a trademark. Internal names (the data folder
> `OpenJarvisLocal` and the Android application ID) are unchanged on purpose. The phone wake phrase is now **Hey Iris**; **Hey Jarvis** no longer works. The
> rename is in progress, so parts of the apps may still show the old name. See [the upgrade guide](docs/release/UPGRADE_FROM_JARVIS.md).
> The repository moved from `rashiq-webdev/jarvis` to `rashiq-webdev/iris-local`; the old address redirects in a browser (builds installed before the rename do not follow it in their update check).

## Install

Website and downloads: **[openiris.in](https://openiris.in/)**

The latest public **beta** for Windows and Android is [2.0.0 beta 5](https://github.com/rashiq-webdev/iris-local/releases/tag/v2.0.0-beta.5) (a pre-release), with
SHA-256 checksums in `SHA256SUMS.txt`. The Linux build is still beta 1. There is no Microsoft Store or Google Play listing. You can also [build from source](#build-from-source).

- **Windows 11 x64** (Windows 10 22H2 should work but is untested). Iris Desktop uses a per-user installer and needs no
  administrator access. The installer is not code-signed, so Windows may warn about an unknown publisher.
- **Android 8 or later** (tested on Android 16). The companion app pairs with Iris Desktop.
- **Ubuntu 22.04 or later** (beta, PC side only, used in the browser): see [Install on Linux](https://openiris.in/docs/linux/).

To update, install the newer version over the old one. To remove Iris, use Windows **Settings > Apps > Installed apps**.

## First steps

1. In Iris Desktop, choose **Set up Iris on this PC**. Setup installs Python 3.11 if needed and downloads dependencies.
   It also offers optional voice support, GPU voice libraries on PCs with an NVIDIA driver, and Ollama, which local AI
   needs. Iris starts at sign-in after setup.
2. Open **AI Hub**; on its Overview tab select **Download** on the model recommended for your PC. Choose the everyday
   model under **AI Hub > Brains**.
3. To pair your phone, follow [Install on Android and pair](https://openiris.in/docs/android/). Your phone reaches the PC
   over your own Tailscale network. Tailscale on both devices is not enough: the PC must also let the phone in: choose
   **Set up phone access** under **My devices > Pair**. Then choose **Pair a new device**, scan the QR code with the phone's camera
   app, and type the six-digit code.
4. To use Claude or Groq, enter your own API key in **Settings > General** ("Your keys"), and turn the cloud brain on separately.

## What works today

"Works" means tried on real hardware (one Windows 11 PC, one Android 16 phone). The website feature list
(`website/app/features.ts`) is checked against `docs/product/IMPLEMENTATION_STATUS.md` by `scripts/check_site_claims.py`.

- Local AI on your PC, streaming chat, a voice assistant (English verified), and quick ask (**Ctrl+Alt+J**).
- AI Hub: hardware-aware model suggestions, downloads only after you confirm, measured speed and memory.
- Your PC on your phone, files between devices, phone screen on your PC, notifications and continuity.
- Privacy Mode (needs a virtual display driver you install yourself; Windows locks when it ends).
- A permission broker outside the model: Safe, Assistant and Advanced modes, per-device abilities, an audit log, and an
  emergency stop (**Ctrl+Alt+Shift+J**).

## Experimental and planned

Experimental means built and tested but not proven on enough hardware: community models and the AI Security Lab, free
AI provider keys (Gemini, OpenRouter and others), Tailscale or your own WireGuard VPN as the private connection, the
deep brain (Colibri), clipboard and calls, developer tools, and trackpad mode. Keyboard and mouse sharing and an
extended display are planned.

Not in the public downloads: the **Hey Iris** wake word (the phone needs the owner-built Hey Iris model; see docs/branding/HEY_IRIS_STATUS.md for what was measured).
Details: [docs/release/KNOWN_LIMITATIONS.md](docs/release/KNOWN_LIMITATIONS.md) and
[docs/release/IRIS_REBRANDING_CHECKLIST.md](docs/release/IRIS_REBRANDING_CHECKLIST.md).

## Privacy and safety

AI requests stay on your PC unless you turn on a cloud brain. There is no account, no server of ours and no telemetry.
API keys are stored in Windows Credential Manager and never shown again. Iris asks before consequential actions, each
paired device gets only the abilities you enable, and a background job can never approve anything. A spoken yes counts
only in a live call in Iris Desktop; everywhere else you click or tap. Update checks run only when you press **Check for
updates** in **Settings > About**; they do not see beta versions yet, so look at the website for a newer beta. See [PRIVACY.md](PRIVACY.md)
and [SECURITY.md](SECURITY.md).

## Help and support

- In the app: **Help** in Iris Desktop and in the Android app (from beta 2). On the web: [openiris.in/help](https://openiris.in/help/).
- Questions, bugs and ideas: see [SUPPORT.md](SUPPORT.md). Security problems go through the private vulnerability
  report, never a public issue ([SECURITY.md](SECURITY.md)).
- There is no paid support; this is a spare-time open-source project.

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md) and the [Code of Conduct](CODE_OF_CONDUCT.md). Anything consequential must go
through the permission broker; never rename the internal identifiers listed in `jarvis_core/branding.py` (`COMPAT`).

More: [CAPABILITIES.md](CAPABILITIES.md) · [ARCHITECTURE.md](ARCHITECTURE.md) · [IMPLEMENTATION_STATUS.md](IMPLEMENTATION_STATUS.md) ·
[docs index](docs/README.md) · [branding](docs/branding/BRAND_GUIDELINES.md)

## What you can say

Iris picks tools from your request and chains several calls when needed. Every answer ends with an
**Evidence** line listing the tools that actually ran.

| Area | Examples |
|---|---|
| Apps and windows | Open VS Code · Switch to Spotify · Minimize all windows · Open Notepad and type Hello Iris · Close the Calculator window |
| System | Check my GPU temperature · What is using the most memory? · Turn the volume down 5 · Lock the computer · Open Wi-Fi settings |
| Files | Find PDFs in Downloads from this week · Find duplicate files in Downloads · Organize my Downloads folder · Read report.docx in Documents · Create a Word document… · Zip these files |
| Development | Git status for Documents/myproject · Run npm test in Documents/myapp · Start npm run dev in … and check http://localhost:5173 |
| Web | Search the web for … · Read https://… and summarize it · Open the website https://… |
| Phone | Is my phone connected? · Phone battery · Open YouTube on my phone · Draft a WhatsApp message to Mom saying … · Prepare a dry-run call to Mom · Call Mom |
| Internet calls | WhatsApp video call Dad · Join the meeting https://meet.google.com/… · Teams call alex@example.com |
| Memory | Remember that my project folder is Documents/app · What do you remember about me? · Forget my project folder |
| Reminders and alerts | Remind me at 6 PM to check the build · Remind me every weekday at 9:30 to stand up · Alert me when my battery drops below 20% · Tell me when Claude recovers |
| Screen | What's on my screen? · What error is shown on screen? |
| Stop | Stop everything (or Ctrl+Alt+Shift+J, the red dashboard button, or tray → Pause) |

## Browser automation (Playwright)

Iris has its own Chrome window (separate profile in `%LOCALAPPDATA%\OpenJarvisLocal\browser-profile`, controlled
through a private pipe, with no network port another program could use) that it can read, click and type in. It
stays open between requests while Iris runs, so
"Search YouTube for Tamil songs", then "Play the first video" works. Log in to sites in that window yourself when
needed; your normal Chrome profile, passwords and cookies are never touched. Iris never types into password or
card fields; clicking Buy/Pay/Send/Delete/Submit-style buttons, submitting non-search forms and pressing Enter need
your approval. Browser work always uses the local brain.

## Android app

The companion app connects to your PC over your own Tailscale network. The wake phrase is **Hey Iris**. The wake model is not
in this repository: it is a build input (`-PirisWakeModel`), so a public build has no voice wake and says so; tap Talk instead.

Depending on the abilities enabled in **My devices**, you can view either device's screen on the other, access files from shared folders,
share links, text and clipboard contents, ring a device, control media, see phone notifications on the PC and place calls from the PC.

## Models and their licences

Iris's own code is Apache-2.0 (LICENSE). Models are downloaded on your machine and keep their own licences. No
model is in this repository (the Hey Iris wake model is supplied at build time). See THIRD_PARTY_NOTICES.md for the full list.

| Model | Used for | Licence |
|---|---|---|
| Qwen (via Ollama, llama.cpp or Colibri) | the local brain | Apache-2.0 |
| Whisper large-v3-turbo, base | speech recognition | MIT |
| vasista22/whisper-tamil-medium | Tamil recognition | Apache-2.0 |
| Kokoro-82M | English voice | Apache-2.0 |
| 3D-Speaker CAM++ | Voice lock | Apache-2.0 |
| Hey Iris (livekit-wakeword, build-time input, not in the repository) | phone wake word | Apache-2.0 (code); see docs/branding/HEY_IRIS_DATA_NOTICES.md |
| facebook/mms-tts-tam (optional, only with the source code) | Tamil voice | **CC BY-NC 4.0, non-commercial** |

## Skills: coding, prompts, research, writing

Skills are instruction files in `jarvis_skills/<name>/SKILL.md`. When a request matches a skill's triggers, Iris
follows its instructions and gets its tools for that request. Skills never add permissions; every tool call still
goes through the broker.

| Skill | Try saying | Tools |
|---|---|---|
| coding-assistant | Find my local-jarvis project and give me an overview · Where is the push code? · Fix the failing test | `find_project`, `project_overview`, `code_search`, `read_code`, dev commands, `claude_code_start` |
| prompt-engineer | Write a prompt for Claude Code to … · Improve this prompt · Save it as "dark-mode" · Show my saved prompts | `save_prompt`, `list_prompts`, `get_prompt`, `delete_prompt` |
| research-writer | Research … and summarize it with sources · Compare X and Y · Write a report on … | `web_search`, `read_webpage`, `save_report` (Documents\Iris Reports, .md or .docx) |
| writing-assistant | Draft an email to … · Polish this message · Translate to Tamil | `draft_email` (opens your mail app; never sends), `save_report` |
| skill-teacher | What skills do you have? · Learn a new skill: … | `list_skills`, `learn_skill` (Claude Code writes and tests it; you approve) |

Prompt-writing and skill-teaching are *exclusive*: when they match, other skills step aside. That way "write a
prompt about my React app" doesn't pull in code tools. Research answers always end with a Sources list; if the
model leaves it out, Iris adds the pages it actually read. Code reading stays on the local brain; prompt,
research and writing requests may use the cloud brain when it's on.

## Optional cloud brains

Iris supports Claude and Groq with your own API keys. Replies stream with the local brain and Claude.
See [SECURITY.md](SECURITY.md) for the privacy rules.

## Permission modes

Set in Iris Desktop under **Settings > General**, or with a command (see below).

- **Safe**: read-only inspection only.
- **Assistant** (default): routine, reversible actions run immediately; consequential actions show an approval
  dialog with the exact target, number, path or command.
- **Advanced**: additionally allows arbitrary PowerShell/cmd commands and opening shells; each one is confirmed.

A spoken yes approves only in a live call in Iris Desktop; `--json` runs can never approve consequential actions. Background jobs are read-only.
Standing approvals (grants) can skip specific prompts; calls, messages, shell, deletion and power never skip.
Running project code (tests, builds, `npm run`, `git commit`) asks each time unless you grant `dev_execute`.
Iris never modifies its own folder or your PowerShell profile folders.

In PowerShell, on a PC with Iris installed, this shows the settings:

```powershell
powershell -ExecutionPolicy Bypass -File "$env:LOCALAPPDATA\OpenJarvisLocal\server\scripts\iris-settings.ps1" show
```

Put one of these in place of `show`:

| Instead of `show` | What it does |
|---|---|
| `mode assistant` | sets the mode: `safe`, `assistant` or `advanced` |
| `add-root "D:\Projects"` | lets the file tools use one more folder |
| `grant file_write_overwrite` | a standing approval; `revoke` takes it back |
| `profile balanced` | `eco`, `balanced` or `performance` |
| `audit --limit 30` | shows the last 30 entries of the audit log |

Approved folders always include Desktop, Documents, Downloads, Pictures, Music, Videos and the Iris workspace
(`%LOCALAPPDATA%\OpenJarvisLocal\workspace`).

## For developers

Run the PowerShell commands from the repository root unless a command changes directory.

### Setup and local tools

```powershell
.\scripts\setup.ps1 -DownloadSpeechModel
.\scripts\dashboard.ps1
.\scripts\serve-local-ollama.ps1
```

For a manual install, run `.\scripts\install.ps1`. It accepts `-Speech`, `-GpuSpeech`, `-Ollama` and `-DownloadPython`.

```powershell
.\scripts\setup.ps1 -DownloadModel
.\scripts\desktop-shortcut.ps1
.\scripts\iris.ps1
.\scripts\iris.ps1 "Open VS Code"
.\scripts\iris.ps1 --json "Is Claude Code working?"
.\scripts\iris.ps1 --voice
.\scripts\iris.ps1 --voice --wake-word --language ta
.\scripts\startup.ps1 Enable
```

### Phone access over Tailscale

In Iris Desktop: **My devices > Pair > Set up phone access**. Or run this in a source checkout to publish the service to your own tailnet:

```powershell
.\scripts\remote-call.ps1 Enable
```

### Android debugging

1. Settings → About phone → tap Build number 7 times (Developer options).
2. Developer options → enable USB debugging. Connect USB, unlock, accept the RSA prompt.
3. Check: `py -3.11 skills/android-adb-caller/scripts/make_call.py --devices` shows state `device`.
4. Contacts: copy `skills/android-adb-caller/contacts.example.json` to `%LOCALAPPDATA%\OpenJarvisLocal\contacts.json`
   and replace the sample numbers (samples are blocked from dialing). Entries may have `"aliases": [...]`.

Wireless debugging (optional): Developer options → Wireless debugging → Pair with code, then
`adb -P 5038 pair <ip>:<port>` and `adb -P 5038 connect <ip>:<port>`. Iris uses its own ADB server on port 5038.

```powershell
py -3.11 skills/android-adb-caller/scripts/make_call.py --list-contacts
py -3.11 skills/android-adb-caller/scripts/make_call.py Mom --dry-run
py -3.11 skills/android-adb-caller/scripts/make_call.py Mom            # interactive: type the full number to confirm
.\scripts\setup.ps1 -InstallScrcpy                                     # then: "Mirror my phone"
```

### Background monitoring, reminders and alerts

One lightweight process (no AI, no GPU) checks Claude status every 5 minutes, delivers reminders and evaluates
watches every minute, and shows Windows notifications.

```powershell
.\scripts\monitor.ps1 Start | Stop | RunOnce | Status | Logs | EnableStartup | DisableStartup | Uninstall
py -3.11 reminders.py add 18:00 "Check the build" --repeat weekdays
py -3.11 reminders.py list | history | pause 3 | resume 3 | delete 3
py -3.11 reminders.py watch battery_below --threshold 20
py -3.11 reminders.py watch url_down --target http://localhost:3000/health
```

### Models and performance

```powershell
.\scripts\model.ps1 List | Loaded | Details | Unload | Gpu
.\scripts\iris.ps1 --model qwen3.5:4b "…"      # after: ollama pull qwen3.5:4b (with OLLAMA_HOST=127.0.0.1:11436)
py -3.11 benchmark_ollama.py
```

Profiles: **eco** (4k context, short answers), **balanced** (default, 4k context), **performance** (8k context,
longer answers; uses more VRAM). One model is loaded at a time; it unloads after 5 idle minutes.

### Tests

```powershell
.\scripts\verify.ps1                 # unit tests and a live local tool call
.\scripts\verify.ps1 -EndToEnd       # also run end-to-end checks
.\scripts\verify.ps1 -Smoke          # + dashboard/tray smoke test (close the dashboard first)
cd android; .\gradlew.bat testDebugUnitTest
```

### Build from source

Install Python 3.11, Node 22, Rust, the Android SDK and JDK 17. Run `.\scripts\build-release.ps1` to build the Windows installer and Android APK. The script needs a private list of personal values to check the builds. It also scans the files for secrets, then writes `SHA256SUMS.txt` for the installer and APK. The Windows installer stays unsigned, and the APK is signed only when you have created a release key.

### Troubleshooting

- *No connection could be made… 11436*: open the dashboard or run `serve-local-ollama.ps1`.
- *needs confirmation from the dashboard or an interactive terminal*: use the dashboard or `iris.ps1` without
  `--json`; voice and JSON runs cannot approve.
- *outside your approved folders*: add the folder in **Settings > Startup & safety**.
- Phone `unauthorized`: unlock the phone and accept the USB debugging prompt.
- Logs and state: `%LOCALAPPDATA%\OpenJarvisLocal` (`audit.jsonl`, `claude-monitor.log`, `process-logs\`).

### Backups and uninstall

Source backups are kept in `%LOCALAPPDATA%\OpenJarvisLocal\backups`. Files Iris overwrites are copied to
`%LOCALAPPDATA%\OpenJarvisLocal\file-backups` first.
Run `.\scripts\uninstall.ps1` for a dry run or `.\scripts\uninstall.ps1 -Apply` to uninstall.
