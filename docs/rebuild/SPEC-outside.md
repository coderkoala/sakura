# R71: phone, lists, Nepali, advisories, mailing lists

Requirement `R71`, after the owner's answers of 27 December 2026. Code: `phonebox.py`, `nepali.py`, `advice.py`, `leave.py`, `webpage.post`, `scripts/install-nepali.sh`.
Tests: `tests/test_outside.py`.

- **From the phone.** KDE Connect saves what the phone shares into a folder. The owner names an empty one and so switches this on. The worker takes whole files from it: a
  sound becomes a voice memo, a picture or PDF a scan, text goes line by line into the capture inbox. What was taken moves to `taken`, what was not stays and is said once.
- **Orders.** `done`, `done 12`, `snooze 1h`, `snooze 12 1h`, as a line of text or a button of KDE Connect. An approval is never given from the phone, because it cannot
  show exactly what would be approved.
- **Lists.** A list is a text file with `[ ]` and `[x]`. A copy that comes back adds lines and ticks. A line missing there stays here. There is no server; for more than one
  person the file is passed on.
- **Nepali.** Days, hours and amounts of a capture are understood in Devanagari and in Latin letters. A year from 2070 in Nepali digits is a Nepali year. Text recognition reads
  English and Nepali together once installed. Speech goes to the local speech server when one answers, else to `whisper-cli` on the processor.
  The general model only tells which language it hears; Nepali then goes to a model trained on it (`ngo-nepali-asr-v3`, Apache-2.0). Downloads are compared with fixed checksums.
- **Advisories.** osv.dev gets the ecosystem, name and version of packages from npm, PyPI, crates.io, Packagist and RubyGems. Packages from another registry, git or a folder are counted and never sent. An
  answer in another form is an error, not good news. `go.sum` is named as not read: it does not tell a private module from a public one.
  pnpm and the later yarn do not write down the registry; where another one is set up, none of their packages are sent.
- **Mailing lists.** Only the way that the mail's header names. With RFC 8058 one encrypted request to a public address, no redirects; else a draft; else the page is
  named. Never for mail marked as spam. The model has no tool for it.
- **Declined by the owner:** Home Assistant (9.8), load-shedding times (15.6).
