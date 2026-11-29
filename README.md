# Local Jarvis for Windows

A personal assistant that operates this PC and your Android phone using **only local AI**: OpenJarvis 1.0.4's
orchestrator, `qwen3.5:9b` on a dedicated Ollama listener (`127.0.0.1:11436`), local Whisper large-v3-turbo speech
recognition (English and Tamil), and neural voices: local Kokoro "Emma" (English) and Meta MMS (Tamil), or Google
Gemini TTS for either language (online: `.\scripts\jarvis-settings.ps1 english-voice gemini|local` and
`tamil-voice gemini|local`). On calls, **Voice lock** (call page > Voice lock > Teach my voice) makes Jarvis
answer only your voice, and voice replies are kept to one to three sentences. Time and date questions are answered
straight from the clock. `jarvis-settings.ps1 voice-brain haiku` uses Claude Haiku (about 2 s) for calls only. Local by default; an optional cloud brain (Groq or Claude, your choice) handles
non-personal requests under a privacy guard. Run every command below from this folder in PowerShell.

See also: [CAPABILITIES.md](CAPABILITIES.md) · [SECURITY.md](SECURITY.md) · [ARCHITECTURE.md](ARCHITECTURE.md) ·
[IMPLEMENTATION_STATUS.md](IMPLEMENTATION_STATUS.md) · [IMPLEMENTATION_REPORT.md](IMPLEMENTATION_REPORT.md)

## Requirements

Windows 10/11, Python 3.11 (`py -3.11`), Ollama, an NVIDIA GPU with 8 GB VRAM (RTX 4070 tested), Git.
Optional: Android platform-tools (ADB), scrcpy, Tailscale (remote voice calls).

## Install and start

```powershell
.\scripts\setup.ps1 -DownloadSpeechModel        # venv + dependencies + tests (idempotent)
.\scripts\setup.ps1 -DownloadModel              # pull qwen3.5:9b (start the dashboard first)
.\scripts\dashboard.ps1                         # dashboard + tray; starts/stops its own Ollama listener
.\scripts\desktop-shortcut.ps1                  # "Jarvis" icon on the desktop and Start menu (-Remove to delete)
.\scripts\desktop-shortcut.ps1 -Shared          # "Jarvis (shared)" for every Windows account on this PC (PIN sign-in)
```

`dashboard.ps1` opens the **Jarvis HUD**: a holographic desktop window (WebView2) with a 3D core that reacts to
what Jarvis is doing, live system gauges, Claude Code status, activity, controls and the live PC screen. It is the
same interface as the phone page. Closing the window hides it to the tray; the tray has **Settings** (the classic
dashboard with permission modes, approved folders, grants, reminders, memory and the audit log), microphone,
pause/resume and exit. Approvals for consequential actions appear as a card in the HUD. Other entry points:

```powershell
.\scripts\jarvis.ps1                            # interactive terminal (approvals typed as YES)
.\scripts\jarvis.ps1 "Open VS Code"             # one request
.\scripts\jarvis.ps1 --json "Is Claude Code working?"   # one request with tool evidence (no approvals possible)
.\scripts\jarvis.ps1 --voice                    # speak one command (English)
.\scripts\jarvis.ps1 --voice --wake-word --language ta
.\scripts\jarvis.ps1 --status | --pause | --resume | --mute | --unmute
.\scripts\serve-local-ollama.ps1                # run the Ollama listener without the dashboard
```

Stop Jarvis by closing the dashboard (tray → Exit Jarvis). Restart by running `dashboard.ps1` again.
Start at login: dashboard Security tab, or `.\scripts\startup.ps1 Enable` / `Disable`.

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
through a localhost-only debugging port) that it can read, click and type in. It stays open between requests, so
"Search YouTube for Tamil songs", then "Play the first video" works. Log in to sites in that window yourself when
needed; your normal Chrome profile, passwords and cookies are never touched. Jarvis never types into password or
card fields; clicking Buy/Pay/Send/Delete/Submit-style buttons, submitting non-search forms and pressing Enter need
your approval. Browser work always uses the local brain.

