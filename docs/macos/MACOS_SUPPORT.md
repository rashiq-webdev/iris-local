# macOS support: status

State of 2026-12-24. **Nothing here has run on a real Mac.** The code was written and tested on Windows. The tests use fakes for
everything that belongs to macOS. Read "supported" below as "written, and its logic is tested with fakes". What a real Mac does
is **not tried**, for every row.

Needs: a Mac with Apple silicon (M1 or newer) and macOS 14 (Sonoma) or newer. Install: [INSTALL_MACOS.md](INSTALL_MACOS.md).

## What is there

| Feature | State | How |
| --- | --- | --- |
| Server on `127.0.0.1:8765` | written | `scripts/macos/iris_server.py` starts the same server as on Linux |
| Chat with a local model | written | Ollama: the one on the Mac, or the one the installer downloads. Iris sees the Apple chip as a graphics card that shares the memory and counts half of the memory for AI. That half is a careful guess, not a measurement |
| Cloud models with your own key | written | the same code as everywhere |
| Data folder | written | `~/Library/Application Support/iris-local`; `IRIS_DATA_DIR` changes it |
| Keys and secrets | written | the login Keychain only. If it is not available, saving a key fails. There is no plain-file fallback |
| Start when you sign in | written | a LaunchAgent, `~/Library/LaunchAgents/local.iris.server.plist`; started again after a crash |
| Open apps, files, folders, links | written | `/usr/bin/open`. A folder that could be an app is only shown in Finder, never started |
| Reminders and watches | written | the Linux loop, inside the server. The pop-up is a macOS notification |
| Files in the approved folders | written | delete moves to the Trash with `/usr/bin/trash`. A macOS without that command deletes nothing and says so |
| Volume and mute, keep awake, battery, system overview | written | `osascript`, `caffeinate`, `psutil` |
| Phone through Tailscale | written | Iris finds the Tailscale app or command; the one-button set-up opens the download page, then signs in and publishes, with the owner's login limited first |
| Phone tools: ring, battery, send text or a link | written | through the phone's own app, the same code as on Windows |
| Approvals ("may I do this?") | written | in the desktop app, the browser page or the phone, where you asked; in Terminal by typing YES. There is no macOS question box: a request with nowhere to ask is refused |
| Clipboard with a phone | written, **off** | Iris cannot tell yet whether the Mac is locked. Setting `macos_clipboard` turns it on |
| Desktop app | written | see "The desktop app" |

## What is not there

These say "not available on macOS yet" and do nothing.

| Feature | Why |
| --- | --- |
| Voice, wake word, Iris Live on the Mac, the Mac's microphone | the speech packages were not checked for macOS, and the microphone stays shut while the lock state is unknown |
| Seeing or controlling the screen, reading windows, typing, clicking | needs the Screen Recording and Accessibility permissions and its own code. Left out on purpose: it cannot be made safe without a Mac to try it on |
| Viewing or controlling the Mac from a phone, Privacy Mode, unlock, extra displays | Windows only |
| Sharing the Mac's folders with a phone, sending a file from the Mac to a phone | the rules for what is private do not know macOS. The Linux rules would let `~/Library` through (Keychains, browser profiles, Messages) |
| Phone messages as pop-ups on the Mac | they could show on a locked screen |
| Play, pause and next track | macOS has no command for it |
| Lock, sleep, restart, shut down | not written |
| Iris's own Chrome window, YouTube control | the code finds Chrome the Windows way |
| Android phone on a USB cable, WhatsApp and Teams calls on the PC, Claude Code windows, PowerShell and cmd | written for Windows |
| Phone over home Wi-Fi without Tailscale | Windows' "private network" check has no Mac version, so that listener stays closed |
| Updates from inside the app | run `install.sh` of the new version |
| **Intel Macs** | see below |

The list the program itself uses is `jarvis_core/macos_support.py`. Every built-in tool must be in one of its two sets.

## Intel Macs

The installer refuses them. Iris needs the `cryptography` package 50. Since version 49.0.0 (June 2026) it has no build for Intel
Macs. The last one that has, 48.0.1, has three published security holes (CVE-2026-69247, -69248, -69249). Using it would
make Iris less safe, so it is not offered.

