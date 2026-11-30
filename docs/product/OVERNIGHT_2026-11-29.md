# Overnight plan, 2026-11-29 → 30

The owner is asleep. Rules for the night: commit only after the full suites are green; **no push, no public sync, no
release, no website deploy** until the owner says so in the morning; no GPU-heavy runs (benchmarks that load models);
no paid services; Codex (gpt-6.2-astra for complex work, gpt-6.2-sol for routine) does the implementation once its
usage limit resets (~02:03), Claude reviews, tests and merges.

## Before Codex is back (Claude)

1. Run `scripts/acceptance_check.py` and `scripts/security_check.py` on the branch; fix what they show.
2. Check the reinstalled Jarvis Desktop by hand (CDP): Chat shows the model that answered, the Deep toggle survives
   switching views, Models shows the everyday-model card.
3. Prepare batch D briefs from the current code (privacy-scanned).

## Batch D (Codex, from ~02:05)

| ID | Model | Task |
|---|---|---|
| d1 | astra | Wire `brain_fit` after `gpu.make_room`; never refuse a turn (review rules from batch C) |
| d2 | astra | Remote desktop: ACK window size as a setting + per-viewer query param (default unchanged: 3), so the morning test can compare 3 vs 6 vs 10 on the phone |
| d3 | astra | C11 input sharing, server side: session start/stop routes, `input_share` grant, events to the device over the existing feed, release rules; no Windows hooks enabled |
| d4 | astra | Second security review of batch C as merged (privacy_mode, connect_lan, screen stats, prompt layout, security fixes) |
| d5 | sol | Android native shell: icons in the bottom bar, loading/empty/error states, AI screen shows which model answered |
| d6 | sol | Website docs for the new features (Deep toggle, everyday model, remote toolbar, Connect AI tools, Privacy Mode audio), accurate wording only |
| d7 | sol | CHANGELOG "Unreleased" brought up to date from IMPLEMENTATION_STATUS |
| d8 | sol | Desktop: Privacy Mode view shows the speaker mute state and what recovery will do |

Then: review each diff, fix review findings (Codex fix round if it has quota), full suites, commit, update
IMPLEMENTATION_STATUS.md. Repeat with a batch E from what's left if time and quota allow.

## Needs the owner (morning)

- "push main to GitHub now" (then server restart, Desktop reinstall, public repo sync).
- Phone: wireless debugging on → install the debug APK; live view to read the new fps/decode/link numbers and try
  the ACK window values; native app Pause; toolbar; Talk; one-breath preroll.
- GPU: OK to load the 9B model for `scripts/bench_prompt_cache.py` (old vs new prompt layout).
- Privacy Mode on the real PC (speaker mute, two monitors, crash recovery).
- Codex/ChatGPT plan limits; GitHub billing; Windows Sandbox (admin); release approval.

## Log (filled in during the night)

- 23:00 Acceptance check on the real installer and debug APK: Python, desktop (vitest + tsc), Android unit tests,
  version match all passed; privacy scan: installer clean, debug APK has the owner's address and a build path
  (expected for debug builds; release builds remove them). `scripts/security_check.py`: all ok.
- 23:00 Installed Jarvis Desktop checked over CDP: Models shows the Fast brain card (qwen3.5:9b selected, ~5.9 GB,
  Select/Load) against the real Ollama; Chat's Deep toggle is disabled while Colibri isn't running (no reason shown:
  fixed in d9).
- 23:00 Android 15 emulator (new AVD `jarvis_test`; the owner's other AVDs untouched): the debug APK installs and runs,
  the setup guide opens by itself on a fresh install, offline phone mode works, no crashes. The emulator can't reach
  the PC (no Tailscale; the app only accepts HTTPS addresses), so the native screens weren't reached; the emulator was
  NOT paired with the owner's Jarvis.
- 02:06-02:12 Batch D (9 Codex agents): all merged after review (e2e8605). d4 review -> fix round E.
- 02:15-02:25 Round E (5 Astra agents): e2-e5 merged with review changes (9798d8d); e1 (Privacy Mode) parked in
  docs/product/patches (breaks 18 tests; can re-lock Windows on a bad reading).
- 02:30 Emulator smoke test of the new APK: installs, starts, no crash.
- 02:30 Codex usage limit until 07:06; the Privacy Mode redo (g1, with the reviewer's constraints and the existing
  tests) is queued for 07:08.
- Not done tonight (needs the owner): push + deploy + public sync, phone tests (ACK window 3/6/10 via ?ackwin=N,
  native app, Pause, toolbar), prompt-cache benchmark (loads the 9B model), Privacy Mode on the real PC.
- 07:08-07:20 g1 (Privacy Mode redo, Astra): merged after review; 11 order assertions updated to lock-then-restore
  (intended); Python 689 OK. Still needs the supervised test on the PC (Codex's list: unlock during a display retry
  must stay unlocked; Win+P during activation; one monitor unplugged; a muted headset reconnected).
