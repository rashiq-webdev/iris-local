# Jarvis Companion: personalization

The Companion (the optional floating assistant on a paired Android phone) can be personalized with a few **structured preferences**,
a short **memory**, scheduled **briefings** and simple **monitoring rules**. All of it lives on this PC, is off until you turn the
Companion on, and is yours to inspect, export and delete.

Code: `jarvis_core/companion_prefs.py`, `companion_memory.py`, `companion_rules.py`, `companion_briefing.py`,
`jarvis_server/companion_personal.py`. Screen: Jarvis Desktop > Companion.

## Off by default

The setting `companion_enabled` is `false` until you turn it on **at this PC** (Jarvis Desktop > Companion; never from a phone).
While it is off:

- reads (`GET prefs / memory / rules`) answer `enabled: false` (what is stored is still visible, so you can inspect and delete it);
- writes (preferences, memory, rules, briefing preview) are refused with HTTP 409 and nothing is stored;
- the background tick does nothing, no briefing is built, no rule is evaluated, no local model is called;
- **deleting still works**, from the PC and from the phone for its own data.

## Data model and where it is stored

One JSON document per owner in `<Jarvis data folder>\companion\personal\<32-hex hash>.json`, written atomically, at most 200 KB:

```
{ "version": 1, "owner": "pc" | "phone:<device id>",
  "prefs":  { ...see below... },
  "memory": [ {id, kind, key, value, source, updated} ... up to 100 ],
  "rules":  [ {id, name, metric, op, threshold, enabled} ... up to 10 ],
  "state":  { "briefing:<slot>": "YYYY-MM-DD", "rule:<id>": true|false } }   // when a briefing last went out, whether a rule is firing
```

The file name is a hash of the owner, so no request text ever becomes part of a path. Nothing is sent anywhere. The audit log
records the kind of change (`companion_prefs set`, `companion_memory edit/delete_all/export`, ...), the device id and field names:
never a value.

### Preferences (schema version 1)

| Field | Values |
|---|---|
| `preferred_name` | text, up to 40 characters |
| `language` | `en`, `ta` |
| `assistant_name` | text, 1 to 30 characters |
| `personality` | `concise`, `friendly`, `formal`, `playful` |
| `working_hours`, `quiet_hours` | `{enabled, start "HH:MM", end "HH:MM"}` (+ `days` 0-6 for working hours); quiet hours may wrap midnight |
| `important_projects` | up to 10 names, 60 characters each |
| `update_categories` | any of `development tasks reminders pc_health downloads approvals notifications briefing monitoring` |
| `notification_frequency` | `instant`, `hourly`, `digest`, `important_only` |
| `briefings` | `morning`, `evening` (`{enabled, time, sections}`), up to 3 `custom` (+ `name`), `speak` (default false), `polish` (default false) |
| `task_priorities` | up to 10 `{name, priority: high/normal/low}` |
| `authorized_sources` | any of `tasks reminders development claude_codex pc approvals downloads notifications` |

Every field is validated against its closed set or bound; unknown fields are ignored and reported; a bad value is refused as a whole.
`export` gives `{version, owner, prefs, memory, rules}`; `import` runs the same validation, and an export from a newer schema is refused.

### Memory

Only **structured** entries: `kind` (`preference`, `project`, `routine`, `style`), a short lowercase `key`, a `value` of up to 200
characters, and `source` (`user_setting` typed in a settings screen, or `user_confirmed` a suggestion you accepted). There is no
free-text diary and no automatic learning in this release. Entries that mention health, religion, politics, sexuality, finances,
identity numbers, passwords or similar are refused (a word list: a backstop, not the only protection, since only text you typed gets
here). You can view, edit, delete one, delete all, export (JSON) and "forget everything" (preferences, memory, rules).

## What is never collected

Nothing is read from other apps, the screen, the camera or microphone, the clipboard, contacts, location, browsing, or your chat
history to build this. Nothing is inferred about you. Notifications are used only when **you** list `notifications` as an authorized
source for that phone *and* the phone's notification-sharing grant is on, and only that phone's own, as app names and counts. No
per-event model call, no paid API, no cloud.

## Ownership and isolation

Owner keys follow chat history (`chat_sessions.owner_of`): `pc` or `phone:<device id>`.

- A paired phone reads and edits **only its own** data; naming another device is refused (403) on every route, including export and
  delete. A phone that did not identify itself, and a browser from another machine, get nothing.