## Android app

`android/` is a native app (Kotlin): the Jarvis HUD full screen, plus a background service that listens for
**"Hey Jarvis"** on the phone itself, even with the screen off. Two models must agree: your personal wake model,
trained on the PC from your recordings, and LiveKit's pretrained `hey_jarvis` model. It shows Jarvis's
notifications and asks for **Allow / Deny** on Claude Code and Codex approvals right in the wake card.

What runs where:
- **Requests about the PC** go to the PC over Tailscale. This covers anything that names the PC, Claude Code,
  Codex, the screen or files (`PcRouting.kt`).
- **Everything else** is handled on the phone:
  - simple commands directly (alarms, calls, messages, media, navigation);
  - otherwise the phone brain: Claude through the PC's relay when the PC is on, else Gemini with the Google key,
    or the on-phone Qwen3-1.7B model.

The phone brain sends what it needs to the cloud model you chose, which can include the phone's screen text when
phone control is on. Use the local model for fully offline use.

Install: open Jarvis in Chrome on the phone and tap **Get the Android app** (or open
`https://<your-pc>.<tailnet>.ts.net/app/download` while signed in), allow "Install unknown apps" for Chrome, install,
open it and sign in with the call PIN once. The app then gets its own device key (180 days, at most 5 devices),
stored encrypted with the Android Keystore. To manage devices, use **Settings › Paired devices** in the HUD, or
`.\scripts\jarvis-settings.ps1 app-devices list|remove <id>|clear`. A new PIN signs out every device.

Build: `cd android; .\gradlew.bat assembleDebug` (JDK 17, Android SDK 35, NDK 27.2, CMake 3.22.1, llama.cpp v1.0.0
at `~/sdk/llama.cpp-v1.0.0`). The build folder is moved to `%LOCALAPPDATA%\OpenJarvisLocal\android-build`; copy its
`app\outputs\apk\debug\app-debug.apk` to `%LOCALAPPDATA%\OpenJarvisLocal\app\jarvis.apk`.

The wake-word models are not in git. Copy `melspectrogram.onnx`, `embedding_model.onnx` and `hey_jarvis_v0.1.onnx`
(openWakeWord) and `livekit_hey_jarvis.onnx` (livekit-wakeword v2.0.0 release) into
`android/app/src/main/assets/wakeword/`. Without them the app falls back to the PC's wake check. Note: openWakeWord's
pre-trained models are licensed CC BY-NC-SA 4.0 (non-commercial); LiveKit's model is Apache-2.0.

## Models and their licences

Jarvis's own code is Apache-2.0 (LICENSE). Models are downloaded on your machine and keep their own licences; none is
stored in this repository. See THIRD_PARTY_NOTICES.md for the full list.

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

Unit tests: `.\gradlew.bat testDebugUnitTest`.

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

## Optional cloud brain (Groq) with privacy guard

Jarvis can answer non-personal requests with Groq's free `openai/gpt-oss-120b` (about 2 s instead of about 10 s).
Requests involving files, screen, phone, contacts, messages, memory, reminders or Claude Code always stay local.
See SECURITY.md for the exact rules.

A second cloud option is **Claude Haiku 5.5** (Anthropic), directly or through a local Anthropic-compatible proxy.
The HUD **Brain** button cycles Local → Groq → Claude (only providers with a stored key appear).

