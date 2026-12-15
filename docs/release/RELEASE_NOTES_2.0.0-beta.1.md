# Jarvis 2.0.0-beta.1: release notes (release candidate, NOT PUBLISHED)

> **Name note:** this document describes Beta 1 as it shipped, under its former name Jarvis. The product is now called Iris (IRIS Local); the phone wake phrase is now "Hey Iris". See `UPGRADE_FROM_JARVIS.md`. The text below is kept unchanged as the record of Beta 1.

This is the first public beta candidate. It has not been published, and nothing here has been tested on a clean PC.
Every statement below comes from `docs/product/IMPLEMENTATION_STATUS.md`, `docs/intelligence/IMPLEMENTATION_STATUS.md`
and the website's feature list (`website/app/features.ts`). "Works today" means it was tried on real hardware (one
Windows 11 PC and one Android 16 phone) and the result was observed. Unit tests alone never count.

The app version in the files is `2.0.0` (the `VERSION` file); "beta.1" is the release tag and the name of these
documents. The Windows installer file is named `Jarvis_2.0.0_x64-setup.exe`.

What Jarvis is: a personal assistant that runs on your own Windows PC, with an Android phone app that connects to it
over a private network. It asks before it does anything consequential. Your data stays on your PC.

## Works today (hardware verified on the development PC and phone)

| Feature | What it does | Limits |
|---|---|---|
| Local AI on your PC | Chat and give tasks to an AI running on your PC with Ollama. Nothing leaves the PC unless you turn a cloud brain on. | Measured on one 8 GB RTX 4070 laptop. The everyday model is qwen3.5:9b. |
| Voice assistant (English) | Talk to Jarvis on the PC (Whisper plus Kokoro on the GPU) or say "Hey Jarvis" to the phone. | English only is verified. Tamil is supported but not verified with real speech. |
| Asks before it acts | About 81 tools sit behind a permission broker. Consequential actions wait for a click, or a spoken yes in a Live call. | Some tool rows are unit tested only. |
| AI Hub: models that fit your PC | Reads your graphics card, memory and disk, suggests local models that fit, and downloads one only after you confirm. Measures real speed and memory. | One real download tested (qwen3.5:2b). Other hardware profiles are simulated. |
| Your PC on your phone | See and control the PC from the Android phone: tap, scroll, type; about 30 fps measured. | Over Tailscale or your own WireGuard VPN (see experimental). 60 fps is not claimed. |
| Privacy Mode | The PC's screens go dark while you work remotely (a signed virtual display driver you install yourself); Windows locks when it ends; PC speakers are muted. | Verified on one PC with one screen setup. |
| Files between devices | Upload, download and manage files in folders you share, with resumable transfers. | Share-sheet integration is unit tested only. |
| Phone screen on your PC | Mirror the Android screen and control it with the PC's mouse when you allow it. | Minor lag reported. |
| Notifications and continuity | Phone notifications on the PC, send links and text to the phone, ring it, media keys both ways. | File send and battery alerts not verified. |
| Quick ask | A small always-on-top window from the tray or Ctrl+Alt+J. | Seen in the installed app on the development PC. |
| Streaming chat replies | Typed chat streams with Stop and Retry. | Groq and Colibri replies arrive whole. |
| Cross-device audio (PC microphone on the phone, Talk through PC) | Both directions clear in the owner's test; off by default behind their own grants. | 30-minute cap; the "PC sound on phones" part is a preview. |

## Experimental (built and tested, but not proven on enough hardware)

- **Brain profiles** (Reflex, Lite, Voice, Balanced, Coding, Deep, Community, Custom, Auto) with the Voice default
  Qwen3.5 4B (benchmarked: 12 of 12 tool cases, English reply about 2 s). Merged and unit tested; not seen on screen
  on the running PC.
- **Strict local-only mode**: one switch that blocks every cloud engine, cloud-tagged model and online lookup.
  Implemented and unit tested; the status document records it as not yet verified.
- **Community models and the AI Security Lab**: optionally try community fine-tunes (including abliterated or
  uncensored ones) or import your own. They never download or switch on automatically, start chat-only, and get
  tools only after Jarvis's own tests pass and you allow it. One community model was tested: it failed 3 of 8 trust
  checks and stayed chat-only.
- **Private connection over your own WireGuard VPN**, as an option next to Tailscale (which has been used daily).
  Off by default; refuses anything that is not your paired devices. One phone, one PC and one cloud VM tested.
- **Optional Jarvis Live setup**: a one-step, confirmed download of LiveKit Server v1.13.11 and a separate voice
  environment, with size and SHA-256 checked first. Offered by the installer (default No) and in Settings. Not
  bundled. The status document lists it as in progress and not verified end to end on a clean PC.
