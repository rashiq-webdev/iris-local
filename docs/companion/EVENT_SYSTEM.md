# Iris Companion: the PC-side event feed

The Companion (the optional floating assistant on the phone) learns what is happening on this PC from one
authenticated feed. This page is the contract the Android client is written against, where each event comes from,
and the limits and privacy rules the PC keeps.

Code: `jarvis_core/companion_events.py` (store, templates, rules), `jarvis_core/companion_sources.py` (one function per
existing source), `jarvis_server/companion.py` (routes). Tests: `tests/test_companion_events.py`.

## Switch

`companion_enabled` (setting, default **false**). While off: `publish()` records nothing, no file is created, and every
route answers `{"enabled": false, ...}` with no events. `companion_private_bodies` (default false) lets the text of
private events (reminders) appear on the feed; see Privacy.

## Event JSON

```
{ "id": "ev3f9c2a7b1d4e8",        stable for the life of the event (an update keeps it)
  "seq": 1796567890,              server-assigned, strictly increasing cursor value; an update gets a new, higher one
  "time": "2026-12-06T21:10:04+05:30",   when it was created or last updated (ISO 8601 with offset)
  "category": "dev|approval|task|reminder|pc_health|pc_link|model|transfer|pairing|security|briefing|custom",
  "priority": 0|1|2|3,            0 info, 1 normal, 2 important, 3 urgent (approvals and security only)
  "title": "...",                 <= 80 characters, one line
  "body": "...",                  <= 240 characters, one line
  "origin": "pc",
  "device": "",                   "" = every authorized device; otherwise only that paired device id sees it
  "expires": "ISO | null",        after this it is neither served nor kept
  "actions": [{"id","label","target"}],   at most 3; target is ONLY a feature id (see below)
  "dedupe_key": "...",            same key (and device) inside the window = the same row
  "group": "...",                 lets the phone stack related events
  "private": false }
```

`target` is one of: `approvals claude_code codex pc_status tasks reminders models files devices security briefing
chat settings`. Anything else is dropped. An event is data: nothing on the PC (or the phone) executes anything from it.

Priority rules: approvals are always 3; any other category asked for 3 is stored as 2; only `approval` and `security`
can be 3. Quiet hours and priority handling are the client's job; the PC only stamps priority correctly.

## Routes

All need a signed-in caller; a paired device also needs the `assistant` grant (the same one as chat and status). The
asking device comes from the request (`web.caller`). Responses are `Cache-Control: no-store`.

| Route | Answer |
|---|---|
| `GET /api/v1/companion/events?since=<seq>&limit=50` | `{enabled, events, cursor, more, now}` |
| `POST /api/v1/companion/events/read` `{ids}` | `{enabled, changed}` |
| `POST /api/v1/companion/events/snooze` `{id, until}` | `{enabled, snoozed}` (`until`: ISO time or epoch seconds, within a week) |
| `POST /api/v1/companion/events/dismiss` `{ids}` | `{enabled, changed}` |
| `GET /api/v1/companion/status` | `{enabled, unread}` |
| `POST /api/v1/companion/events/clear` | this PC only (Iris Desktop / the HUD on this PC): `{ok, removed}` |

Errors: not signed in 401; not paired or no grant 403; body not a JSON object 400; body over 8 KB 413; `clear` from
another machine 403. A body is read with `web.read_limited` (bounded, fail closed) and must be a JSON object, whatever
its Content-Type. `limit` is 1..100 (default 50); `ids` lists are cut at 100 entries and only string ids count.

### Reading the feed

`GET .../events` returns, for this caller's device only, events with `seq > since`, in `seq` order, that are unexpired,
not dismissed by this device and not snoozed by it. `limit` caps the page; `more` says another page follows. `cursor`
is the value to send as `since` next time: the `seq` of the last event looked at (including ones this device may not
see), and once the page reaches the end, the PC's latest `seq`, so the phone never rescans.

