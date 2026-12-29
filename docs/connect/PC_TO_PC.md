# PC to PC: use one PC from another

Status: built 2026-12-29 on `feat/pc-to-pc`. Tested with two stand-in PCs on one machine (real server code, separate data). **Not tested
with a second real PC, and the Tailscale way has not been tried at all.**

## What it does

In the PC app: My devices > Other PCs. See and control the other PC's screen, copy files both ways through its shared folders, and copy text
from or to it. No sound, microphone or camera, and no asking the other PC's Iris to do things. The assistant has no tool for any of this.

## How

- **To the other PC, this one is one more paired device** (type `pc`). It needs no new code: an installed Iris that shows a check code
  under its pairing code already works. A new PC may only talk to the assistant until the owner switches more on, there.
- **This PC's server does the talking** (`jarvis_core/pc_link.py`, routes in `jarvis_server/other_pcs.py`). The app itself still only
  speaks to `127.0.0.1`.
- **Ways:** the home network (the other PC's "Local network connection" must be on; it is off by default) or its Tailscale name. The other
  PC tells its addresses over the paired connection, so the link moves between them. A request goes to the next address only when the
  connection never opened, so nothing is sent twice.

## Safety

| Risk | What stops it |
|---|---|
| A computer in the middle at a home address | The certificate is only looked at first; the owner compares its check code; the proof is bound to it; then it is the only one trusted there. A different one fails in the handshake: nothing is sent. The limit of a 6-digit code without a PAKE is the same as for the phone (`docs/security/PAIRING_ANY_ADDRESS.md`). |
| A phone using this PC as a way to the other one | Every route is for this PC only, and the home-network and VPN listeners close the path as well. |
| Keys on disk | The private key and the device key are only in the Windows credential vault. No vault: not saved. |
| This PC's own session leaking | Requests are built fresh; no header or cookie is passed on. |
| Being sent to another server | Only private IPv4 addresses and `*.ts.net` names, also for addresses the other PC tells. No redirects or proxies, for the live screen too. (A `*.ts.net` name can be published to the internet by its owner; the certificate must match the name.) |
| Emergency stop here | The live screen closes, a pressed mouse button there is let go, a copy that is running stops at its next piece, and only the saved list and removing a PC still work. Safe mode refuses control. |
| Files | Names from the other PC never leave Downloads and never overwrite; a broken copy is deleted; a copy without a stated size, or one that would leave less than 1 GB free, is refused; copied files carry Windows' "from another computer" mark (not on drives that can't hold it). |
| A bad other PC filling memory | Compressed answers are refused before unpacking; answers read into memory stop at 4 MB. |

## Known limits

- The live screen is the picture stream (all monitors, no video encoder), as on the phone's fallback.
- Text you type is sent key by key; Alt, Windows-key, Ctrl+Shift and Ctrl+arrow combinations, and Shift with
  Enter, Delete or the arrows, are not sent; nor is text from an input method (IME).
- After 180 days the pairing ends, as for phones, and needs a new code.
- A large file shows "Copying..." without a percentage, and has no cancel button (Emergency stop ends it).
