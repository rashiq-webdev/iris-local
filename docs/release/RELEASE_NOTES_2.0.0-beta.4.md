# Iris 2.0.0-beta.4: release notes (pre-release, Windows only)

Beta 4 makes the Windows set-up faster and clearer. It is Beta 3 plus set-up changes only. Install it over any earlier beta; your data is kept.
The Android app is unchanged: use the one from [Beta 2](https://github.com/rashiq-webdev/iris-local/releases/tag/v2.0.0-beta.2).
The version shown inside the app is still `2.0.0`.

## Fixed

- **"The term 'py' is not recognized"** no longer appears on a PC without the `py` command, in the app or in the scripts.
- When set-up stops, the app shows the reason.

## Changed

- **Set-up is faster and shows how far it is**: a percentage, the time left and what it is doing.
- One simple set-up screen. Voice and local AI are ticked for you.
- "Set up again" continues where it stopped.

## File

| File | What it is |
|---|---|
| `Iris_2.0.0_x64-setup.exe` | Windows installer. **Not code-signed**: Windows SmartScreen shows "unknown publisher". Compare the SHA-256 first, then choose More info, Run anyway. |
| `SHA256SUMS.txt` | Its checksum: `fcec38774cba93f9efe8301995fee67f145525ffabd80d66dfa7a2154393c05d` |

## What was tested

On a clean hosted machine (Windows Server 2019, no graphics card, 6 GB of memory, automated): install and set-up with no `py` command, start, sign-in,
recovery after a crash, uninstall, reinstall, first set-up with voice and Ollama (6.5 minutes), download of the recommended model (3 minutes),
a first correct answer, an update with Ollama running, and updates from Beta 1 and from Beta 3.

Not tested on a clean PC: Windows 11 itself, clicking through the set-up screens, voice, graphics cards and phone pairing.

## Good to know

- Without a graphics card, answers can be very slow: the first one took almost 5 minutes on the small test machine.
- Task mode is experimental and off by default. Treat instructions hidden in web pages and files as an open risk.
- No automatic updates. See `KNOWN_LIMITATIONS.md` for the full list.
