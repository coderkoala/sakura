# Reply-debt tracker and commitment extraction

Implemented 26 December 2026 from the owner's personal-assistant list (`1.1 Reply-debt
tracker`, `1.6 Commitments extraction`). Both are explicit local data only: nothing is
read from mail or other services automatically. Commitments are suggested from explicit
text and saved only after an explicit accept/add; waiting items can produce a nudge draft
in the existing draft outbox (which still requires exact body-hash approval before sending).

## Reply-debt tracker (`waiting`)

SQLite migration 12 adds `waiting_items`:

- `person` (who was asked), `question` (what was asked), `sent_at` (YYYY-MM-DD),
  `expected_by` (optional YYYY-MM-DD, must not precede `sent_at`), `channel` (email,
  message, call, ...), `note`, `state` (`waiting|answered|closed`), `answered_at`,
  `created_at`, `updated_at`.
- Derived on read: `age_days` since `sent_at`, `expected_in_days`, `overdue_days`.
- Validation rejects empty person/question, bad or impossible dates, expected-before-sent,
  control characters and oversized fields. Delete uses SQLite secure deletion.
- CLI:
  - `sakura waiting add --person NAME --question TEXT --sent DATE|today|yesterday
    [--expected-by DATE] [--channel TEXT] [--note TEXT]`
  - `sakura waiting list [--state waiting|answered|closed|all] [--person NAME]
    [--older-than-days N]`
  - `sakura waiting show ID`, `answer ID`, `close ID`, `delete ID`
  - `sakura waiting nudge ID [--to EMAIL]`: builds a follow-up message from the person's
    first contact email (or `--to` override), stores a draft in the draft outbox, returns
    the draft plus send-check result (recipient contact card shown; body hash printed;
    nothing is sent). If no contact email exists and no `--to` is passed, it fails clearly.
- Read-only local-only shelf capability `waiting.list {person?, older_than_days?}` with
  instant examples `what am I waiting on`, `what replies am I waiting for`,
  `who owes me an answer`, `what is still unanswered`, `waiting on Priya`,
  `waiting on Priya for 4 days`. Verification re-lists for the recorded `as_of` date and
  compares summaries. Gateway read-only commands: `waiting [list|show ID]`.

Nudge draft text:

```text
Subject: Following up: <question without trailing punctuation>
Hi <first name>,

I wanted to follow up on the question I sent you on <sent_at>:

"<full question>"

Could you let me know when you get a chance?

Thanks,
```

The subject/body avoid relative dates, attachments, links and placeholder words so the
existing send-check guard accepts a clean nudge (or reports real issues if the question
itself contains one).

## Commitment extraction and tracker (`commitments`)

`extract_commitments(text, base=..., direction=auto|sent|incoming|unknown, source=...)`
is pure and writes nothing. It splits explicit text into sentences and looks for
obligation phrases (`I'll`, `I will`, `I'm going to`, `I need to`, `I have to`, `I promised
to`, `I must`, `we'll`, `please`, `can/could/would/will you`, `you should/need to/must`).
It infers direction: first-person/we -> `sent`, second-person/please/request -> `incoming`;
explicit override wins.

Deadline phrases resolved relative to `base` (default local today; optional `--as-of` for
tests/replay):

- ISO date (`2026-12-30`, with optional `by/before/due/on`)
- month + day, optional year (`December 31, 2026`, `Dec 30`); missing-year dates roll to
  next year if already past
- day + month (`31 December`)
- `today`, `tonight`, `tomorrow`, `end of week`/`eow`
- `in N days` / `in N weeks`
- `next week`
- weekdays (`Friday`, `by Friday`, `next Friday`)
- undated obligations remain suggestions with `due_date=null`

The date phrase is removed from the task; leading `to/that`, trailing prepositions and
punctuation are cleaned; duplicate suggestions are collapsed. Each suggestion has
`task`, `due_date`, `due_text`, `text` (sentence), `direction` and `source`.

SQLite migration 12 adds `commitments`:

- `task`, optional `due_date`, `due_text`, original `text`, `direction`, `source`,
  `status` (`open|done|dropped`), `done_at`, timestamps.
- Derived on read: `days_until_due`, `overdue_days`, `due_state`
  (`overdue|today|upcoming|no_deadline`).
- CLI:
  - `sakura commitments extract [--source S] [--direction auto|sent|incoming|unknown]
    [--as-of DATE] TEXT...` — suggestions only, saved nothing.
  - `sakura commitments accept ... [--index N] TEXT...` — explicit yes; saves that
    suggestion and prints it.
  - `sakura commitments add --task TEXT [--due DATE] [--text TEXT] [--source S]
    [--direction sent|incoming|unknown]`
  - `sakura commitments list [--status open|done|dropped|all] [--within-days N]`,
    `show ID`, `done ID`, `drop ID`, `delete ID`.
- Read-only local-only shelf capability `commitments.list {within_days?}` with instant
  examples `what did I promise`, `what commitments do I have`, `what do I owe`,
  `what is due today`, `what is due this week`. `within_days` includes overdue and due
  through today+N; verification re-lists for recorded `as_of`. Gateway:
  `commitments [list|show ID]`.

## Data lifecycle

`data export` bumped to `sakura.data-export/v4` adding `waiting` and `commitments`; v1–v3
bundles remain accepted (missing arrays are empty). Merge skips identical entries;
replace requires `--confirm-replace` and removes entries not in the bundle; invalid rows
fail atomically before writes. `data delete --scope waiting|commitments|all` previews by
default and secure-deletes with vacuum. Live `data verify` validates row shapes via the
normalizers (`waiting_invalid`/`commitments_invalid`) and reports counts.

## Tests and live check

`tests/test_followups.py` adds 6 tests: extraction of all deadline forms/directions/dedupe
and purity; waiting store ages/overdue/filter/status/validation/secure delete; commitment
store accept-only saving/list/within-days/done/drop/validation; CLI waiting add/list/nudge
draft/send-check/answer + commitments extract/accept/list/add/done/drop/delete and errors;
instant waiting/commitments answers + read-only model capabilities/verification; v4 bundle
export/verify/delete/restore/replace/invalid-row refusal and v3 legacy restore.

Live throwaway-home smoke (temp `SAKURA_HOME`, `TZ=Asia/Kathmandu`, removed afterwards) on
26 December 2026:

```text
contacts add Priya Sharma (priya@example.com)
waiting add Priya "Did you send the quote?" sent=today-4 expected=today-1 -> age 4, overdue 1
waiting list -> #1 Priya Sharma — 4 day(s) waiting — Did you send the quote? ... expected ... (1 day(s) overdue)
instant "waiting on Priya for 4 days" -> Waiting on Priya: #1 ... 4 day(s) waiting
waiting nudge 1 -> draft #1 state draft to priya@example.com subject "Following up: Did you send the quote?";
  check passed; recipient card Priya Sharma; body includes absolute sent date
waiting answer 1 -> state answered, answered_at today
commitments extract --as-of 2026-12-26 "I'll send the quote by Friday. Can you review the draft by 2026-12-31?"
  -> 2 suggestions: send the quote due 2027-01-01 sent; review the draft due 2026-12-31 incoming
commitments list -> [] (extract saved nothing)
commitments accept --index 1 -> saved #1 send the quote due 2027-01-01
commitments add renew passport --due tomorrow -> #2 upcoming
instant "what did I promise" -> both open commitments
data export -> sakura.data-export/v4 waiting=1 commitments=2 mode 0600
verify bundle ok; delete waiting 1 + commitments 2; restore added waiting=1 commitments=2;
verify live ok with waiting=1 commitments=2
```
