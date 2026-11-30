# Jarvis Live security review

The trust boundaries are the voice client, the LiveKit room and media listeners, the privileged worker and token issuer, and the loopback Jarvis service. A participant may send untrusted speech or attempt to join or publish outside its session. Processes that obtain service credentials could impersonate trusted components.

## Credentials and room isolation

- The LiveKit API key and secret are service credentials. Keep them in the owner-only runtime configuration and limit access to trusted server-side processes. Exclude credentials from source, client bundles, command examples, and logs.
- Mint short-lived participant tokens after authenticating the caller and authorizing the specific room. Bind tokens to an intended room and identity. Grant only the publish and subscribe actions needed by that client, with no administrative grants.
- Assign a distinct room per session. Bind dispatch to the intended room and reject cross-room access. Test expiry and identity collisions, and define how active participants are removed when a session closes. Token expiry alone should not be the room teardown mechanism.
- Keep the local HUD bootstrap token and Jarvis bearer session on the owner's PC. Authenticate the local bridge and authorize downstream operations through the existing permission broker. Speech is untrusted input. A valid room token does not approve a Jarvis tool call.

## Network exposure

- HTTP signaling currently listens on `127.0.0.1:7880`. RTC TCP was observed on all interfaces at `7881` despite `bind_addresses`. The configured RTC UDP range is `50100-50200`; verify the effective UDP bindings and reachability.
- Set `rtc.node_ip` explicitly. An advertised ICE address controls what peers try to reach. Confirm the socket bindings and enforce the intended interface and source scope with Windows Firewall.
- For Android, evaluate Tailscale-restricted signaling and media access. The phone cannot reach the PC's loopback listener directly. Choose an authenticated, TLS-protected signaling path and a reachable RTC address, then verify tailnet policy and Windows Firewall from allowed and denied peers.
- Keep Jarvis on loopback. Tailnet membership and LiveKit grants serve different checks, so require both network authorization and a valid room grant.

## Audio and logs

- The PoC plans no recording or egress. Process audio in memory and discard buffers on cancellation and disconnect.
- Log lifecycle events, outcome categories, and timings. Exclude raw audio, transcripts, prompts, response text, secrets, authorization headers, and participant JWTs. Check SDK and server debug output for the same exclusions.
- Treat voice content sent to the Deep brain under the existing privacy guard as a distinct data flow. Deep is selected only on user request.

## Open items

- Review the token issuer and worker authentication, then test least-privilege grants, expiry, cross-room denial, and session teardown.
- Verify effective listener exposure over loopback, LAN, and Tailscale, including signaling and ICE reachability and any firewall exceptions.
- Verify room cleanup, buffer disposal, and log redaction on interruption, disconnect, and restart. Decide log retention and credential rotation procedures before broader use.