## What was wrong before (audit)

With `sys.platform` as `darwin`, the most damaging first:

1. "Not Windows" meant "Linux" in the file-sharing rules: a phone could have been given `~/Library`. Now closed.
2. A Mac's disk treats `Venv` and `venv` as the same folder, Iris's protected-folder check did not. Now it does.
3. Secrets: `keyring` follows its own settings, which can name a plain file. On a Mac Iris now talks to the Keychain only.
4. Tools called Windows functions (`ctypes.windll`, `os.startfile`, PowerShell) and ended in confusing errors. Now one check
   before every tool says what is missing.
5. Apple's documentation says that since macOS 14 an app may not open plain `http` to an IP address unless its `Info.plist`
   allows it. The desktop app would then not reach the server. Allowed now for `127.0.0.1` only.
6. An Apple chip looked like a computer without a graphics card, so Iris would have picked its smallest model.
7. Data went to `~/.local/share`, Ollama and Tailscale were not found, no reminders, no start at sign-in, no installer.

`dashboard.py`, `notify.py` and `unlock_agent.py` still do not load on a Mac. They are Windows programs the Mac server never starts.

## Things to know

- **Keychain.** macOS ties a Keychain item to the program that saved it. That program is Python, so another script started with
  Iris's own Python could read Iris's items without a question from macOS.
- **Permissions macOS may ask for** (not tried): Documents, Desktop and Downloads the first time Iris reads them; notifications,
  which appear under the name "Script Editor"; a note that a background item was added.
- Without Apple's developer tools, `/usr/bin/git` opens a window that offers to install them.

## The desktop app

`bash scripts/macos/build_app.sh` on a Mac makes `Iris.app` in a `.dmg`. It is the window and the menu bar icon; the server is
set up with `install.sh`. The guide overlay and the confirmation pill are off on a Mac.

State: the compiler checked the Rust code for Apple silicon on a Windows PC (`cargo check`, no errors). It was not linked, so there is
no Mac app yet, and nobody has opened one.

### Gatekeeper: what people see

The app is not signed by a known developer. When someone downloads it and opens it, macOS stops it and says that Apple could not
check it. They can still allow it, if they trust where it came from: System Settings > Privacy & Security, then **Open Anyway**
near the bottom, and their password. Apple describes it at <https://support.apple.com/102445>. Never tell anyone to turn Gatekeeper off, and never give them a command that removes the mark
macOS puts on downloads.

`install.sh` is a text file that people start themselves in Terminal, so this window should not appear for it (not tried).

### Signing and notarisation

To open without that stop, the app needs both:

1. a **Developer ID Application** certificate and
2. **notarisation**: Apple checks each build automatically.

Both need the Apple Developer Program: **99 USD a year**, with the owner's identity checked by Apple. That is the owner's
decision. Nothing was bought or registered. After that, `build_app.sh` needs no change: Tauri signs and notarises when these are
set (keep them out of the repository):

    APPLE_SIGNING_IDENTITY   (and APPLE_CERTIFICATE, APPLE_CERTIFICATE_PASSWORD on a build machine)
    APPLE_API_ISSUER, APPLE_API_KEY, APPLE_API_KEY_PATH    or    APPLE_ID, APPLE_PASSWORD, APPLE_TEAM_ID

When voice comes to the Mac, the signed app will also need the entitlement `com.apple.security.device.audio-input`.

## First test on a real Mac

In this order, and write down what happens:

1. `python3.11 -m unittest -v tests.test_macos_real tests.test_macos_installer` in the source folder.
2. `bash scripts/macos/install.sh --dry-run`, then without `--dry-run`.
3. Open `http://127.0.0.1:8765`, enter the PIN, ask something.
4. Save a key in the settings and look for `iris-local` in Keychain Access.
5. "Remind me in one minute", "open Safari", "open my Downloads folder", "delete test.txt".
6. Restart the Mac: does Iris answer after signing in? Close the lid: does it answer after waking?
7. Phone access with Tailscale, then a chat from the phone.
8. Build the desktop app, open it, sign in, chat.
9. `install.sh` again (update), then `uninstall.sh`.
