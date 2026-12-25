# Goals, progress updates and weekly reviews

Implemented 26 December 2026 as the next personal-assistant slice: explicit local goals
with progress history plus a deterministic **weekly review** that pulls together goals,
commitments, waiting replies, renewals, capture inbox, watched-folder events and the local
calendar. Everything is local; no model or network is used.

## Data model (SQLite migration 17)

`goals` table:

- `id`, `title` (required one-line, <=200 chars), `area` (one of `health`, `work`,
  `finance`, `learning`, `relationships`, `personal`, `other`; aliases such as `money` ->
  `finance`, `career` -> `work`, `study` -> `learning`, `family`/`friends` ->
  `relationships`, `self`/`home` -> `personal`), `horizon` (`week`, `month`, `quarter`,
  `year`, `someday`; aliases `weekly`, `monthly`, `quarterly`, `yearly`, `annual`,
  `long`, `short`), optional `target_date` (YYYY-MM-DD), `progress` (integer 0–100),
  `notes` (multi-line <=4000 chars), `status` (`active`, `paused`, `done`, `dropped`),
  `updates_json`, `created_at`, `updated_at`, `done_at`.
- `updates_json` holds the progress-update history for the goal: list of
  `{id, progress, note, created_at}` (id starts at 1, progress 0–100, note <=1000 chars,
  <=500 entries). `goals update` appends one update with timestamp, updates the goal's
  progress (when `--progress` is given) and sets `updated_at`; `--progress` and/or
  `--note` is required. Updates on dropped goals are refused.
- Validation rejects empty/control-character titles, unknown area/horizon/status, bad
  target dates, out-of-range/boolean progress and malformed updates; deletes are secure
  (`secure_delete` + `VACUUM`).
- Derived on read (`decorate_goal` / `goal_summary`): `days_until_target`, `overdue_days`,
  `target_state` (`none`, `overdue`, `today`, `soon` <=7 days, `later`), `update_count`,
  `last_update_at`, `stale_days` (since `updated_at`) and `needs_attention` (active goal
  overdue or due within 7 days with progress <100).
- Store surface: `add`, `get`, `list` (status default `active` or `all`; filters `area`,
  `horizon`, `within_days` with overdue included; sorted target date with no-target
  last), `edit` (title/area/horizon/target_date/notes; progress via update), `update`,
  `updates`, `set_status`, `done`, `pause`, `resume`, `drop`, `reopen`, `delete`,
  `export_data`.

## Capabilities and instant answers

- **`goals.list {status?, area?, horizon?, within_days?}`** (read-only, local-only, on
  shelf) returns `as_of`, filter fields, `count`, goal summaries and a `summary` with
  counts `active/paused/done/dropped`, `overdue` and `due_soon` across all goals. Verified
  by re-running for the recorded `as_of` and comparing the complete payload. Preview says
  read-only. Instant examples: `what are my goals`, `show my goals`, `what are my active
  goals`, `how are my goals going`, `list my goals`, `what goals are due`,
  `what goals are due this week` (within 7 days), `what goals are due soon` (within 14
  days), `what are my paused goals`, `what goals did I finish`.
- **`review.weekly {on?}`** (read-only, local-only, on shelf) runs the weekly review for
  `on` (YYYY-MM-DD, default today) and is verified by re-running for the recorded
  `as_of` and comparing the complete payload. Instant examples: `weekly review`,
  `do my weekly review`, `my weekly review`, `week review`, `how did my week go`,
  `what should I focus on this week`.

## Deterministic weekly review

Window: trailing 7 days ending on `as_of` (`from = as_of - 6 days`) and the next 7 days
(`next_7_days_to = as_of + 7 days`). Output sections:

- `window`: `{from, to, next_7_days_to}`.
- `goals`: status `counts`; `active`, `overdue`, `due_soon` summaries; `done_this_week`
  (status done with `done_at` in window); `updated_this_week` entries
  `{goal_id, title, progress, note, created_at}`.
- `commitments`: `open` count, `overdue`, `due_soon` (due today..as_of+7), `done_this_week`.
- `waiting`: `open` count, `overdue` (expected date before as_of), all waiting `items`.
- `renewals`: `due` count and summaries from the renewal radar (per-record lead windows,
  including expired).
- `captures`: `inbox` count and summaries (`id`, trimmed text, suggested destination,
  created_at).
- `watchers`: watched folder count, pending new-event count and pending metadata events.
- `calendar`: local ICS events overlapping `as_of..as_of+7` (`uid`, summary, start, end,
  location); a malformed calendar file becomes an `error` field rather than crashing the
  review.
- `focus`: ordered actionable lines (overdue goals, overdue commitments, overdue waiting,
  renewals due/expired, goals due within 7 days, commitments due in next 7 days, capture
  inbox count, watched-file events to review, then non-overdue waiting questions); capped
  at 8 with `focus_total` in the payload. `highlights`: goal done this week, goal updates
  this week, commitments done this week.
- `review_lines(output)` renders a verdict-first report: heading
  `Weekly review — 20 Dec – 26 Dec 2026 (as of 2026-12-26)`, one summary line each for
  Goals/Commitments/Waiting/Renewals/Captures/Watchers/Calendar, then **Focus** and
  **Highlights** (or `- nothing urgent found` when nothing is pending).

## CLI and gateway

