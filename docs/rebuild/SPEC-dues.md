# R68: deadlines, the last time, lakh and crore, mail to oneself

Requirement `R68`. Code: `src/sakura/dues.py`, `amounts.py`. Tests: `tests/test_dues.py`.

- **Deadlines.** A day read in a text counts only when a word such as "due", "by" or "until" stands within 40 characters before it. It is marked "read in the text", and is
  left out once it is past. `sakura ahead` and `brief.ahead` show the sure ones, so promises, goals and renewals are in the week ahead too.
- **The last time** looks in notes, finished records, indexed documents and jobs. Shell history is not read (see `AGENTS.md`).
- **Amounts** go through `amounts.money`. NPR and INR are grouped in lakh and crore; JSON keeps plain numbers. Never use the format `g` for an amount: it keeps six digits.
- **Mail to oneself:** the sender of a mail can be forged, so it only becomes an entry in the inbox. Mail that was there before the first look is left alone.
