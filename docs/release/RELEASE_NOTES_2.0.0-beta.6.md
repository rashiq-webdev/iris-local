# Iris 2.0.0-beta.6: release notes (pre-release, Windows and Android)

Windows and Android. Install it over any earlier beta; your data is kept. Update the PC and the phone app together: several new things need both.

## New

- **Use one PC from another.** My devices has a new tab, Other PCs: see and control another PC of yours, copy files both ways and copy text. The
  other PC decides what is allowed and may still run Beta 5. No sound, microphone or camera. Tested between two simulated PCs only.
- **Several PCs on one phone.** Add more than one PC in Devices and switch between them.
- **A task with several steps shows each step live**, in the chat and on Home, asks for your OK there and ends with its result.
- **Approve or deny in the phone chat itself**, where you asked.
- **Photos and videos in the phone chat**, answered by the AI model on your PC. Of a video, Iris looks at still pictures.
- **Answer Claude Code from the phone**: permission requests, plans and questions with several answers. An alert opens straight on its choices.
- **One card for PC screen, sound, microphone and camera** on the phone. Pausing Iris now asks first.
- **Sums in chat are worked out by a calculator**, not guessed by the AI model.

## Fixed

- The phone's live PC screen, camera, microphone and sound tried only the home Wi-Fi and the saved address. They now try every address of
  your PC, for example Tailscale when your own VPN is off.
- A task gave up within seconds when the AI model repeated a refused step. It is now told why. A failed chat answer no longer turns into a task.
- A task such as "open YouTube and play a song" did the work and still said it failed, or never got started. Work done in an earlier step now
  counts, but only an action that worked: looking at the screen or saving a note no longer passes for having typed something.
  This is much rarer now, not gone: a task can still do its work and be reported as unfinished.
- A task no longer fails because Iris's own browser was closed in between.
- Iris could crash on the first action on the desktop after a start.
- Iris understands its own name wherever only the old one worked, for example "yes, Iris" when it asks for your OK. Texts and guides that still
  said Jarvis say Iris. Folders and settings of existing installs keep their names, so nothing has to be paired or set up again.
- PC microphone, sound and camera on the phone ended after a short hold-up. They now wait, and come back after a drop. The microphone is clearer.
- A slow answer in the phone chat showed Retry although the PC was still working. The phone now waits for it, and Retry never asks twice.
- Starting a new Claude Code task from the phone was always refused with "Confirm first." It could also wait forever on a question nobody saw,
  when the project names its own MCP servers; Iris now starts it without the ones you have not approved.
- The phone asked to restart Iris when one Claude Code message held a damaged character.
- The update check understands beta versions on Linux too.

## Good to know

- **Not code-signed**: Windows SmartScreen shows "unknown publisher". Compare the SHA-256 first.
- **"Hey Iris" is not in this phone app.** Its wake model is not published.
- Task mode is experimental and off by default. Tasks with several steps can still stop partway.
- Sums with three or more parts, asked in Tamil with English letters, can be wrong.
- Without a graphics card, answers can take minutes.

## Files

| File | What it is |
|---|---|
| `Iris_2.0.0_x64-setup.exe` | Windows installer. **Not code-signed.** After comparing the SHA-256: More info, Run anyway. |
| `app-release.apk` | Android app, for Android 8 or later. Installs over the earlier betas. |
| `app-release.aab` | The same app as an Android bundle, for developers. You don't need it. |
| `SHA256SUMS.txt` | The checksums of the files above. |

There is no Linux file in this release.

## What was tested

On clean hosted machines (Windows Server 2019, no graphics card, 5 to 7.5 GB of memory, automated): install and set-up with no `py` command, start, sign-in,
recovery after a crash, uninstall, reinstall, first set-up with voice and Ollama (8 minutes), download of the recommended model with Ollama
stopped (5 minutes), a first correct answer (6.5 minutes without a graphics card), an update with Ollama running, updates from Beta 1 and from
Beta 5 with the data kept, the update check, and phone access up to Tailscale's sign-in page.

With the real AI model (qwen3.5:9b) and a **simulated** PC, no real app: 21 everyday requests such as "open YouTube and play a song", 48 tries. 46 ended
right, none claimed work that was not done, and two played the song on YouTube because Spotify was not installed, and said so.

On an Android emulator: updating the phone app from Beta 5 kept the pairing and the permissions, and the main screens opened.

On the developer's own Windows 11 PC and Android 16 phone (a private build of the same code): opening the live view of the PC over mobile data
and Tailscale, and starting a Claude Code task from the phone up to the point where Claude Code opened.

**Not tested yet: those tasks on a real PC with real apps, a whole Claude Code task started from the phone, one PC using another on two real PCs, and
tapping and typing in the live view.** Also not tested: Windows installing Tailscale by itself, a complete Tailscale sign-in, Windows 11 on a clean PC,
clicking through the set-up screens, voice and graphics cards on a clean PC. The macOS code has never run on a Mac.
