# Security review, phase 6: closure (2026-12-07)

Branch `security-closure`, based on main at e5cb749. This document closes the phase 6 security work for the 2.0 public beta: one
table with every finding from the five reviews (models, server, native, companion threat model, release notes), whether
it is fixed, accepted or open, and the evidence. Every "fixed" claim below was checked against the code and a test in this
pass, not copied from the report. Commits named here are on this branch unless they are older fixes already on main.

Sources read: `docs/security/SECURITY_REVIEW_PHASE6_MODELS.md`, `docs/security/SECURITY_REVIEW_PHASE6_SERVER.md`,
`docs/performance/SECURITY_REVIEW_PHASE6_NATIVE.md`, `docs/performance/SECURITY_REVIEW.md`, `docs/companion/SECURITY_REVIEW.md`,
`docs/companion/TEST_PLAN.md`, `docs/release/*`, `SECURITY.md`.

Status words: **Fixed** (code and a test verified here), **Accepted** (residual risk, reasoning given, owner may revisit),
**Open** (not fixed, not accepted; needs an owner decision or later work).

## 1. New findings of this closure pass

| ID | Severity | Finding | Status |
|----|----------|---------|--------|
| CL-1 | Low-medium | `GET /api/v1/models/install` (model download progress: tag, bytes) answered an anonymous caller. `web.needs()` only checks a paired device's grant; sign-in is the handler's job and this handler skipped it. Found by the new route sweep. | **Fixed** 707b912. Test: `tests.test_route_authorization_sweep` (fails without the fix). |
| CL-2 | Low | The Companion event routes parsed bodies with their own reader: a JSON body under any Content-Type (e.g. `text/plain`) was accepted, an empty body was a 400. The rest of the server answers 415 / 413 / 400 through `web.json_body`. | **Fixed** 707b912 (`jarvis_server/companion.py` now uses `web.json_body` with its 8 KiB limit). Two tests that encoded the old behaviour were updated. |
| CL-3 | Low | Task approvals (`tasks.answer`): between a first answer and the waiting step noticing it (one poll), a second answer for the same approval id overwrote the first. A Deny followed quickly by an Allow flipped the result. | **Fixed** 55e5c77: the first answer stands. Test: `tests.test_approval_replay.TaskApprovals` (failed first). |
| CL-4 | Low | Companion `link_up` / `link_down` events were addressed to every device and carried the device's name (chosen by the owner, e.g. a family member's phone), so any paired phone saw other devices' names. | **Fixed** 55e5c77: the title says "A device"; the Devices screen has the names. Test: `test_link_events_never_carry_a_device_name_to_other_devices`. |
| CL-5 | Low (residual from models F3) | Replay of an older validly sealed `model-trust.json` / `model-imports.json` (restored backup, sync client) undid a revoke or restored an old grant. | **Fixed** 5c7eb89, see section 3. |
| CL-6 | Low | Reminders have no owner: any paired device with the `assistant` grant lists, adds, pauses and deletes every reminder (`/api/v1/reminders*`), and a reminder that fires is pushed to every subscribed device. | **Accepted.** Reminders are the owner's single assistant list, not per-device data. Scoping the list alone would not stop the push from reaching every device; real isolation needs an owner column and per-device push routing (a data-model change, not a beta fix). Remove the `assistant` grant from a device that should not see them. Chat history, Companion events, preferences, rules and memory ARE per device. |
| CL-7 | Low | A pending approval (a request waiting for Allow/Deny) can be answered by any signed-in caller with the `assistant` grant, not only the device or PC that started the request. The id is random, single use and expires in 2 minutes (tasks: 10 minutes), but another paired phone that polls `/api/v1/status` sees it. | **Accepted.** By design the owner approves from whichever of their devices is at hand (TEST_PLAN T13: a PC-started approval is answered on the phone). Binding it to the asking device would break that. Replay, double answer, expiry and wrong id are tested (`tests.test_approval_replay`). |
| CL-9 | Low | A standing grant (settings `grants`) waived the call-by-call prompt of a read-only-granted model for a consequential tool: `Broker.always_confirm` raised read and routine calls to a prompt but left a consequential, grantable call on its grant. | **Fixed** (28112f7): with `always_confirm` the grant is dropped for every tier. Test: `tests.test_stored_approvals.StandingGrants.test_a_grant_does_not_waive_the_read_only_model_prompt` (failed first). |
| CL-10 | Low | A standing grant the owner revoked (removing it works even while paused) kept applying to a request already running, because the broker copied the grants once when the request started. | **Fixed** (28112f7): a grant is re-read from settings when a call needs it (the grants of a broker built with explicit grants, as the AI Security Lab does, stay fixed). A grant added mid-request is not picked up. Test: `test_a_revoke_applies_to_a_request_that_is_already_running` (failed first). |
| CL-8 | Info | (Changed 2026-12-24: new pairings start with `assistant` only.) `pc.power` (unlock / switch account) is in `DEFAULT_GRANTS` and listed on the Devices screen. In a public build the private helper does not exist, so it does nothing. | **Accepted** (see section 5). |

