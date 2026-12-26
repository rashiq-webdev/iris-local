# Beta 5: readiness checklist

State on 2026-12-25. "Done" means it was run and seen, with the evidence named. Nothing here is published.

| # | Check | State | Evidence or what is missing |
|---|---|---|---|
| 1 | Clean-machine install, start-up repair, uninstall, update from Beta 1 and Beta 4.1 | Done | Installer `59d8aa42…8bba18` (from `87d9e46`), 42 steps in two runs, 0 failures: `docs/testing/evidence/appveyor-beta5-pin-rule-2026-12-26.txt`. The temporary link is deleted |
| 2 | Security review of 2026-12-24, items 1 to 8 | Done in code | Tests only. Owner decision of 2026-12-25: whoever only knows the PIN can refuse a waiting action but not approve it |
| 3 | Full Windows test suite on the final commit | Done | 4,202 tests on the final code, 0 failures, 64 skipped |
| 4 | Linux tests on the final commit | **Open** | Run with the next public push |
| 5 | Desktop, Rust, website and Android tests | Done | Android at `f034712`: 761 (1 skipped: the owner's wake model). Desktop on the final code: 431. Rust and website were not changed since their last run (9 Rust tests, website build and checks) |
| 6 | Benchmarks compared with the earlier code, no step backwards | Practice tasks: level; 9B **not finished** | The owner chose the published 4.1 agent plus the safety rule. One run each, against 4.1: `qwen3.5:2b` 33 and 31 of 45, `qwen3.5:4b` 42 and 41 of 45, `qwen3.5:9b` 15 and 15 of the 16 tasks both ran (stopped: too little free memory on the test PC). No unseen-test score exists for this combination |
| 7 | Independent test set | Done, result not good | `heldout3`, one run per model and version. Spent |
| 8 | Memory stays inside the limits with each local model | Done for round 3 | All three models finished; lowest free RAM 3.4 GB; see the round 3 report. On a PC busy with other programs the test stops itself at the limit, as designed |
| 9 | Installers built from a clean checkout, SHA-256 recorded | Done | From `87d9e46`. Windows `59d8aa42…8bba18`, Android `badfa8e7…6b4b12` |
| 10 | Privacy and secret scan of the installers and of the public copy | Installers done, public copy **open** | 0 findings in the installers. The public copy is scanned at export |
| 11 | "What was tested" filled in in the release notes | Done | |
| 12 | Try it by hand on Windows 11, with real clicks and a graphics card | **Owner** | The hosted machine is Windows Server without a graphics card |
| 13 | Code signing | Not done | Windows shows "unknown publisher"; said in the notes |
| 14 | Android app | Works on the owner's phone, **taps not tried** | A private build of the same code (test key, the owner's wake model) went over Beta 2 on Android 16 with its data kept, and the phone reached the PC afterwards. With `f034712` the live view ran over home Wi-Fi (33 ms, nothing on the tunnel). The on-phone model stays out of memory until needed (1.8 GB to 72 MB); its loading, and taps in the live view, have not been tried on the phone. Pairing a new phone is still untested. The public file has the same signing key as the published Beta 2 file |

## Needs the owner's yes, each on its own

1. (Done 2026-12-25, with the owner's yes) Clean-machine test through a temporary unlisted link, since deleted.
2. Push the source, and the public copy.
3. Publish the release, then update the website.
4. (Done 2026-12-25, with the owner's yes) Update Iris on the owner's own PC: `2f44956`.
