# R53: trips, coming back, a tax year, invoices, a sick day

Requirement `R53`. Code: `src/sakura/journeys.py`, `src/sakura/journeys_cli.py`. Tests: `tests/test_journeys.py`. Kinds: `trip`, `invoice`.

- `history.trip`: calendar events within the dates; mails that look like a ticket and name the place or a date of the trip; packing lists and
  checklists that share a word with the trip; expenses within the dates. A passport has to be valid for six months past the last day, a visa
  and an insurance up to the last day. A total in NPR is only given with rates that the feed kept, and names their date.
- `history.trips`: trips that began, and stays in other countries.
- `brief.missed`: since a day, or since the last trip or away time began.
- `money.year`: Nepal's year runs from 1 Shrawan to the end of Ashadh. An expense belongs to the first budget that has one of its words, else
  to "other". These are sums; no tax is worked out and no advice is given.
- `invoice`: `sakura log NUMBER AMOUNT` enters a payment. Paid in full, an invoice (and a debt) is not due any more. Open ones count as income in
  the outlook. `--remind` writes a draft and sends nothing.
- `sakura sick` marks the owner as away with the text for illness, holds pop-ups until midnight and lists what the calendar still has. It moves
  and answers nothing by itself. It is a command of the owner only.
- `sakura prompt` starts Python each time. In a prompt that is slow, call it in the background.
