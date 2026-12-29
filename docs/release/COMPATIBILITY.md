# Iris: compatibility of 2.0.0-beta.1 (published under the earlier name Jarvis)

What Iris needs, and what it has actually been tried on. "Tested" means a person ran it on that hardware and saw the
result. Anything simulated or only unit tested is marked so. Sources: the website's Hardware page,
`docs/product/IMPLEMENTATION_STATUS.md`, `docs/connect/COMPATIBILITY_MATRIX.md`, `docs/intelligence/IMPLEMENTATION_STATUS.md`.

## Requirements

| | Needed | Notes |
|---|---|---|
| Windows PC | Windows 11, x64 (the website also says Windows 10 22H2 "should work", see below: untested) | The installer is per-user (NSIS, no administrator rights for the app itself). Setup installs Python 3.11 for you if the PC has none (download, hash pinned and signature checked). |
| Disk | Iris itself is small; the local AI is the big part | Models are separate downloads, one to several GB each. Iris checks free disk before a download. Optional voice tier: about 0.7 GB of libraries plus about 0.5 GB of models; NVIDIA voice libraries about 2.2 GB more. |
| Graphics card | Not required | Remote desktop, files, notifications, Privacy Mode and the clipboard work without one. Remote desktop video uses an NVIDIA or Intel video encoder when present, otherwise the processor. AMD cards use the processor for now. |
| Local AI (Ollama) | Optional, installed by Setup only if you tick it | Without a graphics card the local AI runs on the processor, slowly. A cloud brain is optional and off by default. |
| Memory | Depends on the model you choose | The AI Hub reads your RAM, graphics memory and disk and says which models fit. Reference measurements are from one 8 GB graphics card laptop with 32 GB RAM. |
| Android phone | Android 8.0 or newer (minSdk 26), arm64 | The APK carries 64-bit ARM libraries only. Wake word, on-phone model and the native screens need a real phone. |
| Private connection | Tailscale, or your own WireGuard VPN server | Nothing of the project's is involved; you bring your own network. The VPN route is off by default. |
| Iris Live (optional) | Windows PC, downloaded after you confirm | LiveKit Server v1.13.11 plus a separate Python environment. Not bundled. |
| Cloud keys (optional) | Your own keys | Off by default. Strict local-only mode blocks all of them. |

## Tested and not tested

| Platform | Status | Evidence |
|---|---|---|
| Windows 11 Home 26200, Intel i9-14900HX, 32 GB RAM, NVIDIA RTX 4070 Laptop (8 GB) plus Intel UHD, 1920x1080 internal panel | **Tested.** This is the only PC Iris has been developed or tested on. | Hardware-verified rows in IMPLEMENTATION_STATUS.md |
| Android 16 (realme phone), one device | **Tested.** The only phone used for hardware checks. | same |
| Android 15 emulator | Partly: a fresh install opened the setup guide; offline phone mode ran without a crash. The emulator could not reach the PC. | IMPLEMENTATION_STATUS.md |
| Windows 10 22H2 | **Not tested.** The website says it should work. | none |
| Other Windows 11 editions (Pro, Enterprise, Education) | **Not tested.** | none |
| Windows on Arm | **Not supported or tested.** The installer is x64. | none |
| A clean Windows PC or VM (no Iris or Jarvis files, no developer tools) | **Not tested.** Windows Sandbox was never enabled; the CI clean-runner install job has never run. | RELEASE_CANDIDATE.md |
| Other Android versions (8 to 15), other phone makers, tablets | **Not tested.** Some makers stop background apps to save battery; allow Iris to run in the background. | website Hardware page |
| NVIDIA GPUs other than the RTX 4070 Laptop, AMD GPUs, Intel Arc, integrated-only PCs | **Simulated only** (456 simulated PCs agree between the Python and website recommenders), never run. | `scripts/check_website_recommend.mjs`, `tests/test_recommend.py` |
| CPU-only local AI | Not measured on a real CPU-only PC. | none |
| Second PC (PC to PC features), Android tablet (extended display) | **Not tested**; no such device available. | COMPATIBILITY_MATRIX.md |
| Multi-monitor PCs (Privacy Mode, extended display) | **Not tested.** | IMPLEMENTATION_STATUS.md |
| Google Play delivery of the AAB | **Not tested.** Nothing was submitted. | RELEASE_CANDIDATE.md |
| Upgrade from a version that was still called Jarvis | **Not tested.** | none |

## Feature requirements worth knowing

| Feature | Needs | Honest limit |
|---|---|---|
| Privacy Mode | A signed Indirect Display Driver (the Virtual Display Driver, MIT upstream) that you install yourself; Iris never installs drivers | Verified from the phone with the driver on the one PC. Multi-monitor and Win+P local exit not tried. |
| Extended display | The same driver | Integrated and unit tested; never tried on hardware. Website lists it as coming. |
| Remote desktop | WebView with WebCodecs (Chrome 94+) on the phone | About 30 fps measured on one phone over Tailscale; 60 fps is not claimed. |
| Clipboard | Phone: foreground or a user action (Android restriction) | Phone to PC arrival not confirmed. |
| Phone as webcam or microphone | A third-party virtual camera or audio driver | Designed only, no code. |
| Tamil voice | Optional opt-in downloads (non-commercial licences) | Recognition not verified with real Tamil speech. |
