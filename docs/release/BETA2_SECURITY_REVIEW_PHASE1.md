# Beta 2 sprint, Phase 1: security and release review of Beta 1

Date: 2026-12-10. Reviewed: the published GitHub release v2.0.0-beta.1 on rashiq-webdev/iris-local (published 2026-12-10 07:15 UTC,
marked pre-release) and the public repository clone. Read-only: nothing was changed, published or deleted. No credential value is
printed here.

## Verified

| Check | Result |
|---|---|
| Installer SHA-256 | Downloaded file equals the release digest and SHA256SUMS.txt (e2b48e94...5617). |
| APK SHA-256 | Downloaded file equals the release digest and SHA256SUMS.txt (07ed0935...e013). |
| APK signature | Verifies with APK Signature Scheme v2 (one signer). Certificate: CN=Jarvis, O=Jarvis open-source project. SHA-256 of the certificate: a66322d1baeaf84d68724757090286208dc4d6165c428e6ad3510bfbbe9f45a1. Record this; every future update must carry the same certificate. |
| Secrets in the working tree | Pattern scan (Google, GitHub, OpenAI-style keys, private-key blocks) of the public clone finds only two test strings that look like fake `sk-` fixtures for redaction tests (ProductivityActionsTest.kt, test_api_v1.py). Not real credentials. |
| Secrets in private history | `git log --all -G` for Google/Stitch key shapes finds 0 commits. The Stitch key exposure is therefore not in the repository; it was exposed outside Git (chat, console). |
| Key and certificate files tracked | Only test fixtures (android/app/src/test/resources/pair-cert-a.p12, pair-cert-b.p12) and code (Secrets.kt, secret_store.py). |
| Privileged unlock helper | unlock_agent.py (stores the Windows PIN, runs as SYSTEM) and scripts/setup-unlock.ps1 are not in the installer payload or the public repo. The server-side client (jarvis_core/unlock.py) ships but only talks to that helper; without it the endpoint answers "Unlock isn't set up on this PC". Actions pass the permission check `pc.unlock` / `pc.switch` first. No Windows authentication, UAC or secure-desktop bypass is shipped. |

## Findings (need owner decisions; nothing was changed)

1. **The release notes advertise PC lock, unlock and switch user (line 5), which cannot work for a public user.** The SYSTEM helper is deliberately excluded, so a public install can only ever show "not set up". Correct the notes: lock works; unlock and switch user need the owner-only helper and are not part of the public build. Editing a published release needs your approval.
2. **SHA256SUMS.txt lists app-release.aab, but no AAB is attached to the release.** Either attach it or regenerate the list for the attached files.
3. **The APK contains `assets/wakeword/hey_jarvis_v0.1.onnx` (1.27 MB) that nothing in the source loads** (the code loads `hey_iris.onnx`). It is a LiveKit wake-word model under Apache-2.0 (LIVEKIT_NOTICE and LIVEKIT_LICENSE ship), so there is no licence problem, but it is dead weight and contradicts "no wake-word model". The three files in that folder are git-ignored, so the APK is not reproducible from the repository alone: record where the encoders (embedding_model.onnx, melspectrogram.onnx) come from and their hashes, and drop hey_jarvis from Beta 2.
4. **The APK certificate is named "Jarvis".** Harmless (compatibility identifier), and changing it would break updates. Leave it.
5. **Not produced for Beta 1: SBOM, vulnerability scan, AAB attachment.** Phase 13 produces them for Beta 2.

## Owner actions

- Revoke and rotate the Stitch, Kaggle and DuckDNS credentials at their providers (open since earlier).
- Decide on findings 1 and 2.

## Not covered yet

Dependency vulnerability scan (npm audit, cargo audit, pip-audit, Gradle), full licence inventory, unpacking the installer in a clean VM for a privacy scan (the privacy scan of the build output was clean), and the specialist lock-screen review beyond the above.
