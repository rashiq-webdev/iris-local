# Jarvis Live Android integration

Plan to use LiveKit Android SDK 2.31.0 (Apache-2.0) in the existing Kotlin/Compose app. SDK integration and hardware validation are pending.

## Join and leave

1. From the voice screen, authenticate through a planned client-facing session path and obtain a short-lived participant token scoped to the authorized room. The API secret and the PC's HUD bootstrap token stay on the PC.
2. Connect to the approved signaling endpoint and subscribe to the worker's reply audio. Validate a separate ICE path for the advertised RTC address and ports. The current PC loopback endpoint is reachable only from the PC.
3. Publish the mic after permission and capture handoff succeed. Expose join status, mute, and stop in Compose.
4. On stop or terminal failure, unpublish, disconnect, release audio focus and capture, and stop the foreground service. Resume the wake-word listener when its original conditions still allow it.

## Microphone ownership and foreground service

- Treat idle wake-word detection and live transmission as exclusive microphone owners. On intentional start, pause the wake-word listener and await confirmed mic release before publishing. On teardown, await confirmed room capture release before restarting detection.
- Keep the active room and capture lifecycle in a microphone foreground service. Use the microphone service type and applicable foreground-service and recording permissions. Start from an Android-permitted state and show the ongoing notification and a stop action.
- Handle blocked background starts by routing the user through a visible start action. A wake event must honor mic permissions, current app state, and Android's foreground-service restrictions before starting live capture.
- Tie join and reconnect results to the active session so a late callback cannot reopen the microphone after stop. Keep the service and Compose state synchronized across recreation, route changes, and connection loss.

## Private connectivity

- Evaluate Tailscale for access to the home PC. Define a TLS signaling endpoint and a reachable RTC node address. Restrict them to authorized tailnet clients with both tailnet policy and Windows Firewall.
- Verify token validity and room grants independently of network reachability. Keep the Jarvis HTTP service and worker bridge local to the PC.

## Integration notes

- The Android owner will add the Gradle dependency and wire the Compose, service, and wake-word lifecycle after token issuance and networking are defined.
- Use JUnit for lifecycle transitions and repeat the [hardware checks](TEST_PLAN.md) for the supported Android devices and audio routes.
- Pair failure states with the app's existing voice behavior where available, after releasing the LiveKit microphone lease.