```text
sakura goals add TITLE [--area AREA] [--horizon HORIZON] [--target YYYY-MM-DD]
  [--progress 0..100] [--notes TEXT]
sakura goals list [--status active|paused|done|dropped|all] [--area A] [--horizon H]
  [--within-days N] [--json]
sakura goals show ID [--json]
sakura goals edit ID [--title T] [--area A] [--horizon H] [--target DATE|"" ] [--notes TEXT]
sakura goals update ID [--progress N] [--note TEXT] [--json]
sakura goals done|pause|resume|drop|reopen|delete ID [--json]
sakura review weekly [--on YYYY-MM-DD] [--json]     # review defaults to weekly
```

`review weekly` runs through the executor (`review.weekly`), recording provenance, audit
and independent verification; exit 0 on succeeded/preview, 1 otherwise. Gateway read-only:
`goals [list|show ID|due]` (list/due via `goals.list`, due = within 7 days) and
`review [weekly]` (via `review.weekly` with verification line); both registered in the
gateway command table and help.

## Data lifecycle (bundle v9, migration 17)

- `data export` became `sakura.data-export/v9` with this slice, adding `goals` (including
  each goal's `updates` history); v1–v8 bundles remain accepted (missing `goals` is empty).
  (Later slices moved the current bundle to v10; older bundles stay accepted.)
- Goal validation on restore rejects malformed rows/updates atomically. Merge skips
  existing goals by `(title, area, horizon, target_date, created_at)`; replace requires
  `--confirm-replace` and deletes/reinserts goals atomically.
- `data delete --scope goals|all` previews by default and secure-deletes goals with
  vacuum. Live verification validates goal rows (`goals_invalid` on failure) and reports
  `goals`; `data verify FILE` reports `goals` in summary.
- Existing schema-version assertions in other test suites were updated from v8 to v9 and
  the migration-set assertion to 1..17.

## Tests and live smoke

`tests/test_goals.py` adds **5 tests**:

- `test_goal_crud_progress_history_validation_and_secure_delete`: add/defaults/area and
  horizon aliases/list ordering and filters, edit preserving updates, update history
  (progress/note/both), derived target states/needs_attention/stale fields,
  done/pause/resume/drop/reopen and dropped-goal refusals, validation errors, missing
  errors, secure delete removing secret notes.
- `test_weekly_review_aggregates_all_stores_and_focus`: goal states/updates/done-this-week,
  commitments overdue/due-soon/done, waiting overdue/open, renewal radar, capture inbox,
  watcher pending, calendar upcoming, focus order/cap and highlights; empty-state review
  and lines.
- `test_instant_and_verified_capabilities`: instant goals list/due/paused/done and weekly
  review/focus/week questions, read-only previews, verified `goals.list`/`review.weekly`,
  invalid args/date refusals.
- `test_cli_goals_review_and_gateway`: full goals CLI JSON/human and error paths,
  `review weekly --on` verified JSON/human, gateway `goals`, `goals due`, `goals show`,
  `review`, `review weekly`.
- `test_data_bundle_v9_roundtrip_delete_restore_and_v8_legacy`: v9 export/verify/live,
  delete scope goals, restore with update history, merge/replace, invalid status refusal,
  legacy v8 restore with zero goals.

Live throwaway-home smoke (`/tmp/opencode/run_goals_smoke.py`; temp `HOME`/`SAKURA_HOME`,
`TZ=Asia/Kathmandu`, no model; removed afterward) on 26 December 2026:

```text
goals add Run 5k (health/month target 2027-01-01 progress 20) id 1; Read 2 books (learning/
  quarter 50) id 2; Pay tax (finance/week target 2026-12-24 10) id 3; Wrap gifts
  (personal/week target 2026-12-25 100) id 4
goals update 1 --progress 45 --note "3 runs done" -> goal 45%, update id 1
goals done 4 -> status done with done_at
goals show 1 -> updates 1 with note; goals list -> active [3 Pay tax overdue, 1 Run 5k
  soon, 2 Read 2 books none]
added commitments Send insurance form due 2026-12-24, Call bank due 2026-12-29; waiting
  Priya (expected 2026-12-24) and Bank; renewal Insurance expires 2027-01-05; captures
  note/todo (2); watcher Watched baseline old.txt + new.txt pending 1; calendar Team sync
  2026-12-28 12:00Z
review weekly --on 2026-12-26 --json -> succeeded verified: goals 3 active/1 done/1 overdue/
  1 due soon/1 done this week/1 update; commitments open 2 overdue 1 due soon 1; waiting
  open 2 overdue 1; renewals due 1; captures inbox 2; watchers 1 pending in 1 folder;
  calendar upcoming 1; focus_total 8; highlights Goal done #4 Wrap gifts, Goal update #1
  Run 5k → 45% — 3 runs done
human review: Weekly review — 20 Dec – 26 Dec 2026 (as of 2026-12-26) with Focus list and
  "verification: passed — weekly review for 2026-12-26 checked (8 focus item(s))"
instant "what are my goals" -> Active goals (3): ...; "what goals are due this week" ->
  active due/overdue goals; "weekly review" -> weekly review report
edit notes, pause/resume verified; error paths: progress 101, target 2026-02-30, edit no
  changes, update no progress/note, review invalid date all exit 1 with clear errors
data export -> v9 goals=4; data verify FILE ok goals=4; data verify live ok goals=4;
  data delete --scope goals --apply -> goals 4; restore --apply -> added goals 4 with Run
  5k update history preserved; data verify live ok
temp home removed; smoke_cleanup=ok
```

## Not in this slice

No goal reminders/notifications or automatic job creation (use existing jobs/reminders
explicitly), no sub-goal/OKR hierarchy or habit streaks, no automatic carry-over of
unfinished commitments into goals, no edits to the calendar/commitments from the review
(read-only), and no cloud/model summaries of the review.
