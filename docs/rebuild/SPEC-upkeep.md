# R51: one screen, and looking after what is kept

Requirement `R51`. Code: `src/sakura/upkeep.py`, `src/sakura/upkeep_cli.py`. Tests: `tests/test_upkeep.py`.

All tools read and propose. Nothing is closed, merged, moved or deleted by them.

- `brief.dash`: events left today, three tasks, what is due, the running timer, approvals that wait. No weather and no other computers.
- `calendar.together`: 9 to 17 on weekdays where each person lives, and free in the owner's calendar. One time a day, three at most. The
  calendars of the others are not known, and the answer says so. A contact without a time zone is an error, not a guess.
- `todo.stale`: 60 days for tasks, checklists and goals, 21 for habits, 180 for reading. Put-off tasks do not count.
- `review.memory`: two notes of one project are "nearly the same" when they share four fifths of their words.
- `renewals.sweep`: only names of files. A date counts when the name also has a word for a paper and a word for an end.
- `tidy.old`: by the date of the last change. It says nothing about how long a paper has to be kept by law.
- `privacy.map`: numbers of rows and the path of the database.
- `trust.why`: from the audit log: who asked, by which way, the rule, the approval, the check afterwards. It cannot say what a model thought.
- Kind `word`: the check before sending warns about the spellings under `not`.
- `sakura bookmarks` reads a copy of Firefox's file. It shows only folder names and numbers; `--take` puts addresses into the reading queue.
  The model has no tool for it.
