# Live verification kit

Most Freefall-parity features are only **Unit tested** (see `docs/product/FREEFALL_PARITY.md`): a test passed, but nobody
watched the feature work on a real PC. This kit turns your own observations into evidence. **You** run it, on your own
Windows PC, and judge every step by looking. The kit never decides a result and never pre-fills one.

## Run it

1. Start Iris as usual. For some steps turn on the experimental settings: `guide_mode`, `overlay_companion`,
   `app_memory`, `mcp_server` (all off by default; `mcp_server_live_actions` only for MCP5).
2. From the Iris folder, with the Iris Python:

       "%LOCALAPPDATA%\OpenJarvisLocal\venv\Scripts\python.exe" scripts\verify_live.py

   Useful options: `--list` (all steps), `--only IG,IC` (step ids or section prefixes, for example `MCP`, `DR1`),
   `--out FOLDER`, `--template` (rewrite the blank template). Run it in a normal terminal window, not inside Iris.
3. For each step the kit prints what to do and what you should see. Answer `p` (pass), `f` (fail), `s` (skip) or `q`
   (save and stop). A note is required for fail and skip. Enter, a blank line or a typo never counts as a pass.
4. The results file is rewritten after every step, so stopping early keeps everything. It is
   `docs/release/evidence/LIVE_VERIFICATION_<date>.md` (never overwritten; a second run the same day gets a time suffix).
   Steps you did not reach say NOT RUN. The blank form is `docs/release/evidence/LIVE_VERIFICATION_TEMPLATE.md`.

## What the kit does on its own

- Some steps send a request to your running Iris through the documented HTTP API v1 (`POST /api/v1/chat`), exactly as if
  you had typed it. **It asks first** ("Send now? y/n"), prints the exact text, and gives you a countdown to put the
  right window in front. The request can really act on your PC (scroll, press keys). Answer `n` to do it by hand.
- Sign-in: it reads `local-hud-token` from your own Iris data folder when the first server step runs, trades it for a
  short session (`POST /api/v1/session`, this PC only) and never prints or stores the token. If the server is not
  running, the token file is missing or the sign-in is refused, those steps are recorded as SKIPPED with the reason.
- It writes one harmless local HTML page (username box, password box, "Alpha Submit" and "Swap labels" buttons) into
  your temp folder for the password and screen_act steps. Nothing on it is sent anywhere.
- It prints the exact Claude Code and Codex MCP config (with your paths) and only runs the MCP steps when you say
  `mcp_server` is on. It reads `timeline.jsonl` and runs `assistant.py --replay latest` (read only).
- Automatic observations ("the reply mentions 'would'") are saved as **hints** next to your verdict. They never change it.
- Reply excerpts (240 characters, long token-like strings removed) are saved in the evidence file. Do not run the kit
  while private content is on screen if you plan to commit the file.

## What a PASS upgrades

A row can move from **Unit tested** to **Hardware verified** only if every step listed for it is a human PASS. The
results file ends with a table that says, per row, whether that holds. Updating `FREEFALL_PARITY.md` is a separate,
manual decision: copy the evidence file's name into the row.

| Parity row | Feature | Steps that must all PASS |
|---|---|---|
| 7 | Accessibility-first understanding, re-check before acting | PW1, PW2, SA1, SA2 |
| 11 | Instant commands | IC1 to IC6 |
| 14 | Dry run | DR1, DR2 |
| 15 | Guide mode (never acts) | GM1 to GM5 |
| 18 | Floating companion overlay (Implemented -> Hardware verified) | GM1, GM2, GM4, GM5 |
| 20 | Esc twice, touch-to-stop | IG1 to IG3 |
| 21 | Password and secure fields | PW1, PW2, PW3 (PW3 is a known gap: it fails until the focus gap S1 is closed, which correctly blocks the upgrade) |
| 25 | Multi-monitor awareness | GM4, GM5 |
| 26 | App notes | AN1 to AN3 |
| 27 | Action timeline and replay | TL1, TL2 |
| 29 | MCP server with a real client | MCP1 to MCP6 (MCP5 and MCP6 are optional: skipping them keeps the row "incomplete"; edit the decision in the file note if you accept that) |
| 35 | Linux client | LX1 to LX4 are **server-in-WSL smoke checks only**; they do not make Linux desktop features Hardware verified |

A SKIPPED step (for example GM4 on a one-monitor PC) leaves its row incomplete on purpose. A FAIL means do not upgrade
and open a finding.

## Not covered

Rows 1, 6, 8, 9, 12, 16, 17, 19, 22, 24, 28 and 30 have no live step here (not built yet, or measured elsewhere). The
kit does not test voice, the camera or the microphone, and never touches the screen by itself: only your running Iris does,
and only after you confirm.

## Evidence rules

The label is `live-human`. Do not edit PASS lines by hand afterwards; run the kit again instead. A results file with
FAILs is still worth committing: it is the honest record.
