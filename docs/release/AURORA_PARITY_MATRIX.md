# Aurora branch vs main: feature parity (as of 2026-12-10)

Branch feat/aurora-android-ui is 110 commits ahead of origin/main (56 ahead of the local main; the earlier "104" figure was an older
count). 278 files changed (146 added, 113 modified, 0 deleted or renamed), +31,186 / -1,741 lines. Nothing from main was deleted by
file; the question is whether each feature still works. "Device-tested" means the owner confirmed it on the real phone or PC;
"Unit-tested" means automated tests only; "Not verified" means neither. Nothing in the last column is claimed beyond that evidence.

## Android

| Feature | main | Aurora | Evidence |
|---|---|---|---|
| Home, Ask, AI, Devices, Settings tabs | WebView/HUD pages | Native Compose | Owner used them on the phone (2026-12-10) |
| Iris Live voice call (LiveKit) | WebView page | Native screen (IrisLiveScreen) | Unit-tested; earlier device runs; latency not measured |
| PC live screen: video, tiles | WebView | Native (H.264 MediaCodec) | Device-tested earlier; FPS and latency not measured |
| PC live screen: monitor picker, trackpad, keyboard, pinch zoom, landscape, snapshot, Privacy Mode | WebView | Native | **Not verified on the real phone** |
| PC tools and PC files | WebView | Native | Back behaviour device-tested; file preview and download **not verified** |
| PC system sound | n/a (new) | Native | Device-tested |
| PC camera | n/a (new) | Native | Device-tested |
| PC microphone | n/a (new) | Native | Device-tested |
| Talk through PC | n/a (new) | Native | Device-tested |
| PC call (camera + microphone + talk together) | n/a (new) | Native | Device-tested |
| Claude and Codex sessions, approvals | WebView | Native | Device-tested |
| Activity | WebView | Native | Owner used it; offline and error states not verified |
| Connection route picker (Home Wi-Fi / private link) | n/a (new) | Native | Device-tested |
| Back navigation layering | WebView history | BackNav | Unit-tested, device-tested |
| Companion shortcuts, widget, Quick Settings tile | Native | Native, routed to the new screens | Unit-tested (FeatureRegistry); tile and widget **not verified** after the retarget |
| Help Center | WebView | Native | Unit-tested; offline behaviour not verified |
| Hey Iris hands-free | Present in the dev build | Off in the public APK | See the Phase 1 report: the public APK has no Hey Iris model |
| PC lock | Native | Native | Used on the phone |
| PC unlock, switch user | Needs the owner-only helper | Same | Not available in public builds |

## Windows desktop (React/Tauri)

| Feature | main | Aurora | Evidence |
|---|---|---|---|
| Home, Ask Iris, AI Hub, Devices, Activity, Settings | Present | Restyled, same six sections | Screenshot-checked; 308 tests pass |
| Start the server from the app | no | New (8ae56a3) | Compiles, unit tests pass; not exercised in the app |
| Update the installed server after an app update | no | New (666b911) | Unit-tested stamp only; the update itself **not run** (the owner's PC uses the dev setup) |
| Setup wizard, Iris Live setup | Present | Present | Seen running on 2026-12-10 |

## Known gaps to close before Beta 2 (from this matrix)

1. Real-phone pass over the PC live screen controls and Privacy Mode.
2. File preview and download on the phone.
3. Companion tile and widget after the screen retarget.
4. Offline and error states for Activity and Help.
5. Run the server-update path on an installer-based machine (clean-install VM).