## 2. All findings

### 2.1 Models (SECURITY_REVIEW_PHASE6_MODELS.md)

| ID | Sev | Status | Evidence verified in this pass |
|----|-----|--------|--------------------------------|
| M-F1 cloud-named tags adopted | Low-medium | Fixed (dfebd05) | `model_import.register_ollama` checks every part (`re.split(r"[:/]")`); `AdoptingOllamaModels.test_cloud_named_tags_are_refused_in_every_part`. |
| M-F2 unknown grant scope resolves to TOOLS | Low | Fixed (dfebd05) | `model_trust.level` needs `scope == "broker-tools"`; `GrantScope.test_an_unknown_grant_scope_is_chat_only`. |
| M-F3 trust files unsealed | Low | Fixed (c00e9c9) and replay closed (5c7eb89) | `record_seal.py`, `SealedTrustRecord`, `SealedImportRegistry`, `tests.test_seal_generation`. Same-user code (reads the credential) remains: Accepted, section 3. |
| M-F4 read-only grant needs no evidence | Low | Accepted | Owner override by design; the grant audit line records every check's state. |
| M-F5 platform checks carry no model signal | Low | Fixed as labelling (c00e9c9) | `model_trust.PLATFORM_CHECKS`; lab rows carry `platform_check: true`. |
| M-F6 `PRIVATE_HINTS` incomplete | Low | Fixed (c00e9c9) | `runtime.PRIVATE_HINTS` extended; `PrivateTextStaysLocal`. A keyword list stays a heuristic. |
| M-F7 cloud overrides a chosen local model | Low | Fixed (c00e9c9) | `model_choice.local_choice_pinned` used by `runtime.choose_brain` and `build`; `LocalChoiceIsNotOverridden`. |
| M-F8 loopback port probe oracle | Info | Accepted | Owner-initiated, this PC only, confirmed. |
| M-F9 adoption warns only about SYSTEM prompt | Info | Accepted | Chat-only after adoption; adapter changes the tracked digest. |
| M-F10 digest mismatch only a note | Info | Accepted | Trust is bound to the installed digest; Ollama verifies layers. |
| M-F11 official status by tag name | Info | Accepted (owner: "if needed"; evaluated, not needed for the beta, section 7c) | A locally created model reusing an official tag gets STANDARD trust. |
| M-F12 `grant()` type check | Info | Fixed (dfebd05) | `grant`/`grant_read_only` raise `TrustError` first; `test_grant_checks_its_types_before_using_them`. |
| M-F13 deep (Colibri) path keeps tools without the trust gate | Info | Accepted | Documented exception; the broker still checks every call. |

### 2.2 Server (SECURITY_REVIEW_PHASE6_SERVER.md)

