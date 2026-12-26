# Jarvis Connect: security review

Status: Phase 0 review of the existing system plus the threat model for Connect, as of 2026-11-27. This is updated at every milestone. It builds on `docs/v2/SECURITY_AUDIT.md`, where findings H1–H6, M1–M20 and L1–L12 were fixed or tracked in v2.

## Assets

The PC's screen and input; files on the PC and phone; clipboard; notifications (including OTPs and banking alerts); calls, SMS and contacts; camera and microphone; the Windows session; device keys and session tokens; the owner's AI conversation and memory.

## Existing controls Connect reuses (verified in code)

| Control | Where |
|---|---|
| One `authorize()` per direct action. Every POST route is classified, and a test proves each action route reaches the check. | `jarvis_core/permissions.py`, `tests/test_permissions.py` |
| Emergency stop: pause flag, tray, global hotkey, `/stop`. The live view closes on pause or lock; input is refused while paused. | `assistant.emergency_stop`, `jarvis_server/screen.py`, `desktop/src-tauri` |
| Device keys: stored hashed, 180-day expiry, revocation ends that device's web sessions. Android stores the key in the Keystore. | `app_devices.py`, `web.authorized` |
| Desktop bearer sessions: this PC only, refused from Tailscale or forwarded requests. | `web.bearer`, `api_v1.session` |
| Audit log with redaction. | `state.audit`, `state.redact` |
| Untrusted-content gating for outbound tools, and the cloud consent guard. | `taint.py`, `models.ensure_cloud_allowed` |

## Debt to resolve before high-risk Connect features

1. **The personal unlock feature stores a Windows PIN** (`unlock_agent.py`, DPAPI, admin-only folder). The Connect brief forbids storing Windows credentials for connectivity features.
   - **Decision:** Connect never uses it.
   - Privacy Mode and remote sessions require the PC to be signed in already, or lock it; they never unlock it.
   - The unlock feature stays a separate personal-use opt-in, off by default for any distributed build. Settings > Security already shows when sign-in at power-on is on.
2. **No per-device permissions.** Every paired device has the same rights. Connect adds a capability grant per device (screen view, input, privacy, files read/write, clipboard, notifications, calls, audio, camera, microphone, automation). It is checked in `authorize()` along with the existing rules, and is least privilege by default.
3. **Hard-coded limits** (`MAX_DEVICES = 5`, one device type) become configurable.
4. **Transport:** today there's Tailscale (WireGuard-encrypted) or localhost only. A LAN listener must not weaken this (see below).

## Threat model for the new surfaces

| Threat | Mitigation (planned; each milestone records its tests) |
|---|---|
| Someone on the same Wi-Fi reaches the LAN listener | Off by default. TLS with a per-install key, plus device-bound authentication on every request and stream; nothing works without pairing. Rate limiting and audit on failures. Never bound to a public interface. |
| Pairing is hijacked (replay, man-in-the-middle) | QR or a short code shown on the PC. Short-lived single-use pairing tokens. The device's public key is pinned at pairing. Requests carry timestamp plus nonce (replay window). Standard primitives only (ECDSA P-256 from the Android Keystore, verified with `cryptography`; TLS). |
| A stolen device key | Per-device revocation takes effect immediately, closing that device's streams and sessions. Keys expire. Capability grants limit what a key can do. |
| Remote control while the owner is at the PC | A visible local indicator while a remote session is active. Local emergency exit: hotkey and tray. Sessions are audited. Never a hidden session. |
| Privacy Mode fails open (screen visible) or fails closed (owner locked out) | Physical displays are detached through documented display-configuration APIs, not a black overlay. A watchdog restores the topology and locks Windows when the session ends, the connection is lost, or the app crashes. Win+P and signing in at the PC always bring the screens back (there is no separate Privacy Mode hotkey; Ctrl+Alt+Shift+J is the emergency stop). Configurations that can't be guaranteed are reported as unsupported. |
| Path traversal or symlink escape in the file manager | Only explicitly shared folders. Resolved-path containment checks, the existing junction and reparse-point rules, protected folders refused, overwrite needs confirmation. |
| Clipboard or notification leaks (OTPs, passwords) | Off by default and per-device. Sensitive patterns (OTPs, banking) redacted or held back. Password-manager sources excluded where detectable. Short retention. Never sent to cloud AI without consent. |
| Input forwarded into secure contexts | Input isn't forwarded to the secure desktop or password fields where these can be detected. A local stop shortcut. |
| A large transfer starving the control channel | Separate channels and backpressure. Control messages go first. |
| The AI agent misusing Connect tools | Every Connect tool is a `ToolDef` with a risk tier and checks the device's capability. Consequential actions ask first. Untrusted content can't trigger outbound transfers (taint). |

