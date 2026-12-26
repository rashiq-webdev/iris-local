# Pairing the phone at any address

Status: implemented on branch `feat/pair-any-address` (2026-12-07). Not installed, not merged. Man-in-the-middle claims below are
backed by simulations in code (named tests), **not** by an attack on a real network or phone.

## What changed

Before, the phone could pair only at an https address whose certificate the Android system store accepts, in practice the
Tailscale `.ts.net` name. The home Wi-Fi listener (`connect_lan`, port 8766, self-signed) was reachable only after pairing,
because the phone learned its certificate fingerprint from `/app/connect-info`, which needs a paired device.

Now the phone can pair at any address the PC lists as **Pair here: yes**:

| Address | Trust mode | How the phone knows it is the PC |
|---|---|---|
| Tailscale name, a custom name with a real certificate | `ca` | The system certificate store and the host name, exactly as before. Unchanged. |
| Home Wi-Fi `192.168.x.y:8766`, a custom address that answers with this PC's own certificate | `pinned` | The certificate fingerprint, learned out of band (QR) or by the owner comparing a check code. |
| VPN in-tunnel name, bare tunnel IP, DuckDNS front door | not pairable | Pairing stays closed (see decisions). The phone learns the tunnel name after pairing. |

## Design and why

No PAKE library exists in the repo or the Android build (`cryptography` has none; Android exposes none; adding SRP/SPAKE2 means a
new dependency and I will not hand-roll one). So the design is the one the task allowed as a fallback, with the weak part made
explicit:

1. **Out-of-band anchor for the certificate (the part that actually stops a man in the middle).**
   - Scanning a QR code from the PC: the code carries the listener's SHA-256 fingerprint and addresses
     (`jarvis-connect://pair?v=2&s=<secret>&pc=<name>&fp=<sha256>&a=<host:port>`). The owner's own screen is the second channel. The
     phone pins that certificate; nothing else is ever trusted at that address. The per-address QR codes in Phone addresses carry the
     address and fingerprint but **no secret** (the 6-digit code is typed afterwards).
   - Typing the address and the 6-digit code: the phone first *looks* at the certificate without trusting it (the handshake is aborted
     the moment the certificate arrives, so no request, code or key is sent), shows a check code (first 80 bits of the fingerprint,
     five groups of four) and asks the owner to compare it with the one the PC shows next to the pairing code. Only after "They match" does
     it connect again, pinned to exactly that certificate. 80 bits because mDNS already broadcasts 64 bits of the fingerprint, so a
     shorter code could be ground.
2. **A PIN-bound proof instead of the code (defence in depth, not the main defence).** On the home listener the PC refuses the bare
   code or secret (`400`, not counted against the pairing). The phone asks `POST /connect/pair/begin` for a one-time nonce (60 s,
   only while a pairing is open, at most 40 waiting, nothing derived from the code is returned), then sends
   `HMAC-SHA256(key = SHA-256(code or secret), "iris-pair-v2" \n kind \n listener-cert-fingerprint \n nonce \n SHA-256(phone public key))`.
   The PC computes it with *its own* certificate fingerprint, so a relay that shows the phone a different certificate produces a proof
   that fails. A wrong proof counts against the same 5-try and global 20-per-10-minutes limits as a wrong code. Only hashes of the code
   are kept, as before, and the HMAC key is that stored hash.
3. **Pin after pairing.** The phone stores the certificate fingerprint per `host:port` in `connect.json` (shared by the window and
   the service). Every request made through `Jarvis.send` / `Jarvis.call` (the app's own HTTP, pairing, connect-info, status, events,
   uploads) pins it, never consults the system store for that address and never falls back; a different certificate fails closed with a
   clear `PinMismatch` message. Code that uses the system store (the OkHttp users Mirror, Input share and the phone-brain relay, the
   system DownloadManager, the web window) is **not** pinned: at a pinned address it is refused outright (`Jarvis.requireSystemTrust`,
   the window shows a message) rather than allowed to accept a CA-issued certificate. Addresses never change trust mode without pairing again.
