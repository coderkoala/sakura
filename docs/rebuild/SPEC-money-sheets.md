# R47: budgets, outlook, odd charges, sheets and checklist templates

Requirement `R47`. Code: `src/sakura/money.py`, `src/sakura/sheets.py`, `src/sakura/sheets_cli.py`. Tests: `tests/test_sheets_money.py`.

- **Budgets** are records of the kind `budget`. An expense counts when its currency is the same and its note has one of the budget's words.
  An expense can count for two budgets.
- **Outlook**: bills and subscriptions with an amount, repeated up to the end, and debts with a date. What is late counts once, on its own
  date. Bills without an amount are named and not guessed. Nothing is paid, ever.
- **Odd charges**: the same amount for the same note within a day, or more than three times the median of at least three others.
- **Sheets** (`emergency`, `doctor`, `inventory`, `trip`) are plain Markdown from local records. `--out` writes a file with mode 0600 and
  never over another file. A sheet is made only when the owner asks on the command line: no model can make one.
- **Templates** fill a checklist that is ticked off by number. They are general reminders and not official lists.

Currencies are never converted or added to each other. No migration.
