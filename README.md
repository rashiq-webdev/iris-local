# Jarvis 2.0.0

Jarvis is an open-source assistant for Windows with an Android companion app. It uses Ollama for local AI and supports optional Claude and Groq cloud brains. The code is licensed under Apache-2.0. See the [project website](https://jarvis-local-ai.duckdns.org).

## Get Jarvis

**Windows.** Jarvis Desktop uses a per-user installer and needs no administrator access. On a PC without Jarvis, its first screen offers **Set up Jarvis on this PC**.

**Android.** The companion app runs on Android 8 or later and pairs with Jarvis Desktop.

Neither app has a public release yet. Windows and Android builds will be available from [GitHub Releases](https://github.com/rashiq-webdev/jarvis/releases) when the first beta is published.

## First steps

1. In Jarvis Desktop, choose **Set up Jarvis on this PC**. Setup installs Python 3.11 if needed and downloads Jarvis's dependencies. It also offers optional voice support, GPU voice libraries on PCs with an NVIDIA driver, and Ollama. Jarvis starts at sign-in after setup.
2. Open **AI Hub**; on its Overview tab select **Download** on the model recommended for your PC. Choose which installed model Jarvis uses every day under **AI Hub > Brains**.
3. To pair your phone, open **My devices > Pair** in Jarvis Desktop. Follow the steps for your own Tailscale network. Enter the PC address shown there in the companion app, then pair with the six-digit code or QR code.
4. If you want to use Claude or Groq, enter your own API key in **Settings > Your keys**. Turn on the cloud brain separately when you want to use it.

## Privacy and safety

AI requests stay local unless you turn on a cloud brain. API keys are stored in Windows Credential Manager and are never shown again. Jarvis offers Safe, Assistant and Advanced permission modes, and asks before consequential actions. Each paired device gets only the abilities you enable. Press **Ctrl+Alt+Shift+J** for an emergency stop. To check for updates, press **Check for updates** in **About**.

See also: [CAPABILITIES.md](CAPABILITIES.md) · [SECURITY.md](SECURITY.md) · [ARCHITECTURE.md](ARCHITECTURE.md) ·
[IMPLEMENTATION_STATUS.md](IMPLEMENTATION_STATUS.md) · [IMPLEMENTATION_REPORT.md](IMPLEMENTATION_REPORT.md)

## What you can say

Jarvis picks tools from your request and chains several calls when needed. Every answer ends with an
**Evidence** line listing the tools that actually ran.

| Area | Examples |
|---|---|
| Apps and windows | Open VS Code · Switch to Spotify · Minimize all windows · Open Notepad and type Hello Jarvis · Close the Calculator window |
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

Jarvis has its own Chrome window (separate profile in `%LOCALAPPDATA%\OpenJarvisLocal\browser-profile`, controlled
through a private pipe, with no network port another program could use) that it can read, click and type in. It
stays open between requests while Jarvis runs, so
"Search YouTube for Tamil songs", then "Play the first video" works. Log in to sites in that window yourself when
needed; your normal Chrome profile, passwords and cookies are never touched. Jarvis never types into password or
card fields; clicking Buy/Pay/Send/Delete/Submit-style buttons, submitting non-search forms and pressing Enter need
your approval. Browser work always uses the local brain.

## Android app

The companion app connects to your PC over your own Tailscale network. Public builds use LiveKit's Apache-2.0
wake model for **Hey Jarvis** on the phone.

Depending on the abilities enabled in **My devices**, you can view either device's screen on the other, access files from shared folders,
share links, text and clipboard contents, ring a device, control media, see phone notifications on the PC and place calls from the PC.

## Models and their licences

Jarvis's own code is Apache-2.0 (LICENSE). Models are downloaded on your machine and keep their own licences. The only
model in this repository is LiveKit's "Hey Jarvis" wake model for the Android app (Apache-2.0, with its LICENSE and
NOTICE). See THIRD_PARTY_NOTICES.md for the full list.

| Model | Used for | Licence |
|---|---|---|
| Qwen (via Ollama, llama.cpp or Colibri) | the local brain | Apache-2.0 |
| Whisper large-v3-turbo, base | speech recognition | MIT |
| vasista22/whisper-tamil-medium | Tamil recognition | Apache-2.0 |
| Kokoro-82M | English voice | Apache-2.0 |
| 3D-Speaker CAM++ | Voice lock | Apache-2.0 |
| LiveKit hey_jarvis | phone wake word | Apache-2.0 |
| facebook/mms-tts-tam (optional, `setup.ps1 -TamilVoice`) | Tamil voice | **CC BY-NC 4.0, non-commercial** |
| openWakeWord hey_jarvis (optional) | phone wake word | **CC BY-NC-SA 4.0, non-commercial** |

## Skills: coding, prompts, research, writing

Skills are instruction files in `jarvis_skills/<name>/SKILL.md`. When a request matches a skill's triggers, Jarvis
follows its instructions and gets its tools for that request. Skills never add permissions; every tool call still
goes through the broker.

| Skill | Try saying | Tools |
|---|---|---|
| coding-assistant | Find my local-jarvis project and give me an overview · Where is the push code? · Fix the failing test | `find_project`, `project_overview`, `code_search`, `read_code`, dev commands, `claude_code_start` |
| prompt-engineer | Write a prompt for Claude Code to … · Improve this prompt · Save it as "dark-mode" · Show my saved prompts | `save_prompt`, `list_prompts`, `get_prompt`, `delete_prompt` |
| research-writer | Research … and summarize it with sources · Compare X and Y · Write a report on … | `web_search`, `read_webpage`, `save_report` (Documents\Jarvis Reports, .md or .docx) |
| writing-assistant | Draft an email to … · Polish this message · Translate to Tamil | `draft_email` (opens your mail app; never sends), `save_report` |
| skill-teacher | What skills do you have? · Learn a new skill: … | `list_skills`, `learn_skill` (Claude Code writes and tests it; you approve) |

Prompt-writing and skill-teaching are *exclusive*: when they match, other skills step aside. That way "write a
prompt about my React app" doesn't pull in code tools. Research answers always end with a Sources list; if the
model leaves it out, Jarvis adds the pages it actually read. Code reading stays on the local brain; prompt,
research and writing requests may use the cloud brain when it's on.

## Optional cloud brains

Jarvis supports Claude and Groq with your own API keys. Replies stream with the local brain and Claude.
See [SECURITY.md](SECURITY.md) for the privacy rules.

## Permission modes

Set in the dashboard Security tab or with `.\scripts\jarvis-settings.ps1` (see below).

- **Safe**: read-only inspection only.
- **Assistant** (default): routine, reversible actions run immediately; consequential actions show an approval
  dialog with the exact target, number, path or command.
- **Advanced**: additionally allows arbitrary PowerShell/cmd commands and opening shells; each one is confirmed.

Voice commands and `--json` runs can never approve consequential actions. Background jobs are read-only.
Standing approvals (grants) can skip specific prompts; calls, messages, shell, deletion and power never skip.
Running project code (tests, builds, `npm run`, `git commit`) asks each time unless you grant `dev_execute`.
Jarvis never modifies its own folder or your PowerShell profile folders.

```powershell
.\scripts\jarvis-settings.ps1 show
.\scripts\jarvis-settings.ps1 mode assistant
.\scripts\jarvis-settings.ps1 add-root "D:\Projects"       # extra approved folder
.\scripts\jarvis-settings.ps1 grant file_write_overwrite   # or revoke …
.\scripts\jarvis-settings.ps1 profile balanced             # eco | balanced | performance
.\scripts\jarvis-settings.ps1 audit --limit 30
```

Approved folders always include Desktop, Documents, Downloads, Pictures, Music, Videos and the Jarvis workspace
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
.\scripts\jarvis.ps1
.\scripts\jarvis.ps1 "Open VS Code"
.\scripts\jarvis.ps1 --json "Is Claude Code working?"
.\scripts\jarvis.ps1 --voice
.\scripts\jarvis.ps1 --voice --wake-word --language ta
.\scripts\startup.ps1 Enable
```

### Phone access over Tailscale

Run this on the PC to publish the service to your own tailnet. Then use **My devices > Pair** in Jarvis Desktop.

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
`adb -P 5038 pair <ip>:<port>` and `adb -P 5038 connect <ip>:<port>`. Jarvis uses its own ADB server on port 5038.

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
.\scripts\jarvis.ps1 --model qwen3.5:4b "…"      # after: ollama pull qwen3.5:4b (with OLLAMA_HOST=127.0.0.1:11436)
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
- *needs confirmation from the dashboard or an interactive terminal*: use the dashboard or `jarvis.ps1` without
  `--json`; voice and JSON runs cannot approve.
- *outside your approved folders*: add the folder in the Security tab.
- Phone `unauthorized`: unlock the phone and accept the USB debugging prompt.
- Logs and state: `%LOCALAPPDATA%\OpenJarvisLocal` (`audit.jsonl`, `claude-monitor.log`, `process-logs\`).

### Backups and uninstall

Source backups are kept in `%LOCALAPPDATA%\OpenJarvisLocal\backups`. Files Jarvis overwrites are copied to
`%LOCALAPPDATA%\OpenJarvisLocal\file-backups` first.
Run `.\scripts\uninstall.ps1` for a dry run or `.\scripts\uninstall.ps1 -Apply` to uninstall.
