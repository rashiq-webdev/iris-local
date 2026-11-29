**What and why**

**How it was tested** (mark what really ran: unit tests / on a real PC / on a real phone)

- [ ] `python -m unittest discover -s tests` and `python scripts/security_check.py` pass
- [ ] Jarvis Desktop: `npx tsc --noEmit` and `npx vitest run` pass (if changed)
- [ ] Android: `gradlew testDebugUnitTest` passes (if changed)
- [ ] No permission check bypassed or weakened; tests don't touch real user data
- [ ] THIRD_PARTY_NOTICES.md regenerated (if dependencies changed)