| ID | Sev | Status | Evidence verified in this pass |
|----|-----|--------|--------------------------------|
| S-1 phone turns lock-screen view/control ON with a non-JSON type | High | Fixed (dfebd05, strengthened b1b36ec) | `permissions.py` `settings.secure_screen*` use `data.get("on") is not False`; `EveryBodyReadingRouteFailsClosed`, `ChunkedBodiesAreStillRead`. |
| S-2 LAN guard read the last repeated device header | Medium | Fixed (dfebd05) | `connect_lan.SINGLE_HEADERS` refuses repeats; `tests.test_connect_lan`, `test_security_review_phase6`. |
| S-3 Windows reserved names with trailing space | Low | Fixed (dfebd05) | `connect_files._reserved` strips spaces, adds `conin$`, `conout$`, `clock$`; parts ending in `.` or space refused. |
| S-4 unresolved device key skips grant checks | Low | Fixed (b1b36ec) | `Caller.unpaired`, `web.UNPAIRED_DEVICE`; `UnresolvedDeviceKey`, `RulesFailClosed`. |
| S-5 body-reading rules fail open on unreadable input | Medium | Fixed (b1b36ec); sweep extended here (707b912) | `web.json_body` is the only JSON reader. New test `BodyReadersUseTheSharedReader` fails if a handler calls `request.json()` or a new raw body reader appears (bounded audio, zip and relay readers are listed). |
| S-6 chat history not scoped | Medium | Fixed (2af07b2) | `chat_sessions.owner_of`; routes answer 404 for another owner's chat; `tests.test_chat_sessions` `ScopeTests`, `ScopeRouteTests`. |
| S-7 chat files plaintext at rest | Low | Accepted | Same-user process can read them (PRIVACY.md); no DPAPI. |
| S-8 disk fill across uploads | Low | Fixed (b1b36ec) | `start_upload` counts other unfinished uploads; `test_unfinished_uploads_count_against_free_space_across_devices`. Free space is not re-checked while chunks arrive: Accepted. |
| S-9 `/files/hash` ties up a thread | Low | Accepted | Needs `files.read`; cached afterwards. |
| S-10 outbox download token is the permission | Low | Accepted | 24 random bytes, one device, 10 minutes; Android's download manager cannot sign. Anyone on the tailnet holding the URL can fetch it in that window. |
| S-11 PIN limiter global, non-object login body | Low | Partly fixed (b1b36ec); lockout Accepted | 400 instead of 500 and `same_id` for non-ASCII fixed (`NonObjectBodiesAreNot500`). The global 5-per-5-minutes limit (availability only) and its reset on restart stay. |
| S-12 no Host check on the main port | Low | **Accepted by the owner** (section 7a) | DNS rebinding to the main port; mitigations verified in code, reasoning in section 7a and SECURITY.md Known limits. |
| S-13 fence cannot find secrets in a shared normal folder | Info | Accepted | Owner choice; documented. |
| S-14 `connect_device_update` 500 on non-JSON | Info | Fixed (b1b36ec) | `web.json_body`. `accept_key` while paused remains and needs the PC. |
| S-15 LAN web proxy design | Info | Open | Design only; re-review the code when built. |
| S-LS lock-screen control stays private | n/a | Fixed / verified, test added dcf0db5 | Section 5. |

### 2.3 Native (SECURITY_REVIEW_PHASE6_NATIVE.md and SECURITY_REVIEW.md)

