# Controlling the lock screen from the phone (like AnyDesk): design

Status: design only (2026-12-05). Nothing here is built. Viewing exists (commit aafeeaf and earlier); control does not.
Owner's decisions so far: view AND control, signed per device (asked 2026-12-05); a native control screen in the Android app
(asked 2026-12-05); the owner types the UAC admin PIN himself on the phone (his daily account is a standard user, so a UAC prompt
asks for an administrator account's PIN).

## Why "signed per device" has to be checked by the helper
The SYSTEM helper (`unlock_agent.py`) authenticates requests with an HMAC key that the owner's Windows account can read. So any
program running as that account can already ask it for a frame, and could ask it to click. Gates in the web server (setting,
grants, pause) only constrain the HTTP route, not the helper. Control hands out administrator-level actions (a click on a UAC
prompt's field, typing a PIN), so the helper itself must refuse input that a paired phone did not sign.

## Trust model
- **Trust list:** `C:\ProgramData\JarvisUnlock\phones.json`, writable only by SYSTEM and administrators (same ACL as the helper's
  folder). Each entry: device id, ECDSA P-256 public key (the one the phone pinned at pairing, `app_devices` `public_key`), a label,
  an enrolment time. The Jarvis account cannot add to it.
- **Enrolment:** an elevated step, `C:\ProgramData\JarvisUnlock	rust-phone.ps1` (an admin-only copy that `setup-unlock.ps1 -Update`
  installs; the script refuses to run from anywhere a normal account can edit), approved with UAC. It lists paired phones by name and
  model but never prints a fingerprint: the owner types the fingerprint the PHONE shows, the script finds the matching phone, names it
  and asks yes/no. It also refuses if ordinary users can write the folder or the list. Revocation: `trust-phone.ps1 -Remove`; the helper
  re-reads the list on every request. Removing a phone in Jarvis does not remove its enrolment: run `-Remove` too.
- **Signature:** the phone signs, with its Android Keystore key, the canonical text
  `jarvis-lock-control-v1 \n device_id \n nonce \n unix_time \n action \n canonical_json(payload)`.
  The helper checks: device is on the list, the signature verifies, time within 10 s, nonce never seen (kept 120 s), and the payload
  has only the allowed fields. The server relays the signed blob unchanged; it cannot alter it.
- **Why a native screen:** a web page served by the PC is a file the owner's account can change. If the page asked the app to sign,
  a tampered page could make the phone sign anything. In a native screen the tap that produces a signature is a touch on the
  app's own view, so the signature means "the owner touched here".

## What control can do (and not)
- Allowed actions: `click` (x, y as integers 0..1000 across the captured desktop), `key` (a short allow-list: Enter, Tab, Esc, Backspace, arrows),
  `text` (up to 64 printable characters, typed with the same helper code the PIN typer uses).
- Never: any action while the desktop in front is not the lock screen / a secure prompt (strict check, repeated immediately before
  each injected event, as in `shot`); keyboard shortcuts; text longer than the cap; more than 10 actions a second.
- Typed text waits as hex in the helper's `requests` folder until taken; the server refuses to type unless that folder is unreadable to
  ordinary users (`setup-unlock.ps1 -Update` makes it so). A signed tap that is captured can be replayed only inside its 10 s window.
- Typed text is never written to any log, audit line or file; the audit records only the kind of action and a count.
- The saved-PIN typer (`unlock`) stays separate and must refuse when a UAC credential prompt is in front (to be verified by a test
  on the real prompt, not assumed). The owner types the admin PIN himself.
- Gating: new setting `secure_screen_control` (default off, turning it on needs this PC + a confirmation, separate from view) and a
  new device grant `screen.secure.control` (default off). Pause and emergency stop stop it at once. A control session ends after
  5 minutes without input.

## Speed
Today a frame costs a new SYSTEM child process on the secure desktop (0.6-0.9 s each, about 1 frame a second). Control that feels
like AnyDesk needs a long-running child on the secure desktop that keeps its desktop handle and streams frames (5 fps or more) and
executes verified input. That is a change of the helper's architecture (a named pipe between the SYSTEM helper and its child,
lifecycle when the desktop switches between Default, the lock screen and the UAC desktop) and gets its own review. Stage 1 proves the
signed-input path at 1 frame a second first.

## Stages (each ends with tests and an independent review before the next)
0. The owner views a real lock screen on the phone, on the home route and on the VPN route (not done: the switch was off).
1. Helper: trust list, signature verification, `input` action, tests with a fake Windows layer. Elevated update by the owner only
   after review.
2. Server: relay route, setting, grant, audit without content, pause handling. Desktop Settings card.
3. Android: a native `LockControlActivity` (frames via the signed home route, taps and the keyboard, signing with the Keystore key),
   enrolment UI text, fallback to the VPN route.
4. Persistent capture child for speed.
5. End-to-end test on the real lock screen and a real UAC prompt (the owner types his admin PIN), then install.

## Wake (separate feature, in progress)
A sleeping PC cannot serve anything, so waking is a native-app button that sends a magic packet on the home Wi-Fi. It works only on the
same Wi-Fi (not over the VPN or mobile data; AnyDesk has the same limit). Feasibility is being tested first with a free
wake-on-LAN app (`scripts/wake-probe.ps1`). If the probe passes: the phone learns the PC's MAC and the broadcast address while the PC is
awake, over the authenticated channel (never hard-coded; the repository is public), and after resume the lock screen is what appears.

## Independent review (2026-12-05) and what it changed
- **Typing is off** (`secure_screen.TEXT_ENABLED = False`) until text can be encrypted on the phone to a key only the SYSTEM helper holds.
  Reason: typed text waits as hex in `requests\`, which the owner's own account must be able to write and so can read; a program running
  as the owner could take a PIN. Taps (including the lock screen's own PIN pad) and Enter/Tab/Esc/Backspace/arrows work.
- Results no longer say how many characters were typed; one request waits at most 3 s for the one before it ("busy"); the folder check is an
  allowlist (SYSTEM, Administrators, owner, this account); the enrolment script logs inside the admin-only folder and refuses `..` account names.
- **Open, for the Android stage:** bind a frame or desktop sequence number into the signed click (a tap aimed at a stale frame could land on
  a newly appeared UAC "Yes"); bind a PC identifier (a phone enrolled on two PCs can be replayed on the other inside 10 s); persist the nonce
  store across helper restarts; have the helper re-check the owner and ACL of `phones.json` and its folder when it reads them.

## Typing a PIN (added 2026-12-19): encrypted to the helper's own key
Plain typed text stays refused (`TEXT_ENABLED = False`): it would wait readable in `requests\\`. Instead the phone sends action `etext`:
- The helper makes a P-256 key once (`enc.key`: private, SYSTEM and Administrators only, locked down before it holds anything and kept
  across `-Update`; `enc.pub`: public, readable). ECDH uses Windows CNG; HKDF-SHA256, an HMAC-SHA256 keystream and an HMAC tag use the
  standard library. The plaintext is padded to 256 bytes (no PIN length leaks); the tag binds device, nonce, time and the ephemeral key,
  and the phone's ECDSA signature covers the ephemeral key, ciphertext and tag. The helper decrypts only after the signature, time and
  nonce checks, as SYSTEM, then types it with the existing code. The text is never logged.
- The phone must trust the right key: this server runs as the owner, so a key relayed through it could be swapped by the same program the
  encryption defends against. The phone therefore PINS the key after the owner compared its fingerprint with the one the ELEVATED window
  prints (`trust-phone.ps1` while enrolling, or Settings > Lock screen > Show typing key). A changed key is never used silently.
- Evidence: unit tests with real P-256 maths (CNG against the `cryptography` library, and Kotlin against Python on one fixed vector).
  Not yet: a PIN typed on a real UAC prompt on the owner's PC.

### After the independent review (2026-12-19)
Fixed: the key lives in `private\\` (made, locked to SYSTEM and Administrators while still empty, re-locked on every start), so it is never
created under the folder's Users-can-read ACL; the helper refuses plaintext `text` from the wire (`PLAIN_TEXT = False`); an encrypted text is good
for 10 s; a missing key and an unreadable text are different answers; the phone's PIN field is ALWAYS encrypted (the PC's frame header, which a
program on the PC controls, cannot make a PIN travel as plain text); the phone trusts a key only after the owner TYPED its whole fingerprint.
Known limits, stated plainly: (1) the owner cannot prove the window that prints the fingerprint is the elevated one (a look-alike window
is conceivable); showing it on the secure desktop from the helper itself would be stronger. (2) The signed PIN is not bound to a particular
prompt: a relay could hold it for up to 10 s and deliver it to a prompt it started itself (a frame number or prompt hash in the signed message
would close this). (3) The helper key is static and stored as plain JSON behind the ACL (no DPAPI wrapping, no forward secrecy), so a leaked
`enc.key` decrypts PINs captured earlier from the relay. (4) The pin is one per phone, not per PC.

### After the second review (2026-12-19)
Fixed: `setup-unlock.ps1` now takes over an already existing helper folder (owner Administrators, every other explicit entry dropped) before it
sets the folder's permissions, so a program that created `C:\ProgramData\JarvisUnlock` first cannot keep write access; the helper re-owns and
resets `private\` on every start, refuses it if it is a link, and decrypts only after the folder was verified private (`KEY_READY`); a key file
left by the first build (in the folder Users can read) is deleted at start, and any PIN sent with that build should be treated as exposed; the
phone no longer shows the key's fingerprint while it is untrusted (the owner types what the PC window prints, so it cannot be copied from the
phone); the plain Type box is always masked and labelled "not for PINs"; the unused plaintext signer was removed; the window is 10 s.
Still open: the limits above, plus `_control_seen` is in memory (a helper restart inside the window allows one replay, which needs SYSTEM-side
action), and the new overlay layout was not seen on a device.