```powershell
.\scripts\jarvis-settings.ps1 claude-key          # Claude API key or local proxy token (typed hidden)
.\scripts\jarvis-settings.ps1 claude-endpoint http://127.0.0.1:<port>   # a proxy on this PC; 'direct' = api.anthropic.com
.\scripts\jarvis-settings.ps1 cloud-provider claude                   # or groq
.\scripts\jarvis-settings.ps1 claude-model sonnet                     # haiku | sonnet | gpt-sol (GPT Sol 6.2, proxy only)
.\scripts\jarvis-settings.ps1 cloud-key          # store your Groq key (typed hidden, Windows Credential Manager)
.\scripts\jarvis-settings.ps1 cloud on            # or off; also the Brain button in the HUD Controls
.\scripts\jarvis-settings.ps1 cloud-model openai/gpt-oss-20b   # faster, lighter alternative
.\scripts\jarvis-settings.ps1 cloud-key-remove
```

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

## Talk to Jarvis from your phone (Tailscale)

The voice-call server listens on `127.0.0.1:8765` only. Tailscale publishes it over HTTPS to devices signed in
to **your** tailnet (never Funnel/public). You also need the call PIN.

```powershell
.\scripts\remote-call.ps1 Install        # official Tailscale package; then run: tailscale up
.\scripts\remote-call.ps1 Enable         # prints https://<pc>.<tailnet>.ts.net/ and the PIN
.\scripts\remote-call.ps1 AllowLogin -Login you@example.com   # optional: only your Tailscale account
.\scripts\remote-call.ps1 NewPin | Pin | Status | Start | Stop | Disable
.\scripts\remote-call.ps1 SetPin -Pin 123456      # choose your own 6-digit PIN
.\scripts\remote-call.ps1 EnableStartup | DisableStartup   # start the call server at login (your account)
```

