# Security

## Reporting a vulnerability

Please **don't** open a public issue. Use GitHub's private vulnerability reporting on the Iris repository
(Security tab → "Report a vulnerability"), with steps to reproduce and the version you tested. You'll get an
acknowledgement, and a fix or a plan, as soon as the maintainers can; credit is given unless you prefer otherwise.
Iris has no bug bounty.

In scope: anything that lets someone act on a PC or phone without the owner's approval, read data a device isn't
allowed to, get past pairing, Privacy Mode or the permission broker, or leak keys or personal data.

# Security model

## Principles

- All AI inference is local: OpenJarvis's Ollama engine is subclassed (`jarvis_core/runtime.py`) to use only
  `127.0.0.1:11436`, with `trust_env=False` (no proxies), `OLLAMA_NO_CLOUD=1`, an allowlist of `qwen3.5:9b` and
  `qwen3.5:4b`, and a check that the model exists locally with no `remote_host`. If Ollama is down the request
  fails with a local error; there is no fallback engine.
- Permissions are enforced **outside the model** by `jarvis_core/broker.py`, wired into OpenJarvis's
  `OrchestratorAgent(before_tool_call=…)` governance hook. Prompts cannot change mode, folders or grants; only
  the dashboard and `settings.py` (run by you) write `settings.json`.

## Optional cloud brain (Groq), chosen by the user on 2026-11-22

This deliberately relaxes the original "all inference local" rule, at the user's request, with a privacy guard in
code (`jarvis_core/runtime.py`: `choose_brain`, `CLOUD_SAFE_TOOLS`, `PRIVATE_HINTS`):
- Off by default; turned on with the HUD **Brain** button or `iris-settings.ps1 cloud on`. The key is stored in
  Windows Credential Manager (`iris-settings.ps1 cloud-key`), never in files or logs.
- The cloud (Groq, `openai/gpt-oss-120b`) is used only when the request's tool groups are system, web or models,
  or it is a plain question or web search, and nothing in it mentions Wi-Fi/network names, location, passwords,
  contacts or personal files. It receives only `CLOUD_SAFE_TOOLS` (stats, web, media keys, public Claude status).
- Files, documents, window text, screen analysis (always local, including screenshots), phone, contacts,
  messages, memory, reminders, Claude Code sessions and developer projects never reach the cloud.
- On calls, earlier exchanges go to the cloud as context only if they were cloud-handled themselves.
- No silent fallback: a Groq error or rate limit is reported; the request is not rerouted.
- Every reply shows which brain answered (☁ GROQ / ⌂ LOCAL; `Brain:` in the terminal; `brain` in JSON), and each
  decision is in the audit log. Groq does not retain inference data by default and offers Zero Data Retention in its
  console's Data Controls; turning that on is recommended.

## Enforcement path for every tool call

1. Arguments are validated against the tool's declared JSON schema (unknown keys, wrong types, out-of-range
   values, control characters and oversized strings are rejected).
2. The tool computes its risk tier **from the actual arguments** (for example: creating a file is routine,
   overwriting one is consequential; `git status` is read, `git push`/`reset`/`clean` are consequential).
3. The broker applies mode and channel:
   | Channel | read | routine | consequential | advanced |
   |---|---|---|---|---|
   | dashboard / terminal | yes | yes (not in Safe) | approval dialog / typed YES | Advanced mode + approval |
   | voice (mic or phone call) | yes | yes (not in Safe) | refused | refused |
   | `--json` (non-interactive) | yes | yes (not in Safe) | refused | refused |
   | unattended background jobs | yes | refused | refused | refused |

   One exception to "voice": in a live call in Iris Desktop on this PC, a clear spoken yes or no answers the approval box
   that is waiting. The Allow and Deny buttons always work too.
4. The approval text shows the real target (phone number and device, file path and size, exact command).
5. Approval is single-use: the adapter only executes a call whose exact arguments the broker approved, and
   re-checks the emergency-stop flag before running.
6. Every decision is appended to `%LOCALAPPDATA%\OpenJarvisLocal\audit.jsonl` with phone numbers masked.

Standing grants (`file_write_overwrite`, `desktop_input`, `desktop_click_sensitive`, `android_input`,
`screen_capture`, `dev_execute`) can skip their specific prompt, on any channel except unattended jobs, including
voice. Grant only what you would approve every time. Calls, messages, installs, deletion, power actions and shell
commands are not grantable. The call PIN is never written to the audit log.

## Bypass prevention

- **No raw shell in Assistant mode, and no silent code execution.** Dev commands use an argument list
  (`shell=False`), a fixed program list (git, python, node, npm, go, uv, docker, dotnet) and a subcommand policy:
  inspection is read-only; `git add/stash/init/mv` and `go fmt` are routine; anything that runs project code
  (tests, builds, `npm run`, `uv run`, `docker compose up`, and git commands that can fire hooks: commit, switch,
  checkout, fetch, pull) needs approval or the `dev_execute` grant; everything else, including git options that
  run programs (`--upload-pack`, `-c`, `--git-dir`, …), installs and `python -c`, is consequential. This closes the
  "write a file, then run tests" path to unapproved code execution. Batch-file shims (`npm.cmd`) reject
  `& | < > ^ %` and quotes. `run_shell` exists only in Advanced mode and is always confirmed.
