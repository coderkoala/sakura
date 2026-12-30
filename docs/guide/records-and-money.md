# Records and money

## Records

A record is anything with a date or a log: a bill, a habit, a medicine, a warranty, a decision. All of them work the same way.

```bash
sakura records kinds                          # every kind, and what it can hold
sakura records add bill Internet amount=1500 currency=NPR --due 2027-01-05
sakura records add habit Walk
sakura records add medicine Iron dose=1 stock=30
sakura records add warranty "Washing machine" shop="Khetan" --due 2028-03-01
sakura records add decision "Use SQLite" why="no server to run"     # asks you again in 90 days

sakura records                                # what is late, due or coming up
sakura records list habit
sakura records show internet                  # with its log
sakura records edit internet amount=1700
sakura records close 1                        # out of the way, by number; reopen brings it back, delete removes it
```

Fields are written `name=value`. Dates can be `2027-01-05`, `tomorrow`, `friday`, `+10d` or `"BS 2083-09-21"`. `--every`
sets how often something comes back, where the kind does not do that by itself.

Write down that something was done, paid or measured with `log`:

```bash
sakura records add measure Weight unit=kg
sakura log internet 1500                      # paid
sakura log walk --on yesterday
sakura log weight 71.2
sakura records unlog 12                       # take entry 12 back
sakura take Weight weight.csv                 # entries from a CSV file; --yes keeps them
```

| Area | Kinds |
| --- | --- |
| life | `routine` `habit` `checklist` `capsule` |
| work | `task` `time` `repo` `fix` `benchmark` `deploy` `site` `template` |
| health | `medicine` `symptom` `vaccine` `measure` `emergency` |
| money | `bill` `budget` `subscription` `owed` `invoice` `account` |
| things | `item` `parcel` `detail` `backup` `warranty` `vehicle` `key` |
| mind | `decision` `lesson` `fact` `highlight` `reading` `journal` `page` `scan` `answer` `word` |
| travel | `place` `stay` `trip` `packing` |
| people | `gift` `intro` |

