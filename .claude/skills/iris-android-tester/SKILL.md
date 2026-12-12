---
name: iris-android-tester
description: Drive the IRIS Android app like an ordinary user through its visible UI on the emulator (never the owner's phone unless told), logging every interaction, screenshots and touch-target sizes. Use for Android regression, usability journeys and accessibility checks.
---

# IRIS Android tester

## Activate when
A task needs the native Android app exercised through what a user can see: smoke or regression runs, a usability journey, a touch-target or clipping check, or evidence screenshots.

## Required tools
- `testing/lab/android_ui.py` (adb + uiautomator; nothing else to install). Run it with the project venv Python.
- adb server on port 5038 (`ADB_SERVER_PORT=5038`), an emulator (default serial `emulator-5554`) with `com.jarvis.local` installed.
- Maestro (`~/sdk/maestro/bin/maestro`) for scripted flows when a fixed script is wanted; the driver above is for exploratory, persona-style runs.

## Prerequisites
Install the current build: `scripts/build-android-iris.ps1`, then `adb -s emulator-5554 install -r <apk>`. The app is not exported by component name; launch with `android_ui.py launch`.

## Workflow
1. `launch`, then `ui` to read the visible elements. Decide the next action from that list only.
2. Act with `tap "<visible label>"`, `scroll`, `type`, `back`. Use `tapxy` only when nothing has a label (and record that as an accessibility finding).
3. After every screen change run `ui` again and `shot <png>`.
4. Pass `--log run.jsonl` on every call: the log is the evidence of interaction count and order.
5. Touch targets: from `ui`, any clickable element with width or height under 48 dp (126 px at 420 dpi, `adb shell wm density`) is a finding.

## Persona runs
Give the agent playing a persona only: its description, the task wording, and the output of `ui`/screenshots. Never source code, route names or API docs.

## Expected output
`run.jsonl`, the screenshots, and a findings table: task, completed (yes/no), interactions, confusing wording, clipped or tiny controls, errors.

## Evidence rules
Label every result "AI-simulated, emulator" (or "AI-simulated, physical device" when `--serial` names the phone with the owner's approval). Agent time is not human time. State the build revision (`git rev-parse --short HEAD`) and APK mtime.

## Safety
Emulator by default. Never tap anything that sends, deletes, unlocks or pairs on a real device. Use synthetic accounts. Do not change the owner's phone settings.

## Acceptance
A run is valid when the log has one line per action, each screenshot opens, and every finding cites a screenshot.

## Failure handling
`nothing visible matches`: re-run `ui`, the screen may have changed or the label is inside an image (record as an accessibility finding). adb offline: `adb kill-server` is NOT allowed (shared server); reconnect the device instead.
