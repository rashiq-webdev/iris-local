# Jarvis Live test plan

Use synthetic speech or consented live phrases. Record test outcomes and timings without saving audio, transcripts, or credentials. Keep automated tests offline with mocks and deterministic fixtures. Perform listener and media checks separately on the owner's hardware.

## Offline checks

1. In Python `unittest`, inject fake VAD/audio, Jarvis responses, and LiveKit transport. Submit a short utterance and assert that STT, chat, and TTS run in order and only the active room receives the synthesized frames.
2. Feed mocked chat `text`, `reset`, and `done` events. Confirm a reset clears queued draft audio and `done` finalizes the current turn once. Inject delayed output after cancellation and confirm it never reaches the track.
3. Interrupt at each of STT, chat streaming, synthesis, and playback. Check that the new turn is accepted and old work is cancelled where supported. Verify cleanup after disconnect, timeout, and worker shutdown.
4. Mock token issuance and authorization. Exercise missing authentication, expiry, wrong room, and disallowed grants. Confirm provider selection defaults to Ollama, and that Deep requires explicit user selection.
5. Mock the permission broker with an approval-required tool. Exercise deny and approve paths without executing side effects. Keep any Android tool checks dry-run or mocked.
6. When client code exists, use Vitest for Desktop join, failure, and fallback state. Use Android JUnit for permission denial, microphone handoff, teardown, and rejected stale reconnect events.

## Windows PoC

1. Follow [Windows setup](WINDOWS_SETUP.md). Verify the full executable checksum, inspect the runtime config ACL, check HTTP health, and compare observed TCP and UDP bindings with the intended firewall scope.
2. Start Jarvis and the isolated worker. Verify registration and dispatch to a single test room. Join from Desktop with an authorized token, speak a short phrase, and confirm a synthesized reply over the room.
3. Speak over the reply and confirm playback stops promptly, the old answer does not resume, and the second turn receives its own reply. Repeat during a pause and with speaker audio audible to the mic to spot false or missed interruption.
4. Open a separate test room. Verify a token scoped to the first room cannot join the second and a participant cannot hear or publish into the other session. Test a join with an expired token and a join from an unauthorized network path.
5. Stop the worker, make Jarvis unavailable, and disrupt the network in separate trials. Verify recovery or a clean handoff to the existing voice path, with microphone ownership released once. Restore the baseline between trials.
6. Inspect logs after success and failure for sensitive payloads. Verify no recording or egress is active. Check that repeated sessions release room and worker resources.

## Android hardware

1. Verify signaling and RTC media from an authorized Tailscale peer and verify denial from a peer outside the permitted scope. Repeat with Wi-Fi loss and restoration.
2. Start from the Compose UI and from a permitted wake-word flow. Verify the wake-word listener releases the mic before the room publishes. Check the microphone foreground notification, mute, and stop controls.
3. Background the app, test a permitted screen-off session, and exercise permission revocation and service shutdown. Check that capture ends on stop and the wake-word listener resumes only when permitted.
4. Test speaker and headset routes, barge-in, and reconnect. Confirm the user hears one reply and only one component owns capture.

## Acceptance evidence

Capture versions, topology, pass/fail, and any unresolved defect for each run. Use the [benchmark plan](PERFORMANCE_BENCHMARKS.md) for latency and resource measurements.
The owner-PC HTTP health check is the baseline. Voice and device acceptance remain pending.