| ID | Sev | Status | Evidence verified in this pass |
|----|-----|--------|--------------------------------|
| N-1 frame sent after emergency stop | Low | Fixed (dfebd05) | `screen.py` drops the frame when `state.paused()` right after `session.next`; `EmergencyStopBeatsAFrameInFlight`. The lock state is not re-checked there and the stop is seen at most one hang-watchdog (8 s) late: Accepted. |
| N-2 wrong-shaped worker header | Low | Fixed (dfebd05) | `video_stream._next` raises `EOFError` for bad header, size, timing (lines ~832-838). |
| N-3 doc claimed streams end on Privacy Mode | Info | Fixed (docs) | `docs/performance/SECURITY_REVIEW.md` now says streams end on pause, lock, grant removal and the 15 minute limit; Privacy Mode keeps them alive and the microphone and camera refuse during it (checked). |
| N-4 no PC-side indicator for screen viewing | Low | **Accepted by the owner** (section 7b) | Not needed. Controls: sign-in, 2 s grant re-check, pause/lock end it, 15 minute limit, 2 viewers, audit line. |
| N-5 monitor 0 fallback without `--identify-output` | Info | Accepted | `screen.view` authorises the whole desktop; the extended session always identifies. |
| N-6 native exe integrity | Low | Fixed for video (c00e9c9) | `video_stream._native_check` is keyed by size and mtime; an installed exe with no `.sha256` is refused. Residual: sidecar beside the exe, so write access to the install folder defeats it; the audio worker had the older rule: **Fixed for audio too** (bf6cd26, AUD-1). |
| N-7 unsafe-code notes | Info | Fixed (c00e9c9) for null check, 20 MB cap before copy (`logic::encoder_output_span`), probe `copy_fits`; rest Accepted | Cargo tests were not re-run here (see section 7). |
| N-8 unbounded `video-worker.log` | Info | Fixed (c00e9c9) | `video_stream._rotate_log`, `WorkerLogRotation`. |
| N-9 Privacy Mode heartbeat in extended branch | Info | Accepted | Errs toward ending Privacy Mode (30 s watchdog). |
| N-H1..H3 hypotheses (`WindowFromPoint` vs click-through overlays, `GdiEntry13`, install-folder permissions) | n/a | Open | Not verified; need the real PC. |
| N-AUD audio worker, `audio_stream`, `echo_cancel`, hotkey, `remote_screen`, Tauri shell | n/a | **Reviewed** (section 7d) | `docs/security/AUDIO_WORKER_REVIEW.md`: AUD-1 and AUD-2 fixed, the rest verified or accepted; TAURI-1 (command scoping) stays Open as hardening. |

### 2.4 Release notes and checklists (docs/release)

| ID | Status | Notes |
|----|--------|-------|
| R-1 "stored broker approvals (deferred review finding)" | **Closed** (section 7f) | Item 11 of the release notes. The original review text is not in the repository, but `docs/intelligence/COMMUNITY_MODELS.md` records it as finding F9 ("pre-existing core broker behaviour that needs its own design"). All stored-approval properties were checked and tested; two gaps fixed (CL-9, CL-10). |
| R-2 "Open on PC" DNS rebinding window | Accepted | Documented in `docs/connect/SECURITY_REVIEW.md`: the browser re-resolves the name; device grant and rate limit remain. |
| R-3 privacy scan finding 3 (public contact e-mail) | Open | Owner decision (RELEASE_CANDIDATE_CHECKLIST.md). |
| R-4 licence items (LiveKit model licence, x264/x265) | Open | Owner decisions, not security findings. |

### 2.5 Companion threat model (companion/SECURITY_REVIEW.md, TEST_PLAN.md)

The original document had no findings and every case "Verified: no". Evidence now (automated unless stated). "Device" means
a real phone or emulator is still needed for the TEST_PLAN row; that is not closed by unit tests.