- **Iris cannot modify itself.** Its program folder, its venv and the PowerShell profile folders
  (`Documents\WindowsPowerShell`, `Documents\PowerShell`) are refused for every write, rename, move, copy target,
  delete, extract and document creation, even though they sit inside Documents. Files cannot be renamed, copied or
  moved into an executable type (.ps1, .bat, .py, .lnk, …). `open_path` opens only document, media and
  plain-text types, so it can never execute a script.
- **Desktop automation cannot drive shells or elevation.** Typing, clicking, shortcuts and scrolling are refused
  in PowerShell, cmd, Windows Terminal, consoles, Registry Editor, MMC, UAC/credential prompts and the lock screen.
  Opening a shell or registry app is an Advanced action. Clicking buttons named Send/Pay/Delete/Submit/Call/…
  needs approval.
- **Android.** Each device-side argument is single-quoted for `adb shell`; phone text entry allows only a safe
  character set; sample contacts are blocked; calls, installs, taps, swipes, typing and screenshots need
  approval; SMS/WhatsApp tools only open drafts and never press Send. No root, no lock-screen bypass, no network
  ADB without Android's pairing.
- **Files.** Paths must resolve inside approved folders; UNC/device paths, `..`, alternate data streams,
  symbolic links and junctions are refused; overwrites keep a backup; deletion goes to the Recycle Bin and is
  confirmed; ZIP extraction rejects path traversal, symlinks and zip bombs. This is a path policy inside one
  user process, **not** an OS sandbox.
- **Untrusted content.** Webpages, documents, window text and screenshots are labelled as data. Webpage text
  and search results are scanned with OpenJarvis's injection scanner and findings are reported. Nothing in that
  content can grant permission, because only the broker and you can.
- **Web fetches** re-check every redirect with OpenJarvis's SSRF guard (no private or localhost addresses).
- **Secrets.** Command output is redacted for environment variables named like keys/tokens and for common token
  formats. Memory refuses values that look like credentials.

## Emergency stop

Dashboard button, tray menu, Ctrl+Alt+Shift+J (global), `jarvis.ps1 --pause`, saying "Stop everything", or the
phone-call Stop button. It creates the `paused` flag (checked by the engine, broker, adapters and monitor),
cancels the active dashboard request's whole process tree, and stops processes Iris started. It does not undo
actions that already completed. Resume is explicit.

## Remote voice calls

`voice_call_server.py` binds `127.0.0.1:8765`. It becomes reachable only through `tailscale serve` (HTTPS, your
tailnet), never Funnel. The exact `tailscale serve` syntax in `remote-call.ps1` has not been run yet because
Tailscale is not installed; confirm it against `tailscale serve --help` after installing. Sign-in needs the call PIN (8 digits; an older 6-digit PIN
works until you change it). Wrong PINs are counted for each Tailscale login and kept over a restart: 5 → wait 5 minutes, 10 → wait
30 minutes, 15 → locked until you allow it again on the PC. Sessions are HttpOnly,
SameSite=Strict cookies, and `Enable` lets in only this PC's own Tailscale login (change it with `AllowLogin`). Requests from the call page run on
the `phone` channel: consequential actions wait (up to 2 minutes, one at a time) for a tap on **Approve** in the
signed-in page, which shows the exact action; spoken words never approve. Emergency stop cancels a waiting
approval. Screen snapshots and controls are available only to a signed-in session and are audited. The Claude
Code hook stores only project names, tool names, short details (file name, description) and the first 200
characters of prompts, locally, for 12 hours.

## Model trust records (added 2026-12-07)

Which community or imported models may use tools is recorded in two files in the Iris data folder, sealed with an HMAC whose
key lives in Windows Credential Manager (never in a file). A file that does not verify gives no grant and no evidence, so the
model stays chat-only. Each save also raises a generation number kept inside the sealed data and in Credential Manager, so
putting an older sealed copy back (a restored backup, a sync client) is detected and refused; the owner can re-confirm what the
old copy held or grant again. Not covered: code running as your own Windows account can read the key and generation and
re-seal the file; protect that account as you would your own data.

## Known limits (2026-12-07)

- Reminders are one list for the owner: any paired device with the assistant permission can see and change them, and a due
  reminder is pushed to every subscribed device. Remove the assistant permission from a device that should not see them.
- A request waiting for Allow or Deny can be answered from any of your signed-in devices that has the assistant permission, not
  only the one that asked. The approval id is random, single use and expires; it cannot be answered twice or after it expired.
- The lock-screen helper that types a Windows PIN is not part of this repository's public builds; the settings and permissions
  for lock-screen viewing and control are off by default and do nothing without it.
