# Iris 2.0.0-beta.4.1: release notes (pre-release, Windows only)

Beta 4.1 makes it possible to pair a new phone without typing commands. It is Beta 4 plus phone access changes only. Install it over any earlier beta;
your data is kept, and Iris Desktop asks you to update its server once.
The Android app is unchanged: use the one from [Beta 2](https://github.com/rashiq-webdev/iris-local/releases/tag/v2.0.0-beta.2).
The version shown inside the app is still `2.0.0`.

## Pair a new phone

1. In Iris Desktop, press **Set up phone access** (in first-run setup, or in **My devices > Pair**). Sign in on Tailscale's page when it opens.
2. On the phone, install Tailscale and sign in with the **same account**. Install the Iris app.
3. In Iris Desktop, open **My devices > Pair**. On the phone, type the address shown there or scan the QR code, then type the 6 digits.

## Fixed

- **A new phone could not be paired**: the QR code did not say where the PC is, and phone access needed commands in a terminal.
- The Iris window on the PC keeps working when only your own Tailscale login is allowed in.

## Changed

- **Set up phone access** installs Tailscale (or sends you to its download page), opens its sign-in page, lets in only your own Tailscale login and
  checks that the address answers.
- Iris says so when a phone can't reach the PC yet, uses another Tailscale account, or when Tailscale blocks incoming connections.

## File

| File | What it is |
|---|---|
| `Iris_2.0.0_x64-setup.exe` | Windows installer. **Not code-signed**: Windows SmartScreen shows "unknown publisher". Compare the SHA-256 first, then choose More info, Run anyway. |
| `SHA256SUMS.txt` | Its checksum: `8334e6a861a5c5660223f6d421e9db7f382337e4feea1f656fa940e0d9bdb834` |

## What was tested

On clean hosted machines (Windows Server 2019, no graphics card, 6 GB of memory, automated): install and set-up with no `py` command, start, sign-in,
recovery after a crash, uninstall, reinstall, first set-up with voice and Ollama (5.5 minutes), download of the recommended model (4 minutes),
a first correct answer, an update with Ollama running, and updates from Beta 1 and from Beta 4. For phone access: the message that a phone can't
reach the PC yet, the way to Tailscale's download page, reaching Tailscale's sign-in page, Stop, and refusing another Tailscale login.

**Not tested yet: a complete Tailscale sign-in and pairing with a real phone on this version.** Also not tested: Windows installing Tailscale by
itself, Windows 11 on a clean PC, clicking through the set-up screens, voice and graphics cards.

## Good to know

- On a new PC, the first AI model download can fail if Ollama isn't running yet. Start Ollama from the Start menu and try again.
- Without a graphics card, answers can be very slow: the first one took almost 5 minutes on the small test machine.
- Task mode is experimental and off by default. Treat instructions hidden in web pages and files as an open risk.
- No automatic updates, and the update check does not see new betas: look at the download page. See `KNOWN_LIMITATIONS.md` for the full list.
