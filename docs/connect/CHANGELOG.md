# Jarvis Connect: changelog

## Unreleased (branch `jarvis-connect-v1`)

- 2026-11-27 **C0**:
  - Repository and product audit, baseline tests, parity matrix (O+ Connect researched with sources).
  - Target architecture, roadmap, security review, license and compatibility matrices, test plan.
- 2026-11-27 **C1**: device registry with per-device permission grants, enforced on every route; My devices in Jarvis Desktop; phones report battery, model and network.
- 2026-11-27 **C2 part 1**: pair a device with a one-time code or QR code from Jarvis Desktop; each device's own security key is pinned; My devices shows who is online and over which connection.
- 2026-11-27 **C2 part 2**: optional local-network connection (off by default; only on Private networks; encrypted with a pinned certificate; every request signed), discoverable on the home Wi-Fi without broadcasting names.
- 2026-11-27 **C2 part 3**: the Android app pairs with a QR code or 6-digit code, signs its requests with a Keystore key, uses the home-network connection when it can (pinned certificate) and falls back to Tailscale.
- 2026-11-28 **C3**: the live view streams the PC screen as H.264 video (NVENC on this PC) decoded on the phone with WebCodecs; a still screen costs almost nothing; pick a monitor and a profile (Sharp 60, Balanced, Fast, Data saver); the old picture stream stays as the fallback.
- 2026-11-28 **C4**: Privacy Mode: while you control the PC from the phone, the PC's own screen goes dark (detached, with only a signed virtual monitor on); turning it off, leaving the live view, or anyone bringing a screen back at the PC locks Windows. Unsupported without the virtual display driver.
- 2026-11-28 **C5 part 1**: shared folders on the server: browse, search, previews, resumable downloads and checked uploads, folders, renames and Recycle Bin deletes; only from a paired device with its permission or from this PC.
- 2026-11-28 **C5**: Files in Jarvis Desktop (share folders, transfer history), a PC files panel on the phone (browse, search, preview, download, resumable upload, rename, delete to the Recycle Bin) and "Send to Jarvis PC" in the phone's share sheet.
- 2026-11-28 **C6**: the phone's notifications in Jarvis Desktop (memory only, one-time codes hidden, password managers never, per-app mute, dismiss on the phone, optional Windows toasts); a switch in the phone app, off by default.
- 2026-11-28 **C7**: clipboard between the phone and the PC (text and links): send or get on request, or let the PC send its copies by itself (switched on per device); passwords, codes and private copies stay on the PC.
- 2026-11-28 phone session: C1-C6 checked on the realme; fixes for the permission-refused live view, the Privacy Mode ending race and download names.
- 2026-11-28 **C8**: the phone's screen in Jarvis Desktop (Mirror to PC in the phone app; Android asks each time); optional control from the PC (tap, swipe, Back/Home/Recents) when both the phone and the PC allow it.
- 2026-11-28 **C9**: continuity: send a link, text or file from Jarvis Desktop to the phone, ring it, control its music (with the phone's switch); share a link from the phone to open it on the PC; the PC's media keys from the phone; a PC toast when a phone's battery runs low.
- 2026-11-28 **C10**: calls and replies from Jarvis Desktop: dial, answer, decline or hang up on the phone, and reply to messages through their own notification (with the phone's switch); call audio stays on the phone.
- 2026-12-22 **C15**: ask the assistant to send a PC file to a paired phone; it asks you each time, showing the full path (not tried on a real phone yet).
