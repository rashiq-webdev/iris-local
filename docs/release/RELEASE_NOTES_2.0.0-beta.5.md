# Iris 2.0.0-beta.5: release notes (pre-release, Windows and Android)

Windows and Android. Install it over any earlier beta; your data is kept. Update the phone app too: it now signs the whole request on home Wi-Fi and VPN.

## New

- **The first AI model downloads on a new PC**, also when Ollama isn't running yet. Interrupted setup downloads carry on where they stopped.
- **The update check sees new betas.** Betas 1 to 4.1 can't: install this one by hand.
- **Repair Iris, or add voice and local AI later**, with buttons in Iris Desktop.
- **Pairing a phone is easier in the new phone app**: scan the QR code first, pair again from a link, and get a clear reason when it fails.
- **A calmer desktop app**: the highlight slides to what you choose, Refresh shows that it worked, and loading screens hold their place. It all
  stands still with "Reduce motion".
- **What needs you is easier to see**: a paused Iris and anything waiting for approval show on every screen.
- **Pairing, Files, Security and Settings are easier to follow**, and one button limits phone access to your own Tailscale account.
- **The phone's Home screen says what is wrong** and offers one button to fix it. Sending files says exactly what arrived.
- **The live view of the PC on the phone uses the home Wi-Fi directly**, and falls back to your saved address when it can't.
- **The phone app needs less memory**: its on-phone AI model (about 2 GB) is loaded when needed and let go after 5 minutes without use.
- **Local AI uses much less memory** in long use: the model server's prompt cache is limited to 512 MB (its default is 8 GB).
- **A newly paired phone, and a browser signed in with the call PIN, can only talk to Iris** until you allow more.
- **Knowing the PIN is not enough to approve an action.** That needs the PC or a paired phone. Saying no always works.
- **Wrong PINs lock out only the one who types them**, and new PINs have 8 digits.
- **Turning on phone access lets in only your own Tailscale login.**
- **After reading a page or file, Iris acts only on what you asked for.** Anything else is refused or put to you first.

## Fixed

- Iris asked for permission to write a file you had named as the place to put the result.
- The phone was sometimes refused on the home Wi-Fi and then used the slower way for minutes, most often on a busy PC.
- One slow answer from the PC made the phone leave the home Wi-Fi for a while.
- Setup says why Iris did not start, also when it stops at once.
- Messages say which button to press, not which script to run.
- Send and the session state were cut off in Developer, and the arrow keys in search could move to a line you could not see.

## Good to know

- See `CHANGELOG.md` for what the security changes mean for phones and browsers you already use.
- **Not code-signed**: Windows SmartScreen shows "unknown publisher". Compare the SHA-256 first.
- Without a graphics card, answers can take minutes.
- The AI part of task mode is the one from Beta 4.1, with the new rule about outside text added.
- Task mode is experimental and off by default.

## Files

| File | What it is |
|---|---|
| `Iris_2.0.0_x64-setup.exe` | Windows installer. **Not code-signed.** After comparing the SHA-256: More info, Run anyway. |
| `app-release.apk` | Android app, for Android 8 or later. Installs over the Beta 2 app. |
| `app-release.aab` | The same app as an Android bundle, for developers. You don't need it. |
| `SHA256SUMS.txt` | The checksums of the files above. |

There is no Linux file in this release.

## What was tested

On clean hosted machines (Windows Server 2019, no graphics card, 6 GB of memory, automated): install and set-up with no `py` command, start, sign-in,
recovery after a crash, uninstall, reinstall, first set-up with voice and Ollama (6 minutes), download of the recommended model with Ollama
stopped (4 minutes), a first correct answer, an update with Ollama running, updates from Beta 1 and from Beta 4.1, the update check, and phone
access up to Tailscale's sign-in page.

On the developer's own Windows 11 PC and Android 16 phone (a private build of the same code): updating from an earlier version with the data
kept, and the live view of the PC over home Wi-Fi.

**Not tested yet: tapping and typing in that live view, the on-phone AI model coming back into memory, a complete Tailscale sign-in, and pairing with a real phone.** Also not tested: Windows installing
Tailscale by itself, Windows 11 on a clean PC, clicking through the set-up screens, voice and graphics cards. The macOS code has never run on a Mac.
