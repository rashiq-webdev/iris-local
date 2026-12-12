# Beta 2 implementation status

Branch `feat/aurora-android-ui`, local HEAD 8d8f7ef (53 commits ahead of origin; **nothing pushed, nothing published**). Updated 2026-12-12.
Evidence labels: unit / emulator / physical-device / hosted-CI-VM / AI-simulated / human. "Done" never means human-validated.

| Area | State | Evidence label | Where |
|---|---|---|---|
| Windows install, uninstall, reinstall, restart | Pass (Beta 1 and Beta 2 candidate) | hosted-CI-VM | WINDOWS_SANDBOX_REPORT.md |
| Beta 1 to Beta 2 update | Pass after the install.ps1 folder-swap fix | hosted-CI-VM | same |
| Ollama install, model download, first answer | Pass after two fixes (catalogs in payload, Ollama listener start). First CPU answer 335 s | hosted-CI-VM | same |
| Beta 1 defects found | 4: missing catalogs, slow Ollama download, uninstall leaves server task, update race (all fixed in Beta 2 code) | hosted-CI-VM | CLEAN_INSTALL_TEST.md |
| On-screen wizard, offline Help Center rendering, GPU, microphone, restart persistence on a clean PC | **Not tested** | - | REMAINING_HUMAN_VALIDATION.md |
| Dependency audits: npm, Rust (2), Python, Android | 0 known vulnerabilities after the Android pins; 7 Rust warnings (unmaintained/unsound/yanked crates) listed | tool scans | BETA2_ACCEPTANCE_REPORT.md |
| SBOM | One CycloneDX file, 1035 components, every library has a declared licence (not a legal review) | generated | docs/release/sbom/ |
| Hey Jarvis model in public APK | Excluded from builds; encoder provenance still open | build-verified | BETA2_SECURITY_REVIEW_PHASE1.md |
| Live PC screen: zoom overlap, wrong clicks, one-finger pan/scroll | Fixed and installed on the owner's phone; owner confirmed clicks work | physical-device (owner) | commit 23c0993 |
| Phone listener process (wake word, orb) | **Open finding**: about 38 % of a core on average, 1.4 GB native memory, killed twice by the system in 20 minutes; cause and regression status unknown | physical-device sample | ANDROID_PERF_SAMPLE.md |
| Android unit tests | 704 pass, 0 fail | unit | gradle `testDebugUnitTest` |
| Android personas / usability | Run on emulator with a mock PC | AI-simulated | SYNTHETIC_USABILITY_REPORT.md |
| Voice, Tamil, wake word | Benchmark numbers only; "Hey Iris" v4 not bundled | benchmark corpus | VOICE_BENCHMARK_REPORT.md, TAMIL_LOCALIZATION_REPORT.md, WAKEWORD_LAB_STATUS.md |
| Aurora parity | Matrix written | emulator | AURORA_PARITY_MATRIX.md |

## Needs the owner (nothing below was done; full list in OWNER_CHECKLIST_BETA2.md)
Approve push to origin, public-repo sync, release edits and the final merge; fix the Beta 1 release notes (lock/unlock wording) and the SHA256SUMS/AAB mismatch; decide code signing; rotate the Stitch, Kaggle, DuckDNS and AppVeyor credentials; decide the CPU-only first-answer experience; run the human validation list.