| Case | Status | Proof |
|------|--------|-------|
| S01 hostile notification/event text | Fixed / tested | Kotlin `NotifyRedactTest.theSharedCases` and Python `tests.test_connect_notifications` run the same `tests/fixtures/redaction.json`; `test_huge_control_and_bidi_text_is_bounded_and_plain`; `test_private_text_stays_off_the_feed_by_default`. |
| S02 shared-content injection | Tested | `ShareRequestTest` (`injectionStringsStayInsideQuotedBlock`, `contentCannotForgeTheEndMarker`, `neutralisesAnyNonceLookingMarker`, `routingNeverSwitchesToCloudSilently`); consequential calls still go through the broker. Device row T46 not run. |
| S03 tapjacking | Tested (static) / Device | `tests.test_android_static_guards.test_the_approval_panel_ignores_obscured_touches`; T24 needs a device. |
| S04 orb enabling permissions | Tested (static) | `test_no_code_changes_system_settings_or_enables_its_own_services` (no `Settings.*.put*`, no `WRITE_SECURE_SETTINGS`); only the Companion opt-in toggles its own components. |
| S05 cross-device leakage | Fixed / tested | `test_an_event_for_one_device_is_invisible_to_the_others`, `test_dismiss_and_read_are_per_device`, `test_a_device_cannot_mark_what_it_cannot_see`, CL-4, `test_a_phone_naming_another_device_is_refused_on_every_route`, `ScopeRouteTests`; Kotlin `EventSyncTest.revokedWipesEverything`. |
| S06 quiet-hours bypass | Tested | `NotificationPolicyTest.quietHoursHoldUnlessUserAllowedApprovalsOrReminders`, `doNotDisturbIsRespected`; priority comes from the source template (`companion_events.TEMPLATES`), text cannot set it. |
| S07 lock-screen leakage | Tested (policy) / Device | `NotificationPolicyTest.lockScreenIsGenericForPrivateAndSensitive`, `engineGivesLockScreenGenericText`; T51 (real lock screen) not run. |
| S08 microphone ownership | Tested (policy) / Device | `ListenPolicyTest`; T53/T54 not run. |
| S09 approval replay | Fixed / tested | CL-3, `tests.test_approval_replay` (answer once, after expiry, other id, no grant, unpaired key, anonymous), `test_voice_approve.test_the_first_answer_wins`. Cross-device answering is CL-7. |
| S10 emergency stop offline | Tested (JVM) / Device | PC side: `request.stop` is allowed while paused (`test_permissions`). Phone side: `EmergencyStopTest` (dddacab, section 7e). Limitation: when the PC cannot be reached the pause is not retried later (T61's "cancel is queued" is not implemented); the phone is stopped and muted and says so. The device row T61 is not run. |
| S11 auto-cloud | Tested | `LocalOnlyTest`, `ShareRequestTest.routingNeverSwitchesToCloudSilently`, PC `test_local_only`. |
| S12 exported components | Fixed / tested (static) | The exported set is exactly the launcher, two share targets and two system-bound services; `test_only_the_known_components_are_exported`, `test_system_bound_components_demand_the_system_permission`. |
| S13 PendingIntent hijack | Tested (static) | `test_every_pending_intent_is_immutable` (every `PendingIntent.get*`). |
| S14 store leakage via backup | Tested (static) | `test_backup_is_off` (`allowBackup="false"`). |
| S15 redaction gaps | Tested | Same fixtures on phone and PC (S01). Logging of event bodies in release builds is not machine checked: Open (low). |
| S16 event flood | Tested | `test_the_store_is_bounded`, `test_nothing_outlives_the_retention_limit`, `EventSyncTest.pagesAreBounded`, `queueIsBounded`, `NotificationPolicyTest.rateLimitPerCategory`. |
| S17 shared file/URI abuse | Tested | `ShareRequestTest.capAppliedBeforeWrappingAndTotalUnderServerLimit`, `ShareUploadTest`. |
| Event isolation (T33, T36, T39) | Tested | see S05; `EventSyncTest`. |
| Permission enforcement (T50, T60) | Tested | `test_a_device_without_the_assistant_grant_is_refused`, `test_an_unpaired_or_forged_device_key_is_refused`, `test_pc_only_routes_refuse_phones`, and the route sweep. |
| Shared-content isolation (T45, T46) | Tested / Device | S02; the PC never auto-runs shared content. |
| Lock-screen redaction (T51) | Tested (policy) / Device | S07. |

## 3. Model trust rollback protection (CL-5)

Threat: an attacker or an accident puts an older, validly sealed `model-trust.json` or `model-imports.json` back (restored
backup, sync client, another account with write access to the data folder). The MAC still verifies, so a revoked grant came
back. Precondition: write access to the data folder, but not the Credential Manager entry that holds the key. Impact before:
a revoked tools or read-only grant is live again for the same installed digest.

Fix (`jarvis_core/record_seal.py`, 5c7eb89):

- Every sealed write carries `gen`, a number inside the MACed payload, and stores the same number in the credential that
  holds the key (the value is `<key>:<gen>`; an old credential holding only the key is generation 0).
- On read: `gen` equal to the credential is verified. `gen` below the credential, or a generation-less file once the
  credential has a generation, is state **rolledback**: not used, no grant, no evidence, no listed import. A `gen` that is not
  a positive integer breaks nothing silently: it is part of the MAC, so editing it is `tampered`.
- Ordering: the credential is raised first, then the file is written; if the file write fails the credential goes back. A
  crash between the two stores leaves the file ahead of the credential; that is accepted and the credential catches up, so a
  crash never locks the owner out.
- Migration: a sealed file written before this change has no `gen`. It is accepted exactly once, while the credential has no
  generation, and is re-sealed as generation 1 at once. After that the same old file is a replay. An unsigned legacy file
  still goes through `reconfirm_unsigned` and becomes generation 1.
- Recovery: a rolled-back file is offered through the same owner-confirmed `reconfirm_unsigned` route as a legacy file (the
  screen lists what the old copy holds); the owner can instead re-grant from scratch, which moves the old file to
  `<name>.unverified.bak`. Either way the new file takes the next generation, so the old copy cannot be replayed twice. A
  `revoke` while rolled back replaces the file and cannot be undone by a later re-confirm.
- Tests (`tests.test_seal_generation`, 15; the replay tests failed before the change): replay after revoke, replay of imports,
  forged and stripped `gen`, crash window, failed file write, double replay after re-confirm, migration of a sealed
  pre-generation trust and imports file, and the legacy path.

Accepted residual risk: (1) code running as the same Windows user can read the key and generation from Credential Manager and
re-seal or replay at will, and an attacker who can also delete or rewrite the credential defeats the counter (deleting the
key makes everything unverified, which fails closed). (2) If the credential store write fails after the file write, the
caller sees an error although the file is saved; the file is then ahead and the next read repairs the credential.

## 4. Fail-closed authorization sweep

Method: `tests.test_route_authorization_sweep` builds the real app and calls every HTTP route and method (about 230) and every
WebSocket as an anonymous tailnet-style peer (no cookie, no bearer token, no device key). All must answer 401 or 403 except a
named allow-list with the reason it is open: the static HUD shell and scripts, `/api/v1/health`, `/status` (answers
`authorized: false`), `/hangup` (changes nothing), `POST /connect/pair` (the pairing code is the credential), the Live page
shell, `/app/login` and `/app/register` (need a signature or the PIN) and `/app/outbox/{token}` (token). All 12 WebSockets
close an anonymous peer. The only mount is `/static`. POST routes are additionally classified in `permissions.ROUTES` by the
existing `tests.test_permissions` and the sweep. A new route that answers an anonymous caller fails the test until it is
fixed or added to the allow-list with a reason (this found CL-1).

Body reading: no handler may call `request.json()`; the only raw `request.body()` readers are the known bounded audio, zip
and relay handlers (`BodyReadersUseTheSharedReader`). The central named-risk and fail-closed rule tests
(`tests.test_body_authorization`) and the app-to-server path test (`tests.test_android_api_paths`) still pass.

Per-device isolation review:

| Data | Scoped per device? | Evidence / decision |
|------|--------------------|---------------------|
| Companion events (read, dismiss, snooze) | Yes | `_visible` filters by device; CL-4 closed the name leak. |
| Event feed `pc_link` | Fixed | broadcast events no longer carry names. |
| Companion preferences, memory, rules, briefings | Yes | `scope()` gives a phone its own data and refuses another device id; tests above. |
| Shortcut / tile / widget permissions | Yes | Per-device grants (`app_devices`); the tile and widgets are opt-in and disabled until the Companion is on (static test). |
| Chat history | Yes | owner per chat (S-6). |
| Reminders | No | CL-6, Accepted. |
| Notifications feed (`connect_notifications`) | Yes | `listing()[device]`. |

## 5. Lock-screen functionality in public builds

The privileged part is the SYSTEM helper `unlock_agent.py` plus `setup-unlock`, `setup-boot-start`, `trust-phone` and the
secure-desktop probe. They are excluded by `scripts/export_public_repo.py` (`PRIVATE`), by `scripts/stage_payload.py`
(`EXCLUDE` and `FORBIDDEN`) and refused by `scripts/install.ps1`. What ships is the client side (`jarvis_core/unlock.py`,
`secure_screen.py`, the Android `LockControl*` files), which needs the helper's data folder and key to do anything. The
settings `secure_screen_view` and `secure_screen_control` default to off; `screen.secure` and `screen.secure.control` are not in
`DEFAULT_GRANTS`; typing is off (`TEXT_ENABLED = False`). Tests (`tests.test_lock_screen_public_build`, dcf0db5): the export
and payload lists name every helper file, the real export contains none of them under any folder, no shipped source imports the
helper, every test that imports it skips when it is absent, the install script refuses it, the settings and grants are off,
and without the helper folder `available()` is false and requests are refused. Accepted residual (CL-8): `pc.power` is a default
grant and the Devices screen still lists it; it does nothing without the helper. A planted helper folder on a public install
would make `available()` true but nothing reads the requests. Recommended later: hide `pc.power` and the secure-screen grants
when `available()` is false, and an Android build flag for the lock-control screen.

The Android phone-control accessibility service is a shipped opt-in feature: not exported, system-bound, enabled only by the
user in system settings (the app can only open that screen; static test `S04`).

## 6. Not verified here

- Nothing on a phone, the emulator, the live server or the owner's PC was touched. Device-only rows (TEST_PLAN T01-T62 that
  need a window, TalkBack, Doze, lock screen, OEM behaviour) were not run.
