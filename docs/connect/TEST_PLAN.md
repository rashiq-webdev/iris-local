# Jarvis Connect: test plan

## Levels (only real results are reported)

1. **Unit:** Python unittest (`tests/`), vitest (`desktop/src`), Kotlin JVM (`android/app/src/test`).
2. **Integration:** Starlette TestClient against `build_app()` with isolated data folders. Real HTTP for local servers. Transfers against real files in temporary folders.
3. **Security regression:** `scripts/security_check.py`, which includes the permissions inventory. It gets one test per device capability (refused without the grant, allowed with it) and revocation tests (streams closed, sessions ended).
4. **Hardware:** on this PC and the paired phone, recorded in COMPATIBILITY_MATRIX with the date and result. UI Automation drives the desktop app; ADB drives the phone where possible; the owner does what needs a person (speaking, granting Android permissions, watching the physical screen).
5. **Performance:** scripts that print measured fps, latency, CPU/GPU/VRAM and throughput into PERFORMANCE_REPORT.

## Required scenarios and where each is covered

| Scenario | Level |
|---|---|
| Pairing, revocation, unauthorized access refused | unit + integration + hardware |
| Per-device capability grants | unit + integration (each capability) |
| Remote desktop connect, input, monitor switch, profile change, reconnect | integration + hardware + performance |
| Privacy Mode: physical display protected, multi-monitor, disconnect, crash, sleep/wake, lock/sign-in | unit (topology logic with fake displays) + **hardware, watched at the PC** |
| Large and interrupted transfers, conflicts, integrity | integration (real files up to multiple GB) + hardware |
| Clipboard loops, notification redaction | unit + hardware |
| Phone mirroring | hardware |
| Emergency stop ends every Connect stream and input | integration + hardware |
| Concurrent AI and streaming | performance |
| Existing Jarvis regression (voice, agents, wake word, remote view) | all existing suites after every milestone |
