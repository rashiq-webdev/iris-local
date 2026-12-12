# Beta 2: what only the owner can do or decide

Updated 2026-12-12. Local HEAD is 53+ commits ahead of origin; nothing is pushed, published, merged or tagged.

## Approvals
- [x] 2026-12-12 (owner approved): pushed `feat/aurora-android-ui` to the private origin and fast-forwarded `origin/main` onto it (no merge commit, no conflicts). Local `main` moved to the same commit.
- [x] 2026-12-12: public repository updated (fresh-history export, privacy check 0 findings, one "Iris update" commit pushed to `rashiq-webdev/iris-local` main). The check caught a phone model number in a doc first; removed.
- [x] 2026-12-12: Beta 1 release v2.0.0-beta.1 edited: SHA256SUMS.txt no longer lists the AAB that was never attached (installer and APK hashes unchanged), and the notes now say the clean-machine test found defects in that installer. The unlock wording was already correct.
- [ ] Any tag, a new release, code signing (needs a SignPath account; not possible from here).
- [ ] Installing a new release on your devices (done only on request: the phone has today's build with your wake model).
- [ ] History rewrite for commit f3586a6 (`testing/lab/run_asr_norm.sh` has machine paths): offered, not answered.

## Security hygiene
- [ ] Rotate the credentials that were exposed outside Git: Stitch, Kaggle, DuckDNS, and the AppVeyor API token (pasted in chat).
- [ ] Delete the AppVeyor project `rashiq-webdev/iris-local` if you no longer want it (its settings hold the last test script, no secrets).

## Decisions
- [ ] Code signing (SignPath application, `docs/release/SIGNING_RUNBOOK.md`); Beta 2 is unsigned until then.
- [ ] What a CPU-only PC should show during the first answer, which took about 5.6 minutes in the clean-VM test.
- [ ] Hey Iris v4 in the public APK: currently not bundled; public builds have no wake word.
- [ ] Encoder provenance for the bundled wake-word encoder models.

## Things to try on your own devices (I could not)
- [ ] One Iris Live call and one cloud-brain reply on the phone (libraries were updated for security).
- [ ] The phone's listener process: 1.4 GB native memory, 30-90 % CPU, killed by the system twice in 20 minutes (`docs/testing/ANDROID_PERF_SAMPLE.md`). Say when you want the regression check and memory profile.
- [ ] A real clean Windows PC (not a hosted VM): click through the wizard, read the offline Help Center, GPU speech.
- [ ] 24-hour unplugged battery runs.

## Real people
- [ ] 3-5 non-technical testers on the main journeys; a native Tamil reader (screens and the two help articles); consenting speakers for real-room English/Tamil/mixed speech, soft-spoken and far-field; Hey Iris in a real room with a long false-trigger run. Full list: `docs/testing/REMAINING_HUMAN_VALIDATION.md`.
