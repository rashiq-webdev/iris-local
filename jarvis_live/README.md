# Jarvis Live worker

Run the worker from the `jarvis-v2` checkout. Jarvis must be listening on
`127.0.0.1:8765` with the Live routes enabled and its local voice brain selected.
Start the installed LiveKit server in a separate PowerShell window.

```powershell
$jarvisData = Join-Path $env:LOCALAPPDATA 'OpenJarvisLocal'
$live = Join-Path $jarvisData 'livekit'
& "$jarvisData\engines\livekit-1.13.11\livekit-server.exe" --config "$live\livekit.yaml"
```

For a same-PC call, set `rtc.node_ip` to `127.0.0.1` in the server configuration
before startup. For a call from a device, the advertised address must be reachable
from that device. Check the RTC TCP listener separately from the HTTP bind address.

```powershell
$live = Join-Path $env:LOCALAPPDATA 'OpenJarvisLocal\livekit'
(Invoke-WebRequest -UseBasicParsing http://127.0.0.1:7880/).Content
& "$live\venv\Scripts\python.exe" -m jarvis_live.agent dev
```

The health check should print `OK`. Use `start` in place of `dev` for normal worker
operation. Both modes read the port and single key pair from `livekit.yaml`.
Jarvis writes the owner-only `agent-token` beside it. Keep LiveKit and Silero
in this separate Python 3.11 environment so Jarvis retains its GPU runtime.

Dispatch the named agent `jarvis-live` into the caller's private room when issuing
the authorized call. Join that same room with a microphone-enabled client.
Silero segments the microphone input. Jarvis performs recognition, chat and
synthesis over loopback. Say “stop”, “wait”, “end the call”, “speak in Tamil”
or “switch to English”. “Ask Deep, explain gravity” selects Deep for one turn.

The timing log uses random turn IDs and milliseconds. The STT interval starts
when the SDK delivers its VAD end event. First audio means the first synthesized
frame yielded to LiveKit. Interruption timing ends when LiveKit finishes the
interrupted speech handle. Device buffering can add audible latency.

From the checkout, run the helper tests with any supported Python 3.11 interpreter.

```powershell
python -m unittest discover -s tests -p test_jarvis_live_agent.py
```
