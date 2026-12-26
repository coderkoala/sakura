# R46: everything seen as one

Requirement `R46`. Code: `src/sakura/history.py`, `src/sakura/history_cli.py`. Tests: `tests/test_history.py`.

`everything` turns notes, contacts, commitments, waiting replies, mail, drafts, captures, expenses, goals, voice memos, wellbeing,
renewals, calendar events and records into the same small items: the local day, a line, where it is from, and whether it is open or done.
All views filter, count and group those items. No model sums anything up and nothing is written, except by `sakura journal`.

- `history.search`: every word has to be in an item, from the start of a word on. Newest first, with the place where it was found.
  The opt-in document index is asked too.
- `history.about`: a contact is also found by its other names and mail addresses. Open promises, questions and debts come first.
- `history.day`, `history.years` (three days around today's date in ten years before), `history.review` (a month or year next to the
  same number of days before it).
- The journal is one record; each entry is added to its log. `sakura evening` asks three questions in a terminal and adds the answers.

Sensitive notes are never shown here. The audit log keeps that a view ran, not the words or the result. Only a local model can be given
these tools. No migration.

Limits: a topic is found by its words, not by its meaning. Conversations are not searched, because they are not kept by default.
