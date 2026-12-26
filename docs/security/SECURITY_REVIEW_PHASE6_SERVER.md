# Security review, phase 6: server surfaces (2026-12-06)

Scope: LAN / VPN / Tailscale exposure, shared-folder files and uploads, the device permission model, chat history,
`/api/v1/diag/client-stats`, and keeping lock-screen control private. Branch `release-candidate-prep`, read-only review with
small fixes; nothing committed. Method: read every route's guard (a script listed all 206 registered routes and what each
handler checks, then the thin wrappers were read by hand), then hostile-input tests in
`tests/test_security_review_phase6.py` (new file, temp data folder only).

Severity: High = a lower-privileged caller gets something the owner reserved for the PC; Medium = a real gap that needs an
already-trusted caller or a second failure; Low = hardening; Info = design note.

## Findings

| # | Sev | Where | Finding | Status |
|---|-----|-------|---------|--------|
| 1 | High | `jarvis_server/web.py:142-170` (`check`), `jarvis_core/permissions.py:109-117` | A paired phone could turn lock-screen **viewing** and **control** ON by sending `{"on": true}` with a non-JSON `Content-Type` (or none). `check()` read the body only for a JSON type, so the rules saw no data and judged the request as "turn it off" (allowed from a phone, no PC, no confirmation, allowed while paused). The handlers (`api_v1.py:376-422`) parse the body whatever its type, so they turned it on. Reproduced: HTTP 200 and the setting flipped. | **Fixed** (see below) |
| 2 | Medium | `jarvis_core/connect_lan.py` `LanGuard.refusal` | The LAN guard read the **last** copy of a repeated `X-Jarvis-Device` / `X-Jarvis-Sig` header (`dict(headers)`), the app reads the **first**. Device A (paired, valid signature) could carry device B's key first: the guard verified A's signature and set `jarvis_device_ok`, the app then treated the request as B and used B's grants. Needs B's key (a bearer secret), so it is a way to turn one leaked key into B's identity without B's private key. The VPN guard already refused repeats (`SINGLE_HEADERS`); the LAN guard did not. | **Fixed** (400 on a repeated device/sig/cookie/host header) |
| 3 | Low | `jarvis_core/connect_files.py` `_clean_rel`, `check_name`, `RESERVED` | Windows device names with a trailing space (`"nul "`; `os.path.exists` is True for it) passed the reserved-name check (`"nul ".split(".")[0]` is not in the set). Also not listed: `conin$`, `conout$`, `clock$`, `COM¹..³`, `LPT¹..³`. Impact was small (no data, a device handle where a file was expected; creating such a name was already refused by `check_name`). | **Fixed** (names are normalised before the check; components ending in `.` or space are refused) |
| 4 | Low | `jarvis_core/permissions.py` `authorize`, `web.py:68` (`caller`) | A request with an `X-Jarvis-Device` key that matches no device yields `Caller("phone", "", False)`. Every grant check is `caller.device and not granted`, so an empty id skipped them. Today `authorized()` refuses such a request first (401), so no route is reachable; the check was only closed by convention. | **Fixed 2026-12-06 (branch `sec-body-auth`).** `web.caller()` returns `Caller(..., unpaired=True)` when `x-jarvis-device` is present but names no paired device, with the device id `!unpaired` (never an empty id; not a real id, so every route's own `app_devices.allowed(who.device, ...)` is False for it, e.g. `model_manager._access_error`, the screen and phone-app checks). `permissions.authorize` refuses every action for an unpaired caller (403, audited) before any other rule, and `web.capability_refused` and `web.needs_device` refuse it too, so no path can fall through with `device == ""`. The four-plus `tests/test_core.py` tests that failed the first attempt (eight in all) had patched only `app_devices.check` to True with no device record, i.e. a key that signs in but belongs to nobody; they now also patch `app_devices.device` and `allowed` like the neighbouring tests, which is what a paired phone looks like. Tests: `tests/test_body_authorization.py` `UnresolvedDeviceKey`, `RulesFailClosed.test_an_unpaired_caller_is_refused_every_action`. Remaining risk: low; `authorized()` still refuses first (401). Routes that treat "no device" as "this PC or a browser" (`not who.device`) now see a device id instead, so none of them takes the unpaired caller for the PC. |
| 5 | Medium | `web.py:145` (`check`), handlers that call `request.json()` | The body-type gap in #1 is general: rules whose `while_paused`, `confirm` or `this_pc_only` read the body can still be given "no data" by a body larger than 64 KiB, or sent with chunked encoding (no `Content-Length`), under a non-JSON type. After the fix, bodies up to 64 KiB are read for any type, and the two lock-screen rules fail closed. Rules still fail **open** on unreadable input for: `task.answer` while paused (`allow is not True`), `privacy.set` and `preferences.enabled` while paused, `connect.cam.settings`, `connect.mic.settings`, `connect.clipboard` while paused (the last three are this-PC only), `settings.grants` while paused (this PC only). Worst case: a paired phone with the assistant grant approves a task action while Jarvis is paused. | **Fixed 2026-12-06 (branch `sec-body-auth`).** One bounded reader, `web.json_body(request, limit)`, is used by `web.check()` and by every handler (all `await request.json()` in `jarvis_server/` were replaced; four handlers that already read a small bounded raw body and answer 400 / 413 / 415 themselves, `/screen/input`, extended-display start, lock-screen input and the phone brain relay, were left as they are; the camera, microphone and PC-sound settings handlers and the model/input/live-setup handlers that swallowed body errors now return its answer). It refuses a declared non-JSON Content-Type (415), a body over the limit, declared or streamed, chunked included (413; `check` limit 64 KiB, handlers 1 MiB), malformed JSON, non-UTF-8 or a JSON value that is not an object (400); only a request with no body gives `{}` (no Content-Type at all is read as JSON). `check()` reads the body only when the rule reads the request (`Rule.reads_data()`), so wake-sample zips and `raw=True` upload chunks are untouched. Every rule that reads data now fails closed: "allowed while paused" is decided by an explicit value (`is False`, `== "cancel"`) for `task.answer`, `settings.grants`, `connect.device`, `connect.cam.settings`, `connect.mic.settings`, `preferences.enabled`, `privacy.set`, `connect.clipboard` (before: "anything but the risky value"). Tests (`tests/test_body_authorization.py`): `EveryBodyReadingRouteFailsClosed` (every route whose rule reads the body, from `permissions.ROUTES`: non-JSON types 415, over 64 KiB declared and chunked 413, chunked non-JSON 415, malformed / array / string / null / invalid UTF-8 400), `ChunkedBodiesAreStillRead`, `TaskAnswerWhilePaused`, `RulesFailClosed` (every `while_paused`, `this_pc_only`, `capability` lambda on missing data, and every `confirm` lambda must ask on empty data unless it is on the named-risk list, so a new rule has to be classified). Remaining risk: a rule that reads data and is added with a bare "not the safe value" lambda is caught only by those generic tests, not by review; routes whose rules read nothing never look at the body (handlers still bound it at 1 MiB). |
| 6 | Medium | `api_v1.py:778-842`, `permissions.py:186-190` | Chat history is not scoped by channel. Any signed-in caller with the `assistant` grant (a paired phone has it by default; also a PIN browser session) can list and read **every** kept chat, including ones typed at the PC, and can append to any chat whose id it knows by sending that `chat_id` (`chat_sessions.record` accepts any valid id). Resume re-seeds the PC's short-term memory from a chosen chat (always as local history, never sent to a cloud brain). Delete and delete-all are this-PC-only and delete-all needs `confirmed` (tested). | **Fixed 2026-12-06 (branch `chat-scope`).** Every chat now has an owner (`pc`, `phone:<device id>`, or `web` for a call page from another machine). This PC (Jarvis Desktop and the HUD on this PC) sees every chat; a phone or remote page lists, reads and resumes only chats it started, and a chat that belongs to someone else answers 404, exactly like a chat that does not exist. A `chat_id` that names someone else's chat is never appended to (the exchange starts a new chat of the caller's own). The 30-minute continuation is per owner, not per channel. Chats from before owners existed belong to the PC. Tests: `tests/test_chat_sessions.py` (`ScopeTests`, `ScopeRouteTests`). The Jarvis Desktop History panel is unchanged (it is the PC). No `chat.history` grant was added. |
| 7 | Low | `chat_sessions.py:60-72, 125-129` | Files are plain JSON in `%LOCALAPPDATA%\OpenJarvisLocal\chat_sessions` (inherits the profile's ACL, not shared or synced; no extra permission set). `listing()` and `_trim()` read every session file under one lock on each call (200 files). IDs are validated (`^[a-z0-9]{8,32}$`, tested against traversal, null bytes, `.json`, encoded dots); a file whose inner id is invalid is ignored. `listing` and `get` are `Cache-Control: no-store`. The text is plaintext at rest by design (PRIVACY.md). | Info. Residual: a process running as the owner can read it; Windows file encryption/DPAPI not used. |
| 8 | Low | `files.py:209-235`, `connect_files.py` `start_upload` | Disk-fill: the free-space check is per upload at start (`free >= size + 200 MiB`), not summed over the 3 unfinished uploads a device may hold (up to 20 GiB declared each, 5 devices). A device with `files.write` and a writable share can fill the staging drive. Chunks are 8 MiB at most and bound to the device, the offset and the declared size. | **Fixed 2026-12-06 (branch `sec-body-auth`).** `connect_files.start_upload` now requires free space for this upload plus the bytes every other unfinished upload (any device, same drive) still has to write, plus the 200 MiB reserve; finishing or cancelling an upload releases its share. The 3-per-device limit stays. Test: `tests/test_connect_files.py` `test_unfinished_uploads_count_against_free_space_across_devices`. Remaining risk: free space is checked at start, not while chunks arrive, so other programs filling the drive in between are not accounted for (the chunk route is bound to the declared size). |
| 9 | Low | `files.py:90-100`, `connect_files.sha256` | `/files/hash` on a very large file ties up a worker thread for the whole read (cached afterwards). Needs `files.read`. | Open, accepted. |
| 10 | Low | `phone_app.py:138` (`outbox_download`), `connect_continuity.outbox_add` | The token in the URL is the permission (24 random bytes, one device, 10 minutes, not one-use: repeat downloads work). `outbox_add` applies the program-folder fence and the link check but not the `_private` fence (owner chose the file at the PC, so by design). A file could be swapped for a link between `outbox_add` and the download (race, owner's own folder). The route is public on the main port (any tailnet node with the token), closed on the LAN and VPN listeners (no device key). | Info, **design documented, not changed.** The token is the permission because Android's download manager cannot send the device key or sign the request (the point of the route); it is 24 random bytes, bound to one device, expires in 10 minutes, and each read re-checks pause and the device's `continuity` grant (`phone_app.outbox_download` every 2 s). Making it one-use would break resumed and retried downloads, and requiring the device key defeats the design, so nothing was tightened. Residual: anyone on the tailnet holding the URL can fetch it within 10 minutes. |
| 11 | Low | `pages.py:74-92` (`/login`) | The PIN is 6 digits; the limit is 5 failures per 5 minutes **globally**, so a few bad requests lock the owner out for 5 minutes (availability only). A non-ASCII PIN string makes `hmac.compare_digest` raise (500, not counted as a failure; cannot succeed). A non-object JSON body is a 500. Rate limit resets when the server restarts. | **Partly fixed 2026-12-06.** A non-object or malformed JSON body to `/login` is now 400 (was 500), and a non-ASCII PIN (or `/local-login` token) is an ordinary wrong value, counted as a failure (`web.same_id` never raises). Tests: `NonObjectBodiesAreNot500`. **Still open (availability only):** the 5-failures-per-5-minutes limit is global, so a few bad requests lock the owner out for 5 minutes, and the counter resets on restart; changing it needs a per-source key that is trustworthy on the main port, which was out of scope. |
| 12 | Low | `voice_call_server.py` (no Host check) | The main port (127.0.0.1:8765) does not validate the `Host` header. DNS rebinding from a web page on the PC would make requests look local (`helper_local`), but every route still needs a session cookie (cross-origin cookies are not sent; `SameSite=Strict`) or the desktop bearer token (readable only from the owner's file). `/local-login` needs the local token. No bypass found. | **Open, not implemented (deliberately).** The main port is reached by `tailscale serve` (Host = the PC's tailnet name and aliases, which the server does not know; the Serve mode, identity headers and X-Forwarded-For are not under this repository's control and are not documented here), by loopback (`127.0.0.1`, `localhost`, `[::1]`), and by the LAN and VPN listeners (which have their own Host handling). Checked: `LanGuard` (`connect_lan.py`) has no Host check at all (phones reach it by private IP or local name), `VpnGuard` (`connect_vpn.py` `refusal`) allows only its configured domain, `docs/connect/NETWORK_ROUTES.md` records routes but no host names, and no setting holds the tailnet name (only `call_tailscale_login`). An allow-list on the main port would need the tailnet name from configuration, and a wrong or missing entry locks the owner and the phone app out; a rule keyed on "no proxy headers" would break a `serve --tcp` setup. The existing mitigations (session cookie `SameSite=Strict`, cross-site refusal, bearer token readable only from the owner's file) still hold. Recommended later: read the tailnet name from `tailscale status --json` at start and refuse a Host that is not loopback or that name, behind a setting, after testing against the real Serve setup. |
| 13 | Low | `connect_files.py:100-120` fence | The fence resolves a path with `realpath` (8.3 names and trailing dots/spaces normalise for existing paths; tested here). On a PC with 8.3 names off, `APPDAT~1` does not exist, so nothing to bypass. A share of a whole drive exposes ordinary folders by owner choice; the fence cannot find a secret in a normal folder (documented). Executable list lacks `.msc`, `.ocx`, `.diagcab`, `.theme`, `.rdp`, `.website`, `.searchConnector-ms`. | Info |
| 14 | Info | `connect_device_update` (`api_v1.py:1134-1160`) | `await request.json()` before the check: a non-JSON body from the PC is a 500. `accept_key` (pinning a key) is allowed while paused (rule only looks at `adds`). Both need the PC itself. | **Fixed 2026-12-06.** `connect_device_update` and every other handler read the body through `web.json_body`: a non-JSON or non-object body is 415/400, not 500. `accept_key` while paused remains (rule only looks at `adds`; needs the PC itself). |
| 15 | Info | `docs/connect/LAN_WEB_PROXY.md` | The planned phone-side loopback proxy is a design only (nothing in the server changes). Its listed protections (per-launch cookie, Host and Origin checks, dropping client headers, fixed pinned upstream) are the right ones; without the cookie it would be a signing oracle for the device key. | Re-review the code when built |

### Lock-screen control stays private (verified)

* `scripts/export_public_repo.py` `PRIVATE` excludes `unlock_agent.py`, `setup-unlock.ps1`, `setup-boot-start.ps1`,
  `secure_desktop_probe.py`, `run-secure-desktop-probe.ps1`, `trust-phone.ps1` and `backup/**`. `scripts/stage_payload.py`
  `EXCLUDE` and `FORBIDDEN` do the same for the installed payload, and `scripts/install.ps1` refuses a source that contains
  `unlock_agent.py`. The real file list (885 files) contains no copy of the helper under any folder, and no non-test source
  imports it. The tests that import it skip when it is absent.
* What does ship is the client side (`unlock.py`, `secure_screen.py`, the Android `LockControl*` files, the desktop
  `SecureScreen` view). Without the helper there is nothing to talk to: `secure_screen.available()` and `unlock.available()`
  need `ProgramData\JarvisUnlock\key`, `requests`, `shots`, which only `setup-unlock.ps1` (private) creates;
  `request_input`, `request_unlock` and `request_switch` return "not set up"; the input route answers 503 `not_installed`.
  The settings flags (`secure_screen_view`, `secure_screen_control`) can be switched on in a public build but do nothing
  without the helper. Typing stays off (`TEXT_ENABLED = False`).
* Turning viewing or control on needs the PC itself and a confirmation; the three grants `screen.view`, `screen.secure`,
  `screen.secure.control` are off by default (`screen.secure*` are not in `DEFAULT_GRANTS`). Finding #1 broke the "PC itself"
  rule for the two settings; it is fixed and tested.
* Residual (closed 2026-12-24: `DEFAULT_GRANTS` is now `assistant` only): `pc.power` (unlock / switch account) **is** in `DEFAULT_GRANTS`. In a public build it does nothing for the same
  reason, but the Devices screen still lists it. A planted `C:\ProgramData\JarvisUnlock` folder on a public install would
  make `available()` true, and requests would sit in a folder nothing reads (no helper). Recommend hiding `pc.power` and
  `screen.secure*` from the grants list when `available()` is false, and an Android build flag for the lock-control UI.
* **Enable all** (`desktop/src/views/Devices.tsx:237-278`): sends every capability the server lists, after a confirmation that
  names the sensitive ones. It does not touch the Security-tab switches for lock-screen viewing/control (the text says so and
  the code does not call them). It does turn on the three PC-side switches for PC sound, microphone and camera, which are
  PC-wide, not per device, so other devices holding those grants are affected too (the confirmation says "on phones"). The
  server enforces `connect.device` as this-PC-only; the confirmation exists only in the screen, so a local process with the
  desktop token could do the same without it (same trust level as the owner).

## Fixes made

Each has a test in `tests/test_security_review_phase6.py`.

1. `jarvis_server/web.py`: `check()` now also reads a POST body of up to 64 KiB when the type is not JSON, with `raw=True`
   to skip it for file bytes (`files.py` `upload_chunk`). `jarvis_core/permissions.py`: `settings.secure_screen` and
   `settings.secure_screen_control` are fail-closed: only an explicit `{"on": false}` counts as off.
2. `jarvis_core/connect_lan.py`: repeated `X-Jarvis-Device`, `X-Jarvis-Sig`, `Cookie` and `Host` headers are refused (400).
3. `jarvis_core/connect_files.py`: reserved Windows names normalised (trailing space, `$` devices, superscript digits);
   names ending in `.` or space refused in paths.

Second round (2026-12-06, branch `sec-body-auth`; tests in `tests/test_body_authorization.py`, `tests/test_connect_files.py`):

4. `jarvis_server/web.py`: `json_body` / `BodyError` (shared bounded JSON reader), `check()` reads the body through it for rules
   that read data, `caller()` marks an unresolved device key `unpaired`; `voice_call_server.py` registers `BodyError` as an
   exception handler. `jarvis_core/permissions.py`: `Caller.unpaired`, `Rule.reads_data()`, fail-closed `while_paused` lambdas.
5. All handlers use `web.json_body` (415 / 413 / 400 instead of 500 or "empty"); camera, mic, PC-sound settings, model manager,
   input sharing and Live setup return its status instead of a generic 400.
6. `jarvis_core/connect_files.py`: free-space check counts unfinished uploads. `jarvis_server/pages.py`: PIN and local token
   compared with `web.same_id`.
7. Test changes that encoded the old behaviour: `tests/test_core.py` (eight tests mocked only `app_devices.check`, so a key
   passed sign-in but named no device; they now mock `device` and `allowed` too) and `tests/test_security_review_phase6.py`
   (a non-JSON type is now 415 instead of being judged on a guessed body; a no-type body is still read as JSON and refused
   with 403; text/plain "off" requests are refused rather than guessed).


## Route-by-route table

Guard column: **S** = `web.authorized` (signed-in session, desktop bearer, or paired device key; on LAN and VPN a signed device
request); **cap** = device grant checked (`web.needs`, `needs_device`, or `permissions.authorize` with a capability);
**PC** = this PC only (`this_pc_only` or `helper_local`); **ACT** = `permissions.authorize` action (pause, safe mode,
confirmation). LAN = `connect_lan.LanGuard` (private client and private local address, no cookie, authorization or
forwarded headers, device key plus fresh single-use signature on every request, `CLOSED` paths refused); VPN = `VpnGuard`
(peer allow-list, VPN address and Host, same plus cookie sessions made on the VPN).

| Route | Guard | Notes |
|-------|-------|-------|
| `GET /api/v1/health`, `/app/live`, `/app/live.js`, `/`, `/hud.js`, `/sw.js`, `/manifest.webmanifest` | none | static pages and build id; also open on LAN/VPN (health only) |
| `POST /api/v1/session` | helper_local + local token | desktop sign-in; CLOSED on LAN/VPN |
| `POST /login`, `GET /local-login`, `GET /app/login`, `POST /app/register` | PIN or token | CLOSED (`/app/login` open on VPN: needs signature); see #11 |
| `POST /connect/pair` | pairing code | single use, capped; open on LAN (health and pair only) |
| `POST /helper/poll`, `/helper/result` | helper_local + HMAC | CLOSED on LAN/VPN |
| `GET /api/v1/status`, `/status`, `/api/v1/models*` reads, `/api/v1/ai-hub*` reads, `/api/v1/tasks*`, `/api/v1/memory`, `/api/v1/preferences`, `/api/v1/reminders`, `/api/v1/security`, `/api/v1/connect/devices`, `/lan`, `/remote`, `/api/v1/devices`, `/api/v1/settings/*` reads, `/api/v1/updates`, `/api/v1/voice/*` reads, `/turn/audio`, `/wake/model` | S + cap `assistant` | `needs("assistant", ...)`; some also PC |
| `GET /api/v1/chat/sessions`, `/{id}` | S + cap `assistant` | see #6 |
| `POST /api/v1/chat/sessions/{id}/resume` | S + ACT `chat.resume` (cap `assistant`) | refused while a request runs |
| `POST /api/v1/chat/sessions/{id}/delete`, `/delete-all` | S + ACT `chat.delete` (PC; all needs `confirmed`) | allowed while paused |
| `GET /api/v1/diag/client-stats`, `/diag/threads` | S + PC | numbers only, memory only |
| `WS /screen/video` (`?stats=1`) | S + cap `screen.view` | `cstats` accepted only when `stats=1`, 2 KiB, numeric fields only, 1/s |
| `POST /api/v1/chat`, `/chat/stream`, `/voice`, `/text`, `/turn`, `/brain/v1/messages`, `/api/v1/live/chat` | S + `capability_refused` | assistant; the broker checks each tool call; history recorded after |
| `POST /api/v1/chat/stop`, `/stop`, `/api/v1/stop`, `/live/chat/stop`, `/live/tts/cancel` | S + ACT `request.stop` | allowed while paused |
| `POST /api/v1/approve`, `/approve`, `/approve/voice` | S + ACT `approval.answer` | |
| `POST /api/v1/agents/answer`, `/claude/approve` | S + ACT `agent.answer` | |
| `POST /api/v1/claude/send`, `/claude/start`, `/codex/send` (+ legacy paths) | S + ACT, confirmed, not safe mode | cap `agents` |
| `POST /api/v1/control`, `/control` | S + ACT `control` (+ `pc.unlock`, `pc.switch`) | cap per action; unlock needs the private helper |
| `POST /api/v1/tasks/{id}/cancel`, `/answer` | S + ACT | see #5 (`task.answer` while paused) |
| `GET /api/v1/dev/processes*` | S + cap `agents` | |
| `POST /api/v1/dev/processes/{name}/stop` | S + ACT `dev.stop` (confirmed) | |
| `POST /api/v1/settings/mode`, `/grants`, `/roots`, `/keys`, `/video-engine` | S + ACT, PC only | |
| `POST /api/v1/settings/local-only` | S + ACT; ON any granted caller, OFF PC + confirmed | fail-closed already |
| `POST /api/v1/settings/secure-screen`, `/secure-screen-control` | S + ACT; ON PC + confirmed | fixed (#1) |
| `GET /api/v1/screen/secure`, `POST /api/v1/screen/secure/input` | S + caps `screen.view`, `screen.secure` (+ `screen.secure.control`) + both settings + helper | paired phone only |
| `POST /api/v1/devices/revoke`, `/app/devices/revoke` | S + ACT `devices.revoke` | allowed while paused |
| `POST /api/v1/connect/devices/{id}` | S + ACT `connect.device` (PC) | only the PC changes grants |
| `POST /api/v1/connect/pair/start`, `/cancel` | S + ACT (PC) | |
| `POST /api/v1/connect/lan` | S + ACT `connect.lan` (PC; off while paused) | |
| `GET/POST /api/v1/connect/files*` (list, search, preview, hash, download) | S + `needs_device` + cap `files.read` | per-access fence; download re-checks grant and share every 2 s |
| `POST /api/v1/connect/files/upload*`, `/change` | S + `needs_device` + ACT `files.write` | delete and replace confirmed; no executables; dot-folders refused |
| `GET /api/v1/connect/files/shares`, `POST` | S + PC (+ ACT `files.share`) | |
| `GET/POST /api/v1/connect/clipboard/pc` | S + `needs_device` + cap `clipboard` (+ ACT) | |
| `POST /api/v1/connect/continuity/pc` | S + `needs_device` + ACT `continuity.pc` | |
| `GET /app/outbox/{token}` | token only | see #10 |
| `GET /api/v1/connect/privacy`, `POST` | S + `needs_device` + cap `privacy` | |
| `WS /api/v1/connect/audio`, `/mic`, `/camera`, `/speak`, `/input/ws`, `/app/mirror`, `/connect/mirror/view` | S + caps (`pc_audio`, `pc_mic`, `pc_cam`, `pc_speak`, `input_share`, `mirror`) + PC-side switch | re-checked on revoke |
| `POST /api/v1/connect/audio|mic|camera/settings`, `/input/start|stop|ready`, `/extended-display/*` | S + ACT (PC for settings/start) | |
| `POST /api/v1/live/session`, `/setup`, WS `/livekit/rtc*` | S + ACT, phone with grant or desktop | `live_relay._allowed` |
| `POST /api/v1/live/stt`, `/tts` | desktop session or agent token | |
| `POST /api/v1/models/*`, `/ai-hub/*` mutations | S + ACT (`models.*`; PC only for import, lab, brains, trust, deep, install) | |
| `POST /api/v1/memory/forget|folders|search`, `/preferences/*`, `/reminders/*`, `/watches/*/delete` | S (+ ACT) | |
| `POST /app/status`, `/app/identity`, `/app/google-key`, `/app/notifications`, `/app/calls`, `/wake/samples`, `/voice/*` | S + ACT | |
| `GET /app/events`, `/app/devices`, `/app/connect-info`, `/app/download`, `/push/*`, `/screen*`, `/live` | S (+ cap) | |
| `POST /hangup` | none | returns `{ok}`, changes nothing |
| `WS /api/v1/events` | helper_local + desktop session in first message | CLOSED on LAN/VPN |

All POST routes are in `permissions.ROUTES` (existing test enforces it). No route was found that skips the sign-in check.

## Remote access notes

* The server binds to 127.0.0.1 only; remote reach is Tailscale Serve, the LAN listener (off by default, TLS with a pinned
  self-signed certificate, Private Windows networks only, device key plus single-use signature per request, WebSockets
  re-checked each second), and the VPN listener (off by default, bound to one address, peer allow-list, Host check, the
  hub treated as untrusted, closed to pairing and sign-in).
* `helper_local` ("this PC") is true only for a loopback client with no forwarded or Tailscale headers; both extra listeners
  mark the scope themselves and never forward through loopback, so a LAN or VPN peer is never "this PC" (tested by the
  existing `test_connect_lan*` and `test_connect_vpn*`).
* Signatures cover method, path and query, time and a nonce, single use for 2 minutes, in memory (a restart clears the
  nonce set, but the 120 s window bounds a replay across a restart).
* Not covered: Tailscale ACLs or the shared hub's own configuration (outside this repository).

## Tests

`tests/test_security_review_phase6.py` (first round) and `tests/test_body_authorization.py` (body authorization, unpaired
device key, non-object bodies). Full-suite results are in the commit message and the hand-off report.

### Added in the second round (checks beyond the tests)

* Real senders read for the 415 change: the desktop client (`desktop/src/api.ts` sets `application/json` whenever there is a body;
  octet-stream only for audio), the call page and Live page (`voice_call.html`, `live.js`: JSON type on every JSON POST), the
  Android app (`Jarvis.kt` default `application/json`), `session_agent.py` (its own parser), the Live agent and
  `scripts/read_client_stats.py` (JSON type). Nothing found sending JSON under another type. A client that does will now get 415
  (the fix belongs in the client, not in the server).
* The camera and microphone settings handlers read a body only for a change; a plain GET while paused still works
  (`ReadingASettingWhilePaused`).
