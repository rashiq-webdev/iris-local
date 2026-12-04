# Jarvis Live one-step setup: the verified-download design

Jarvis Live (the LiveKit voice stack) is optional. Nothing LiveKit-licensed is bundled with Jarvis: the installer downloads nothing, and the app downloads only after the user confirms. Code: `jarvis_core/livekit_setup.py`, routes `jarvis_server/live_setup.py`, UI `desktop/src/views/LiveSetup.tsx`.

## What it does

| Step | Detail |
|---|---|
| Download | The exact URL `https://github.com/livekit/livekit/releases/download/v1.13.11/livekit_1.13.11_windows_amd64.zip` over HTTPS only (every redirect hop must be HTTPS), at most 25 MB read, 10 minute limit, to a temp folder. |
| Verify | Size 19,691,002 bytes and SHA-256 `5d071ea43339f0140d24a66f0b2ff8a7bf6c4d0dceb19b30abca835670213667` are checked **before** anything is extracted. A mismatch deletes the download and stops. |
| Extract | Only the member named exactly `livekit-server.exe` (never `extractall`; size cap; written to a temp file then renamed) into `%LOCALAPPDATA%\OpenJarvisLocal\engines\livekit-1.13.11\`. The extracted file's SHA-256 (`7c63b07e...16c2`, computed from the real asset) must match; it is recorded in `livekit-server.setup.json` next to it and re-checked by every status read. |
| Voice environment | A separate venv `livekit\venv` made with the Python that runs Jarvis, then `pip install --no-input --only-binary=:all:` of exact pins (livekit 1.2.1, livekit-agents 1.9.0, livekit-api 1.2.3, livekit-blingfire 1.2.1, livekit-local-inference 0.3.2, livekit-plugins-silero 1.9.0, livekit-protocol 1.1.32, numpy 2.4.6, onnxruntime 1.32.0, aiohttp 3.14.5). Only that venv's `python.exe` ever runs pip (a test asserts it); the main Jarvis environment (onnxruntime-gpu) is never touched. |
| Config | `livekit_server.prepare()` writes `livekit\livekit.yaml` (one generated key, owner-only ACL) as before. |
| Check | `import livekit.agents` in the venv, and the server started on free loopback ports with a throwaway config in a temp folder (the real config and ports 7880/7881/50100-50200 are not used), which must answer `OK`. Windows may show a firewall prompt for that test server. |

## Safety rules

- One job at a time; cancel is honoured between download chunks and while pip runs; every exit path (done, error, cancelled, crash) sets a terminal status the UI polls (`GET /api/v1/live/setup`).
- `POST /api/v1/live/setup {action: start|cancel|remove, confirmed: true}` uses the permission action `live.setup`: this PC only (a phone gets 403), not in safe mode, confirmation required for start and remove, only cancel while paused.
- Steps can be repeated: a verified server and an existing venv are kept. An exe, venv or config that was already there (no manifest entry) is "present, not created by setup": it is never overwritten (a different exe is refused) and never removed.
- **Remove** deletes only what the manifests say setup created (server exe and its manifest, `livekit\venv`, `livekit.yaml` and `agent-token`), and refuses while Jarvis Live is switched on or setup is running.
- Audit entries (`livekit_setup`: step and outcome only, no secrets).
- The server exe is Authenticode-unsigned upstream; the UI says so and the SHA-256 is the check.
- Setup does not turn Jarvis Live on (`jarvis_live` setting).

## Windows installer

The NSIS installer hook (`desktop/src-tauri/installer-hooks.nsh`) asks "Set up Jarvis Live (optional)?" after the files are installed (default No; never asked for `/S`, `/P` or `/UPDATE`). Yes starts Jarvis Desktop with `--setup-live`, which opens the setup screen in the app. Tauri's finish page already uses both of its checkbox slots (run Jarvis, desktop shortcut), so a finish-page checkbox is not possible from a hooks file.
