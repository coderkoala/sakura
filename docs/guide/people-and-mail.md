# People and mail

Sakura has no mail account. It reads mail files that you give it, helps you decide what needs an answer, and writes drafts.
**It never sends mail.** You do that with your mail program.

## Contacts

```bash
sakura contacts add "Priya Sharma" --alias Priya --email priya@example.com --org Acme \
  --birthday 05-14 --timezone Asia/Kathmandu --cadence-weeks 2 --notes "prefers tea"
sakura contacts show Priya
sakura contacts edit Priya --last-contacted today --clear notes
sakura contacts due                           # who you wanted to get back to
sakura contacts search acme
sakura contacts same                          # two entries that may be one person; then: sakura contacts merge
sakura birthdays --letter Asha                # a birthday letter as a draft
sakura about Priya                            # all you keep about somebody, what is open first
```

Contacts come only from you. Nothing is taken from your mail or phone by itself; `sakura mail signatures` offers phone numbers
and roles that your contacts do not have yet.

Or ask: "who is Priya", "what is Priya's email", "who should I reach out to", "Asha got a new number, 9851000002".

## Reading mail

Export messages as `.eml` files from your mail program, then:

```bash
sakura mail me you@example.org                # once: which addresses are yours
sakura mail import ~/mail-export/
sakura mail import ~/sent-export/ --mailbox sent
sakura mail triage                            # what needs you, what waits, what is only news, what is junk
sakura mail list --unread
sakura mail show 12
sakura mail search quote
sakura mail read 12                           # out of the queue
sakura mail label 12 needs-you                # when Sakura sorted it wrongly; auto goes back
```

Importing the same message twice does no harm. The text and who wrote it are kept; attachments are not, until you ask for
them with `sakura file --mail 12`.

What it can find in there:

```bash
sakura mail brief 12                          # the thread: what was decided, not answered, which dates
sakura mail papers                            # receipts, bills, tickets, invitations
sakura mail promises                          # promises that are not in your list; --take 1 adds the first
sakura mail trouble                           # mail that bounced or was not delivered
sakura mail newsletters                       # automatic mail by sender
sakura mail newsletters --leave news@shop.example
sakura mail rest 12 +3d                       # away until then, or until an answer comes
sakura mail notes                             # mail to yourself, such as "todo: ...", goes to the capture inbox
```

Leaving a mailing list tells the sender that somebody reads your address. So Sakura asks for each one.

## Drafts

Every reply waits in one place until you have looked at it.

```bash
sakura drafts add --to priya@example.com --subject "Invoice 42" \
  --body "Hi Priya, attached is invoice 42." --attachment invoice.pdf
sakura drafts list                            # what waits
sakura drafts check 1
sakura drafts show 1                          # the text, and its fingerprint
sakura drafts approve 1 --sha256 HASH
sakura drafts mark-sent 1 --sha256 HASH       # after you sent it
```

The check stops a draft without a recipient, one that talks about an attachment or link that is not there, one with a gap such as
`[Name]` or `TODO` left in it, and one with a word from [your own list](../privacy-and-safety.md#what-sakura-may-never-touch). It
warns about "tomorrow", an empty subject, an unknown recipient or a likely typo. Changing a draft takes its approval back.

Templates save typing:

```bash
sakura records add template Quote subject="Quote {invoice_no}" text="Hi {first_name}, here is the quote."
sakura mail template Quote invoice_no=12 --to Priya
sakura mail away until 2027-01-05             # then: sakura mail away drafts
sakura records add word Kathmandu not=Katmandu    # the check puts this spelling right
```

## Waiting for an answer

```bash
sakura waiting add --person "Priya Sharma" --question "Did you send the quote?" --sent 2026-12-22 --expected-by 2026-12-25
sakura waiting list
sakura waiting nudge 1                        # a polite reminder, as a draft
sakura waiting answer 1
```

## Promises

```bash
sakura commitments extract "I'll send the quote by Friday."            # shows what it found, keeps nothing
sakura commitments accept --index 1 "I'll send the quote by Friday."   # keeps it
sakura commitments add --task "Send the quote" --due 2027-01-08
sakura commitments list --within-days 7
sakura commitments done 1
```

Or ask: "what did I promise", "what am I waiting on", "who owes me an answer".
