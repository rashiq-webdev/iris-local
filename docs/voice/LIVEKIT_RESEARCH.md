# LiveKit research

Phase 1 evidence comes from the owner's Windows PC on 2026-11-30. The client SDK evaluation and the voice pipeline are planned.

## Versions and licences

- LiveKit Server v1.13.11 is Apache-2.0. The official Windows executable runs directly without Docker or WSL.
- LiveKit Agents 1.9.0 is Apache-2.0. The installed Silero plugin is 1.9.0, `livekit-api` is 1.2.3, and the Python `livekit` package is 1.2.1.
- The LiveKit JavaScript SDK is Apache-2.0. A version has yet to be selected for the desktop client.
- The LiveKit Android SDK is Apache-2.0. Version 2.31.0 is planned for the Compose app.

## Windows findings

- The installed release executable is `livekit-server.exe`. Its SHA-256 was verified against the GitHub release digest with prefix `5d071ea4`. The executable is unsigned under Authenticode. Use the full release digest for future comparisons.
- The HTTP endpoint returned `OK` on `127.0.0.1:7880`. RTC TCP binds all interfaces even when `bind_addresses` limits HTTP to loopback. Automatic node IP selection picked a VPN adapter (`172.31.x`), so configure `rtc.node_ip` explicitly for each deployment.
- Windows CPU monitoring produced a startup error. The local HTTP health check succeeded despite it.

## Python environments

- The LiveKit environment is `%LOCALAPPDATA%\OpenJarvisLocal\livekit\venv`, with Python 3.11 and CPU `onnxruntime` 1.32 alongside the installed LiveKit packages.
- Jarvis uses its main environment for faster-whisper and Kokoro, with `onnxruntime-gpu==1.23.2`.
- Keep LiveKit Agents and its dependencies out of the main environment. Installing CPU `onnxruntime` there would overwrite files used by the GPU build and break GPU speech.

## Worker requirements

- The worker needs the self-hosted LiveKit signaling URL and server-side credentials to register, plus a dispatch path that assigns it a room. The client needs a reachable signaling URL, a room-scoped participant token, and a working ICE media path.
- The worker needs a VAD model and adapters for recognition, brain streaming, and synthesis. It will call the warm Jarvis service for those three stages using authenticated local requests.
- Silero VAD runs on CPU in the worker. It supplies speech activity signals for turn boundaries and barge-in. Transcription and response generation remain in Jarvis.
- The design excludes LiveKit Cloud, SIP, and paid plugins.
