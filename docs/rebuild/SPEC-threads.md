# R60: repeating events, the days ahead, after a meeting, old notes

Requirement `R60`. Code: `src/sakura/calendar.py`, `threads.py`, `threads_cli.py`. Tests: `tests/test_threads.py`.

- **A change to the calendar touches only its event.** Before R60 each add, edit or delete wrote the whole file anew from the few fields Sakura knows. Repeat
  rules, people, alarms and tasks of an imported file were lost. Now all other lines stay, and so do people and alarms of the event itself.
- **Repeating events** are written out 400 days back and ahead: daily, weekly, monthly and yearly, with interval, count, end, weekdays, `EXDATE` and moved ones
  (`RECURRENCE-ID`). The clock time stays the same through summer time. For any other rule only the first event shows, and `sakura calendar check` says so. An event
  that repeats cannot be edited here; deleting it by its own UID deletes all of it.
- `DURATION`, and days without an end, are read. The text of an alarm is no longer taken for that of the event.
- **`sakura everywhere`** searches saved pages and conversations too. It is a command only: a page can say anything, so the model gets no such tool.
- **`sakura again`** counts shared words, rare ones more. It is no search by meaning.