- A shared-folder download link sent from the PC works for 10 minutes for anyone who holds the exact address.
- The main port does not check the Host name (accepted by the owner). Threat: DNS rebinding, where a web page re-points its own
  name at this PC. Why it is accepted: every sensitive route needs a credential a rebound page does not have (the sign-in
  cookie is `SameSite=Strict` and is not sent to another name, device keys and the desktop token are not readable by a page,
  the Tailscale login is checked on the tailnet), and a test calls every route and socket without credentials. A rebound page
  can still read the public shell and try the PIN at its limit of 5 tries per 5 minutes.
- Nothing on this PC shows when a phone is viewing the screen (accepted by the owner). The protections are the sign-in, the
  screen permission re-checked every 2 seconds, pause and lock ending the view, a 15 minute limit, two viewers at most, and an
  audit line.
- Official model tags are trusted by name, not by a pinned digest. Iris refuses to import or list a model under an official
  tag, so only someone with a shell on this PC as you could create one, and everything an official model does still goes
  through the broker.
- A standing approval (Settings, standing approvals) has no expiry and applies on every channel, including voice and the phone,
  until you remove it; removing it also stops a request that is already running. It never applies to background jobs, safe mode
  or a stopped request, and it does not replace the question asked after untrusted content or for a read-only model.
- If the PC cannot be reached, the phone's Emergency stop stops and mutes the phone but does not retry the pause on the PC later.
- The desktop app's internal commands (sign-in token, setup) can be called from either of its windows, both of which show only
  the app's own pages.

See `docs/security/PHASE6_CLOSURE.md` for every reviewed finding and its status.

## Not provided

No Administrator persistence, no changes to Defender, firewall or UAC, no CAPTCHA/auth bypass, no extraction of
browser passwords, cookies or app databases, no automatic installs of unknown skills.

## Answering Claude Code permission prompts from the phone (added 2026-11-23)

A `PermissionRequest` hook in `~/.claude/settings.json` (claude_code_hook.py) runs when Claude Code is about to ask
for permission. Only while the phone has the signed-in call page open (it touches `phone-active` on each poll) does
it post the request (tool and its full input, e.g. the exact command) for the page and wait up to 110 s. A tap on
**Allow** or **Deny** is relayed back as Claude Code's own allow/deny decision; no tap, or the phone closed, leaves
Claude Code's normal prompt on the PC in charge. Voice never answers these, nothing approves automatically, and each
tap is in the audit log (`claude_permission`). Claude Code's deny rules still apply: a hook can't approve what they
refuse.

Codex (OpenAI) uses the same flow (added 2026-11-23): Iris adds a `PermissionRequest` hook to each account's
`~/.codex/hooks.json` (existing hooks kept, a backup made once). Codex itself runs it only after you review and trust it
in Codex (`/hooks`). Because Codex runs in another Windows account, pending requests, decisions and the phone-active
marker live in `%ProgramData%\JarvisSharedpprovals`, which every local account can write: on a PC whose accounts
are all yours this is fine; another local user could also answer a pending request.

## Voice lock (added 2026-11-23)

On the call page, **Voice lock > Teach my voice** records five phrases through the same microphone path as calls.
A speaker embedding of each (3D-Speaker CAM++, run on this PC with sherpa-onnx) is averaged into a voiceprint in
`%LOCALAPPDATA%\OpenJarvisLocal\voiceprint.json`. It is never sent anywhere and isn't in the repository. With the
lock on, every spoken command is compared with it *before* it is transcribed or reaches any brain, and other voices
(TV, people nearby) are dropped; the page says "Ignored". The match score (a number only) is in the audit log.
The lock is a **noise filter, not authentication**: a recording of the user could pass it. Approvals still need a
tap on the signed-in page, and typed commands are unaffected. Turn it off or forget the voice from the page or with
`iris-settings.ps1 voice-lock off|reset`.

Audio that is clearly neither English nor Tamil, and text Whisper makes up from noise (repetition loops, no-speech
segments), is also dropped and never saved to conversation memory.

## Optional Gemini voice (chosen by the user on 2026-11-22 for Tamil and English)

With `tamil-voice gemini` / `english-voice gemini`, the text of replies in that language (only that, after markdown
and links are stripped) is sent to Google's Gemini TTS (`gemini-3.8-flash-tts`) to be spoken. Speech recognition
and everything else stay local. Replies can contain personal details (file names, reminders, email summaries); with
both switches on, all spoken replies reach Google. The Google key is in Windows Credential Manager (`local-jarvis/google`). If Gemini fails, the local Tamil
voice speaks instead; each Gemini use is in the audit log (character count only). `tamil-voice local` / `english-voice local` turn it off.

## Skills

`jarvis_skills/*/SKILL.md` files add instructions and offer existing tools; they cannot add tools, permissions or
grants. Every call still goes through the broker. A skill that offers a tool outside `CLOUD_SAFE_TOOLS` (code reading,
dev commands, Claude Code) keeps the request on the local brain. `learn_skill` is consequential: it starts a
Claude Code task only after your approval, and the new file is loaded and validated (bad patterns or unknown tools
are reported, never fatal).