## Rules carried over from the brief (non-negotiable)

- No bypassing Windows authentication, UAC or the secure desktop.
- No unsigned drivers, and no driver installed without the owner's explicit approval.
- No bypassing Android scoped storage, clipboard limits, MediaProjection consent, `FLAG_SECURE`, telephony restrictions or DRM.
- No cameras or microphones switched on silently.
- No proprietary cryptography.
- Unfinished features are reported as unfinished.

## C1 review (2026-11-27): device registry and per-device grants

- **What changed:** every paired device has its own grants, from 14 capabilities. `permissions.authorize` checks the calling device's grant for each direct action (`Rule.capability`). Read routes go through `web.needs(capability, handler)` in the route table. A test lists every GET and WebSocket route and fails if one is neither gated nor on a short, commented list of deliberately open routes.
- **Phone web-view sessions:** a cookie session opened with a device key (`/app/login`) is now treated as that phone, so the app's own web pages get the same grant checks as its background service. Before C1, they were treated as a generic web page.
- **Never gated:** emergency stop, pause and revoking a device. Gating them would let a narrow grant block someone from cutting a device off. While Jarvis is paused, grants can only be taken away.
- **Owner-only changes:** only Jarvis Desktop on this PC can change a device's name, type, trust or grants (`connect.device`, this PC only). A phone can't grant itself anything; tested.
- **Compatibility:** devices paired before C1 (no `grants` in their entry) get `LEGACY_GRANTS`, exactly what the phone app could already do. Since 2026-12-24 a new pairing starts with `assistant` only (`DEFAULT_GRANTS`). New Connect capabilities (files, clipboard, notifications, calls, audio, camera, microphone, privacy) start off.
- **Not yet built:** the switches for unbuilt features grant permission only. Those features don't exist yet, so turning a switch on enables nothing.
- **Status reports:** `/app/status` accepts only validated fields (battery 0-100, charging as a boolean, model, OS, app version and network, each capped at 60 characters). It needs no grant because it only describes the device. Nothing personal is sent: no location, contacts or app list.
- **Fixed:** before C1, a paired phone could read the `api_v1` overview routes: memory, preferences, tasks, dev-process output and the security overview. These now need the `assistant` grant, or `agents` for dev-process output.

## C2 review (2026-11-27): pairing, device keys, local-network listener

