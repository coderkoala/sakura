# R44: dated records of everyday life

Requirement `R44`. Code: `src/sakura/records.py`, `src/sakura/records_cli.py`. Tests: `tests/test_records.py`.

Many wishes on the owner's list have one shape: a title, a few fields, perhaps a next date, and a log. They share one store and one
engine. A kind is declared in `KINDS` with its fields and a rule for the next date; a new kind needs no migration and no new command.

| Rule | Next date | Used by |
| --- | --- | --- |
| `log` | `every` after the latest entry | routine, habit, medicine, vehicle, key |
| `period` | first date plus one `every` for each entry, so paying late settles one month | bill, subscription |
| `ladder` | 1, 3, 7, 16, 35, 90, 180, 365 days while the answer is known; back to 1 day when it is not | fact, highlight |
| `once` | one date; an entry settles it for some kinds | the others |

- Everything else (streak, medicine left, balance change, days in a country) is worked out when read. Taking an entry back with
  `sakura records unlog` takes back what followed from it.
- Capabilities: `records.due`, `records.list`, `records.last` only read. `records.add` and `records.log` change something, so a model
  needs the owner's exact approval.
- The audit log keeps that a record capability ran, not its title, fields, numbers or notes: the log is never cut, and a deleted
  symptom must not live on in it. An approval that waits still holds its exact arguments, as every approval does.
- The daily brief names what is due, except health records, which it only counts.
- Migration 21 (`records`, `record_log`); data bundle v12. Older bundles restore as before.

Limits: amounts are never converted between currencies. `medicine` keeps count and gives no medical advice. `stay` counts the first and
last day; a visa's own rules can differ. `key` holds a reminder and never the secret.