Read, dismiss and snooze marks are kept **per device** (the PC's own pages share one set). Read state only feeds
`unread` in `/status`; the event JSON has no per-viewer fields. A dismissed event stays dismissed for that device until
the event is updated (a status change is news again). A snooze that runs out brings the event back to that device under
a new, higher `seq`.

### Offline and reconnect

The phone keeps the last `cursor` and sends it as `since` on every poll. After being offline it resumes from there: it
gets exactly the events that arrived (or were updated) meanwhile, once. Because an update re-stamps the same `id` with a
higher `seq`, the phone replaces by `id` and never shows the same event twice. If the phone sends a `since` larger than
anything this PC has (the store was wiped or replaced), the PC treats it as 0 and returns everything still valid; a
fresh store starts its cursor at the clock, so a number the phone has already seen is not handed out again. Events that
expired while the phone was away are simply gone. A response with `"enabled": false` means the owner switched the
feature off: stop showing the orb's events and keep the cursor.

## Store

One file, `%LOCALAPPDATA%\OpenJarvisLocal\companion_events.json` (the data folder), written atomically and guarded by a
lock, so concurrent sources are safe and it survives a restart together with every device's marks.

* **Cap**: 500 events (oldest, least important dropped first; urgent ones last). **Retention**: nothing lives past 14
  days, whatever its `expires`. **Expiry**: each template sets one (approvals 5-15 minutes, info a few hours); expired
  events are purged on every write and read and never served.
* **Dedupe**: the same `dedupe_key` for the same `device` inside the window (default 5 minutes; status events use 6-24
  hours) is one row. Identical content again changes nothing (no new `seq`); changed content **updates in place** (same
  `id`, new `seq`, marks cleared). Examples: Claude Code "needs you" becomes "finished" in the same row; a task
  "needs your OK" becomes "done"; a battery alert becomes "battery OK".
* **Rate limit and coalescing**: at most 12 new rows per category per minute and 3 per group per 2 minutes; further ones
  fold into one summary row ("17 more tests updates") that is updated in place. Urgent (3) events are never folded.
* A damaged file is moved to `companion_events.bad` and a fresh store started; a failing publish never reaches the code
  that called it.

## Authorization model

* Not signed in: 401, no information (not even whether the feature is on).
* Paired device: its key must be valid and the device must hold the `assistant` capability (owner changes it in Iris
  Desktop > Devices); a removed, expired or forged key is refused. Over the VPN/LAN listener the request must also carry
  the device's signature, exactly as for every other route.
* Visibility: `device == ""` events go to every authorized device and to this PC's own pages; an event with a device id
  goes only to that device. A device can mark, dismiss or snooze only events it can see.
* `clear` needs this PC (permissions rule `companion.clear`, `this_pc_only`); a phone gets 403 and the attempt is audited.
* New POST routes are classified in `permissions.ROUTES` (`assistant` / `companion.clear`).

## Privacy

* No cloud, no AI model per event. Titles and bodies come from fixed templates (`TEMPLATES`) filled with short, cleaned
  values (project names, percentages, drive letters). `SUMMARIZER` is an unused seam for a future local summary.
* Text is cleaned on the way in: control characters and bidi marks removed, one line, bounded, API-key / token / bearer /
  `password: ...` shapes and long opaque strings replaced. Event text is data: braces, markup and "instructions" in it are
  stored as plain text and never interpreted.
* Never in an event: approval payloads (the command, file, plan or question), the user's chat text or the assistant's
  reply, file names, audit details, keys. Approval events say who is asking, what kind of prompt it is, and the
  session: its title in Claude Code (as in its tab), or the folder when it has none.
* `private: true` marks text the user wrote (reminders). Its body is stored as the generic public text ("A reminder is
  due.") unless `companion_private_bodies` is on; even then secrets are scrubbed. The client should still hide private
  bodies on a locked screen.
* Device-targeted events (file transfers) carry no file name, only the size.

## Sources

Each is one call into `jarvis_core/companion_sources.py` at the place the thing already happens. No new polling loop
was added; two ride existing ticks.

| Source | Site (file, function) | Event kinds / category |
|---|---|---|
| Claude Code needs you / finished | `jarvis_push.py` `Watcher.check` (existing 2 s watcher), next to the push `send` | `claude_needs_you`, `claude_finished` (dev); one row per session |
| Reminder fired, watch alert, Claude status change | `jarvis_push.py` `Watcher._history` (the reminder/alert history rows) | `reminder` (reminder, private), `watch_alert` (task, or pc_health for battery/disk watches), `claude_status` (dev) |
| Codex needs you / finished | `voice_call_server.py` `codex_loop` (existing 10 s loop) | `codex_needs_you`, `codex_finished` (dev) |
| Claude Code / Codex approvals, questions, plans | `voice_call_server.py` `codex_loop` (reads `claude_approvals()` there) | `agent_approval` (approval, 3), then `approval_resolved` |
| Iris asks you to approve | `voice_call_server.py` `phone_confirm` (asked / finished) | `jarvis_approval` (approval, 3), then `approval_resolved` |
| Long chat task finished | `voice_call_server.py` request path, beside the existing "finished your task" push | `task_finished` (task) |
| Background / scheduled tasks | `jarvis_core/tasks.py` `Engine._notify` | `task_approval` (approval, 3), `task_done`, `task_failed` (task); one row per task |
| PC battery, storage, GPU temperature | `jarvis_core/companion_sources.py` `tick` → `pc_health`, called from `Watcher.check`; uses `tools_system.overview()` at most every 3 minutes | `pc_battery_low/ok`, `pc_storage_low/ok`, `pc_temp_high/ok` (pc_health); alerts once per crossing, recovery updates the same row |
| PC link connect / disconnect | same tick → `link_presence`, using `app_devices.devices()` presence, at most every 30 s | `link_up`, `link_down` (pc_link) |
| Remote link problems | `jarvis_core/state.py` `audit` → `on_audit` | `link_problem` (pc_link) from `connect_vpn failed/not_running`, `connect_lan failed` |
| Device pairing requests / pairing done | `state.audit` → `on_audit` | `pairing_offer` (key offered, accept at the PC), `pairing_done` (pairing) |
| Security events | `state.audit` → `on_audit` | `security_login_denied` (3), `security_pairing_failed`, `security_device_revoked`, `security_refused` (security; only refusals for a missing grant or a PC-only action, not paused / safe-mode refusals) |
| Model download finished / failed | `jarvis_core/model_downloads.py` `_finish` | `model_download_done`, `model_download_failed` (model) |
| Model benchmark finished / failed | `jarvis_server/model_manager.py` `_benchmark` | `model_bench_done`, `model_bench_failed` (model) |
| File transfer finished | `jarvis_core/connect_files.py` `record` | `transfer_done`, `transfer_failed` (transfer), only to the device that did it |
| Briefings, custom | Called by the personal lane: `companion_events.publish("briefing", title, body, ...)` | `briefing`, `custom` |

The audit hook only looks at a fixed `(kind, outcome)` table and a few harmless fields; the audit details never reach
an event.

## Failure modes

* Companion off: nothing recorded, routes answer `enabled: false`.
* Data folder unwritable or file damaged: `publish` returns `None` and the source carries on; a damaged file is set aside.
* A source raising: caught in the source wrapper and again in `publish`; the audit line, push, task or download it sits
  next to is unaffected.
* Event storm: coalesced into a summary row; the file stays under the cap.
* PC restarts: events, marks and the cursor persist; in-memory rate counters and the "was it already low" memory restart
  (an alert condition that is still true is announced once more).
* Not verifiable without a device: real notification delivery and the phone's polling cadence; everything above the
  routes is covered by tests.