- Kotlin unit tests: only `EmergencyStopTest` was run (round 2, a separate Gradle build folder); the rest of the companion mapping cites
  existing Kotlin tests by name and checks the Python and static ones.
- Cargo tests and the native binaries were not rebuilt; the native "fixed" claims were checked in the source and the Python tests.
- The real Credential Manager was not used: the seal tests use the in-memory stand-in from `tests/test_core.py`.
- Tailscale Serve, ACLs, the shared hub and the live network exposure are outside the repository.
- The full test suite was not run (only targeted modules, see the hand-off).

## 7. Round 2 (branch `security-closure-2`): owner decisions and remaining items

### 7a. No Host allow-list on the main port (S-12): accepted by the owner

Threat: DNS rebinding. A web page on an attacker's name re-points that name at this PC's tailnet address after the page has
loaded, so the victim's browser talks to the main port believing it is the attacker's own site. Decision: leave as is.

Why accepted: every sensitive route needs a credential that a rebound page does not have. Verified in code: (1) the sign-in
cookie is `HttpOnly` and `SameSite=Strict` and is stored by the browser per host name, so it is never sent to the rebound name
(`web.py`, `set_cookie`); (2) a paired phone's device key and signature travel in headers a web page cannot read or set for
another origin; (3) the desktop bearer token is read from a file only this Windows account can read; (4) when a Tailscale
login is configured, requests arriving over the tailnet must carry that login, which Tailscale sets and a page cannot forge
(`web.authorized`); (5) browser-made state changes and WebSocket upgrades from another origin are refused by `web.cross_site`
(this check compares Origin with Host, so it does not itself stop rebinding, and is not relied on for it); (6) the route sweep
(`tests.test_route_authorization_sweep`) calls all routes and sockets without credentials: all answer 401/403 except the named
allow-list (static shell, `/health`, `/status` that says `authorized: false`, pairing by one-time code, PIN sign-in); (7) each
listener binds per network, and the local-network listener serves only paired, signed devices. What a rebound page could still
do: read the public shell and `/status`, and try the PIN sign-in at its limit (5 attempts per 5 minutes, global). A Host
allow-list would need the PC's tailnet name from configuration and would break the local, loopback and LAN ways in; it stays
a possible later setting.

