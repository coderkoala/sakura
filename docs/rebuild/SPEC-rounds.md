# R59: rounds, what if, tuning, tax dates

Requirement `R59`. Code: `src/sakura/rounds.py`, `rounds_cli.py`. Tests: `tests/test_rounds.py`.

- **Rounds** are reminders made at the start, so they come without a program that keeps running. `stop` cancels those that are left and logs the work
  without the pauses. `--check` asks in each pause what got done, for working side by side with somebody who is not there.
- **What if** compares a day with and without one more event, using the same working hours and task plan as `sakura todo plan`. It writes nothing.
- **Tuning** counts how reminders with buttons were answered. After three times it proposes to drop one that is mostly closed, or to move one that is mostly put off.
- **Tax dates:** VAT and withheld tax by the 25th of the next Nepali month; instalments at the end of Poush (40%), Chaitra (70%) and Ashadh (100%); the
  yearly return by the end of Ashwin. Looked up on 26 December 2026 in publications of advisers (udhamsathi.pages.dev, lawalpine.com, lookuptax.com). No official notice
  for 2083/84 was found, and Sakura says so each time.
- **Nepali due dates** without a year mean the next one: `10 Poush`, `१० पुष`.
