# System performance (Phase 4): where the background CPU goes, and what was changed

Branch `system-performance`, started from main 082974c. Measured 2026-12-06 on the owner's PC. All numbers are from the
scripts named below, run identically before and after, one at a time under the shared bench lock. Nothing here is a
claim about the video pipeline, and no number is carried over between different pipelines.

## Method

| Tool | What it measures |
|---|---|
| `scripts/perf_idle_sampler.py --seconds 60` | The server's own loops and web app in-process on a spare port with a temp data folder; three 60 s phases (idle, a desktop on `/api/v1/events`, desktop + phone polling `/api/v1/status` every 3 s); per-thread CPU and stack sampling. The sampler's own cost is reported separately; "without the sampler" is the server's cost. |
| `scripts/perf_snapshot_bench.py --runs 40` (new) | Wall and CPU time of one `/api/v1/status` snapshot and of each piece in it. |
| `scripts/perf_transfer_bench.py --mb 128` (new) | Upload through `connect_files` (start, chunks, SHA-256 finish) at three chunk sizes. |
| `scripts/perf_reindex_bench.py --files 3000` (new) | The 10-minute memory reindex: first index, then the no-change pass. |
| `scripts/thread_cpu_watch.py` | Read-only look at the owner's live server (60 s: 9.6% of a core with a desktop, a phone and other agents active, 110 threads; not a clean idle figure, so it is not used for before/after). |

Windows CPU time has about 15.6 ms granularity, so sub-millisecond pieces are compared by wall time.

## Findings

1. **The idle loops are not a problem.** With nothing connected the server uses 0.68% of one core (0.73% after the change,
   same noise). The loops (`gpu_loop` 30 s, `claude_retry_loop` 5 s, `codex_loop` 10 s, push watcher 2 s, metrics 4 s only
   while a client wants them) each cost a few ms per tick. Not changed.
2. **The cost that scales with clients is the status snapshot.** Each poll (every 2.5 s per desktop WebSocket, every 3 s per
   phone) rebuilt state from disk. In one snapshot, `folder_trusted` re-parsed `~/.claude.json` and resolved every project
   path once per Claude Code row (about 15 ms for four rows); `session_home` globbed `~/.claude/projects/*/` for each row;
   `_cloud_status` and the lock-screen status read Windows Credential Manager each time.
3. **File transfer is not CPU-bound on the PC.** The phone sends 4 MB chunks (`ShareUpload.CHUNK`); the server path handles
   that at about 2 ms CPU per MB. Only very small chunks hurt.
4. **The memory reindex is already incremental** (mtime and size) and only runs when a folder is indexed.
5. **The biggest real battery cost is on the phone**, not the PC (see "Android wake word").

## Changes (Python only; no Rust was justified by any profile)

* `tools_misc.folder_trusted`: the parsed trusted-folder set is cached and keyed on `~/.claude.json` size + mtime_ns, so a
  granted or revoked trust shows on the very next call. A missing or broken file is still "not trusted".
* `tools_misc.session_home`: a session's starting folder (the first `cwd` in its transcript, which never changes) is cached
  for an hour; a miss is retried after 15 s; at most 256 entries.
* `secret_store.has_secret`: the answer is cached for 10 s and dropped immediately by `set_secret` and `delete_secret` in
  this process. Secret values are never cached and never leave Credential Manager. A key stored or removed by another
  process shows within 10 s.

Security and behaviour: no check was loosened. Trust is still read-only and still re-evaluated whenever the trust file
changes; the lock-screen, camera and permission code is untouched. The one visible difference is the 10 s bound above.
Tests: `tests/test_perf_caches.py` (9) cover trust granted/revoked, broken file, parse-once, sibling folder, session-home
hit/miss/bound, key presence with write/delete invalidation and expiry.

## Results (before, then after; same commands)

Snapshot bench (median wall ms per call, 40 runs):

| Piece | Before | After |
|---|---|---|
| whole `live.snapshot()` | 14.02 | 6.89 (p95 9.75) |
| `folder_trusted` x4 | 15.10 | 0.78 |
| `session_home` x4 | 1.76 | 0.001 |
| `_cloud_status` | 3.02 | 1.42 |
| `secure_screen` status | 2.36 | 1.54 |

(The pieces are not additive: the first whole-snapshot call also includes its own overhead, and `folder_trusted` was
measured on four rows.)

Idle sampler, server CPU as a share of one core without the sampler, 60 s phases:

| Phase | Before | After |
|---|---|---|
| idle | 0.68% | 0.73% (unchanged within noise) |
| desktop connected | 2.29% | 0.96% |
| desktop + phone polling | 3.75% | 1.48% |

This is one run each, on a machine used for other work in between; treat the ratio (about 2.4x less) as the finding and
the exact percentages as approximate. The sampler's `MainThread` figure (about 65% of a core) is the sampler itself.

Upload through `connect_files` (128 MB, on disk, SHA-256 verified; one run):

| Chunk | Write MB/s | CPU ms/MB (write) | Total MB/s incl. verify |
|---|---|---|---|
| 256 KB | 64.7 | 14.2 | 58.9 |
| 1 MB | 219 | 4.2 | 165 |
| 8 MB (phone uses 4 MB) | 701 | 1.2 | 328 |

Per-chunk cost is about 3.5 ms (metadata load, share re-resolution, reopen for append), which is irrelevant at 4 MB. The
network, not the PC, limits real transfers. Not changed.

Memory reindex (3000 text files, embeddings off): first index 41.1 s wall but 10.6 s CPU (SQLite commits per file wait on
disk); the no-change pass that runs every 10 minutes 133 ms wall (0.02% of a core). The first index holds the memory lock
for its whole run, so searches wait during it. Possible later change: commit per batch of files. Not done: it only matters
once per folder and changes transaction behaviour.

## Android wake word (analysis only, nothing measured or changed in this branch)

`ListenPolicy.kt` records the owner's own measurement from 2026-12-01: the two wake models used 27.6 min of CPU in 2 h 21 min
on battery (about 20% of a core), plus a wake lock that stopped the phone sleeping. The fix already shipped: listening
pauses when the screen is off and the phone is not charging (and during Battery Saver or muting), except while a call, the
microphone page or a reply is active. `WakeDetector.accept` runs the LiveKit model on every frame and, in debug builds,
the three openWakeWord models every 80 ms with no silence gate. The next saving would be skipping inference during
silence. That is not a cheap change: both models keep rolling windows, so skipping frames can lower the detection rate,
and it needs a before/after false-reject and false-accept measurement on the real phone with real speech. Not attempted
here; recommended as a separate, device-tested step. A fresh `dumpsys batterystats` comparison on the phone would also be
needed to put a figure on it.

## Not changed on purpose

Idle loop periods (negligible), the metrics loop (only runs when a client asks), the claude agents cache (already 15 s),
upload code, reindex, and anything Rust. No profile showed a Python hotspot big enough to justify a native rewrite.

## Remaining limitations

Single runs on a shared machine; the live server's own CPU with a real phone was not re-measured after the change (the
server was not restarted from this branch); wake-word cost not re-measured; `settings` is still read from SQLite on each
snapshot (about 1 ms across the status pieces).