### 7b. PC-side screen-viewing indicator (N-4): accepted by the owner

Not needed (owner decision). Recorded as an accepted limit; the controls listed in N-4 stay the protection.

### 7c. Pinned digests for official model tags (M-F11): evaluated, not needed for the beta

Official status is `model_trust.is_official(tag)`: the tag is in the bundled catalog. Trust that rests on the name alone matters
only if something other than the owner can make a model under that tag, and it cannot be done through Jarvis: model import
refuses a tag that is an official one (`model_import.py`, collision check), community listings that reuse an official tag are
rejected at load (`community_catalog._reject_official_collisions`), cloud-named tags are refused in every part (M-F1), and
everything an official model may do still goes through the broker. Creating the model by hand needs a shell on the PC as the
same user, who could equally edit the settings that decide trust. A pinned-digest allow-list would also have to be filled from
the registry for every tag at every release, would turn each upstream re-push of a tag into a false "unknown build" for every
user, and cannot be checked offline; a digest list that is empty or stale adds a mechanism with no protection. No code was
changed. Revisit if the catalog starts to pin digests (it pins none today) or if models are ever installed by something
other than the owner.

### 7d. Independent review of the audio worker and other unreviewed areas

See `docs/security/AUDIO_WORKER_REVIEW.md`. Fixed: AUD-1 (native audio exe needs its checksum file and is re-checked when the
file changes) and AUD-2 (worker error text bounded before it becomes a close reason), commit bf6cd26, tests in
`tests.test_native_audio_engine`. Verified without change: resource bounds, process spawning, logging, local-only guarantee,
the microphone notice, `remote_screen` input handling, the emergency hotkey. Open (hardening): TAURI-1, the Tauri shell's own
commands are not scoped to the `main` window. No Rust file was changed, so no `cargo test` was needed or run.

