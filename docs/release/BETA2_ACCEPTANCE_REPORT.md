# Beta 2 acceptance report (in progress)

Revision: branch `feat/aurora-android-ui`, local HEAD 39dcbc3 + uncommitted testing scripts. Nothing here is published or pushed.
Status categories: Implemented / Unit-tested / Emulator-tested / Physical-device-tested / Synthetic-user-tested / Human-validated / Blocked / Not tested.

| Area | Status | Evidence |
|---|---|---|
| Clean Windows install (Beta 1), installer layer | Automated-VM-tested (AppVeyor, Server 2019): install, launch, restart, uninstall, reinstall pass | docs/testing/WINDOWS_SANDBOX_REPORT.md |
| Clean install, set-up script to first AI answer (Beta 2 candidate) | Hosted-CI-VM-tested: passes (first CPU answer 335 s). On-screen wizard clicks **not tested** | WINDOWS_SANDBOX_REPORT.md |
| Beta 1 to Beta 2 update | Hosted-CI-VM-tested: passes after the install.ps1 swap fix | WINDOWS_SANDBOX_REPORT.md |
| npm dependency audit (desktop, website, testing/lab) | Done, 0 vulnerabilities each | `npm audit` 2026-12-11, output in lab-runs/secscan |
| Rust audit, native workspace | Done, 0 vulnerabilities, 0 warnings | `cargo audit`, advisory db 1641 entries |
| Rust audit, desktop (Tauri) | Done, 0 vulnerabilities; 7 warnings (5 unmaintained: chrono 0.4.45, proc-macro-error, zbus_names, zvariant, zvariant_derive; 1 unsound: glib 0.18.5 RUSTSEC-2024-0429; 1 yanked: sha2 0.11.2) | Transitive Linux/Tauri crates mostly; review before release, nothing exploitable shown |
| Python audit (pip-audit) | Done, 0 known vulnerabilities in 154 installed server packages | pip-audit against the server venv, 2026-12-11 (checks PyPI advisories; installed versions only, not a full licence audit) |
| Android dependency audit, licence inventory, SBOM (Android, native Rust, desktop Rust, Python, npm) | Done 2026-12-12. 142 Android artifacts checked against OSV: 4 libraries had 18 advisories (Jackson 2.19.4, protobuf-javalite 3.22.0, OpenTelemetry 1.62.0); fixed by pins (Jackson 2.21.7, protobuf-javalite 3.25.5, OpenTelemetry 1.67.0); re-scan 0 advisories. 704 Android unit tests pass; APK builds | docs/release/sbom/iris-full.cdx.json (1035 components, all libraries carry a declared licence), docs/testing/evidence/android-releaseRuntimeClasspath-2026-12-12.txt |
| Hey Jarvis ONNX removal | Done in the build (asset ignore rule; verified absent from the fast APK). Encoder provenance and the AAB/SHA256SUMS discrepancy: **owner decision / not done** | android/app/build.gradle.kts; BETA2_SECURITY_REVIEW_PHASE1.md |
| Windows UI smoke (existing install, read-only navigation) | Synthetic/automation tested | docs/testing/WINDOWS_UI_TEST_REPORT.md |
| Physical GPU, microphone, real phone, restart persistence on clean PC | **Not tested** | Need hardware or persistent VM |

Remaining owner actions: choose a Windows test environment (Pro upgrade, second PC or VirtualBox), rotate the Stitch, Kaggle and DuckDNS credentials, and approve any push, publish or install.

## Windows clean-machine acceptance (2026-12-12)

Hosted-CI-VM evidence (not a physical PC): Beta 1 as published has four defects (missing model catalogs, slow Ollama download, uninstall leaves the server task, update swap race).
The Beta 2 candidate (unsigned, local commits up to c93fbf8) passes the full clean-install, update, Ollama, model-download and first-answer sequence on CPU.
First CPU answer takes about 5.6 minutes on a 2-vCPU VM: needs a progress/warning decision. Open: signed build, on-screen wizard walk-through, GPU and real-PC runs.

## Android dependency scan details (2026-12-12)

Method: `gradlew :app:dependencies --configuration releaseRuntimeClasspath`, every resolved Maven coordinate queried against OSV (public package names and versions only).
Before: jackson-core 2.19.4 (GHSA-72hv-8253-57qq, -7hhh-6rmp-j9qf, -p6pp-m3f8-5c89, -r7wm-3cxj-wff9), jackson-databind 2.19.4 (12 advisories, 6 high), protobuf-javalite 3.22.0 (GHSA-735f-pc8j-v9w8), opentelemetry-api 1.62.0 (GHSA-ccrj-gw8r-854m).
Jackson comes in through anthropic-java (the optional cloud brain on the phone), protobuf and OpenTelemetry through the LiveKit SDK. After: 0 advisories in 142 artifacts.
Installed on the owner's phone 2026-12-12 (fast build, compiled): the app starts and no crash from IRIS appears in the phone's crash log. Iris Live (LiveKit) and the cloud brain with the bumped libraries were **not exercised**: the owner should start an Iris Live call and one cloud-brain reply once before release.
