# Iris 2.0.0-beta.3: release notes (pre-release, Windows only)

Beta 3 repairs the Windows installer. If you installed Beta 2, install this over it; your data is kept. The Android app is unchanged: use the one from
[Beta 2](https://github.com/rashiq-webdev/iris-local/releases/tag/v2.0.0-beta.2). The version shown inside the app is still `2.0.0`.

## Fixed

- **Iris did not start on a new PC (Beta 2).** The installer was missing files the server needs.
- **Updates stopped with "being used by another process"** once local AI had been used (Beta 1 and 2).
- **A model download could say "failed: timed out"** on a slow disk while Ollama was still checking the file.

## Also changed since Beta 2

- Iris answers in the language you write in, and a Tamil name in an English request no longer changes the language.
- Typing stops when you stop the request, pause Iris or switch windows. In live calls, a spoken "stop" ends the request (English and Tamil).
- Iris can send a file from the PC to a paired phone. It asks every time.
- The experimental task mode, still off by default, was reworked. These changes have automated tests; they were not part of the clean-machine test.

## File

| File | What it is |
|---|---|
| `Iris_2.0.0_x64-setup.exe` | Windows installer. **Not code-signed**: Windows SmartScreen shows "unknown publisher". Compare the SHA-256 first, then choose More info, Run anyway. |
| `SHA256SUMS.txt` | Its checksum: `85ca93371eff15a1fd0afb8a7a4aff882235b76c2608e9f200a3f6962bdfba3d` |

## What was tested

On a clean hosted machine (Windows Server 2019, no graphics card, automated): install, start, sign-in, recovery after a crash, uninstall, reinstall,
Ollama set-up, download of the recommended model, a first correct answer, an update with Ollama running, and updates from Beta 1 and from Beta 2.

Not tested on a clean PC: Windows 11 itself, clicking through the set-up screens, voice, graphics cards and phone pairing.

## Good to know

- Without a graphics card, answers can be very slow: the first one took about 5 minutes on the small test machine.
- Autonomous task mode is experimental and off by default. Treat instructions hidden in web pages and files as an open risk.
- No automatic updates. See `KNOWN_LIMITATIONS.md` for the full list.