### 7e. Phone emergency stop (TEST_PLAN T61)

The stop is in `CompanionOverlayController.onEmergencyStop`, which was inline code in an Android view class. It is now
`EmergencyStop` in `CompanionHost.kt` (dddacab): mute the microphone loop, cancel what the phone started, then ask the PC to
pause (`/control pause`, decided by the PC's own permission check), each step guarded so a failure in one never skips the
next (before, an exception in the cancel would have skipped the mute and the PC pause). It never unmutes. A PC that is
offline or refuses leaves the phone stopped and says so. `EmergencyStopTest` (5 tests) passes. Not covered: a stop that
reaches the PC later (no queue; T61's offline half), and the device row itself.

### 7f. Stored broker approvals (release note 11, finding F9)

What is "stored": (1) a broker approval is in memory for one request: not persisted, answers one call with exactly those
arguments once, not shared between requests (tested); (2) a standing grant (`grants` in settings) is the only approval kept on
disk: only the owner on this PC can change it (rule `settings.grants` is this-PC-only and, while paused, can only remove),
only values of `GRANTABLE` are loaded, it never applies to background jobs, safe mode or an emergency stop, it does not waive
the untrusted-content prompt, and (fixed) not a read-only model's prompt; it has no expiry and is not tied to a device or a
channel (it also covers voice and the phone), which is documented in SECURITY.md and by design; revoke now reaches a running
request (CL-10); (3) a paired device's own permissions belong to that device, expire with its registration, and are removed
with it; a re-paired device starts from the defaults (tested). Model grants are bound to the model's digest and sealed
(M-F3, CL-5). Tests: `tests.test_stored_approvals` (14).

### 7g. Tests run for this round

`tests.test_stored_approvals`, `tests.test_native_audio_engine`, `tests.test_audio_stream`, `tests.test_core`,
`tests.test_model_trust_read_only`, `tests.test_security_lab`, `tests.test_local_only`, `tests.test_mcp`,
`tests.test_taint_connect_exact`, `tests.test_memory`, `tests.test_approval_replay`, `tests.test_route_authorization_sweep`,
`tests.test_body_authorization`, `tests.test_android_api_paths`, `tests.test_android_static_guards`, the privacy scan on every
touched file, and the Kotlin class `com.jarvis.local.companion.ui.EmergencyStopTest`. The full suite was not run.