- **Pairing:** a code or QR secret from Jarvis Desktop only (this PC, not while paused), one at a time, 5 minutes, single use. 5 wrong tries burn it; 20 failures in 10 minutes stop all redeeming. The 6-digit code can't be brute-forced: at most 5 guesses in a million per code. Only hashes are kept, in memory. The device limit applies.
- **Device keys:** P-256 key pairs from the Android Keystore; the PC pins the public key at pairing. A device paired the old way can offer a key, but it is pinned only when the owner accepts it at the PC, after comparing the fingerprint the phone shows. A pinned key is never swapped; the device must be removed and paired again.
- **Signed requests:** ECDSA-SHA256 over method, path and query, time and nonce, with a 120-second window. Nonces work once, and the nonce cache is bounded. Each request is verified once, with the result cached on the request. Signatures are required on the local network and not over Tailscale, where Tailscale already authenticates the connection. That keeps the Anthropic SDK relay, which sends a fixed header, working. The body isn't signed; TLS protects it in transit. **Superseded (2026-12-24): see Request signatures below.**
- **Local-network listener:** off by default, and only the owner at the PC can turn it on (while paused, only off). It answers only on interfaces Windows marks Private. On a Public network (a café or hotel), strangers also have private addresses, so the listener refuses everything there. It accepts only private client addresses. It never accepts the desktop bearer, cookies, forwarded or Tailscale headers, or the sign-in pages. Everything else needs a paired device with a pinned key and a fresh signature; legacy devices without a key stay on Tailscale. A test walks every route without a device key and fails if anything but pairing and health answers; it is mutation-checked.
- **Request signatures (v2, 2026-12-24):** `X-Jarvis-Sig2: <seconds>.<nonce>.<SHA-256 of the body>.<signature>`, ECDSA-SHA256 over `jarvis-connect-v2`, time, nonce, method, path and query, and the body hash, one per line. The home-network and VPN listeners check the signature first, then read the whole body (at most 16 MB; an upload piece is 8 MB) and compare its hash before any route runs. A WebSocket request signs an empty body.
  - **Older signature (v1, `X-Jarvis-Sig`):** accepted for one release, only from a device paired before v2, and only until that device has sent its first v2 signature (`"sig": 2` in `app-devices.json`). Each use is in the audit log as `connect_identity / old_signature`, at most once an hour per device. A request with a v2 header is judged by that header alone, so removing or damaging it gains nothing once a device has used v2. Until then, someone who can already read and change the encrypted connection could drop the v2 header.
  - **The phone app sends both**, with one nonce, so it also works with a PC that was not updated. An app that was not updated can't use the home network with a PC it pairs with after the PC's update; it says to update the app.
  - **To remove in the next release:** `HEADER`, `message`, `verify` and the v1 branch of `check_request` in `connect_identity.py`; `signs_v2` and `"sig"` in `app_devices.py`; `X-Jarvis-Sig` in `DeviceIdentity.kt`; the v1 tests.
- **TLS:** a self-signed P-256 certificate per install, stored as a file in `%LOCALAPPDATA%\OpenJarvisLocal\connect` like the push key. The phone gets its SHA-256 over its authenticated connection (`/app/connect-info`, with the device key, over Tailscale) and pins it, so no certificate authority is trusted and nothing in a QR code or a discovery answer can change it. **Superseded in part (2026-12-07, pairing at any address):** a v=2 pairing or address QR code, scanned from the owner's own screen and confirmed in a dialog, now supplies the fingerprint for pairing at the address it names, and the phone pins it there; a discovery answer still changes nothing. See `docs/security/PAIRING_ANY_ADDRESS.md`. Risk accepted: another process of the same Windows user can read the key file (as with the push and session files).
- **Discovery:** mDNS advertises only an install id and a fingerprint prefix; no PC or user name. The phone treats a discovered address as a hint, and the pinned certificate decides.
- **Firewall:** Windows rules that allow Python inbound on Private and Public networks already existed before Connect. They are the owner's and were not changed. The Private-network rule above is what keeps the listener closed on Public networks.
- **Android client (part 3):** any app or web page can open the deep link, so it is parsed strictly, always confirmed by the owner, warns before re-pairing, carries no address and is redeemed only at the app's own server (`Jarvis.base`). Home-network details come only from `/app/connect-info`, and are stored only once the key is pinned. Calls use the home network only after a signed probe on Wi-Fi succeeded (no connection timeouts in the call path). A guard refusal is marked (`X-Jarvis-Lan-Refused`), so the phone knows nothing ran and uses Tailscale. Other failures fall back only when nothing was sent or for GET, so a POST never runs twice. A declined key is not offered again. Hardware verification is pending.
- **Review fixes (2026-11-27, before deploy):**
  - The guard itself verifies the device key and the signature: a junk or unsigned key no longer reaches even the page shell. The route walk runs with no key, a junk key, an unsigned valid key and a bad signature, and is mutation-checked.
  - The Windows network-category lookup runs in a background thread; the guard only reads its cache.
  - Pairing over Tailscale respects the allowed Tailscale login.
  - The combined startup (`serve_with_lan`) is tested with the listener off and on.
