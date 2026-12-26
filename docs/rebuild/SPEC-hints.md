# R63: routines from words, sites, before a trip

Requirement `R63`. Code: `src/sakura/hints.py`, `hints_cli.py`, `rules.py`. Tests: `tests/test_hints.py`. Kind: `site`.

- **`sakura every`** matches each wish with the instant answers, without the model. What only reads becomes a rule that shows the answer, all else a plain reminder.
  It prints the rules and writes nothing without `--yes`. The new rules go to the end of `rules.toml`; if the file could not be read afterwards, it is put back.
- **`vip = true`** in a mail rule means people marked as VIP in the contacts, compared by their whole address.
- **`sakura sites`** connects to the sites that the owner named, only when the command is run. The earlier of certificate and domain becomes the date of the record.
- **`sakura nudges`** takes flights, buses and trains from the calendar within the days of the trip. Run again, it adds only what is missing.
- The `paperwork` template names no fees or papers of an office, since those change; it asks for the official page to be kept.
