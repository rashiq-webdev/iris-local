# Swapping the Hey Iris wake model (owner build)

"Hey Iris" is the only wake phrase since 2026-12-08 (`docs/branding/HEY_IRIS_STATUS.md`). The phone's model file is a
**build-time input**, so replacing the model is: replace one file, rebuild, install.

## Why it is a build input

The model weights are derived from the owner's voice. They are not committed to git, not in the public repository and not in
any public or CI build (`*.onnx` is in `.gitignore`; never un-ignore it). A build without the file still compiles and runs, but
has no voice wake: Settings and the notification say "Hey Iris voice wake needs the Iris wake model; tap Talk instead." and
Talk works.

## The whole procedure

1. Put the new model (a `.onnx` of exactly **7,406,175 bytes**, the livekit-wakeword streaming format with input `chunk` of
   1 x 1280) here:

   ```powershell
   Copy-Item C:\path\to\hey_iris_v5.onnx "$env:LOCALAPPDATA\OpenJarvisLocal\wake-training\models\hey_iris_current.onnx" -Force
   ```

2. Build the phone APK:

   ```powershell
   .\scripts\build-android-iris.ps1            # assembleFast; prints the APK path and the model's SHA-256
   ```

   Equivalent by hand: `cd android; .\gradlew.bat assembleFast -PirisWakeModel=<path to the .onnx>`
   (set `JARVIS_ANDROID_BUILD_DIR` for a separate build folder).

3. Check the SHA-256 the script printed. The same value is shown in the app: Settings > Wake word check.
4. Install it yourself (`adb install -r`, then `adb shell cmd package compile -m speed -f com.jarvis.local`, see AGENTS.md).
5. Run Wake word check (normal room, TV or music, listen only) and keep the copied results; they include the first 12
   characters of the model SHA-256, so numbers can be tied to a model.

No code edit is needed for a new model: the build checks the size only (a wrong size fails the build with a message), no
SHA-256 is pinned, and the app refuses a file that lacks the expected input (it then behaves as "no wake model"). The model's
SHA-256 is written to `BuildConfig.IRIS_WAKE_MODEL_SHA256` at build time.

## What the app does with it

- Asset: `assets/wakeword/hey_iris.onnx` (generated into the build, plus `HEY_IRIS_NOTICE`), loaded by `HeyIrisModel.load`.
- Trigger at a score of 0.5 (`HeyIrisModel.THRESHOLD`, also `WakeDecision.CONFIRM_ALONE`), then a 2 second cooldown.
- Battery Saver, mute, the screen-off pause and the 30 second model refresh are unchanged.

## PC side

The PC has no Hey Iris audio model and none is bundled. The PC wake mode (voice call page, phone audio checked by the PC)
decides from the Whisper transcript: the first words must contain "Iris" (with Whisper's near spellings). The old PC
openWakeWord "hey_jarvis" model is not used, and `wake_word` mode behaves accordingly. Putting the phone's livekit model on
the PC would need a Python runner and its own evaluation; it was not invented here.

## Public and CI builds

`scripts/build-release.ps1` does not pass `-PirisWakeModel`, so public builds contain no wake model and no voice wake.
That is deliberate: the weights are private. Say so in release notes; do not ship the model.
