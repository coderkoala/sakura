# Local draft outbox and send-check guard

Implemented 26 December 2026 from the owner's personal-assistant list (`1.4 Send-check
guard`, `1.5 Draft outbox`, and the pre-send contact card part of `1.9 Contact auto-card`).
Every generated reply waits in one local queue; approval is bound to the exact body
SHA-256, any edit resets approval, and a pre-send guard catches common mistakes before
anything leaves. This slice is local-only: no mail transport is connected and `mark-sent`
only records the owner's local hand-off.

## Data model

SQLite migration 11 adds `drafts` with one row per draft:

- envelope: `to`, `cc`, `bcc` (validated email lists), `subject`, `attachments` (names),
  `in_reply_to`, `reply_all` confirmation flag
- exact text: `body` (stored with normalized LF line endings; leading/trailing whitespace
  preserved), `body_sha256` (lowercase SHA-256 of UTF-8 body bytes)
- lifecycle: `state` (`draft`, `approved`, `sent`), `approved_at`, `approved_sha256`,
  `sent_at`, `created_at`, `updated_at`

Validation rejects missing/blank bodies, control characters, malformed emails, invalid
state/timestamp combinations, attachments over limits, and lists over 100 recipients / 32
attachments. `normalize_draft_entry` also verifies that any supplied body/sha256 and
approval/sent state agree with the stored body so backups cannot provide a body that was
not the approved one.

## CLI and gateway

```text
sakura drafts add [--to EMAIL ...] [--cc EMAIL ...] [--bcc EMAIL ...] [--subject S]
  (--body TEXT | --body-file FILE) [--attachment NAME ...]
  [--in-reply-to MSGID] [--reply-all]
sakura drafts list [--state waiting|draft|approved|sent|all] [--limit N]
sakura drafts show ID
sakura drafts check ID
sakura drafts edit ID [--to ...] [--cc ...] [--bcc ...] [--subject S]
  [--body TEXT | --body-file FILE] [--attachment NAME ...] [--in-reply-to MSGID]
  [--reply-all | --no-reply-all] [--clear to|cc|bcc|subject|attachments|in_reply_to ...]
sakura drafts approve ID --sha256 HEX [--acknowledge-warnings]
sakura drafts mark-sent ID --sha256 HEX
sakura drafts delete ID
```

`add` with no `--body`/`--body-file` reads stdin when piped. `list` defaults to
`waiting` (draft or approved). Any `edit` resets the draft to `state=draft` and clears
approval, even if only the subject or recipients changed. `approve` requires the exact
current body SHA-256; changing the body, subject, envelope or attachments requires a new
approval. Blockers always prevent approval; warnings prevent approval until fixed or
explicitly acknowledged with `--acknowledge-warnings`. `mark-sent` only succeeds for an
approved draft whose current and approved hashes match; it records a local timestamp and
does not send mail. `delete` uses SQLite `secure_delete` + `VACUUM`.

The gateway provides read-only review commands `drafts [list|show ID|check ID]`; approval
stays in the CLI where the exact body hash is visible and typed.

## Send-check guard

`send_check(draft, contacts=..., today=...)` returns `passed`, separate `blockers` and
`warnings` (each `{code, severity, message, ...}`), `body_sha256`, `as_of` and matched
contact cards for recipients.

Blockers:

- `no_recipient` — no address in to/cc/bcc
- `mentions_attachment_without_one` — text/subject says attached/attachment/enclosed and
  `attachments` is empty
- `mentions_link_without_url` — text claims a link (for example "link below", "here is the
  link", "link:") but contains no `http(s)://` or `www.` URL
- `unresolved_placeholder` — `[Name]`, `{{amount}}`, `{invoice_no}`, `TODO`, `TBD` or
  `FIXME` remain (Markdown links `[text](url)` are not flagged)

Warnings:

- `relative_date` — "tomorrow", "today", "tonight", "yesterday", "next week/month",
  weekdays; shows the drafted date, resolved date for simple terms, and today's date so a
  relative date cannot slip silently
- `no_subject` — empty subject
- `reply_all_unconfirmed` — cc/bcc recipients exist but `reply_all` was not confirmed
  (`--reply-all`)
- `duplicate_recipient` — same address appears across to/cc/bcc (case-insensitive)
- `recipient_not_in_contacts`, `possible_recipient_typo` — when contacts exist, unknown
  recipients get a check warning and a close-match suggestion (cutoff 0.8)
- recipient cards — matching local contacts return name, org/role, last-spoke age, reply
  latency, timezone/language, VIP and notes snippet (the pre-send contact auto-card)

## Typed capabilities

Two read-only local-only capabilities sit on the model shelf (not the fixed prompt):

| ID | Arguments | Verification |
| --- | --- | --- |
| `drafts.queue` | none | re-lists waiting drafts and compares summaries |
| `drafts.check` | `id` | re-fetches the draft, re-runs send-check for recorded `as_of`, compares state/subject/report |

Instant examples: `what drafts are waiting`, `show my draft outbox`, `what is in my
outbox`, `list drafts`, `check draft 1`, `send-check draft 1`, `is draft 1 ready to send`.
Answers include blocker/warning codes when a draft needs attention.

## Data lifecycle

`sakura data export` now writes `sakura.data-export/v3` with `contacts` and `drafts`
alongside memories and conversations; `v1` and `v2` bundles are still accepted on
verify/restore. Merge skips drafts with the same envelope/content; replace requires
`--confirm-replace` and removes drafts not in the bundle; invalid draft entries (including
a body that does not match its hash) fail validation atomically before any writes.
`data delete --scope drafts|all` previews by default and requires `--apply`; live
`data verify` checks each draft's body hash and state/hash consistency (`draft_checksum`)
and reports draft count.

## Tests and live check

`tests/test_drafts.py` adds 7 tests: store add/edit/delete/validation; send-check guard
blockers/warnings/contact cards/typos/duplicates/Markdown links; exact-hash approval,
warning acknowledgement, edit reset and mark-sent; CLI workflow including body-file/stdin
and errors; instant queue/check capabilities; v3 bundle export/verify/restore/replace/delete
and invalid-draft rejection; legacy v2 restore.

Live throwaway-home smoke (`SAKURA_HOME` under `/tmp/opencode`, removed afterwards) on
26 December 2026:

```text
add draft to priya@exmple.com with [Name], {{amount}}, "see attached", "link:", "tomorrow"
  -> state draft; blockers: mentions_attachment_without_one, mentions_link_without_url,
     unresolved_placeholder; warnings: relative_date, no_subject, reply_all_unconfirmed,
     recipient_not_in_contacts, possible_recipient_typo
edit to priya@example.com, cc cleared, subject Invoice 42, attachment invoice.pdf, clean body
  -> body SHA-256 fac4fd...9e285; check passed, recipient card Priya Sharma
instant "what drafts are waiting" -> #1 [draft] to=priya@example.com ... Invoice 42
instant "check draft 1" -> passed send-check (body SHA-256 fac4fd...)
approve with wrong hash -> refused; approve exact hash -> state approved
mark-sent exact hash -> state sent; waiting list empty
data export -> sakura.data-export/v3, drafts=1, mode 0600
data verify bundle -> ok, drafts=1; delete drafts 1; restore added 1; verify live ok drafts=1
```