- **Release debt (C17):** the Android build still has the owner's Tailscale address compiled in (`JARVIS_URL` in `build.gradle.kts`). That predates Connect and must become a first-run setting before the app is distributed.

## C3 review (2026-11-28): remote desktop video

- **Same rules as the existing live view:** sign-in, the device's `screen.view` grant (checked again every 2 seconds, so removing the device or the grant ends a running stream), pause and PC lock end it, no time limit (owner decision 2026-12-20), audited. A test removes the grant mid-stream.
- **Isolation:** capture and encoding run in a child process per viewer. A crash in native code (FFmpeg, the GPU driver) ends that stream, never the voice server; a hang is ended by an 8-second watchdog per frame, which kills the worker and frees its place (tested with a stalling worker). At most 2 viewers at once. On a forced stop the whole process tree is killed (the venv launcher plus its interpreter).
- **No bypass:** Desktop Duplication can't see the secure desktop (UAC, sign-in), and nothing tries to. The stream reopens with backoff, then falls back to GDI, which also sees nothing there. The other Windows account's screen still comes only through its own signed helper, so the video route hands that case to the tile stream.
- **Input:** unchanged (`screen.input` grant, screen lock). A monitor index is checked on the server before mapping.
- **Not done:** behaviour across lock/unlock, a UAC prompt, a resolution change and display sleep is untested on hardware, because forcing these would disrupt the owner's session.

## C4 review (2026-11-28): Privacy Mode

- **Real privacy, not an overlay:** the physical displays are detached (`SetDisplayConfig` with only the signed virtual monitor's path), so they get no picture. Verified by the owner's eyes. The change is never saved to Windows' display database, so a reboot or a restore brings the owner's layout back.
- **Never claimed when it isn't true:** "unsupported" without the virtual monitor. Every apply is checked with `QueryDisplayConfig`; if a physical screen is still active, it is undone and an error returned.
- **Ending it locks Windows:** turning it off, the viewer leaving (30 s), the Jarvis server dying, a restart while private (journal), or a physical screen coming back by any other way. Win+P, a plugged-in monitor or Windows reverting after sleep all lead to an immediate lock. So whoever is at the PC never sees the owner's session; they see the sign-in screen.
- **Local emergency control kept:** Win+P and the owner's own Windows sign-in work at all times. Jarvis never blocks local input, never stores or uses the Windows password for this, and never bypasses the lock screen.
- **Permission:** the device's `privacy` grant (off by default), turning on confirmed on the screen, and while paused only off. Every change is audited with its reason.
- **Driver:** the Virtual Display Driver, display part only (the bundled kernel audio driver was not installed). Installed at the owner's explicit request and approved by them through UAC. Authenticode-signed by SignPath Foundation; not Microsoft attestation-signed, so a distributed product needs that (C17).
- **Residual risks:**
  - Someone at the PC can end Privacy Mode with Win+P. That is intended (emergency control), and it locks the PC.
  - The PC's keyboard and mouse still work while its screen is dark. Someone at the PC could type or click blind into the owner's session; Jarvis does not block local input (that would take away local emergency control).
  - The live view has no time limit. When it ends (viewer left, pause, lock), Privacy Mode ends 30 seconds later and locks the PC, unless the owner starts watching again.
  - The virtual monitor now duplicates the laptop panel all the time. Measured: the panel still runs at 165 Hz (the virtual monitor at 60 Hz), and there is no hidden desktop area. The live view was re-checked in this layout: NVENC with DXGI, 84 frames.

## C5 review (2026-11-28): shared folders and transfers (server)

- **Only what the owner shares at the PC.** A share can't be, sit inside, or contain Jarvis's own data. Sharing the user profile would otherwise expose the local sign-in token, session store and TLS key, turning a read permission into control of the PC. Windows and program folders can't be shared either. Every path is checked on every access.
- **Short names fixed.** The checks first compared paths as spelled, so an 8.3 short name (`ALEX_~1`, `PROTEC~1`) could have sidestepped them. All comparisons now use the canonical long path. Found while testing, fixed before release, and mutation-checked.
- **A PIN browser session gets no device abilities.** Grants belong to paired devices, so a browser signed in with the PIN over Tailscale (no device) is refused for files and Privacy Mode; it was not refused for Privacy Mode before this. Tested.
- **No file renders in the app's window:** downloads are attachments with `nosniff`, text previews are JSON, and image previews are re-encoded JPEG.
- **"At once" holds for transfers:** downloads re-check pause and the grant every 2 seconds (and at the first piece). Uploads are bound to their device and checked on every chunk.
- **Uploads can't fill the disk:** declared size, free space, at most 3 unfinished per device (a retry resumes, and failures cancel), chunks of at most 8 MB. The size is always checked; the SHA-256 is checked when the client sends one (the Android share sheet does; the page doesn't).
- **No program files:** executable and script extensions are refused, and nothing is written in dot-folders (`.git`) or as dot-files. That is an extension list, not a guarantee: a writable share over a folder full of configuration could still receive, say, a `settings.json`. Share writable folders for documents and photos.
- **Deletes are reversible:** Recycle Bin only, on fixed drives, confirmed on the screen.