Or ask: "what is due this week", "when was my last haircut", "who owes me money", "what is my net worth", "where did I put my
passport". A `key` record says when to change a password. Never write the password itself into a record: see
[Secrets](../privacy-and-safety.md#secrets).

## Papers that run out

Renewals watch over passports, visas, licences, insurance, leases, domains and the like, and speak up early enough.

```bash
sakura renewals add "Passport" --kind passport --expires 2027-05-25 --file ~/Documents/passport.pdf
sakura renewals add "Home insurance" --kind insurance --expires 2027-01-07 --lead-days 45
sakura renewals radar                         # what is due now
sakura renewals list
sakura keep papers ~/Documents                # papers whose file name says when they end
```

A passport comes up 183 days before, because many countries want six months. A visa 90 days, citizenship papers 180,
licences and domains 60, a subscription 7, the rest 30. `--lead-days` changes it. Sakura never opens the file you name.

## Spending

```bash
sakura capture "expense: 450 NPR lunch"       # then: sakura capture accept ID
sakura ask "I spent 350 rupees on a taxi"     # the same in words, after your yes
sakura receipt esewa.png                      # reads amount, day and shop; --yes makes it an expense
sakura capture expenses                       # the list; --drop ID removes one
sakura spending --days 7                      # by currency, compared with the time before
sakura month 2026-11                          # one month next to the one before
```

Currencies are added up separately and never converted. Rupees are grouped in lakh and crore.

## Budgets and what is coming

```bash
sakura records add budget Food amount=15000 currency=NPR words="food groceries momo"
sakura money                                  # budgets this month
sakura money outlook --days 60                # bills, subscriptions and debts ahead
sakura money unusual                          # charged twice, or much more than usual
sakura dearer                                 # subscriptions that cost more than the time before
```

A budget counts the expenses whose note has one of its words. Or ask: "how is my budget", "was I charged twice".

## Invoices

```bash
sakura records add invoice 2026-14 client=Priya amount=50000 currency=NPR --due +30d
sakura log 2026-14 20000                      # a part was paid
sakura invoices                               # what is open
sakura invoices --remind 2026-14              # writes a draft; nothing is sent
```

## A tax year

```bash
sakura year 2082/83                           # spending by budget, paid invoices, receipts; or: sakura year 2026
sakura taxdates --keep                        # the next usual tax dates of Nepal, put into what is due
```

These are sums of what you wrote down, and no tax advice.

## Trips

```bash
sakura records add trip Pokhara from=2027-01-10 until=2027-01-14 place=Pokhara
sakura trip                                   # dates, events, tickets from mail, packing, papers that end too early, spending
sakura nudges Pokhara --yes                   # reminders for papers, packing, check-in and when to leave
sakura trip Pokhara --sheet trip.md           # a page for the pocket, or for somebody at home
sakura trip all                               # where you have been
```

## Sheets to print or hand over

```bash
sakura records add emergency "Blood group" value=O+
sakura sheet emergency                        # blood group, allergies, who to call, as you wrote them down
sakura sheet doctor --days 60 --out ~/doctor.md
sakura sheet inventory                        # what you own, for the insurance
```

`sakura forms` lists what forms usually ask for and which of that you have not written down yet. Add it with
`sakura records add detail "passport number" value=...`.

`sakura claim "Washing machine" --reason "It leaks since Monday" --with photo.jpg` makes a folder for a warranty or insurance
claim: the papers, a letter, and what is missing.

## The workshop

Your parts, what you build with them, and what a print will take. By voice or in writing: "I have 12 ESP32 boards and 40 10k resistors in the
blue drawer", "do I have any 10k resistors, and where?", "I used 3 of the 10k resistors for the plant waterer", "what do I still need for the plant waterer?"

```bash
sakura parts add "12 ESP32 boards" "40 10k resistors" --in "blue drawer"
sakura parts                              # everything, with its drawer
sakura parts use "3 10k resistors" --for "plant waterer"
sakura build new "plant waterer" --about "waters the basil" --needs "1 ESP32" "1 pump" "2 10k resistors"
sakura build log "plant waterer" "soldered the pump driver, one leg smoked"
sakura build show "plant waterer"         # what is there, what to buy, and the diary
sakura build done "plant waterer"
sakura filament bracket.stl --material petg --infill 30 --copies 4 --price 2500
```

- A number goes first: `40 10k resistors` are forty. What is used is taken from the drawer, never more than there is, and `sakura undo` puts it back.
- To be told when something runs low: `sakura records edit "10k resistors" low=10`, or say "tell me to buy more when I'm down to ten". From then on it is marked "buy again".
- `filament` reads STL and 3MF and estimates before slicing: a skin of 1 mm and the rest filled. It does not know supports, waste or time. It says so
  when a model has holes in its surface, or is so small that it was probably drawn in inches.

## Recipes

```bash
sakura cook                                   # what you could cook: what was not on the table for longest
sakura cook --have "eggs, spinach, rice" --minutes 30
sakura cook dal --for 6 --guest Asha          # the amounts for six, and what Asha cannot eat
sakura cook dal --for 6 --go                  # step by step; t starts a timer for a step that names a time
```

Or say "save this recipe: ...", "how do I make my dal for six people?" and "what can I cook with eggs and spinach?".

Amounts are worked out by the program, not by the language model. They grow evenly, so use your own judgement for salt, spices and baking powder. The time a step takes does not change with the amount either.

**What a guest cannot eat** comes from your own notes: say "Asha cannot eat peanuts" once. For you yourself (`--guest me`) your emergency card counts. Sakura then marks the ingredients whose names match, and knows a few groups such as nuts, dairy, gluten and meat. She does not know what is inside a sauce or a spice mix. With an allergy, read the labels and ask.
