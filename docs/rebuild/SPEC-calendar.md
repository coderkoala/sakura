# Local ICS calendar, availability and event writes

Implemented 26 December 2026 from the owner's personal-assistant list (`2.1 Natural-language
availability`, `2.4 Local calendar write`). The calendar is a private local `.ics` file
(default `SAKURA_CALENDAR`, else `SAKURA_HOME/calendar.ics` or
`~/.local/share/sakura/calendar.ics`). Sakura writes timed VEVENTs in UTC, never writes
`ATTENDEE` or `ORGANIZER`, and never opens a network connection: there are no invitations
or silent sends.

## ICS store

`src/sakura/calendar.py` (`CalendarStore`) parses/serializes standard VCALENDAR/VEVENT
text using the standard library only:

- timestamps: UTC `Z`, `TZID=` parameter, floating local times, and date-only values
  interpreted in the calendar timezone; all stored as UTC ISO seconds
- fields: `UID`, `DTSTART`, `DTEND`, `SUMMARY`, `DESCRIPTION`, `LOCATION`, `DTSTAMP`,
  `CREATED`, `LAST-MODIFIED`
- RFC line unfolding/folding (75-octet lines) and text escaping (`\\`, `\n`, `\;`, `\,`)
- validation: required title, start/end date-time, end after start, span at most 366 days,
  timezone validity, no control characters, file size limit, duplicate/missing UID checks
- writes go through owner-only atomic `0600` writes; existing malformed/duplicate-UID
  files fail with clear errors instead of being overwritten
- event operations: `list_events` (date/timezone filters), `get_event`, `add_event`,
  `edit_event` by UID or unique prefix, `delete_event`

## Availability

`CalendarStore.available(...)` finds free slots in a date window:

- defaults: 60 minutes, `period=this_week` (`today|tomorrow|this_week|next_week`),
  `from_date`/`to_date` override, work hours `09:00–17:00`, buffer 15 minutes, max 5
  results, weekends skipped unless `include_weekends=True`
- existing events are converted to UTC and expanded by the buffer on both sides, clipped
  to the working day, merged, and each remaining gap returns the first slot that fits the
  requested duration
- on today, past time is excluded and the start is rounded up to the next 5-minute mark;
  explicit date windows with past days skip past days
- output includes `timezone`, `start_date`, `end_date`, `duration_minutes`, `work_start`,
  `work_end`, `buffer_minutes`, `as_of`, `calendar_sha256`, `count`, `slots` (local-offset
  start/end plus UTC), and `events_considered`
- invalid duration/buffer/window/work-hours/timezone values produce clear `CalendarError`s

Capability `calendar.available` is read-only, local-only and verified by re-running for the
same recorded `as_of` and comparing output plus calendar hash. Instant examples include
`when am I free for 90 minutes this week`, `when am I free for 90 minutes next week`,
`when am I free for 30 minutes tomorrow`, `find me 90 minutes next week`, `when am I free
for 60 minutes` and `am I free for 45 minutes tomorrow`.

## Event writes, approval and undo

Three local-shelf modify capabilities exist:

| ID | Arguments | Preview / verification / undo |
| --- | --- | --- |
| `calendar.add_event` | `summary`, `start`, `end`, optional `description`, `location`, `timezone` | preview shows parsed local times and "no ATTENDEE/ORGANIZER, no network"; verifier re-reads the UID and compares every field; undo restores previous ICS text/absence |
| `calendar.edit_event` | `uid` plus any of `summary`, `start`, `end`, `description` (`""` clears), `location` (`""` clears), `timezone` | preview shows before/current plus requested changes; verifier re-reads; undo restores previous ICS text |
| `calendar.delete_event` | `uid` | preview shows the event; verifier confirms UID gone; undo restores previous ICS text |

All three bind the exact-argument approval digest to the calendar path and current file
SHA-256 (`binding_fn`), so a calendar change between preview/approval and execution
invalidates the approval (`approval_invalid`). Model-origin calls are `modify` and always
return `approval_required` until the owner approves the exact digest; owner CLI
invocations execute as the owner's own hand. Outputs include `_undo` actions of kind
`file_restore`.

`undo.py` gained the `file_restore` action kind: it stores the previous file text (or
`null` when the file did not exist), refuses sensitive/non-file targets and non-text/NUL
content, writes owner-only atomically, verifies restored bytes by SHA-256 (or absence), and
supports best-effort rollback of the undo itself. `sakura undo` can therefore reverse a
calendar add/edit/delete just like file moves/trash.

## CLI and gateway

```text
sakura calendar list [--from DATE] [--to DATE] [--tz TZ]
sakura calendar show UID [--tz TZ]
sakura calendar free [--duration N] [--period today|tomorrow|this_week|next_week]
  [--from DATE] [--to DATE] [--tz TZ] [--work-start HH:MM] [--work-end HH:MM]
  [--buffer N] [--limit N] [--weekends]
sakura calendar add SUMMARY --start ISO --end ISO [--description TEXT] [--location TEXT]
  [--tz TZ] [--dry-run]
sakura calendar edit UID [--summary TEXT] [--start ISO] [--end ISO]
  [--description TEXT] [--location TEXT] [--tz TZ] [--dry-run]
sakura calendar delete UID [--dry-run]
```

`calendar add/edit/delete` run through the executor (audit, verification, undo record,
exact approval when model-originated); `--dry-run` shows the preview. `calendar free` runs
the verified `calendar.available` capability. Gateway supports read-only
`calendar [list|free [MINUTES]]`. `data verify` also checks an existing calendar file is
owner-only (`0600`) when present.

## Tests and live check

`tests/test_calendar.py` adds 5 tests: ICS roundtrip/escaping/folding/timezone conversion/
edit/delete/validation/malformed files; availability with work hours, events, buffers,
weekends, today clamping, evening/no-slot and invalid settings; instant availability,
capability preview/verification and model-local flag; preview/model exact approval/bound-
digest invalidation/edit/delete/undo plus `file_restore` validation; CLI list/show/free/add/
edit/delete/undo and errors.

Live throwaway-home smoke (SAKURA_HOME `/tmp/opencode/calendar-live-*`, `TZ=Asia/Kathmandu`,
removed afterwards) on 26 December 2026:

```text
calendar add "Team sync" --start 2026-12-28T09:00 --end 10:00 --tz Asia/Kathmandu --dry-run
  -> status preview; effect 09:00+05:45 to 10:00+05:45; invitations "none (no ATTENDEE/ORGANIZER, no network)"
calendar add ... -> status succeeded, verified true, uid 1ee94760bbab@sakura.local,
  start_utc 2026-12-28T03:15:00+00:00, calendar.ics mode 0600, no ATTENDEE/ORGANIZER
instant "when am I free for 90 minutes next week":
  Free 90-minute slots (09:00-17:00, buffer 15 min):
  Mon 2026-12-28 10:15–11:45 (Asia/Kathmandu) ... Fri 2027-01-01 09:00–10:30
calendar free --duration 90 --from 2026-12-28 --to 2026-12-28 --tz Asia/Kathmandu
  -> status succeeded, verified true, first_slot 2026-12-28T10:15:00+05:45
model-origin calendar.add_event -> approval_required (digest f5b626875c8f64c2), file unchanged;
  approved exact digest -> succeeded verified true
calendar edit UID -> succeeded verified "Team sync moved"; undo -> ok, restored "Team sync"
calendar delete UID -> succeeded; list missing; undo -> ok, restored "Team sync"
data verify -> ok true, calendar path mode 0600
```
