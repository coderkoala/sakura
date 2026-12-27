# Nepal

Dates, festivals, taxes and amounts. The calendar is part of Sakura and needs no network.

```bash
sakura nepal date                         # today, in both calendars
sakura nepal date 2026-12-26              # 11 Poush 2083
sakura nepal date --bs 2083-07-04         # 21 October 2026
sakura nepal calendar --within-days 30    # festivals and holidays
sakura nepal calendar --query dashain
sakura nepal remind dashain --days-before 14 --time 09:00
sakura lakh 1234567                       # 12,34,567: 12 lakh 34 thousand 567; also: sakura lakh "2.5 crore"
sakura taxdates                           # the next usual tax dates
sakura year 2082/83                       # a tax year in sums
```

Or ask: "what is today's nepali date", "when is dashain", "is today a holiday in nepal", "when is VAT due", "how is the weather in
Pokhara". Other commands take Nepali dates as well: `sakura records add bill Rent --due "10 Poush"`.

- Dates from BS 2000 to 2090 can be converted. BS 2084 and later are a projection until the official calendar is out, and are
  marked `provisional`.
- The holidays of BS 2083 are those of the Ministry of Home Affairs. Those of 2084 are expected dates.
- Tax dates are the usual ones. Check them before you rely on them.
- [Feeds](web-and-programs.md#feeds) for weather, air and exchange rates are off until you switch them on.

## Nepali text and speech

Questions can be in Nepali, in Devanagari or in Latin letters, and so can captures:

```bash
sakura capture add "भोलि बिहान ९ बजे औषधि खान सम्झाऊ"
sakura say "नमस्ते"
```

Recognising Nepali text in pictures needs one more install. It also brings English speech recognition, about 1 GB;
`--text-only` leaves that out:

```bash
bash scripts/install-nepali.sh --text-only
```

`[assistant] language = "nepali"` makes answers Nepali. Speech is recognised in English only.
