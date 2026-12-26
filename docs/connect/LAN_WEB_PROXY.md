# PC screen over the home network: design and evidence (2026-12-05)

Status: investigation done, build not started. Branch `lan-web` (worktree `dev/jarvis-lan-web`).

## The problem
On the same Wi-Fi the phone's PC screen runs at 0.7-1.8 fps with lost acknowledgements ("video write timed out"), because the
PC-screen panel is a web page (`voice_call.html`) that Jarvis's WebView loads from the PC address (`MainActivity.openJarvis`
-> `$pc/app/login`), and the page opens its video WebSocket on that same origin. The PC address is the VPN host
(`.duckdns.org`, WireGuard hub) or the Tailscale name, so video always goes phone -> VPN hub -> PC.

## Evidence
- The server sees the phone as `transport: vpn` (`GET /api/v1/devices`).
- The PC's home-network listener works: `https://192.168.1.6:8766` answers `/api/v1/health` with 200 in 10 ms from the PC and
  401 for `/` without a device key (default-deny). Windows firewall allows the Python interpreter on Private; the Wi-Fi was
  set to Private at 12:35.
- From the phone (over ADB): it is on `192.168.1.3/24` (same subnet), and a TCP connect to `192.168.1.6:8766` succeeds in 53 ms
  against 189 ms to the VPN address `10.77.0.2:443`. ICMP ping is blocked both ways and proves nothing.
- Tailscale on the phone has been offline for a day (the owner moved to the VPN).
- `LanClient` (native Kotlin REST calls only) can use the pinned-certificate home route, but `LanClient.verified` is an
  in-memory flag set by `ConnectSync.probe` in the listener service; the window runs in another process, so its calls may
  not see it. The web page never uses `LanClient` at all.
- Server side already supports this: `LanGuard` accepts any non-CLOSED path, WebSocket upgrades included, from a paired device
  with `X-Jarvis-Device` and a fresh `X-Jarvis-Sig2` over the request and its body (per-request nonce; replays are refused: see the `connect_vpn refused
  replayed /app/events` audit lines). It refuses `Cookie`/`Authorization`/forwarded headers and the paths `/login`,
  `/local-login`, `/app/login`, `/app/register`, `/api/v1/session`, `/api/v1/events`, `/helper/`. So the page cannot
  simply be pointed at the home address: it lives on a cookie from `/app/login`.

## Design: a loopback proxy inside the app, for the PC screen only
`LanProxy` listens on `127.0.0.1:<random port>` in the window process. The WebView loads the PC-screen page through it when a
home route is verified, and goes back to the VPN address when it drops.
1. Upstream is fixed: the pinned home endpoint (`LanClient.pinnedFactory(fingerprint)`), nothing else.
2. Per request: parse the head (capped), drop client `Cookie`, `Authorization`, `X-Jarvis-*`, `Host`, forwarded and proxy
   headers; add `X-Jarvis-Device` and a fresh signature for (method, path) (`Jarvis.vpnSignature`'s signing); one request per
   connection (`Connection: close`) except WebSocket upgrades, which become a byte pipe after the 101. `Content-Length`
   bodies only (no chunked uploads).
3. Gate: the page builds its socket URLs from `location`, so a path prefix cannot carry a secret. Use a per-launch secret
   in an `HttpOnly; SameSite=Strict` cookie that the proxy sets on a one-time `/__start/<token>` request; every other request
   needs it. Check `Host` (`127.0.0.1:<port>`) and `Origin` exactly. Any other app on the phone can reach loopback, so
   without this the proxy would be a signing oracle for the device key.
4. WebView needs cleartext to `127.0.0.1` only (`networkSecurityConfig` domain-config; the manifest has
   `usesCleartextTraffic="false"` today). A new origin means fresh localStorage, cookies and permissions: scope it to the PC
   screen panel.
5. The page must boot without `/app/login` and `/api/v1/events` (both CLOSED on the home network): to be checked
   (needs the phone), together with `isSecureContext` / `VideoDecoder` on `http://127.0.0.1`.

## Before building (advisor's list, all open except the first)
- [x] Phone can reach the PC listener on the home network (53 ms TCP).
- [ ] Why native calls do not already use the home route (`transport` stays `vpn`): probe/verified per process.
- [ ] Time the Keystore signature per request.
- [ ] Spike: load the page through a throwaway proxy; check boot, cookies, WebCodecs, the video WebSocket.
- [ ] Independent review of the proxy before it is installed on the phone.

## Not in scope
Native decoding of the stream in Kotlin; changing the server's `LanGuard` rules; the lock-screen viewer on the phone (it
needs this path first, otherwise it is as slow as the rest).
