# Parked patches

`privacy-hardening-e1.diff` (+ `test_privacy_hardening.py.txt`): Codex's fix (2026-11-30, fix round E) for the
overnight security review's Privacy Mode findings: lock before restoring the screens, timeouts on every display/
lock/audio call (run in a child process with a deadline), the watchdog no longer treats an unreadable journal as
off, atomic heartbeat, periodic audio-restore retries.

Not merged, because:
- 18 existing Privacy Mode tests fail with it (they fake the display layer directly; the patch moves every call into
  a child process), so the tests need reworking with it;
- as written, an unreliable screen or lock reading keeps the session "ending", and each retry locks Windows again
  if it isn't locked: after the owner unlocks, the watchdog could lock the PC again every second.
Next step: rework it so a retry never re-locks after a confirmed lock in the same session, update the tests, then
try it on the PC with the owner present (Privacy Mode on, unplug/recover, crash recovery, speaker mute).

Superseded 2026-11-30 07:14 by a second Codex attempt (g1) that keeps calls in-process, requests the lock at
most once per session and passes all existing tests (order assertions updated to lock-then-restore). Kept here for
reference only.
