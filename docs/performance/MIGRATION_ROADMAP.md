# Migration roadmap

Follows the brief's order; each step is gated on a measured gain with no functional or security regression.

1. P0 baseline: the video worker is done (BASELINE_BENCHMARKS.md). Next: the audio workers, input capture, file
   transfer and idle CPU.
2. P1 video: the capture proof of concept is done and promising. Next: GPU-resident frames into NVENC, then a
   supervised worker speaking the current protocol (done, step A: behind `video_engine`, off by default), then the
   owner acceptance tests (mouse pointer, identity, Android decode, lock screen) and a full-pipeline comparison.
3. P2 audio: only after the baseline shows a bottleneck. Tamil speech-recognition reliability comes first and is not a
   Rust problem (the recogniser returned empty text for synthetic Tamil speech in the Live tests).
4. P3 input and system monitoring, P4 file transfer and IPC: only where profiling shows a meaningful gain.
5. P5 production: regression tests, hardware matrix, installer packaging, security review and public documentation.