4. **The PC tells the paired phone its addresses** (`/app/connect-info` gains `addresses` with mode and fingerprint). The phone keeps its
   pairing when the owner switches the app's PC address between addresses in that list (this generalises the old VPN-name rule), and pins
   the home certificate it was told about. Anything else is another PC and the pairing is dropped, now only after the owner confirms.

Not changed: codes are made at this PC only and never while paused (`connect.pair`), single use, 5-minute expiry, 5 tries, global
limit; the CA-valid path sends the code over system-validated TLS as before; the VPN listener refuses pairing (`CLOSED` and the
handler); after pairing every request is signed with the pinned device key (`connect_identity`).

## Threat model

| Threat | What happens | Held by | Residual |
|---|---|---|---|
| **MITM on the same Wi-Fi, QR path** | Cannot present a certificate with the scanned fingerprint (needs the PC's private key). | Pin from the QR (`PairingTlsTest`: a different certificate at a pinned address is refused before anything is sent). | The QR must come from the owner's own screen. A photo of the QR within 5 minutes gives the secret and fingerprint, as the old QR did. |
| **MITM, typed code, owner compares the check code** | The attacker's certificate has a different check code. | Human comparison of 80 bits. | Depends on the owner really comparing. |
| **MITM, typed code, owner taps "They match" without comparing** | A pure relay fails (proof is bound to the certificate the phone saw). **An active attacker who also drops the phone's request can recover the 6 digits offline from the captured proof and pair its own device.** | Nothing cryptographic. The attack needs an active MITM during the 5-minute window; wrong proofs are audited and counted; the new device shows in My devices, and the phone shows a failure. | **This is the real weakness of any 6-digit secret over an unauthenticated channel without a PAKE.** `test_residual_a_captured_proof_lets_an_attacker_guess_the_six_digits_offline` demonstrates it on purpose. Scan the QR code to avoid it. |
| **Rogue access point / evil twin** | Same as a MITM on the same network. | Same. | Same. |
| **Replay of a captured proof or request** | Nonce is single use and 60 s; the pairing is single use; the proof covers nonce, listener certificate and the phone's key. Later requests carry timestamped, nonce-checked signatures (unchanged). | `test_a_nonce_works_once`, `..._expires`, `test_a_captured_proof_replayed_after_the_genuine_pairing_is_useless`. | None known. |
| **Brute-forcing the PIN online** | 5 tries per pairing, 20 failures per 10 minutes globally, 5 minutes of life, nonce cap. | `connect_pairing` (unchanged limits, now also on the proof path). | A LAN neighbour can burn a pairing by failing 5 times (denial of service, already true before). |
| **Downgrade to an unpinned or unproofed form** | The home listener refuses the bare code; the proof is refused where the server does not own the certificate; an address with a pin never uses the system store; Tailscale and DuckDNS names never get the compare-the-code way (an untrusted certificate there is refused). | `test_a_bare_code_is_refused_at_the_home_address`, `test_a_proof_is_not_accepted_where_the_server_does_not_own_the_certificate`, `PcAddress.alwaysHasRealCertificate`. | An attacker who blocks the real certificate on the Tailscale name just makes pairing fail. |
| **Phone pairs with the wrong PC** | The confirm dialog shows PC name, addresses and check code; the secret is redeemable only by the PC that made it. | Owner confirmation; nothing is paired silently; a QR never replaces a pairing without saying so. | A QR printed by an attacker pairs the phone with the attacker's PC if the owner ignores the dialog. The PC name in the QR is attacker-chosen and not authenticated. |
| **SSRF-style address abuse** | Phone: addresses from a QR must be a private or CGNAT IPv4, or a host name, with a port; never loopback, link-local, metadata or public numbers; at most 4; duplicates and repeated fields refused. PC: custom addresses are owner-added at the PC; the list view probes nothing; Check sends one `GET /api/v1/health`, does not follow redirects, reads 2 KB. | `PairAnyAddressTest.addressesInALinkAreCheckedLikeTypedOnesAndMore`, `test_the_list_view_probes_nothing`. | A custom host name resolves wherever DNS says; the probe is read-only. |
| **Address typos** | `PcAddress.normalize` rejects malformed numbers, ports, paths; a typo to another real PC reaches a pinned or checked certificate and fails the compare or pin. | `PairAnyAddressTest.aHomeAddressWithAPortCanBeTyped`, `test_typed_lan_addresses_and_typos`. | A typo to a *different PC of the owner's* with the pairing open is stopped by the check code. |
| **A pairing or address link fired by another app or a web page** | Any app can open a `jarvis-connect://` link. It cannot pair silently: the dialog makes the owner compare the link's check code with the PC's own screen and only then tap "They match"; a link made by someone else carries another certificate, so the codes differ. A link without a fingerprint can only name a host name with a normal certificate, no secret. | `PairLink.parse` (strict, ambiguity refused), `confirmPairV2`. | Same as typed: an owner who taps "They match" without comparing can be pointed at an attacker's PC (or have the code typed to it). |
| **Leaking secrets** | Audit lines hold no code, secret, proof, nonce or hash. | `test_audit_never_holds_...`. | |

## Decisions the owner should make

1. **Tunnel pairing stays closed.** The VPN listener answers only signed requests from paired peers and closes pairing by design
   (smaller surface on the one address reachable from outside the home). A bare tunnel IP could pair only if `LanGuard` also accepted
   the WireGuard interface (it requires a Windows "Private" network), which would widen the listener that can reach `connect-info`
   style routes. Not done. If wanted: allow the tunnel's PC address in `LanGuard.refusal` for `OPEN` routes only.
2. **The local network connection is not turned on for you.** "Pair here: yes" appears for the home address only when you have turned it on
   in Privacy & network (it is off by default).
3. **Typed-code pairing at the home address requires comparing the check code.** If you would rather refuse it and allow QR only, remove the
   `CONFIRM_CERT` branch in `PairingFlow`.

## Known side effects (fail closed, not insecure)

With the home address as the app's PC address, the web window can show only the PC-screen tab through the signed pinned proxy; the OkHttp
users (Mirror, Input share, phone-brain relay) and the system DownloadManager use the system store and fail with a certificate error.
Switch the app's address to the Tailscale name in Settings (no new pairing needed after the PC has listed it) for those. A PC that
regenerates its home certificate (deleting the `connect` folder) makes the pinned phone fail closed; pair again.

## Rollout notes

- An older phone app cannot read the v=2 pairing QR code that the PC now shows while the local network connection is on (it rejects
  `v=2`); install the new app build first, or turn that connection off to get the v=1 QR code. The 6-digit code at Tailscale still works with the old app.
- The new Tamil strings in `values-ta/setup_strings.xml` are unreviewed (the file is already marked so). `PairingTlsTest` keeps two
  throwaway self-signed PKCS12 files in `android/app/src/test/resources` (password `test`, never used for anything real).

## Tests

`tests/test_connect_pairing_proof.py` (protocol, routes, simulated attackers, links, addresses), updated `test_connect_lan.py`,
`test_connect_pairing_edges.py`, `test_phone_addresses.py`; Android `PairAnyAddressTest` (shared proof vectors with the PC,
v=2 link, pins, address switching) and `PairingTlsTest` (real TLS on loopback with two self-signed certificates: certificate lookup
sends nothing, a different certificate at a pinned address is refused before the request is sent, no system-store fallback).
Nothing here has been run against a real phone or a real hostile network.

## Pairing again from a link (2026-12-24)

A phone that is already paired can now pair again from any pairing link, also one that carries only an address: the app says that this
replaces the pairing, then asks for the 6 digits. The old key and address stay until the PC at the new address accepted the pairing.
Before, such a link was refused ("Change the address in Settings while paired"), so a phone removed on the PC had no simple way back.
The certificate rules above are the same. The remaining risk is the one in the table: an owner who accepts a link made by someone else
and types the digits there.
