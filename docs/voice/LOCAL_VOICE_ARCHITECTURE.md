# Local voice architecture

The planned worker owns WebRTC, Silero VAD, and turn-taking. Jarvis owns recognition, brain execution, synthesis, and permissions.

```text
Mic -> WebRTC -> Silero VAD -> faster-whisper (Jarvis) -> Jarvis brain
    -> Kokoro (Jarvis) -> WebRTC -> client speaker
```

## Processes and network paths

- Desktop or Android publishes microphone audio and subscribes to the worker's reply track.
- LiveKit Server on the owner's PC uses loopback HTTP/signaling on port `7880`, RTC TCP on `7881`, and configured RTC UDP ports `50100-50200`. RTC TCP binds all interfaces. Set `rtc.node_ip` explicitly to the address reachable in the intended test topology.
- The Python 3.11 worker runs in the isolated LiveKit venv. It receives room audio and sends utterances to Jarvis over loopback.
- Jarvis listens on `127.0.0.1:8765` in its main venv. It holds the warm `jarvis_core/speech.py` `recognizer()`, Kokoro, the permission broker, and the GPU scheduler in `jarvis_core/gpu.py`.

## Authentication and API boundaries

- Desktop obtains a bearer session from `POST /api/v1/session` with JSON `{"token":"<local-hud-token>"}`. The bootstrap value comes from `%LOCALAPPDATA%\OpenJarvisLocal\local-hud-token` on this PC.
- Plan short-lived LiveKit participant JWTs scoped to one room and identity, with only the grants needed to publish microphone audio and subscribe. A trusted server-side issuer holds the API secret. Participant JWTs authorize LiveKit room access only.
- Define authenticated STT and TTS bridge contracts and the worker's local authentication. Use `/api/v1/chat/stream` for the brain. It emits NDJSON `text`, `reset`, and `done` events and has `speak` and `spoken` options. Verify how to use those options so the worker publishes each response once.

## Turn-taking and interruption

- At an end-of-turn boundary, send the completed utterance to Jarvis recognition. Submit the transcript to Jarvis chat and route the response through Jarvis synthesis back to the room.
- On accepted barge-in, stop publishing the active reply and clear queued audio. Cancel pending chat and synthesis through the bridge where supported.
- Open a new turn after the interruption. Keep recording the user's utterance while the previous response is being cancelled.
- Tag pending text and audio by turn and discard late output from superseded turns. Track cancellation through the service so abandoned work can release scheduler capacity.
- Treat stream `reset` as invalidation of the draft it replaces. Clear queued synthesis for that draft and test reset after partial playback.

## Scheduling and fallback

- Jarvis arbitrates STT and TTS through its existing GPU scheduler. The worker calls Jarvis for these stages and keeps only its CPU VAD model.
- Ollama is the default voice brain. Select Colibri via `brain: "deep"` only when the user requests Deep. Tool execution goes through the existing permission broker in either mode.
- Keep the existing voice system available as fallback if LiveKit startup, room join, or the bridge fails. Stop the LiveKit session and release the microphone before switching.
