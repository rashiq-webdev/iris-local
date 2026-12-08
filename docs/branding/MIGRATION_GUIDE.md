# Migration guide: Jarvis 2.0 installations moving to IRIS

Status: **design only.** Base commit `4864226`, 2026-12-07. Read `REBRANDING_PLAN.md` first (it lists every identifier).
"IRIS" stands for the final approved name.

## 1. Principle

A rebrand that changes **display text only** needs almost no data migration, because every identifier that stores data,
grants, keys or pairings is kept (REBRANDING_PLAN.md section 4). The migration work is therefore small, and it is
mostly about three things that do depend on the name or on state that lives next to it:

1. the first-run flags that the desktop keeps in browser storage (they must not be lost, or existing users would see
   onboarding again);
2. the wake-phrase setting (so "Hey Jarvis" keeps working after the product is renamed);
3. Windows shortcuts and the installer's idea of "the same product" (if the display name is part of the installer
   identity, an upgrade can leave a second copy).

Context that lowers the risk: README.md and the website say neither app has a public release yet, so today's
installations are the owner's and test machines. The design below still treats them as real users, because the owner's
installed environment must never be broken.

## 2. What is migrated and what is not

| Item | Migrated? | Reason |
|---|---|---|
| Display names, window titles, tray text, notification channel names | Yes (code change, no data) | Text only |
| Desktop first-run flags (`jarvis.onboarding.model-step`, `jarvis.onboarding.live-step`) | **Yes**: copied to a server-side setting (section 4, step M1) | Today they exist only in WebView2 `localStorage`; losing them re-shows onboarding |
| Wake phrase setting | Superseded 2026-12-08: "Hey Iris" is the only phrase (section 8); no legacy phrase is kept | Owner decision |
| Wake training samples and `wake-personal.json` | Not read any more (2026-12-08) | They are "Hey Jarvis" models; the phone ignores them and the server stops training them; the files are not deleted |
| Windows Start menu and desktop shortcuts | No by default (keep `productName`); only if the owner approves an installed-product rename (M3) | Row 21 in the plan: they follow `productName` |
| Android application ID `com.jarvis.local`, signing key, Keystore aliases | **Not migrated, not changed** unless the owner approves | A new ID or key is a new app: data, grants and the update path are lost |
| Data directory `OpenJarvisLocal`, SQLite files | **Not migrated** | Renaming moves all user data for no user benefit |
| Windows Credential Manager entries (`local-jarvis/...`) | **Not migrated** | Renaming would orphan every API key and the record-seal key |
| Scheduled task names (`Jarvis-Server` and others) | **Not migrated** | Uninstall, repair and docs look them up by name |
| Tauri identifier `local.jarvis.desktop` | **Not changed** | It names the WebView profile where the flags above live |
| Deep link `jarvis-connect://pair`, API prefix `/api/v1`, `X-Jarvis-*` headers | **Not changed** | Old phone, new PC (and reverse) |
| Paired devices, grants, voiceprint, memory | **Not touched** | |

If the owner later approves a deeper rename (for example a new Android application ID), it is a separate project with
its own plan: a new app that imports data from the old one through an explicit export, with the old app kept alive for
a transition period. That is out of scope here.

## 3. Versioning and idempotence