The call page also shows live PC status (CPU, RAM, GPU, battery, active window), each step Jarvis takes, a
**Claude Code on this PC** card (what each Claude Code session is working on, and an alert with vibration when
one needs your approval or answer), quick controls (volume, media, lock, pause/resume), **Keep PC awake**
(no sleep or screen-off for up to 4 hours, so it doesn't auto-lock), a **PC screen** panel with **Watch live**
(continuous view, about 5–10 frames per second depending on quality and network; stops after 15 minutes or when
the page goes to the background; tap for fullscreen) and **Snapshot**, and a box for typed commands. Jarvis can't
unlock a locked PC: Windows keeps the lock screen out of reach of all programs by design. The page shows
**PC LOCKED**; sign in at the PC or over AnyDesk. When a request needs approval, the page shows the exact action and you
tap **Approve** or **Deny**; spoken words alone never approve anything. Ask "What is Claude working on?" or
"Does Claude need anything from me?" by voice. Claude Code activity comes from hooks in
`~/.claude/settings.json` that run `claude_code_hook.py`; answering Claude Code's own prompts still happens on
the PC (for example over AnyDesk).

**Let Jarvis improve itself.** Say or type things like "Jarvis, improve your UI: make the gauges smaller" or "Add a
weather panel to the HUD", or pick **+ New task · Jarvis project** in the Claude Code panel. Jarvis starts a new
Claude Code session in this project with your request (after your tap). Claude Code does the coding, following
AGENTS.md and running the tests; progress shows in the panel and your phone rings when it finishes. Jarvis's own
local model never edits Jarvis's code, so it can't loosen its own permissions. One-time setup: Claude Code must
trust this folder (run `claude` here once and press Enter on "Yes, proceed").

**Give Claude Code instructions through Jarvis.** Say or type "Tell Claude to continue the work", or use the
**Message a session** box in the Claude Code panel (pick the session from the list). If several sessions are active,
Jarvis asks which one. Nothing is sent until you approve (tap **Approve** on the card, or confirm in the panel);
voice alone can't send it.
- **Working session:** the message goes into the same live session as soon as Claude finishes its current reply
  (Stop hook in `claude_code_hook.py`).
- **Idle session:** you choose. **Deliver at next reply** keeps it in the same session (added the next time Claude
  finishes a reply there, for example after you message it at the PC). **Continue now (copy)** starts a separate
  background copy with the full conversation (`claude --bg --resume`; needs the session's folder to be trusted in
  Claude Code, which only you can do). Claude Code has no way for another program to type into an idle session, so
  continuing that exact session immediately isn't possible.
Messages older than an hour are discarded. Jarvis never opens terminal windows unless you ask.

**Jarvis calls you.** In the phone HUD, open **Call alerts** → **Enable calls** and allow notifications. Jarvis
then rings the phone (long vibration, stays on screen) even when the page is closed, for: Claude Code needs you,
Claude Code finished, reminders and alerts, and Jarvis tasks that finished (over 15 s) or need approval; each can
be switched off. Tapping **Answer** opens Jarvis and reads the update aloud. This uses standard Web Push: the
message is encrypted on the PC and relayed by Google's push service, which cannot read it. **Test call** checks it.
Tip: in Chrome, use **Add to Home screen** to get a Jarvis app icon.

On the phone (Tailscale app connected) open the printed address, enter the PIN, tap **Start call** and talk.
Hands-free mode detects when you stop speaking; switch to hold-to-talk in noisy places. Choose English, Tamil or
Auto. On a call Jarvis performs read-only and routine actions; consequential ones are refused by voice and must be
done from the dashboard. **Stop everything** works from the call. HTTPS certificates must be enabled for your
tailnet in the Tailscale admin console (DNS → HTTPS Certificates).

## Android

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

## Background monitoring, reminders and alerts

One lightweight process (no AI, no GPU) checks Claude status every 5 minutes, delivers reminders and evaluates
watches every minute, and shows Windows notifications.

```powershell
.\scripts\monitor.ps1 Start | Stop | RunOnce | Status | Logs | EnableStartup | DisableStartup | Uninstall
py -3.11 reminders.py add 18:00 "Check the build" --repeat weekdays
py -3.11 reminders.py list | history | pause 3 | resume 3 | delete 3
py -3.11 reminders.py watch battery_below --threshold 20
py -3.11 reminders.py watch url_down --target http://localhost:3000/health
```

## Models and performance

```powershell
.\scripts\model.ps1 List | Loaded | Details | Unload | Gpu
.\scripts\jarvis.ps1 --model qwen3.5:4b "…"      # after: ollama pull qwen3.5:4b (with OLLAMA_HOST=127.0.0.1:11436)
py -3.11 benchmark_ollama.py
```

Profiles: **eco** (4k context, short answers), **balanced** (default, 4k context), **performance** (8k context,
longer answers; uses more VRAM). One model is loaded at a time; it unloads after 5 idle minutes.

## Tests

```powershell
.\scripts\verify.ps1                 # unit tests (174) + live local tool call (dashboard or Ollama listener running)
.\scripts\verify.ps1 -EndToEnd       # + 16 natural-language cases and an emergency stop, checked against real tools
.\scripts\verify.ps1 -Smoke          # + dashboard/tray smoke test (close the dashboard first)
```

## Troubleshooting

- *No connection could be made… 11436*: open the dashboard or run `serve-local-ollama.ps1`.
- *needs confirmation from the dashboard or an interactive terminal*: use the dashboard or `jarvis.ps1` without
  `--json`; voice and JSON runs cannot approve.
- *outside your approved folders*: add the folder in the Security tab.
- Phone `unauthorized`: unlock the phone and accept the USB debugging prompt.
- Logs and state: `%LOCALAPPDATA%\OpenJarvisLocal` (`audit.jsonl`, `claude-monitor.log`, `process-logs\`).

## Backups and uninstall

Source backups are kept in `%LOCALAPPDATA%\OpenJarvisLocal\backups`. Files Jarvis overwrites are copied to
`%LOCALAPPDATA%\OpenJarvisLocal\file-backups` first. To remove: `monitor.ps1 Uninstall`, `startup.ps1 Disable`,
`remote-call.ps1 Disable`, then delete `%LOCALAPPDATA%\OpenJarvisLocal` (contains your contacts, memory and
reminders). Ollama, its models and `~/.openjarvis` are left untouched.
