# Windows desktop UI test report (smoke run)

Date: 2026-12-11. Evidence label: **AI-simulated user, real desktop app on this PC (build of 2026-12-10 17:57), real local server, real data**. Driven through Tauri WebDriver (`tauri-driver` 2.2.0, `msedgedriver` 158.0.4370.61) with `testing/lab/windows_ui_smoke.py`. Read-only: navigation clicks only.

## Result

All seven main items were found and opened: Home, Ask Iris, AI Hub, Devices, Activity, Settings, Help. Each loaded visible content (570 to 4000+ characters of text) and a screenshot was saved to `%LOCALAPPDATA%\OpenJarvisLocal\lab-runs\win_ui1` (outside the repo, it shows real device names). The header showed "Connected to Iris".

## What this does not cover

One pass, one window size (about 1240 x 820), navigation only. No chat, pairing, settings change, approval, download or Companion flows, no keyboard-only run, no screen reader, no light theme, no other window sizes, no installer or clean-install run. This is a smoke test, not a usability test with people.

## Things noticed in the screenshots (to check, not confirmed defects)

- Devices: the "Keyboard and mouse sharing is off" card still shows a **Stop** button. If sharing is off there is nothing to stop; the label or the visibility may be wrong.
- Devices: the paired phone shows "offline, last seen 7 min ago" while it was connected to this PC by USB debugging. That is expected if it was not on the PC's network at the time; worth confirming the status wording says why.

## Running it again

The desktop app is single-instance, so a running window must be exited first. A polite close only hides it to the tray, so it has to be quit from the tray or ended. The script does not restart it. Tools are in `%LOCALAPPDATA%\OpenJarvisLocal\lab-tools` and are not on PATH.
