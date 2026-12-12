# Remaining human validation

Automated and simulated results never close these.

- 3-5 nontechnical people completing the main journeys (Phase 9).
- A native Tamil reader reviewing wording, grammar and tone (Phases 8, 9).
- Real people speaking to IRIS in English, Tamil and mixed speech, in a real room, for ASR and latency (Phase 8).
- Hey Iris on a real phone in a real room with real TV, music and conversation, including a long false-trigger run (Phase 7).
- 24-hour unplugged battery runs (Phase 6).
- A real clean Windows PC (not a hosted VM) installing from the published installer and from the Beta 2 installer, with the on-screen wizard clicked through by a person, the offline Help Center read, and, where the PC has one, a GPU (Phase 2). The hosted-VM script runs pass (WINDOWS_SANDBOX_REPORT.md) but cannot show these.
- The first local AI answer takes about 5.6 minutes on a 2-vCPU, no-GPU PC: a person should judge whether the progress display or warning is acceptable.
- On the phone: Iris Live (LiveKit) and the cloud brain after the dependency security bumps (unit tests and the build pass; not run on a device).
- Soft-spoken and far-field speakers on real devices: the speech gate drops very quiet audio (`VERY_QUIET_RMS`); the FLEURS benchmark cannot show whether real soft speakers are silenced (`VOICE_BENCHMARK_REPORT.md`).
- Tamil recognition judged by a native speaker on real recordings: 0.68 WER / 0.50 CER on read FLEURS speech, 61 of 100 clips tagged English (`VOICE_BENCHMARK_REPORT.md`); the long-clip empties are undiagnosed.
- Online journeys on a real PC with the real app: successful pairing from a real QR code, replies, files, Iris Live. The persona and mock-PC runs covered the paired-but-unreachable state only, and never sent a real request.
- A person (not an AI) trying the usability fixes made after the persona runs: status wording, Stop Iris, pairing, Help "Start here", Privacy and data (`SYNTHETIC_USABILITY_REPORT.md`).
- The Windows desktop app and the website through persona-style journeys (no WebDriver harness yet).
- Tamil screens: the native Android screens have no Tamil yet (about 280 strings), and the two Tamil help articles are unreviewed.
