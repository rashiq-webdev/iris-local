# Windows LiveKit PoC setup

## One-step setup (recommended)

Jarvis Live is optional. On Windows, either answer **Yes** to "Set up Jarvis Live (optional)?" at the end of the Jarvis installer (the default is No; silent installs never ask), or open **Settings > Voice > Jarvis Live** (or the optional step in first-run setup) and choose **Set up Jarvis Live**. Jarvis shows what it will download and the licences, asks you to confirm, then downloads the pinned LiveKit server (SHA-256 checked before unpacking), creates the separate voice environment with exact package pins, writes the config and tests that the server starts. **Remove** deletes only what setup created. Details: [LIVE_SETUP.md](LIVE_SETUP.md). Setup does not switch Jarvis Live on (the `jarvis_live` setting stays as it is).

The manual steps below are the fallback, and the way to inspect an existing installation.

## Manual setup (fallback)

Run the manual PoC on the owner's PC, with the existing permission rules for host changes. Keep binaries, credentials, configs, and virtual environments under `%LOCALAPPDATA%\OpenJarvisLocal`.

## Verify the existing installation

1. Locate the official v1.13.11 Windows executable and the GitHub digest for that exact release asset. Compare the complete SHA-256. The verified digest on the owner PC began with `5d071ea4`, and the executable was Authenticode-unsigned.

   ```powershell
   $jarvisRuntime = Join-Path $env:LOCALAPPDATA 'OpenJarvisLocal'
   $liveKitExe = Join-Path $jarvisRuntime 'engines\livekit-1.13.11\livekit-server.exe'
   $liveKitConfig = Join-Path $jarvisRuntime 'livekit\livekit.yaml'
   Get-FileHash -Algorithm SHA256 -LiteralPath $liveKitExe
   Get-AuthenticodeSignature -LiteralPath $liveKitExe
   Get-Acl -LiteralPath $liveKitConfig | Format-List Owner,AccessToString
   ```

2. Confirm the config has one generated API key and secret and retains its owner-only ACL. Keep HTTP on `127.0.0.1:7880`, RTC TCP on `7881`, and RTC UDP on `50100-50200`. Set `rtc.node_ip` explicitly to the intended reachable address. Use `127.0.0.1` for the first same-PC trial and verify the advertised candidate during the room test.
3. Check effective Windows Firewall scope before exposing media. RTC TCP binds all interfaces on this build regardless of the HTTP bind configuration. Confirm permitted sources and verify UDP exposure independently before starting a remote trial.
4. If LiveKit is already running, use that instance for the health check. Otherwise, after verifying the config and credentials, start it from PowerShell with `& $liveKitExe --config $liveKitConfig`. Leave the console open for the PoC.
5. In a second shell, check `(Invoke-WebRequest -UseBasicParsing http://127.0.0.1:7880/).Content` for `OK`. Use `Get-NetTCPConnection -State Listen -LocalPort 7880,7881` and `Get-NetUDPEndpoint` to inspect bindings. Document which UDP ports appear during a media session. Windows may report that CPU monitoring is unsupported at startup.

## Verify isolation and stage the audio test

6. Check the LiveKit venv using its own `livekit\venv\Scripts\python.exe` under `$jarvisRuntime`. `-m pip show livekit-agents livekit-plugins-silero livekit-api livekit onnxruntime` inspects the installed packages. Use the [research inventory](LIVEKIT_RESEARCH.md) as the version reference.
7. Use the existing Jarvis main venv and service startup on `127.0.0.1:8765`. Preserve its GPU ONNX Runtime by keeping the LiveKit packages in their dedicated venv.
8. Once worker and token issuance are implemented, launch the worker from the LiveKit venv using the local signaling URL and its configured service credentials. Confirm it registers and receives a room assignment. Use the authorized issuer to obtain a room-scoped test token.
9. Join from the Desktop test client, verify two-way audio and barge-in, then leave. Confirm that microphone capture stops and the room and worker session clean up. Stop any PoC process you started after the trial.

Step 5's HTTP health result was verified on 2026-11-30. Worker and client entry points are pending.
See the [security review](SECURITY_REVIEW.md) before extending the PoC to a phone.