- **Free AI provider keys**: Gemini, OpenRouter, Cerebras, Mistral, Together, DeepSeek, xAI, Fireworks, one custom
  https endpoint. Off by default, one consent per provider, keys in Windows Credential Manager. Gemini verified on
  one phone; the others by automated tests only.
- **Deep brain (Colibri)**: an optional engine for very large models. Off by default; about 7 tokens a second and 1 to
  6 minutes to the first token for new prompts. Quality against the everyday brain is not measured.
- **Trackpad mode and drag**: the phone as a laptop trackpad. Not yet confirmed on the phone.
- **Clipboard and calls**: the PC side was checked; arrival on the phone and phone to PC are not confirmed; calls are
  integration tested only.
- **Keyboard and mouse sharing** (PC keyboard and mouse typing into the phone): the owner verified pointer, clicks and
  typing once on 2026-12-01 (status document). The website still lists it as "coming", so treat it as experimental.
- **Developer tools**: watching and answering Claude Code and Codex sessions, autonomous tasks.
- **Native Android screens (preview), Android AI Hub, update check in About and This phone**: built; the Android AI Hub
  has not been seen on a device. The update check asks GitHub only when you press it and never installs anything.
- **Windows setup screen** ("Set up Jarvis on this PC": Python, optional voice, optional NVIDIA voice libraries,
  optional Ollama): tested in temporary folders on the development PC; a fresh machine has never been tried.

## Not in this release

- A code-signed Windows installer (see known issues).
- Extended display (a phone or tablet as a second screen): integrated and unit tested, never run on hardware.
- Phone as a webcam or microphone for the PC: designed only, no code.
- Remote unlock with a stored Windows PIN and power-on sign-in: deliberately never distributed.
- Automatic updates: there is no signed updater on Windows or Android.
- Google Play or any store listing.
- Model weights of any kind. Models download on your PC after you confirm.
- Any cloud account of the project's: you bring your own keys and your own network.

## Known issues and limits

1. **The Windows installer and `jarvis-desktop.exe` are not code-signed.** Windows SmartScreen will likely show "Windows
   protected your PC" and name an unknown publisher. Use "More info", then "Run anyway" only if you obtained the file
   from the official release and its SHA-256 matches `SHA256SUMS.txt`. This is expected for this beta.
2. **Tamil speech recognition is unverified with real speech.** The recogniser returned empty text for a synthetic
   Tamil question in 5 of 6 calls; it falls back to the CPU (about 4 s) when the GPU is busy. Tamil end-to-end latency
   has not been measured.
3. **Privacy Mode:** the speaker mute, crash recovery and Win+P exit are covered by one session on one PC; **multi-monitor
   setups are not hardware verified.** It needs a virtual display driver that you install yourself.
4. **Android coverage is one phone on Android 16** (plus one Android 15 emulator for a fresh install). Other versions
   and makers are untested; some makers stop background apps and break the wake word and connection.
5. **One development PC.** No other PC, GPU vendor, CPU-only or Windows 10 machine has run Jarvis. A clean install,
   uninstall, reinstall and upgrade have not been tested.
6. **Android signing:** this candidate's APK and AAB are signed with the project's release key (certificate SHA-256
   in `TEST_REPORT_2.0.0-beta.1.md`); neither has been installed on a phone yet. Installing a release-signed APK over
   a debug-signed build requires uninstalling the debug build first.
7. Remote desktop reaches about 30 fps on the one phone tested; lock/unlock, UAC, sleep, a second monitor and
   glass-to-glass latency are untested.
8. The local model's tool choice varies between runs; web search can be rate-limited; a stop does not end
   `claude --bg`, Codex or Chrome.
9. A community model that fails Jarvis's trust checks stays chat-only; passing is not a safety guarantee.
10. GitHub Actions has never run for the project (an account billing lock), so no CI result backs this candidate.
11. Security: stored broker approvals were reviewed and tested (two gaps fixed, see docs/security/PHASE6_CLOSURE.md section 7f);
    "Open on PC" has a small DNS rebinding window (docs/connect/SECURITY_REVIEW.md); the main port has no Host check
    (owner-accepted, SECURITY.md Known limits).
12. Open licence items for the owner (see `LICENSES_AND_NOTICES.md`): the LiveKit Model License, FFmpeg's x264/x265,
    the icons' artwork, and no lawyer review.

## Privacy

Jarvis sends nothing anywhere unless you turn a cloud brain on, use a provider key, press Check for updates, or
confirm a model or Jarvis Live download. See `PRIVACY.md`. The privacy scan result for this candidate is in the test
report.

## Verifying your download

Compare the SHA-256 of each file with `SHA256SUMS.txt`. The Android certificate fingerprint is in the test report.