## C6 review (2026-11-28): phone notifications on the PC

- **Two consents:** the phone's own switch (default off; the data leaves the phone) and the device's "notifications" grant at the PC, plus Android's notification-access permission, which only the owner can grant.
- **Least data:** only title and text are sent. One-time codes are hidden on the phone and again on the PC. This is **best effort** (pattern-based), and the same cases are tested on both sides. Password managers and authenticators are never forwarded. A notification its app marks secret is sent as "hidden", with no content.
- **Memory only:** nothing about a notification is written to disk or the audit log, and nothing reaches the live status (`/live` serves phones and PIN sessions), the assistant or any cloud model. A test checks that audit lines never carry a title or text.
- **Only this PC reads them:** not a paired tablet, and not a PIN browser session.
- **Toasts:** off by default, because a Windows toast can remain in the notification centre after Jarvis forgets the notification. Never shown while the PC is locked.
- **Limits:** 60 per minute, 20 per request, field lengths capped, 200 stored per device, a day at most.

## C7 review (2026-11-28): clipboard

- **Per device, and mostly on request:** the device's "clipboard" grant. The PC sends its copies by itself only to devices the owner switches on at the PC: the latest copy only, at most a minute old, only while the device is online, and the grant is re-checked at delivery.
- **What never leaves the PC:**
  - copies a password manager marks private (the standard Windows clipboard formats for that);
  - copied files;
  - very long text;
  - text that looks like a password, a one-time code or a card number, or a sign-in or reset link. This filter is **best effort**.

  Nothing is shared while the PC is locked, Jarvis is paused, or the other Windows account is on screen.
- **Memory only:** phone text goes on the PC's clipboard marked "not for clipboard history or cloud clipboard", so Windows doesn't keep it. Jarvis ignores its own writes by sequence number (no echo). The history is in memory only, nothing goes to the audit log, and only this PC sees it.
- **The page never carries clipboard content:** on the phone, the buttons ask the app, which reads and sends natively and returns only a status. Copies from the PC are marked sensitive, so Android hides their preview.
- **Tests never touch the owner's clipboard:** they use a fake.

## C8 review (2026-11-28): phone screen on the PC

