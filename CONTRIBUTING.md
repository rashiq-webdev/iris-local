# Contributing to Jarvis

Thank you for helping. Jarvis is a local-first assistant for **Windows and Android**; other platforms are out of scope
for now (see ROADMAP.md).

## Ground rules

- **Safety first.** Jarvis acts on people's PCs and phones. Anything consequential goes through the permission broker
  (`jarvis_core/broker.py`, `jarvis_core/permissions.py`): never bypass it, never let a model decide its own
  permissions, never weaken an approval.
- **No operating-system bypasses.** No UAC or secure-desktop workarounds, no unsigned drivers, no stored Windows
  passwords or PINs, no hidden remote sessions.
- **Local by default.** New cloud features must be optional, off by default and behind the existing consent guard.
- **Honest status.** A feature is "hardware verified" only after it ran on a real device; mock tests are unit tests.
- **Tests never touch real user data**: use `tests/test_core.IsolatedState`, which moves every data path to a temporary
  folder. Never make real calls or send real messages from a test.

## Setting up

Windows 10/11 with Python 3.11, Node.js, Rust (for Jarvis Desktop), JDK 17 and the Android SDK (for the app).
See README.md for the step-by-step setup.

## Before you open a pull request

```powershell
python -m unittest discover -s tests          # Python tests
python scripts/security_check.py              # secret scan, code rules, security tests
python scripts/check_site_claims.py           # the website claims no more than docs/product/IMPLEMENTATION_STATUS.md
cd desktop; npx tsc --noEmit; npx vitest run  # Jarvis Desktop
cd android; .\gradlew.bat testDebugUnitTest   # Android
python scripts/third_party_notices.py --check # when you add or change a dependency
```

- Keep changes focused; explain *why* in the commit message.
- New dependencies: exact versions, a licence compatible with Apache-2.0 for anything we ship, and an updated
  THIRD_PARTY_NOTICES.md.
- UI: follow docs/product/DESIGN_SYSTEM.md (tokens, the Dialog component instead of `window.confirm`, keyboard access).

## Licence

By contributing you agree that your contribution is licensed under the Apache License 2.0 (LICENSE).
