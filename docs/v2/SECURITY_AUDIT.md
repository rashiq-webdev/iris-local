# Local Jarvis — security audit (Phase 1)

Audited 2026-11-26 on branch `jarvis-v2` @ `f29642d`. Read-only. Labels as in [REPOSITORY_AUDIT.md](REPOSITORY_AUDIT.md):
**[V]** read in code · **[O]** observed on this PC · **[A]** assumption. **✔** marks findings re-checked by hand for
this document (beyond the reviewer's read).

**Threat model used.** A single owner on one Windows PC with **two local accounts** (`<main-account>`, which runs
Jarvis, and `<second-account>`) and one paired Android phone. They are connected over Tailscale (`tailscale serve`, tailnet-only).

Attackers considered:
1. Untrusted content the model reads: web pages, documents, window text, terminal output.
2. Any other process or account on the PC.
3. A stolen phone, cookie or device key.
4. Someone with physical access to the PC.

Out of scope: a compromised owner account, and Tailscale itself.

**Current configuration at audit time** [O] — several items below are the owner's deliberate choices:
- `mode: advanced`
- `cloud_brain: true`, `cloud_provider: claude` through a local Anthropic-compatible proxy on this PC; `cloud_scope: all` (chosen by the owner, 2026-11-24)
- `voice_lock: true`, `voice_debug: true` (60 files kept)
- No `call_tailscale_login` allowlist
- Sign-in at power-on **on**: `C:\ProgramData\JarvisUnlock\auto-sign-in` exists (chosen by the owner, 2026-11-26)

## Summary

| Severity | Count | Top items |
|---|---|---|
| High | 6 | H1 shared-folder code planting → SYSTEM; H2 helper impersonation bypasses approvals; H3 forged Codex approvals; H4 prompt-injection exfiltration through read/routine tools; H5 loose binding of phone taps to Claude prompts; H6 auto sign-in window |
| Medium | 20 | Audit secrets, device keys, relay scope, emergency-stop gaps, privacy-label leak, debug audio default, Android bridge/key storage, … |
| Low | 12 | CSRF/Origin, cookie flags, CSP, two injection spots, disk filling, … |

## High

### H1 — Any local account can plant code that runs in every account and as SYSTEM ✔
- **Folder permissions.** [O] `C:\ProgramData\JarvisShared` grants `BUILTIN\Users:(CI)(WD,AD,WEA,WA)`, so any account can create files and folders. `approvals\` grants `Users:(M)`.
- **Load path.** [O] `JarvisShared\python\python311._pth` lists `..\app`, `Lib\site-packages` and `import site`. A planted module or `.pth` file therefore loads into:
  - each account's session helper [V] `session_agent.py:23`, which puts `app` first on `sys.path`;
  - the Codex hook in every account [V] `codex_status.py:136`;
  - **SYSTEM** [V] `scripts/setup-unlock.ps1:64`: `robocopy $python "$home_\python" /MIR` copies the shared Python into the SYSTEM-run `JarvisUnlock\python` on every setup or `-Update`.
- **No hardening.** [V] No script tightens the `JarvisShared` ACL.
- **Fix (Phase 2):**
  - Make `JarvisShared` writable only by Administrators and SYSTEM (`app\`, `python\`).
  - Give each account its own approvals folder, created by the server with a per-account ACL.
  - Have the unlock setup copy its runtime from a verified source (a hash manifest), never from the shared folder.

### H2 — Anyone who can read `agent.token` can impersonate a helper (and the reverse) ✔
- **Token readable by everyone.** [O] `JarvisShared\agent.token` is readable by `Users`.
- **Session id is not checked.** [V] `/helper/poll` takes `session` from the request body unchecked (`voice_call_server.py:1719`). The queue is per session id (`sessions.py:216-230`).
- **Risk downgrade.** [V] A fake helper claiming the console session can answer `assess` with risk `read`. `tooling.py:42-44` trusts that answer, so the broker skips approval.
  - It also receives the phone's remote-input text and screen frames.
  - It can post results for any command id, and `_results` grows with no limit.
- **Reverse direction.** [V] The helper sends its token to whatever listens on `127.0.0.1:8765` (`session_agent.py:27,193-203`). [A] While the server restarts, a local process could bind the port and send commands to another account's desktop.
- **Fix:**
  - Give each account its own secret, stored readable only by that account.
  - Bind the session id to the Windows session of the connecting process: get the peer PID, then `ProcessIdToSessionId`.
  - Never accept a risk tier from a helper; assess on the server side, or treat helper answers as at least `consequential`.
  - Have the helper verify the server, using a server-signed challenge.

### H3 — Another local account can approve Codex actions and forge prompts ✔
- **Approvals folder writable by everyone.** [O] `approvals\` grants `Users:(M)`.
- **Any decision file is accepted.** [V] `claude_code_hook.py:283-290` accepts any `<id>.decision` file. `{"choice":"always-0"}` also adds a lasting permission rule (`:303-309`). The ids can be listed.
- **Fake prompts.** [V] Forged request files show up on the phone.
- **Command text exposed.** [V] Every local user can read the command text of the other account's prompts.
- **Fix:**
  - Use per-account folders (see H1).
  - HMAC-sign decision files with a secret only the server and that account's hook can read.
  - Write approval records only through the server API, not through shared files.

### H4 — Prompt-injected content can exfiltrate data through tools that need no approval
- **Data can leave through read and routine tools.** [V] `read_webpage` and `web_search` are read tier, so they run with no approval even when nobody is at the PC (`tools_misc.py:823`). `browser_open`, `open_website` and `play_on_youtube` are routine (`tools_browser.py:456`, `tools_misc.py:827`). A URL carrying data the model has read therefore leaves the machine.
- **Defences are thin.** [V] The defence is one system-prompt sentence (`runtime.py:460`). `_scan()` only *flags* web results (`tools_misc.py:546-553`). `read_window`, `screen_elements`, `browser_read` and `read_document` are not scanned.
- **Model follow-through.** [A] Whether a given model complies is untested.
- **Fix:**
  - Taint tracking: mark tool output from untrusted sources and wrap it in delimited "untrusted data" blocks.
  - Require approval for any outbound URL request made after untrusted content was read in the same turn, if the URL wasn't given by the user.
  - Block query strings that contain substrings of what the model has read.
  - Add regression tests with injected pages.

### H5 — A phone tap on a Claude Code prompt is loosely bound to the exact action
- **Loose matching.** [V] `agent_prompts.py:246-254` accepts if the first 30 normalized characters of the recorded action appear anywhere in the last 60 terminal lines. Example: `git push origin main` matches a dialog that now shows `git push origin main --force`.
- **Weaker checks elsewhere.** [V] Plans only check for the words "plan"/"proceed" (`:241`).
- **Expiry and clean-up.** [V] Records expire after 900 s (`voice_call_server.py:210`). Clean-up is skipped for subagent calls (`claude_code_hook.py:376`).
- **Fix:**
  - Bind each answer to a hash of the full dialog text captured by the hook, and require an exact match on screen.
  - Shorten expiry to 120 s, matching other approvals.
  - Refuse when the dialog differs at all.

### H6 — Sign-in at power-on leaves a short unlocked window (owner's choice)
- **How it works.** [V] `unlock_agent.py:700-738` types the stored PIN about 20 s after the sign-in screen appears, then locks at 0, 3, 8 and 15 s. Its own comment says an early lock "can be ignored", so the desktop can be briefly unlocked.
- **Resume path.** [V] On resume from Fast-startup hibernation, `resumed=True` skips the 10-minute boot window (`:711`).
- **Status.** [O] The feature is on. The owner chose it knowingly, because the account is passwordless and a background boot task can't start without a password.
- **Fix:**
  - Keep it as an **explicit advanced opt-in**, off in the standard product, as the brief asks.
  - In the standard product, use a background service that needs no interactive sign-in (Phase 2 investigates options).
  - Lock *before* the shell appears, by locking from the Winlogon-side helper on the first desktop switch event.
  - Show a warning in Settings while it is on.

## Medium

| # | Finding | Evidence | Fix |
|---|---|---|---|
| M1 | Any process running as the Jarvis account can unlock or switch the PC with no Jarvis approval: the HMAC key is readable by the caller account. `/control unlock|switch` runs **before** the pause check, so it works during an emergency stop | [V] `setup-unlock.ps1:79`; `voice_call_server.py:1233-1248` vs `:1318` | Move the pause check first; require a fresh phone approval bound to the action |
| M2 | Secrets reach `audit.jsonl`: the broker logs the full tool `args` (shell commands, typed text, file contents, messages); `mask()` only hides phone numbers | [V] `broker.py:94-95`; `state.py:123-125` [O] a `run_shell` command appears verbatim ✔ | Per-tool redaction schema (secret fields hashed or omitted); `redact()` applied to all audit details |
| M3 | Device keys are powerful and hard to revoke: any 12-hour cookie can mint unlimited 180-day device keys; no per-device revoke; changing the PIN doesn't end sessions; no logout | [V] `voice_call_server.py:1343-1352,1865-1870`; `app_devices.py:68` | Device registry with names, scopes, last-seen and revoke; changing the PIN revokes all sessions; a cap on devices |
| M4 | The Claude relay forwards any body (tools, system prompt, `max_tokens`), with no rate or token cap, even while paused | [V] `voice_call_server.py:1420-1464` | Schema allowlist, a `max_tokens` cap, a per-device rate limit, refuse while paused |
| M5 | `/app/google-key` hands the raw Google key to any device-key holder; the audit doesn't record which device | [V] `voice_call_server.py:1524-1535` | Prefer relaying Gemini like Claude; if a copy is kept, scope it per device and audit the device id |
| M6 | Weak remote access control: no Tailscale-login allowlist [O]; the PIN rate limit is global and in memory (anyone can lock the owner out; a restart resets it); a local process can forge the `tailscale-user-login` header | [V] `voice_call_server.py:631-633,733-736` | Require `call_tailscale_login`; per-source limits kept on disk; trust identity headers only from `tailscale serve` (check the peer and use `tailscale whois`) |
| M7 | Direct HUD routes skip the broker and the mode setting: `/screen/input`, `/claude/start`, `/claude/send`, `/codex/send`, `/control lock` (the confirmation exists only in the page's JS) | [V] `voice_call_server.py:1196-1224,1388-1418,1586-1633` | Route every privileged action through one authorization layer with risk tiers, device scopes and server-side confirmation |
| M8 | Emergency stop leaves shell processes (up to 900 s), `claude --bg`, Codex, Chrome and keep-awake running; unlock, switch, scope, resume, `/approve`, relay, google-key and wake upload still work while paused; any phone session can resume after a stop made at the PC | [V] `assistant.py:35-46`; `tools_terminal.py:123,255` | A stop kills the process tree of every Jarvis-started process; a deny-list of routes while paused; resume needs the same or a stronger channel |
| M9 | Request cancellation is one global flag, so a tool already running isn't interrupted and other processes aren't cancelled | [V] `state.py:63-75`; `tooling.py:109-112` | Per-request cancel tokens checked by the broker *and* inside long tools; persisted task state (Phase 4) |
| M10 | Cloud consent is one tap with no confirmation (works while paused); once on, the **entire** history, including turns that ran locally, goes to the cloud; a proxy-only "GPT Sol" model can route screen and file data to a non-Anthropic vendor | [V] `voice_call_server.py:1275-1281`; `runtime.py:30,544-545` | A consent screen listing what is sent and to whom; new consent required per provider; send history only from consent onwards |
| M11 | Gemini TTS sends reply text to Google whichever brain produced it (latent: both voices are local now [O]) | [V] `speech.py:524-529` | Apply the privacy guard to TTS: local voice for replies from local turns |
| M12 | Voice debug recording is **on by default** and keeps every turn, including rejected bystander audio | [V] `state.py:44` ✔; `voice_call_server.py:517,922` | Default off; keep only accepted turns; auto-expire; a visible indicator while on |
| M13 | Some git commands rated read/routine have side effects (`diff --output`, `diff --no-index` reads any path, `tag`, `remote add`, `stash drop`, `go env -w`) | [V] `tools_terminal.py:27-29` | Parse subcommands and flags; reclassify; deny `--no-index`/`--output` outside approved roots |
| M14 | Jarvis's Chrome DevTools port (127.0.0.1:9333) has no authentication, so any local process can drive logged-in sessions; `browser_open` has no private-address check | [V] `tools_browser.py:92,153-160` | Use a pipe-based CDP (`--remote-debugging-pipe`); block private and tailnet ranges unless the user named the URL |
| M15 | `read_webpage` SSRF gaps: check-then-connect (DNS rebinding); the blocklist omits `100.64.0.0/10` (tailnet) | [V] `tools_misc.py:603-606`; [O] `openjarvis/security/ssrf.py` | Connect to the address that was checked; add CGNAT/tailnet ranges |
| M16 | Auto-continue puts up to 200 characters of a failed tool's output into the next prompt as instructions, and tells the model to "take the obvious default" | [V] `assistant.py:150-158,185-186` | Quote tool output as untrusted data, not as instructions |
| M17 | `type_text` into VS Code is routine; with `submit=true` it can run commands in the integrated terminal; it is also routine when the window lookup fails | [V] `tools_desktop.py:34,404-409` | Treat a failed lookup as consequential; `submit` in editors needs approval |
| M18 | `write_file` (new file) is routine and allows `.js` / `.py` on the Desktop and in Downloads, where a double-click runs them | [V] `tools_files.py:31,280` | Executable or script extensions need approval everywhere |
| M19 | **Privacy-label leak in auto-continue** ✔: the retry chooses its brain from scratch (context passed ⇒ `remember=False`, `last_brain=None`); the final reply, which may come from a *local* retry, is stored under the outer run's brain. If that was `cloud`, local content is later sent to the cloud by `context(cloud=True)` | [V] `assistant.py:102,155-162`; `conversation.py:58-59` | Record the brain of the run that produced the stored reply; if a run mixed local and cloud, label it local |
| M20 | Android: the `JarvisPhone` JS bridge (ask, saveKey, fetchGoogleKey, allowContacts, …) is exposed on a WebView that loads a remote origin, with no navigation origin restriction; the PC device key is stored in plain SharedPreferences; phone-brain taps are confirmed only when the element text matches a `RISKY` regex (typing, keys and open_app are never confirmed), and up to 12 KB of screen text (OTPs, messages) goes to the cloud model | [V] `MainActivity.kt:74,95,270`; `Jarvis.kt:15-19`; `PhoneBrain.kt:34,250-261` | Restrict navigation to the PC origin and attach the bridge only for it; Keystore for the device key; confirm by action class rather than by word; screen text redaction and local-first phone control |

## Low

| # | Finding | Evidence |
|---|---|---|
| L1 | No Origin / `Sec-Fetch-Site` checks or `Content-Type` requirement on POST, so pages on other `127.0.0.1` ports can POST with the PC cookie; `/screen/ws` doesn't check Origin; no Host allowlist (DNS rebinding can reach `/login`) | [V] `voice_call_server.py` POST handlers, `:1088-1104` |
| L2 | The cookie `Secure` flag depends on `x-forwarded-proto` | [V] `:750,1338` |
| L3 | CSP `script-src 'unsafe-inline'` (the HUD script is inline); `innerHTML` used with local data in 2 places | [V] `:646`; `voice_call.html:597-713` |
| L4 | PowerShell injection in `open_claude_code_window` (f-string `-Command`; folder not resolved) | [V] `tools_misc.py:209-212` |
| L5 | `claude_code_start` task text could be interpreted by `cmd.exe` if `claude` is a `.cmd` shim | [V] `tools_misc.py:426`; [A] how it is installed |
| L6 | Setup-unlock: `pin-*.new` is written before its ACL is tightened; HMAC key comes from `Get-Random`; the call PIN is in plain text in settings.json | [V] `setup-unlock.ps1:77,84-85` |
| L7 | `JarvisUnlock\results\*.png` and `unlock.log` (account names) are readable by all users | [O] ACL |
| L8 | `/wake/samples` has no cap: 40 MB folder + one training process per upload; the log handle is never closed | [V] `:1466-1508` |
| L9 | Long-polls (`/app/events` 25 s, `/helper/poll` 20 s) each hold a worker thread | [V] |
| L10 | `android_push_file` / `android_pull_file` are routine | [V] `tools_android.py` |
| L11 | The Tailscale login email is logged on connect | [V] |
| L12 | `/screen/input` `int(amount)` sits outside the try block (bad input gives a 500); unconsumed approvals live for the whole request; PersonalWake JSON from the PC is accepted after a shape check only | [V] `:1209`; `PersonalWake.kt:24-33` |

## Route authorization coverage

Every route calls `authorized()` except these [V]:
- `/`, `/sw.js`, the manifest and `/static/*`: public.
- `/local-login`: token file plus a check that no forwarding headers are present. The token is reusable; the docstring calls it one-time.
- `/login`: PIN.
- `/status`: returns only `authorized:false`.
- `/hangup`: no-op.
- `/helper/*`: loopback plus a token readable by every local user (H2).
- `/app/login`: device key; skips the login allowlist.

## Prioritized Phase 2 order

The order is by exploitability × impact, and each step is small and reversible:

1. **H1 + H3**: lock down `JarvisShared`, per-account approvals, signed decisions.
2. **H2**: per-account helper secrets, session binding, server-side risk assessment.
3. **M19**: privacy-label fix.
4. **M12**: debug audio off by default (the owner's current setting stays until they change it).
5. **M2**: audit redaction.
6. **M1, M8**: pause gate before privileged `/control` actions; full stop.
7. **H5**: exact binding of prompts to actions.
8. **M3, M6**: device registry, revocation, login allowlist.
9. **M9**: per-request cancellation.
10. **H4, M16**: untrusted-content handling.
11. **M7**: unified authorization layer (the start of the Phase 3 API gateway).
12. The remaining medium and low items.

Each step gets a regression test, as the brief requires.