- **This PC** (Jarvis Desktop, the HUD at the PC) sees and manages every device, including leftovers of a phone that was removed.
- The PC **cannot** change a phone's private choices: it may set only `update_categories`, `notification_frequency`, `briefings`
  (not `speak` or `polish`) and monitoring rules. Preferred name, language, hours, projects, priorities, `authorized_sources`, memory
  and spoken delivery change only from that phone.
- Overlay, microphone and notification access are **phone-side Android switches**. The PC cannot turn them on; this feature has no
  field for them. The dashboard says so.
- Deleting everything (`everything: true`) and delete-all memory need `confirmed: true`.

## Briefings

Morning, evening and up to three custom briefings, each with its own time and sections. They go out from the server's existing
30-second tick (`voice_call_server.gpu_loop`, no new thread) when the time has come, at most once a day per briefing, up to 3 hours
after the scheduled time (not later: a PC that was asleep does not announce yesterday's morning at night), never during that phone's
quiet hours, and only to paired phones. They are published as a `briefing` event for that one phone through
`companion_events.publish` (the event feed), with a per-day dedupe key. Private content marks the event `private`.

Sections (each optional, each needs the matching `authorized_sources` entry and the device grant: `notifications` needs the
notification grant, the rest the assistant grant):

| Section | Built from |
|---|---|
| `tasks` | Jarvis task engine: queued, running and waiting tasks (count) |
| `reminders` | reminders due in the next 24 h (text and time) |
| `development` | managed dev processes (running / finished) |
| `claude_codex` | Claude Code and Codex session states |
| `pc` | battery, charging, free disk space |
| `approvals` | Claude Code requests waiting for approval |
| `downloads` | model downloads finished or failed in the last 24 h |
| `notifications` | that phone's own notifications, app names and counts only |

Every line comes from a real value. A source that cannot be read leaves its section out (the preview lists it under `skipped`); a
source that was read and is empty says "Nothing new." Nothing is estimated.

**Spoken delivery** is off unless the phone turns `speak` on. The plain text is the event body; the speakable version
(`POST briefing/preview` returns it as `spoken`) holds greeting and counts only, never project, reminder, app or notification names.
**Optional polish** (`polish`, default off) asks the *local* everyday model to reword the text, with a 20 s timeout; the result is
discarded for the plain text if it adds a number, is empty or is much longer. It never uses a cloud model and never falls back to one.

`POST /api/v1/companion/briefing/preview {device?, slot, sections?}` returns the text now and publishes nothing.

## Monitoring rules

`{metric, op, threshold}` from a closed vocabulary; no code, no expressions, no shell, no URLs. At most 10 per device.

| Metric | Operators | Range |
|---|---|---|
| `pc_battery_percent` | below, above | 1-99 (not evaluated while charging) |
| `pc_disk_free_gb` | below | 1-5000 |
| `pending_approvals` | above | 0-50 |
| `failed_tasks_1h` | above | 0-50 |
| `claude_needs_you` | above | 0-20 |
| `codex_needs_you` | above | 0-20 |

Evaluated by the same 30 s tick from values Jarvis already measures (probes run only for metrics some enabled rule uses, once per tick
for all devices). **Edge triggered**: an alert (`monitoring` event to that phone, dedupe key per rule) goes out when the condition
turns true, and again only after it was seen false. An unreadable value is *unknown*: no alert, no re-arm. The firing state is stored,
so a restart does not repeat an alert; a failed delivery is retried on the next tick.

## Routes

`/api/v1/companion/` + `prefs` (GET, POST), `memory` (GET), `memory/edit`, `memory/delete`, `memory/export` (GET), `rules` (GET,
POST), `briefing/preview`, and, for the PC dashboard only, `personal/overview`, `personal/feature` (the on/off switch, this PC only),
`personal/history` and `personal/history/clear` (the event store's notification history, when `companion_events` is present). The
`device` field (body or query) is honoured only for the PC.

## Privacy statement

This is your assistant's notebook about you, on your PC. It holds only what you typed into settings or explicitly accepted, never
inferences. You can read all of it, export it, and erase it per entry, per category or entirely, from the PC or from the phone it
belongs to. It is not shared between phones, not sent to any cloud, not used to train anything, and nothing is collected while the
Companion is off.
