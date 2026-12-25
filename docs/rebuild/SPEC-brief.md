# Deterministic daily brief

Implemented 26 December 2026 as the next personal-assistant slice: a strictly **read-only
daily brief** that aggregates today and a short upcoming window across Sakura's local
stores — calendar, active reminders, open commitments, active goals, waiting replies,
renewal radar, unread mail triage, capture inbox, watched-folder events, wellbeing trends
and pending approvals. No schema or bundle change (stays migration 19 / data bundle v11);
no model, network, notification or automatic action is used.

## Capability and window

Read-only local-only shelf capability **`brief.daily {on?, days?}`**:

- `on` is the report local date `YYYY-MM-DD` (default today); `days` is 1–14 local dates
  starting on `on` inclusive (default 3; `days=1` is today only). The output includes
  `as_of` and `window {from, to, days}`.
- Preview `{mutates: false, effect: ...}`. Verification re-runs with the recorded
  `as_of` and `window.days` and compares the complete payload; changed inputs fail
  verification. Nothing is written — including no approval expiry cleanup (pending
  approvals are read directly by stored status).
- Human output (`brief_lines`) starts with `Daily brief — Sat 26 Dec 2026 (window
  FROM..TO, N day(s))`, then `Focus:`, one summary line and bounded detail lines per
  section. If focus exceeds the cap, it says `... and N more.`

## Sections and rules

