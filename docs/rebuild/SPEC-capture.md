# Unified capture inbox

Implemented 26 December 2026 from the owner's personal-assistant list (`3.1 Unified capture
inbox`, `12.1 One inbox`) with quick-capture CLI and hotkey entry. Capturing writes only the
capture text + deterministic suggestion to the local inbox; triage/accept/route explicitly
creates one real destination item. No model or network is needed.

## Data model

SQLite migration 15 adds `captures` and `expenses`:

- `captures`: `text`, `source` (`cli`, `hotkey`, ...), `state` (`inbox|triaged|dropped`),
  `suggested_destination`, `suggested_fields_json`, `destination`, `fields_json`,
  `target_ref`, `created_at`, `updated_at`, `triaged_at`.
- `expenses`: `capture_id`, `amount` (canonical decimal string), `currency` (3-letter,
  default NPR), `note`, `spent_on`, `source`, `created_at`.
- Validation rejects empty/oversized text, control characters, bad state/destination/
  fields, non-positive/invalid expense amounts, bad currency/dates, and unknown fields.
  Deletes use secure SQLite deletion (`secure_delete` + `VACUUM`).

## Quick capture and deterministic suggestion parser

`sakura capture TEXT...` is a shortcut for `sakura capture add TEXT...` (and
`sakura hotkey --capture` / `sakura capture hotkey` opens the quick-capture dialog via
PyQt6 with kdialog fallback; `--instructions` prints the desktop shortcut command
`sakura hotkey --capture`).

`parse_capture` is pure and deterministic:

- explicit prefixes (case-insensitive): `todo:`, `remind:`/`reminder:`, `note:`,
  `event:`, `expense:`
- `todo:` removes a resolved deadline (`by Friday`, `tomorrow`, `2026-12-30`, ... via the
  commitments deadline parser) into `task`/`due_date`/`due_text`
- `remind:` accepts `TEXT @ WHEN`, trailing `in 10m`, `at tomorrow 09:00` or an ISO
  date-time; `WHEN` is resolved with the same clock parser as jobs; missing time is
  allowed as a suggestion but `accept`/route requires `--at`
- `note:` stores text
- `event:` accepts `SUMMARY @ YYYY-MM-DD HH:MM[-HH:MM] [TZ]` or leading date/time then
  summary; end defaults to start + 1 hour; optional timezone token
- `expense:` accepts `450 NPR lunch`, `NPR 450 lunch`, `$12.50 coffee`, optional
  `on YYYY-MM-DD`; canonical decimal amount/currency/note/spent_on (default NPR/currency,
  today date)
- heuristics without a prefix: `remind ...` -> reminder, `todo ...` -> todo,
  `<currency> <amount>` / `<amount> <currency>` -> expense, everything else -> note.

## Triage into real destinations

`sakura capture inbox` lists untriaged items with suggestions; `sakura capture accept ID`
uses the stored suggestion; `sakura capture route ID DEST ...` overrides destination and
fields; `drop ID` drops an inbox item and `delete ID` securely deletes the capture row.
Routing requires an inbox item (already triaged/dropped is refused) and writes:

| Destination | Target | Fields |
| --- | --- | --- |
| `todo` | commitments store (`source="capture"`) | `task` required, optional `due_date`/`due_text` |
| `reminder` | jobs reminder (`submit_reminder`) | `text` required, `at` required (`ISO`, `tomorrow 09:00`, `+2h`, ...) |
| `note` | explicit user memory (`source="capture"`) | `text` required |
| `event` | local ICS calendar (`calendar.add_event`, default +1h end) | `summary`, `start`, optional `end`, `timezone`, `description`, `location` |
| `expense` | `expenses` row linked to capture | positive `amount`, 3-letter `currency`, `note`, `spent_on` |

Failed routing leaves the capture in the inbox (no silent loss); successful routing stores
destination fields + `target_ref` and marks the capture triaged. `capture expenses` lists
captured expense rows for a future ledger.

## CLI, gateway and capability

```text
sakura capture TEXT... | capture add TEXT... [--source S]
sakura capture inbox [--limit N] | list [--state inbox|triaged|dropped|all]
sakura capture show ID
sakura capture accept ID
sakura capture route ID todo|reminder|note|event|expense
  [--task T] [--due DATE] [--text T] [--at WHEN] [--summary T]
  [--start ISO] [--end ISO] [--tz TZ] [--description T] [--location T]
  [--amount A] [--currency C] [--spent-on DATE] [--note T]
sakura capture drop ID | delete ID | expenses [--limit N]
sakura capture hotkey [--toolkit auto|qt|kdialog] [--instructions]
sakura hotkey --capture [--instructions]
```

Read-only local-only shelf capability `captures.inbox {limit?}` with instant examples
`what is in my capture inbox`, `show my capture inbox`, `what did I capture`,
`capture inbox`, `check my capture inbox`; verification re-reads the inbox and compares.
Gateway supports read-only `capture [inbox|show ID]`.

## Data lifecycle

`data export` bumped to `sakura.data-export/v7` adding `captures` and `expenses`; v1–v6
bundles remain accepted (missing arrays empty). Merge skips identical captures/expenses;
replace requires `--confirm-replace` and deletes rows not in the bundle; invalid rows fail
atomically before writes. `data delete --scope captures|expenses|all` previews by default
and secure-deletes with vacuum. Live `data verify` validates capture/expense rows and
reports counts.

## Tests and live check

`tests/test_captures.py` adds 6 tests: suggestion parser all prefixes/heuristics/time
resolution/validation; store + routing into all five real destinations, overrides,
inbox/dropped state, secure delete; CLI quick-capture rewrite/inbox/show/accept/route/
expenses/calendar list/drop/delete/errors; kdialog capture fake-run + instructions/display;
instant inbox + model-read verified capability; v7 bundle round-trip/delete/restore/
replace/invalid-expense refusal/v6 legacy restore.

Live throwaway-home smoke (temp `SAKURA_HOME`, removed afterwards) on 26 December 2026:
quick-captured `todo: call Priya by Friday`, reminder `stretch @ 2030-01-01T09:00Z`,
note `remember the milk`, event `Team meeting @ 2030-01-02 10:00-11:00 UTC`, expense
`450 NPR lunch on 2026-12-25`; inbox count 5 and instant inbox showed all suggestions;
accept created commitment `call Priya`, reminder job `stretch` due 2030-01-01T09:00Z,
memory note source capture, calendar event 10:00–11:00 UTC, expense row NPR 450 lunch
2026-12-25; inbox empty afterward; hotkey capture instructions printed; v7 export
captures=5 expenses=1 mode 0600 verified; delete scopes 5/1, restore added 5/1, live
verify ok.
