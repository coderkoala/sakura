# Wellbeing check-ins and trend summaries

Implemented 26 December 2026 as the next personal-assistant slice: an explicit **local
wellbeing check-in store** and deterministic **trend summaries** with a verified read-only
capability. Check-ins are self-reported (mood, optional energy, sleep hours, stress and
private note), stored only locally; no model, network, wearable or medical advice is
involved, and trends never include note text.

## Data model (SQLite migration 18)

`wellbeing_checkins`:

- `id`, `date` (local date YYYY-MM-DD, **unique**: at most one check-in per day), `mood`
  (required integer 1–5), `energy` (optional 1–5), `sleep_hours` (optional finite number
  0–24), `stress` (optional 1–5), `note` (optional multi-line <=2000 chars),
  `created_at`, `updated_at`.
- Validation rejects bad/impossible dates, duplicate dates, out-of-range/boolean moods or
  scales, non-finite/out-of-range sleep, control characters and oversized notes. Duplicate
  date errors point to `edit`; deletes are secure (`secure_delete` + `VACUUM`).
- `WellbeingStore`: `add` (date defaults today), `get(id)`, `get_by_date(date)`,
  `resolve(ref)` (date `YYYY-MM-DD` or id), `list` (newest first; optional `from_date`/
  `to_date`, `days` ending today, `limit` 1–5000; `days` cannot combine with from/to),
  `edit` (mood/energy/sleep_hours/stress/note; optional values can be cleared to None;
  preserves created_at, updates updated_at), `delete` (false when missing), `export_data`.
- Display: `format_checkin` shows date, mood/energy/sleep/stress and a truncated one-line
  note; `show` prints the full note separately; list JSON uses a 240-char note summary.

## Trend summaries

`build_wellbeing_trends(store, end_date, days=14)`:

- Window is `days` local dates ending on `end_date` (1–365, default 14); previous window is
  the immediately preceding equal-length range. Output includes `as_of` (`end_date`),
  `from_date`, `to_date`, `days`, `count`, `missing_days`, `coverage_pct`, `current_streak`
  (consecutive check-ins ending at `to_date`; 0 if `to_date` has none), `latest` summary,
  `entries` (ascending summaries: date, mood, energy, sleep_hours, stress — **no notes**),
  `averages` (2-decimal mean of non-missing values: mood/energy/sleep_hours/stress),
  `previous` (`from_date`, `to_date`, `count`, `averages`) and `deltas`
  (current minus previous, 2 decimals, null when either window lacks that metric).
- `trend_lines` renders a friendly deterministic summary: `Wellbeing — last N day(s)
  ending DATE: count, missing, current streak`; one line per available metric with
  `(up/down X vs previous N day(s))` or `(same as previous window)`; a `Latest DATE: mood
  ...` line. With no check-ins it prints guidance to add one.
- Read-only local-only shelf capability **`wellbeing.trends {days?, on?}`**: `on` is the
  report date ending the window (default today); preview is read-only; verification
  re-runs with the recorded `to_date` and `days` and compares the complete payload.
- Instant examples: `wellbeing trends`, `show my wellbeing trend`,
  `wellbeing check-in summary`, `how have I been feeling`, `how is my mood`,
  `how are my energy levels`, `how have I been sleeping`, `how is my sleep`,
  `how am I doing this week` (days 7), `how have I been this week` (days 7).

## CLI and gateway

```text
sakura wellbeing add [--date YYYY-MM-DD|today|yesterday] --mood 1..5
  [--energy 1..5] [--sleep HOURS] [--stress 1..5] [--note TEXT]
sakura wellbeing list [--days N] [--from DATE] [--to DATE] [--limit N] [--json]
sakura wellbeing show DATE|ID [--json]
sakura wellbeing edit DATE|ID [--mood N] [--energy N|none] [--sleep H|none]
  [--stress N|none] [--note TEXT] [--json]
sakura wellbeing delete DATE|ID [--json]
sakura wellbeing trend [--days N] [--on DATE] [--json]
```

`wellbeing trend` runs through the executor (`wellbeing.trends`), with provenance,
audit and verification; exit 0 succeeded/preview, 1 otherwise. Optional values can be
cleared on edit with `none`/`null`/`clear`/`-`; `--note ""` clears notes. Gateway
read-only: `wellbeing` / `wellbeing list`, `wellbeing show DATE|ID`,
`wellbeing trend [DAYS]`; registered in the gateway command table and help.

