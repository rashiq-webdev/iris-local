# Network routes between the phone and the PC

Status 2026-12-06. Honest summary first: **only the network layer was measured** (WireGuard ping, 3 samples, from an earlier session).
Frames per second, decode time, audio loss and recovery **per route were not measured on the phone**: wireless ADB was refused (the
port changes each time wireless debugging is toggled) and the phone showed offline on Tailscale. The tooling to measure them in
about five minutes is built and tested; the steps are below.

## The routes

| Route | Address seen by the PC | How the server labels it |
|---|---|---|
| Direct Wi-Fi (same router) | 192.168.x.x | `lan` |
| Tailscale (direct or via DERP relay) | 100.64.0.0/10 (the phone is 100.64.0.10) | `tailscale` |
| Owner's WireGuard | 10.77.0.0/16 (PC 10.77.0.2, phone 10.77.0.3) | `wireguard` |
| Other private network | 172.16/12, other 10/8 | `private` |
| Anything else / unknown | | `other` / `unknown` |

Tailscale's own status says whether a connection is direct or relayed (`tailscale status`, the line after the peer shows
`direct` or `relay "xxx"`); the server cannot tell, so label the run by hand.

Rules kept: no mandatory cloud relay (all routes are the owner's own networks), every route goes through the same signed-in,
per-device-permission WebSocket, and the fastest route is chosen by the owner, not silently by the app.

## Measured so far

| What | Result | Source |
|---|---|---|
| WireGuard PC -> phone ping | 0% loss, 68-187 ms, average 110 ms (3 samples only, not a distribution) | earlier session |
| Tailscale phone | offline, last seen 2 days before this run | `tailscale status` |
| Direct Wi-Fi, Tailscale direct/relay: fps, audio loss, recovery | **not measured** | needs the phone, see below |

## How to measure a route (about five minutes each)

1. On the PC: `python scripts/measure_routes.py --phone-wireguard 10.77.0.3 --phone-tailscale 100.64.0.10 --phone-lan <phone Wi-Fi IP>`
   gives loss and round trip of the bare network for each address that answers.
2. On the phone, open the live view page with the measurement switch on: add `?stats=1` to the page address (for input latency add
   `&probe=1`). The page then sends numbers only (fps it really drew, decode time, queue, resolution, kbit/s, round trip, frames
   lost) to the PC once a second over its already signed-in video socket. The server labels each report with the route.
3. For input latency, also run `python scripts/latency_probe_window.py` on the PC: the probe moves the pointer a few pixels every
   1.5 s (moves only: no clicks, no keys) and times how long until the decoded picture shows the flip.
4. Let each route run 2 minutes at the profile you care about, then `python scripts/read_client_stats.py --json route.json`.
   It prints one summary per route/engine/profile.
5. Repeat on each route (switch the phone between Wi-Fi, mobile data + Tailscale, WireGuard). Recovery: turn the phone's Wi-Fi off
   for 10 seconds mid-run and see whether `live_reports` resumes.

## Security notes on the tooling

- Reports are accepted only on a video socket opened with `stats=1`, only after the normal sign-in and `screen.view` permission.
- Numbers only (allow-list of 14 fields plus a short probe list, clamped), at most 2 KB, one a second, 300 kept in memory, never written to disk.
- `GET /api/v1/diag/client-stats` answers only Jarvis on this PC (the phone cannot read it back) and is in the route-inventory test.
- The probe uses pointer moves only, and requires the phone to already hold `screen.input`; it cannot click or type.
