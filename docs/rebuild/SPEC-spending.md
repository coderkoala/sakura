# Read-only deterministic spending summary

Implemented 26 December 2026 as the next personal-assistant slice: a strictly **read-only
spending summary** over Sakura's existing local `expenses` table (captured via
`sakura capture "expense: ..."` / capture triage). Expenses are grouped by currency with
no conversion or guessing; the current local-date window is compared with the preceding
equal-length window. No schema or bundle change (stays migration 19 / data bundle v11);
no model/network/write/notification.

## Capability and window

Read-only local-only shelf capability **`spending.summary {days?, on?, currency?}`**:

- `on` is the report local date `YYYY-MM-DD` (default today); `days` is 1–366 local dates
  ending on `on` inclusive (default 30). Window is `from_date = on - days + 1` through
  `to_date = on`; the previous window is the immediately preceding equal-length range
  (`previous_window {from_date, to_date}`).
- `currency` optionally filters to one 3-letter code (case-insensitive, normalized
  uppercase). Without it, all currencies present in either window are shown.
- Calculations use Decimal arithmetic on stored amount strings and round to 2 decimals
  (`ROUND_HALF_UP`), so `0.10 + 0.20` is exactly `0.30`; amounts/totals/deltas are
  formatted as 2-decimal strings. Mixed currencies are never summed together.
- Preview `{mutates: false, effect: ...}`. Verification re-runs with the recorded
  `as_of`, `days` and normalized `currency` and fails if inputs changed.
- Output:
  - `as_of`, `from_date`, `to_date`, `days`, `currency` (normalized or null),
    `previous_window`, `count` (expense rows in current window after filter).
  - `currencies` sorted by code; each has `currency`, `total`, `count`, `average` (null
    when count is 0), `today {total, count}` (entries with `spent_on == on`), `previous
    {from_date, to_date, total, count}`, `delta` (`current - previous`, signed 2-decimal
    string), `direction` (`up`/`down`/`same`), and `largest` (largest current expense as
    entry or null). Currencies with previous spending but none in the current window still
    appear with `total: "0.00"`, `count: 0`, negative delta, `direction: "down"`.
  - `recent`: up to 10 current-window expense entries ordered by `spent_on` descending
    then id descending; each entry has id, 2-decimal amount, currency, <=200-char note,
    spent_on, source, created_at.
- Human output (`spending_lines`): `Spending — last N day(s) ending DATE` (+ `(CODE)`
  when filtered); when no matching rows, `No expenses recorded in the N day(s) ending
  DATE.` (or `for CODE`) plus the capture hint `Add one with: sakura capture "expense:
  450 NPR lunch"`. Otherwise one line per currency:
  `NPR: 1250.00 across 3 expense(s) (average 416.67); today 450.00; previous 7 day(s):
  800.00 (up 450.00)` (`same` when zero delta; `(down X)` for negative), an optional
  `- largest: CODE AMOUNT on DATE — note`, then `Recent:` lines
  `- DATE CODE AMOUNT note [#id]`.

## CLI, gateway and instant answers

```text
sakura spending [--days N] [--on YYYY-MM-DD] [--currency CODE] [--json]
```

Runs `spending.summary` through the executor with provenance, audit and verification
(exit 0 succeeded/preview; 1 on failure). Gateway read-only: `spending` (default 30
days), `spending today` (1), `spending week` (7), `spending month` (30), `spending DAYS`
(1–366); other forms print usage. Instant examples: `spending summary`,
`show my spending summary`, `how much did I spend`, `how much did I spend today`
(days 1), `how much did I spend this week` (days 7), `how much did I spend in the last 30 days`
(days 30), `what did I spend on recently`, `my expenses summary`, `spending trend`.

## Tests and live smoke

`tests/test_spending.py` adds **3 tests**:

- `test_summary_currencies_previous_window_today_largest_recent_and_validation`: seeded
  expenses across current/previous/outside windows and NPR/USD/EUR currencies with
  decimal amounts; asserts windows, per-currency totals/counts/averages/today/previous/
  delta/direction/largest, previous-only currency with zero current, recent ordering,
  currency filters (including lowercase, previous-only, absent), days=1, human lines,
  invalid days/currency, and no store mutation.
- `test_empty_and_verified_capability`: empty summary and guidance, capability metadata,
  preview, verified executor run, invalid on/days/currency failures, verification fails
  when an expense is added between run and verify.
- `test_instant_cli_gateway`: all declared examples verified with expected day windows;
  CLI JSON/human + currency filter + error paths; gateway `spending`, `today`, `week`,
  `month`, numeric days and invalid usage.

Live throwaway-home smoke (`/tmp/opencode/run_spending_smoke.py`; temp HOME/`SAKURA_HOME`,
`TZ=Asia/Kathmandu`, no model; removed afterward) on 26 December 2026:

```text
seeded 11 expenses via capture add + accept (current window 2026-12-20..26:
3 NPR + 3 USD; previous 2026-12-13..19: 1 NPR + 1 USD + 1 EUR; old 12-12 and
future 12-27 NPR excluded)
spending --on 2026-12-26 --days 7 --json -> succeeded verified:
  count 6; currencies EUR/NPR/USD
  NPR total 1250.00 count 3 average 416.67 today 450.00 previous 800.00 delta +450.00 up
    largest 500.00 hotel 2026-12-22
  USD total 20.30 count 3 average 6.77 today 0.00 previous 5.00 delta +15.30 up
    largest 20.00 book (0.10+0.20 exact)
  EUR total 0.00 count 0 average null today 0.00 previous 10.00 delta -10.00 down
  recent: lunch/groceries/hotel/candy/gum/book ordered newest first
human spending -> provenance, "Spending — last 7 day(s) ending 2026-12-26",
  per-currency lines, largest lines, Recent, "verification: passed — spending summary for
  2026-12-26 checked (6 expense(s), 3 currency(ies))"
filters: --currency npr count 3; --days 1 count 1 total 450.00; --currency eur down;
  --currency jpy human "No expenses recorded for JPY in the 7 day(s) ending 2026-12-26."
instant: spending summary / how much did I spend this week / how much did I spend today /
  what did I spend on recently -> Spending — last 30/7/1/30 day(s) ... NPR ...
data verify ok; capture expenses still 11
error paths: bad on date, days 0, days 367, currency US -> exit 1 with clear errors
temp home removed; smoke_cleanup=ok
```

## Not in this slice

No schema or bundle change, no exchange-rate conversion, no budgets/goals or recurring
expense detection, no category inference beyond stored notes, no edits/deletes, no
reminders/notifications, no model/network, and no owner real-home setup change.
