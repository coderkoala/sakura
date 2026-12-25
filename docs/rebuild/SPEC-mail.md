# Local mail index and triage queue

Implemented 26 December 2026 from the owner's personal-assistant list (`1.2 Thread brief`
baseline, `1.3 Triage queue`). This is a local-only index built from **explicit local
inputs** — `.eml` files/directories and manual `mail add` — with no mail account, no
network, no server login and no automatic ingestion. Attachments are not stored; only
header/envelope metadata plus the text body are indexed.

## Data model

SQLite migration 14 adds `mail_messages` plus the `mail_fts` FTS5 index/triggers:

- `message_id` (unique), `thread_id`, `mailbox` (`inbox|sent|archive|spam`),
  `from_name`, `from_email`, `to`, `cc`, `subject`, `body`, `search_text`,
  `received_at`, `in_reply_to`, `unread`, `manual_category`, `source`, timestamps.
- Validation: email addresses, one-line headers, control-character rejection, body up to
  200k chars, mailbox/category enums, unique message IDs. Delete uses SQLite secure
  deletion (`secure_delete` + `VACUUM`).
- `.eml` parsing uses the standard library `email` parser: decoded headers (including
  RFC 2047/UTF-8), `Date` to UTC, `Message-ID`/`In-Reply-To`/`References` to thread root
  (`thread_id`), text/plain preferred with HTML fallback stripped to text, attachments
  skipped (content never stored), missing Message-ID generated deterministically.
- Directory import walks `*.eml` sorted; existing message IDs are skipped and counted as
  duplicates. Sent messages default `unread=false`.

## Triage classification

`classify_message` runs locally with deterministic rules and returns `(category, reason)`:

- manual label wins (`manual label`); `label ... auto` clears it.
- `junk`: `spam` mailbox; automated/no-reply/newsletter/billing/etc sender local parts; or
  newsletter/promotional wording (`unsubscribe`, `view in browser`, `manage preferences`,
  `newsletter`, `promotional`, `sale`, `discount`, `webinar`, `limited time offer`).
- `waiting`: sender says they will follow up (`get back to you`, `will let you know`,
  `looking into`, `checking with`, `will follow up`, `will update you`, ...) or outgoing
  `sent` message with a question/action (`you sent a request and await a reply`).
- `needs-you`: incoming message with a question or action words (`please`, `could you`,
  `can you`, `review`, `approve`, `confirm`, `send`, `deadline`, `due`, `urgent`, ...)
  using whole-word matching so "confirmed" does not trigger `confirm`.
- `fyi`: remaining incoming mail; receipts/confirmations/statements/notifications get a
  matching reason, others "informational message, no action asked".
- Whole-word matching prevents short words like `due`, `sign`, `confirm` matching inside
  unrelated words.

`mail triage` shows unread messages (sent messages default read) grouped in priority order
**NEEDS-YOU, WAITING, FYI, JUNK**, each with a one-line reason and age in days; output is
short/phone-friendly. `unread_total`, per-category `counts`, `groups` and summaries are
also available as JSON.

## CLI, gateway and capability

```text
sakura mail import PATH... [--mailbox inbox|sent|archive|spam] [--read|--unread]
sakura mail add --from-email EMAIL [--from-name NAME] [--to EMAIL ...] [--cc EMAIL ...]
  [--subject TEXT] [--body TEXT|--body-file FILE] [--received DATE|ISO]
  [--message-id ID] [--in-reply-to ID] [--mailbox ...] [--read|--unread]
sakura mail list [--mailbox ...] [--read|--unread] [--limit N]
sakura mail triage [--limit N]
sakura mail show ID
sakura mail thread REF                  # message number, thread id or message id
sakura mail search QUERY... [--limit N]
sakura mail read ID | unread ID | label ID CATEGORY|auto | delete ID
```

`mail triage` runs through the verified `mail.triage` capability (`limit` arg, on the model
shelf, local-only; instant examples `what needs my attention in mail`, `triage my mail`,
`what mail needs a reply`, `show my mail triage`, `check my mail queue`). Verification
re-runs triage for the recorded `as_of` date and compares output. Gateway supports
read-only `mail [triage|list|show ID|thread REF]`. Search uses `mail_fts` with a `LIKE`
fallback.

## Data lifecycle

`data export` bumped to `sakura.data-export/v6` adding `mail`; v1–v5 bundles remain
accepted (missing `mail` is empty). Merge skips existing message IDs/identical rows;
replace requires `--confirm-replace` and deletes messages not in the bundle; invalid rows
fail atomically before writes. `data delete --scope mail|all` previews by default and
secure-deletes with vacuum. Live `data verify` validates mail rows (`mail_invalid`) and
includes `mail_messages` vs `mail_fts` consistency in the FTS check.

## Tests and live check

`tests/test_mail.py` adds 5 tests: `.eml` parse/import/dedupe/threading/FTS search/
attachment-content excluded/HTML-stripped/manual sent import/errors; classification all
four categories/manual labels/read-unread triage/secure delete/validation; CLI
import/add/triage/show/thread/search/label/read/unread/delete and errors; instant triage
and model read-only verified capability; v6 bundle round-trip/delete/restore/replace/
invalid-row refusal/v5 legacy restore.

Live throwaway-home smoke (temp `SAKURA_HOME`, `TZ=Asia/Kathmandu`, removed afterwards) on
26 December 2026: 4 `.eml` inbox files imported (Priya quote question, vendor follow-up,
payment confirmation, promo sale) plus a duplicate rerun skipped 4 and a sent message;
triage verified needs-you=1, waiting=1, fyi=1, junk=1 with reasons:
`asks you to act (could you)`, `sender says they will follow up (get back to you)`,
`informational receipt/notification (confirmation)`, `automated/no-reply sender`;
instant `triage my mail` matched; thread/search worked; secret attachment content never
appeared in DB or output; read removed from queue, manual label moved junk -> fyi, auto
restored; v6 export mail=5 mode 0600 verified; delete scope mail 5; restore added 5; live
verify ok with mail FTS table/fts 5/5.
