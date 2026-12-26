# R45: tasks, a plan for the day, the focus timer and quiet

Requirement `R45`. Code: `src/sakura/focus.py`, `src/sakura/focus_cli.py`. Tests: `tests/test_focus.py`.

- **Tasks** are records (R44) of the kind `task`: minutes, context, project, what it waits for, not before a day, someday. Finishing one
  closes the record; taking the entry back opens it again. Tasks that wait or are put off stay out of "what can I do now", and tasks that
  are put off stay out of "what is due".
- **`todo.next`** answers "what can I do in 15 minutes", the most pressing first. A task without an estimate counts as 30 minutes.
- **`todo.plan`** puts due tasks, then others, into the free time between 09:00 and 17:00 and says when they do not fit. It writes nothing.
- **`calendar.load`** names overlaps, four hours or more without a ten-minute pause, and days without half an hour for lunch.
- **The timer** writes minutes to a record of the kind `time`. More than 16 hours is not believed: the owner says how long it was.
- **`focus.spent`** sums them by task and project. From three finished tasks with an estimate and logged time on, it says how far off the
  estimates are.
- **Quiet**: `sakura quiet 2h`, or a timer with an end, keeps notifications off the screen. Reminders still run, and what was held is in
  `sakura jobs notifications`.

The running timer and the quiet switch are in `session_state` (`focus.*`), are not exported, and go away with `data delete --scope records`.
No migration.

Limits: working hours are fixed at 09:00 to 17:00. Repeating events count once, as everywhere in the local calendar. The reminder at the
end of a timer needs the jobs worker (`sakura jobs systemd`).