- **calendar:** events overlapping `from..to` from the local ICS calendar (via
  `list_events`), sorted by local start/time and uid, capped at 10 with `count` and
  `today_count`; each item has uid, summary, local/UTC start/end, timezone, location,
  date and `is_today` (overlaps the report date in the calendar's local time).
- **reminders:** active jobs (`kind=reminder`, state queued/scheduled/running/
  approval_required/paused; failed/cancelled/completed excluded), classified by local
  due date into overdue (`< on`), today (`== on`) and upcoming (`on < date <= to`);
  `active` is all active reminders; each list capped at 10 with totals; items carry id,
  message (payload message only), due_at UTC, due_date local and state.
- **commitments:** open commitments with due state overdue / due today / upcoming within
  the window; each list capped at 10 with totals and `open` count.
- **goals:** active goals with target state overdue / due today / target within the
  window after today (`due_next`); capped lists and totals plus `active` count.
- **waiting:** open waiting replies using `waiting_summary`; `open`, `items`/`items_total`
  and `overdue`/`overdue_total` (expected date passed), capped at 10; includes person,
  question, sent/expected dates and age/overdue days.
- **renewals:** renewal radar items (expired or within their lead time) via
  `renewal_summary`; `count` and capped `items`.
- **mail:** unread local mail triage (`MailStore.triage`, limit 200) with `unread_total`,
  per-category `counts` (`needs-you`, `waiting`, `fyi`, `junk`) and up to 10 needs-you
  items (id, from, subject, age_days, reason) with `needs_you_total`; no body/excerpt.
- **captures:** capture inbox count and up to 10 summaries (id, <=200-char text,
  suggested destination, created_at).
- **watchers:** watched-folder count, pending event count (sum of folder pending counts)
  and up to 10 new events (id, folder, kind, rel_path, size, detected_at).
- **wellbeing:** 7-day trend ending `on`: `checked_in_today`, `streak`, `week_count`/
  `week_days`/`week_missing_days`, 7-day `week_averages`, and `latest`
  (date/mood/energy/sleep_hours/stress only — note text is never included).
- **approvals:** raw read-only pending approval rows (count `pending`, up to 10 items with
  id, capability_id, expires_at, created_at, `items_total`); no expiry cleanup or writes.
- **focus:** ordered actionable lines, capped at 12 with `focus_total`: pending approvals;
  overdue goals, commitments, waiting replies, renewals and reminders; today's calendar
  events; goals due today/next; commitments due today/upcoming; reminders today/upcoming;
  mail needs-you count; capture inbox count; pending watched-file event count.

## CLI, gateway and instant answers

```text
sakura brief [--on YYYY-MM-DD] [--days N] [--json]
```

Runs `brief.daily` through the executor with provenance, audit and verification (exit 0
succeeded/preview; 1 on failure). Gateway read-only: `brief` (default 3 days),
`brief today` (1 day), `brief week` (7 days), `brief DAYS` (1–14); other forms print
usage. Instant examples: `daily brief`, `morning brief`, `show my daily brief`,
`what should I do today`, `what is on today`, `brief me`, `start my day`,
`what is on my plate today`.

## Tests and live smoke

`tests/test_brief.py` adds **3 tests**:

- `test_daily_brief_aggregates_all_stores_focus_and_lines`: full seeded stores (calendar
  events, 5 commitments, active/done/paused goals, waiting, renewals, 4 unread mail
  categories, captures, watcher new event, 3 wellbeing days with notes, reminders
  including cancelled/far, pending approval); asserts section counts/items, focus order
  and cap, human lines, wellbeing note absence, days=1 window, pending approval remains
  pending, and invalid days.
- `test_empty_brief_verified_capability_and_invalid_inputs`: empty-store zeros and
  human guidance; local-only/read-only shelf metadata; preview; verified executor run;
  invalid on/days failures; verification fails if an input changes between run and
  verify.
- `test_instant_cli_gateway_and_prompt_examples`: all declared example questions match
  `brief.daily` via instant answers with verified output; CLI JSON/human and error paths;
  gateway `brief`, `brief today`, `brief week`, `brief 2`, invalid usage.

Live throwaway-home smoke (`/tmp/opencode/run_brief_smoke.py`; temp HOME/`SAKURA_HOME`,
`TZ=Asia/Kathmandu`, no model; removed afterward) on 26 December 2026:

```text
seeded via CLI: 2 calendar events, 3 commitments, 3 goals, 1 waiting, 2 renewals,
  4 unread mail (needs-you/waiting/fyi/junk), 2 captures, 1 watcher + new.pdf event,
  3 wellbeing check-ins (2026-12-26 note PRIVATE-BRIEF-NOTE), 4 reminder jobs,
  1 pending approval
brief --on 2026-12-26 --days 3 --json -> succeeded verified:
  window 2026-12-26..2026-12-28; approvals pending 1; calendar 2 (1 today);
  reminders 4 active (1 overdue, 1 today, 1 upcoming);
  commitments 3 open (1 overdue, 1 today, 1 upcoming);
  goals 3 active (1 overdue, 1 today, 1 in window);
  waiting 1 open (1 overdue); renewals 2;
  mail 4 unread (needs-you 1, waiting 1, fyi 1, junk 1);
  captures 2; watchers 1 folder/1 pending;
  wellbeing checked in today, streak 3, latest 2026-12-26 mood 5/energy 4/sleep 7.5h/stress 2;
  focus_total 17, 12 shown; note text absent
human brief -> provenance line, "Daily brief — Sat 26 Dec 2026 (window 2026-12-26..2026-12-28,
  3 day(s))", Focus with approval/goal overdue/commitment overdue/waiting/renewals/reminder
  overdue/today event/goal due today+next/commitment due today+next "... and 5 more.",
  Calendar/Reminders/Commitments/Goals/Waiting/Renewals/Mail/Captures/Watchers/Wellbeing/
  Approvals sections, "verification: passed — daily brief for 2026-12-26 checked
  (12 focus item(s))"; PRIVATE-BRIEF-NOTE absent
brief --on 2026-12-26 --days 1 -> window to 2026-12-26, calendar 1, commitments due_today 1,
  upcoming 0
instant: daily brief / morning brief / what should I do today / what is on today
  -> Daily brief — Sat 26 Dec 2026 ... Focus ... Team sync
read-only: approval status remains pending; data verify ok; commitments still 3
error paths: bad on date, days 0, days 15 -> exit 1 with clear errors
temp home removed; smoke_cleanup=ok
```

## Not in this slice

No schema or bundle change; no writes, notifications, reminders or automatic actions; no
model summarization or advice; no external calendar/mail fetch; no change to weekly review
or other capabilities; no owner real-home setup change.