## Data lifecycle (bundle v10, migration 18)

- `data export` is now `sakura.data-export/v10`, adding `wellbeing` (check-ins including
  notes and timestamps); v1–v9 bundles remain accepted (missing `wellbeing` is empty).
  Duplicate dates and invalid rows are rejected atomically.
- Merge skips existing check-ins by date; replace requires `--confirm-replace` and
  deletes/reinserts atomically.
- `data delete --scope wellbeing|all` previews by default and secure-deletes with vacuum.
  Live verification validates wellbeing rows (`wellbeing_invalid` on failure) and reports
  `wellbeing`; `data verify FILE` reports its count. Existing schema-version assertions in
  other suites were updated from v9 to v10 and the migration-set assertion to 1..18.

## Tests and live smoke

`tests/test_wellbeing.py` adds **4 tests**:

- `test_checkin_crud_filters_validation_and_secure_delete`: add/defaults/duplicate
  refusal, all field/date/range/NaN/inf validation, resolve by date/id, list ordering and
  from/to/days/limit filters and errors, edit + clearing optional values + preserved
  created_at, delete by date/id/missing and secure delete removing secret notes.
- `test_trends_averages_deltas_streak_empty_and_validation`: 7-day window averages,
  previous-window averages/deltas, missing/coverage/streak/latest/entries (notes absent),
  single-day no-previous deltas, empty window guidance and invalid days.
- `test_instant_and_verified_capabilities`: instant trend/mood/sleep/week questions with
  verified output, empty-home guidance, capability read-only/local/shelf preview, verified
  executor run with `on`/`days`, invalid date/days refusals.
- `test_cli_gateway_and_v10_bundle`: CLI add/duplicate/invalid/list/show/edit/clear/delete/
  trend JSON+human and errors, gateway list/show/trend, v10 export/verify/delete/restore/
  merge/replace, invalid mood and duplicate date refusals, v9 legacy restore with zero
  wellbeing.

Live throwaway-home smoke (`/tmp/opencode/run_wellbeing_smoke.py`; temp HOME/`SAKURA_HOME`,
`TZ=Asia/Kathmandu`, no model; removed afterward) on 26 December 2026:

```text
added 6 check-ins (Dec 18, 20, 21, 24, 25, 26) with mood/energy/sleep/stress/notes
duplicate date error "already exists (#2); use edit"; invalid mood/sleep/date errors
window list Dec 20..26 newest first; human list shows "mood 5/5, energy 4/5, sleep 7.5h,
  stress 2/5, note: great day"; show prints note; edit note verified
wellbeing trend --on 2026-12-26 --days 7 --json -> succeeded verified:
  count 5, missing_days 2, coverage_pct 71.4, current_streak 3
  averages mood 3.8, energy 3.2, sleep_hours 7.3, stress 2.8
  previous count 1 (2.0/2.0/6.0/5.0); deltas +1.8/+1.2/+1.3/-2.2
  latest 2026-12-26 mood 5 energy 4 sleep 7.5 stress 2; private note absent from trends
human trend: "Wellbeing — last 7 day(s) ending 2026-12-26: 5 check-in(s), 2 day(s) missing,
  current streak 3 day(s)." with Mood/Energy/Sleep/Stress lines + deltas + Latest line +
  "verification: passed"
empty window ending 2027-01-05 -> count 0 missing 7 verified
instant "how have I been sleeping" -> 14-day trend with Sleep 7.08 h/night;
instant "how am I doing this week" -> 7-day trend with deltas; instant "wellbeing trends"
error paths: bad on date, days 0, edit no changes, show missing all exit 1 with clear errors
data export -> v10 wellbeing=6; verify FILE ok wellbeing=6; verify live ok wellbeing=6;
  delete scope wellbeing apply -> 6; restore apply -> added 6 with note preserved; live verify ok
temp home removed; smoke_cleanup=ok
```

## Not in this slice

No reminders/jobs for check-ins, no streaks beyond consecutive check-in dates, no
wearable/phone/voice import, no hourly or multiple entries per day, no diagnosis or
medical advice, no automatic model comments on health data, and no extra encryption at
rest beyond Sakura's owner-only 0600 SQLite database and secure deletes.
