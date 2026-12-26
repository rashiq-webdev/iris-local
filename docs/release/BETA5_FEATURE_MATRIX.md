# Beta 5: feature matrix

Updated 2026-12-25 for the Beta 5 candidate. It says what each part has been proven to do, not what it is meant to do. Longer
records: `docs/product/IMPLEMENTATION_STATUS.md`, `docs/product/FREEFALL_PARITY.md`, `docs/linux/LINUX_SUPPORT.md`.

**How it was checked:** *Owner* = used by the owner on the real PC or phone. *Clean machine* = automated on a hosted Windows
Server 2019 machine without a graphics card. *Tests* = automated tests only. *Not proven* = built, never seen working for real.

## New since Beta 3

| Feature | Checked by | Still open |
|---|---|---|
| Faster set-up with a percentage, time left and one simple screen | Tests; timed on the development PC in test folders (342 s before without voice, 136 s now with voice; the PC was busier during the first run) | Windows 11; real clicks through the screen; the NVIDIA option |
| Set-up without the `py` command, and the real reason shown when it stops | Tests; clean machine | |
| Actions after reading a page or file must come from your own request | Tests; practice benchmarks | It does not judge what an answer says, only what Iris does |
| Desktop app: sliding highlight, loading and refresh feedback, layout fixes | Tests; pictures of the main screens in a browser with example data | The installed app; Mac and Linux windows |
| Memory of the local model server limited | Measured on the development PC (see the round 3 report) | |
| Linux: share folders inside your home folder with a phone | Tests on Ubuntu under Windows (WSL) | A real Linux PC with a real phone |

## By area

| Area | Feature | Checked by | Limits |
|---|---|---|---|
| Install | Install, start, repair after a crash, uninstall, reinstall | Clean machine | Not code-signed: Windows warns |
| Install | Update from Beta 1 and Beta 4.1 | Clean machine | |
| Chat | Chat, stop, sessions, answers in your language | Owner | Slow without a graphics card |
| Task mode (experimental) | Plans, runs steps, checks its work | Tests; benchmarks | The Beta 4.1 agent plus the rule above. Off by default for new installs. Instructions hidden in pages and files stay a risk |
| Voice | English speech and voice, live calls | Owner | |
| Voice | Tamil speech | Tests | Accuracy with real speakers not measured |
| Voice | "Hey Iris" | Owner's phone, small sample | Not in public downloads: the wake model is the owner's voice |
| Connect | Pairing, presence, notifications, files, phone screen, PC screen, PC sound, camera and microphone | Owner, one phone | Other phones not tried |
| Connect | Calls and replies from the PC, clipboard to the phone, sending a file by asking Iris | Tests | Not proven on a phone |
| Desktop control | Numbered elements, click, type, stop with Esc twice, password boxes skipped | Tests | Not proven by hand on real apps |
| Desktop control | Hold to talk, screen stream to a model, click by picture, overlay | Tests with stand-ins | Not proven; off by default |
| Android | Native screens, companion, battery work | Owner, one Android 16 phone | The Beta 5 app is built and has not been tried on a phone |
| Linux | Server, install script, reminders, file sharing | Tests in WSL | No released download; no real Ubuntu PC, microphone or graphics card tried |

## Freefall comparison (36 rows)

Only the rows that moved since 2026-12-22 are listed; none became hardware verified.

| Row | Change |
|---|---|
| 23 Asks only before irreversible things | A second rule now compares each action with your own request after outside text was read |
| 35 Windows and Linux clients | Linux: file sharing with a phone, tests only |

Still missing against Freefall: hold to talk with a real microphone (1, 2), the pill drawn on screen (19), and a check by hand of
rows 7, 10, 16 to 18, 20 and 21.