> **As built in P2b (`jarvis_core/migrations.py`, tests `tests/test_migrations.py`).** The runner differs from the first
> design below in three ways, all on purpose: (1) the version lives in its own file,
> `<data folder>\migrations\schema.json`, not in `settings.json` as `brand_migration`, because settings are in SQLite and
> the JSON file is only a mirror; (2) applied migrations are recorded by stable **id** (for example
> `2026-12-companion-assistant-name`), with `schema_version` as their count, so M1 (onboarding) and M2 (wake phrases) can be
> added by other branches without renumbering; (3) the backup (M0) is a timestamped folder of plain copies plus a manifest
> of SHA-256 hashes under `<data folder>\migration-backups\`, made only when something exists to change, and it is
> **reused** by the next run after a crash so the true "before" copy is never overwritten. Commands:
> `jarvis-settings migrate status | run | restore <backup folder> | release <id>`. `restore` asks first, saves the current
> state of the same files, writes only the files the manifest lists, deletes nothing, and HOLDS the rolled-back
> migrations until `release` (otherwise the next start would redo them). A failed step is recorded in `schema.json`
> (`last_error`) and the server starts anyway with the old data. Registered so far: `2026-12-companion-assistant-name`
> (Companion `assistant_name` "Jarvis" becomes "Iris" unless the user chose a name; marker `state.brand.assistant_name`
> = `migrated` or `user`). The phone keeps its own copy of the Companion settings (`CompanionPrefs.kt`, with the
> default now `Branding.ASSISTANT`); a phone that saved the old default keeps showing it, and nothing on the PC reads the
> stored name for anything but returning it to clients. The Android side is not migrated here. An update that carries the old
> name in an export would also be treated as an explicit choice (marker `user`).

- The server gets one integer `brand_migration` in `settings.json` (new key, default `0`). Today the settings file has
  no schema version (`jarvis_core/state.py` defaults dictionary), so this is the first.
- Migration steps are functions `m1`, `m2`, ... in a new module `jarvis_core/branding_migrate.py`, applied in order at
  server start, each guarded by `brand_migration >= n`. A step must be safe to run twice (check-then-write) and must
  record `brand_migration = n` only after its postcondition check passes.
- A migration never deletes or renames existing data. New keys are added next to old ones.
- The desktop and Android apps read the new setting but still understand the old state, so the order in which the PC
  and the apps are upgraded does not matter.

## 4. Steps

**M0, backup before anything else.** Reuse `jarvis_core/maintenance.py` (documented in its header): `backup` writes a
zip of settings, databases, preferences, reminders, notes, voiceprint, personal wake model, paired devices, push keys,
skills and approved MCP servers, with a manifest the restore checks (it never contains API keys). The migration runs
`backup` once, keeps the path in the audit log, and aborts the rest if it fails. API keys are not in the backup and are
not touched by any step, so they need no rollback.

**M1, onboarding state moves server-side.**
- Add settings `onboarding = {"model_step": bool, "live_step": bool, "welcome": bool, "version": 1}` (the exact shape is
  in `docs/onboarding/PRODUCT_REQUIREMENTS.md`).
- On the desktop, the first load after upgrade reads the two old `localStorage` flags once and, if they are `"done"`,
  posts them to the server and keeps the old keys (no deletion).
- On the server, `m1` also marks `model_step` and `live_step` true when it finds evidence that the user is not new: a
  non-empty conversation database, a non-empty `paired devices` file, or a selected model other than the default. That
  rescues the case where the WebView profile was lost (for example a reinstall).
- Postcondition: `onboarding.model_step` equals the old flag or the evidence, then `brand_migration = 1`.
- Idempotent: running again re-reads the same sources and writes the same values; a value already `true` is never set
  back to `false`.

**M2, wake phrases.**
- Add setting `wake_phrases` (list). Default for **existing** installations (`brand_migration` below 2): `["hey jarvis"]`.
  Default for **new** installations: the new phrase first, legacy second, but only once an evaluated model exists
  (WAKE_WORD_TEST_REPORT.md); until then the list stays `["hey jarvis"]`.
- `jarvis_core/wakeword.py` reads the list; the regexes `NAME`, `LEADING_WAKE`, `NEAR_MISS` are built from a table of
  names (the legacy table is kept verbatim).
- Existing `wake_word` boolean (default off, `state.py:75`) is unchanged.
- Postcondition: `wake_phrases` contains the legacy phrase; `brand_migration = 2`.
- Android: the legacy phrase is the shipped LiveKit model and the personal model, both unchanged. A new phrase needs a
  new model file and its own evaluation; until then the Android app keeps "Hey Jarvis" and only its on-screen text changes.

**M3, shortcuts and installer identity (only if needed).**
- Fact (Tauri's NSIS template, REBRANDING_PLAN.md row 21): uninstall key, install folder and shortcuts follow
  `productName`, so changing it creates a **second install**. Default decision: **keep `productName`** and change only
  window titles, tray text and installer wording; then M3 needs no migration.
- If the owner later wants the installed product renamed, build a migration in an NSIS hook
  (`desktop/src-tauri/installer-hooks.nsh`) that detects the old uninstall key, runs the old uninstaller silently while
  keeping the data folder, and removes old shortcuts; test it in a sandbox (U8) before any release.
- The server never creates shortcuts itself, so no server-side step is needed.

**M4, Android.** No data step. The upgrade is an in-place update of the same package signed with the same key.
`Branding.kt` and resources change; notification channel **names** update on the next `createNotificationChannel` call
(Android keeps the user's per-channel choices because the channel id is unchanged).

## 5. Integrity checks (every step)

1. Before: back up (M0), run `jarvis-settings` health check, record settings hash.
2. After: re-read the settings file and parse it; confirm each key written equals the intended value; confirm the
   number of rows in the SQLite databases is unchanged (the steps do not touch them, the check proves it);
   confirm the Credential Manager entry names are unchanged (names only, never values: `maintenance.py` already lists
   names without values).
3. A failed postcondition raises, logs one audit line (`state.audit`), leaves `brand_migration` at the previous value and
   leaves the server running with the old behaviour.

## 6. Rollback

- Code rollback: `jarvis-settings rollback` returns to the previous version of the code **and** data (documented in
  `maintenance.py`'s header). The migration's new keys are additive, so an old version ignores them.
- Data rollback: `jarvis-settings restore <zip>` with the M0 backup, which asks first and backs up the current state
  before restoring.
- Android: reinstall the previous APK signed with the same key (same application ID), which Android accepts as a downgrade only
  through `adb install -d` or an uninstall; therefore the Android change must stay display-only and low risk.
- Desktop: uninstall and install the previous installer; data folder is untouched by uninstall.

## 7. Existing-user upgrade tests (required before release)

Run in a clean Windows Sandbox or VM using `scripts/sandbox/`, never on the owner's machine.

| # | Scenario | Expected |
|---|---|---|
| U1 | Install the current build, finish onboarding, choose a model, pair a phone, then upgrade to the rebranded build | No onboarding screen; same model; phone still paired; same theme and pinned sections |
| U2 | Same as U1 but delete the WebView `localStorage` before the upgrade | Evidence rule (M1) skips model and live steps; at most the welcome tour is offered once |
| U3 | Upgrade with `wake_word` on and a personal wake model | "Hey Jarvis" still wakes; wake training data intact |
| U4 | Run each migration step twice | Second run changes nothing (byte-identical settings) |
| U5 | Kill the server mid-migration | Next start finishes it; no half-written settings (the existing `save_settings` is atomic: verify) |
| U6 | Downgrade after upgrade (`rollback`) | Old build starts; new keys ignored |
| U7 | Old phone app with new PC, and new phone app with old PC | Pairing, `/api/v1` calls and `X-Jarvis-*` signing work both ways |
| U8 | Installer upgrade | One Programs entry, one install folder, one Start menu shortcut, the `Jarvis-Server` task still starts the server |
| U9 | Android in-place update over the previous APK | Data, grants, Keystore key, widgets and quick tile survive |
| U10 | Fresh install | New name everywhere, onboarding shown once, legacy name appears only where the plan allows |

## 8. "Hey Iris" is the only wake word (owner decision, 2026-12-08)

This replaces the earlier plan to keep "Hey Jarvis" as a legacy phrase (sections M2 and U3 above describe that plan and
are superseded for the wake phrase). The owner chose "Hey Iris only, remove Jarvis now".

- Phone: the live wake path loads the bundled Hey Iris model (threshold 0.5, cooldown 2 s); the Hey Jarvis model, the
  openWakeWord pipeline and the personal model are gone. **"Hey Jarvis" no longer wakes the phone or the PC.**
- The model is a build-time input (`-PirisWakeModel`), never in git. A build without it has no voice wake and says so;
  Talk still works. Procedure: `docs/release/HEY_IRIS_WAKE_MODEL_SWAP.md`.
- PC: the wake mode is the transcript check for "Hey Iris" (and Whisper's near spellings); the old PC openWakeWord model is not
  used. The PC has no Hey Iris audio model.
- Existing data: `wake-personal.json`, wake samples and the `wake_word` setting are left on disk, unread. Upgrading needs no
  data migration, but people who used "Hey Jarvis" must now say "Hey Iris" (and need a phone build that has the model).
- Honest status: the measured results are mixed (18 of 20 in a normal room, 8 of 20 with TV or music, false-trigger run
  inconclusive); see `HEY_IRIS_STATUS.md`. Nothing may claim more than those numbers.
- Wake-word text in the UI comes from the constants (`Branding.WAKE_PHRASE`, `jarvis_core/branding.py`, `desktop/src/branding.ts`,
  `website/brand.json`, `res/values/branding.xml`).

## 9. Explicitly not done without owner approval

Android application ID and signing key, data directory, credential names, scheduled task names, Tauri identifier, API
routes, deep-link scheme, repository rename, store listing, domain and trademark filings. See
`docs/release/IRIS_REBRANDING_CHECKLIST.md` for the gates.