- **Consent on the phone, every time:** Android's screen-capture consent is asked for each session and its token works once. Android shows a status-bar chip while sharing, and capture stops when the phone locks. Mirroring only starts from the phone; the PC can't start it.
- **Only Jarvis Desktop on this PC watches** (desktop session). Nothing is stored; the server only relays.
- **Control is opt-in on both sides:** the PC's "Let the PC control this phone" grant and the phone's own switch (default off). Never while Jarvis is paused or the phone is locked. When the person shares a single app instead of the whole screen, control is off, because positions wouldn't match.
- **What is shown:** everything on the phone's screen, including notification contents that C6 would redact. Windows an app marks secure (banking, password fields) arrive black, and nothing works around that.
- **Deferred:** the ADB-based mirroring path, because it would bypass the per-session consent.
- **Residual risk:** the PC's taps still land on a secure window that shows black, so the person at the PC is tapping blind.

## C9 review (2026-11-28): continuity

- **A phone steering the PC is narrow:** "Open on PC" accepts only http/https links, rebuilt from their parts, with no credentials or control characters. It never opens this PC's own names, the tailnet (Jarvis's own address), loopback or link-local addresses (including the forms browsers also read as loopback: `2130706433`, `127.1`, `0x7f.0.0.1`, `[::ffff:127.0.0.1]`; fixed 2026-11-28 after review), because a signed-in Jarvis page may be open in that browser. Names are looked up before opening (2026-11-28): one that resolves to this PC, link-local or the tailnet (such as `localtest.me`) is refused. Limit: the browser looks the name up again, so a name whose DNS answers differently the second time (DNS rebinding) can still get through; the device grant and the rate limit are the remaining guard. Private LAN addresses are allowed (the home router). Links open through `os.startfile`, never a shell; the limit is 10 a minute; the audit records the host only. Media keys are a fixed set.
- **Both phone-to-PC actions drive the PC,** so safe mode refuses them, as it does screen input. Privacy Mode, the clipboard and file transfers don't drive apps, so they stay allowed in safe mode.
- **The PC acting on the phone needs the phone's consent:** ringing and music control need the owner's switch on the phone (default off). Links, text and files from the PC only raise a notification; nothing opens by itself.
- **Commands don't outlive their moment:** each has an expiry (a ring lasts 60 s), and the device's grant is re-checked at delivery.
- **Files to the phone:** C5's path rules apply, so Jarvis's own files (like the local sign-in token) can't be sent. The one-time address is bound to one device for 10 minutes, so Android's download manager never stores the device key. Pause and a removed grant stop the transfer.

## C10 review (2026-11-28): calls and replies from the PC

- **Only digits are dialled.** Strings with `*` or `#` are phone codes: `**21*…#` would forward the owner's calls, and with them SMS verification codes, to someone else. Numbers are checked on the PC and again on the phone. As a further safety net, Android shows a call-forwarding code in the dialer for confirmation when the app isn't the dialer. Dialling is confirmed at the PC, and the phone shows a notification.
- **Consent on both sides:** the PC grant and the phone's own switch (default off), plus Android's runtime permissions, which only the app's window can ask for. Only Jarvis Desktop on this PC sends these commands; there is no assistant tool for them.
- **No acting on stale state:** answer and decline are accepted only while that phone last reported ringing, which expires after 90 s. Commands expire, and the grant is re-checked at delivery.
- **No reply to the wrong person:** a reply names the notification and the title Desktop showed. The phone refuses if its notification for that key now has a different title. Only free-text reply actions are used, and hidden notifications have none.
- **Private by default:** the phone reports the call state without the number or a name. Numbers and reply text never reach the audit.
- **Not done:** call audio on the PC (C13), and sending new SMS.

## C15 review (2026-12-22): the assistant sends a PC file

- **Stricter than Desktop's own "Send to":** there the owner picks the file; here a model does. So the file must be in an approved folder and pass the private-place fence that phones get in shared folders. That fence is not complete: a secret in an ordinary folder is stopped only by the owner's answer.
- **Asked every time**, with the full path, size and phone. No standing approval covers it (`connect_send` was given for links and text). Voice, unattended jobs and MCP clients can't approve it.
- **After untrusted content** there is no exemption for typed words, unlike text and links.
- **The download address never reaches the model.** It is made only after approval; its known limits (10 minutes, not one-use) are unchanged.
