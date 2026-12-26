# R62: pages to watch, entries from a file

Requirement `R62`. Code: `src/sakura/onpages.py`, `onpages_cli.py`. Tests: `tests/test_onpages.py`. Kind: `page`.

- **Permission.** This follows the owner's decision on live data (26 December 2026): the owner switches each page on by naming it, its address is fixed, and nothing
  personal is sent. The model has no tool to add a page. An address with a key or session in it is not taken.
- **When.** The jobs worker looks after the jobs, at most two pages a minute, each every 24 hours unless `--hours` says otherwise.
- **A refusal is final:** the page is not asked again until the owner says `sakura watch again`. After five other failures in a row it stops too, and says so.
- **What is told:** a number that changed, or only when it crosses `--above` or `--below`, once for each crossing; else the passages that are new. Changes are kept as
  entries of the record. An answer from another site is not used. The text of a page starts nothing: no rule and no tool reads it.
- **CSV:** the columns are found by name or given. The same day and value are not taken twice.
