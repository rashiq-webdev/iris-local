# Jarvis test report: template

Copy this file to `TEST_REPORT_<version>.md` for each candidate. Record only what you ran and saw. Write `NOT TESTED`
for anything you did not run; never leave a guess in a Result cell.

## Candidate

| Item | Value |
|---|---|
| Version and tag | |
| Build commit and tree state (clean or dirty) | |
| Build time (UTC) and builder | |
| Windows build and Android device and OS used for testing | |

## Artifacts

| File | Size (bytes) | SHA-256 | Signing status | Verified with |
|---|---|---|---|---|
| | | | | |

## Automated checks

| Check | Command | Result (count, exit code) | Notes |
|---|---|---|---|
| Python full suite | `python -m unittest discover -s tests` | | Re-run any flaky failure alone and record both |
| Desktop type check | | | |
| Desktop tests | | | |
| Android unit tests | | | |
| Website type check and build | | | |
| Site claims check | `python scripts/check_site_claims.py` | | |
| Website recommender parity | `node scripts/check_website_recommend.mjs` | | |
| Privacy scan of the public export | `python scripts/export_public_repo.py OUT --test PYTHON` | | Never run against the real public repository |
| Release privacy scan of artifacts | `python scripts/check_release_privacy.py <files>` | | |
| Manifest and checksums | `python scripts/make_release_manifest.py <folder>` | | |

## Manual tests (tick when done)

| Done | Test | Who | Environment | Result (Pass, Fail, Untested) | Evidence |
|---|---|---|---|---|---|
| [ ] | Clean install on a clean Windows PC or VM | | | | |
| [ ] | Uninstall, then reinstall | | | | |
| [ ] | Upgrade from a previous version | | | | |
| [ ] | Fresh-phone pairing | | | | |
| [ ] | Privacy Mode recovery (kill server, Win+P, emergency stop, multi-monitor) | | | | |
| [ ] | Extended display | | | | |
| [ ] | Clipboard sync both ways | | | | |
| [ ] | Remote desktop performance on a second PC | | | | |

## Failures and follow-ups

| Item | What failed | Owner | Issue link |
|---|---|---|---|
| | | | |
