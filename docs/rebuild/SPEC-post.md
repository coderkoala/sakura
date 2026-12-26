# R49: more from mail, and people

Requirement `R49`. Code: `src/sakura/post.py`, `src/sakura/post_cli.py`. Tests: `tests/test_post.py`.

Works on mail that was imported (R29). It never fetches, never sends, and never changes anything in a mailbox: "read" is a mark in the
local index, and every reply is a draft in the outbox, which the owner approves by its exact text.

- `mail.brief`: sentences that decide something, questions nobody else answered after them, and dates. Quoted text is left out. These are
  sentences from the mails and not a summary by a model.
- `mail.papers`: receipt, bill, ticket or invitation, by their words. An amount is named when it stands next to "total" or is the only one.
- `mail.promises`: what the list of commitments lacks. Nothing is added without `--take`.
- `mail.trouble`: failed deliveries and full-mailbox warnings, only from automatic senders.
- Resting threads stay out of the triage queue and the brief until their day, or until something new comes in.
- Signatures are only read below a `--` line or the contact's own name, and only for known contacts.
- Away: one draft for each person. Robots, mailing lists, automatic replies, VIPs and threads the owner is part of get none, and the reason
  is shown. DeepSeek's unfinished `absence-policy` branch had the same aim; this needs no table of its own.
- `calendar.next`: contacts whose name, other name or address is in the event. A first name alone can point to the wrong person.
- `calendar.leave`: the known minutes to a place plus ten to spare. It knows nothing about traffic.
- Birthdays are part of "what is due".

Own addresses, resting threads, the away time and which notes were taken are in `session_state` (`mail.*`). They are not exported and go
away with `data delete --scope mail`. No migration.
