# Your day

Tasks, calendar, reminders and the overview of it all. Everything here works without a model.

Reminders and anything else that should reach you by itself need the
[timer](../getting-started.md#switch-on-reminders).

## The overview

```bash
sakura brief                 # today and the next two days
sakura dash                  # one small screen: rest of today, next tasks, what is due, approvals
sakura ahead --days 7        # events, what is due, holidays, days that are too full
sakura deadlines --days 60   # every date in one list, also those found in mail, notes and documents
sakura missed                # what came in and fell due while you were away
sakura evening               # close the day: done, left, three questions for the journal
sakura top 4 9 12            # tonight: the tasks that matter tomorrow, by number
```

Or ask: "what should I do today", "what does my week look like", "what matters today", "what is due this week".

## Tasks

```bash
sakura todo add "Call the bank" --minutes 10 --context phone --due tomorrow
sakura todo                                         # what can be done now
sakura todo next --minutes 15                       # what fits into 15 minutes
sakura todo later "Call the bank" +3d               # or a date, or: someday
sakura todo done "Call the bank"
sakura todo all                                     # also what waits or is put off
sakura todo plan                                    # puts tasks into the free time of today
sakura todo add "Print the form" --only HomeWifi    # hidden until you are on that network or computer
sakura todo add "Sign the lease" --waiting Priya    # comes back when a mail from Priya is imported
sakura slot 45 tax form --by friday                 # free times before then; --take 1 books one
```

`sakura template` lists ready checklists (trip, packing, trek, visa, paperwork, tax, moving, release, event, client, sitter), and
`sakura template trip "Pokhara"` starts one. `sakura board Shopping --add milk` keeps a list as a plain file that you can
[share with a phone](this-computer.md#your-phone).

## Calendar

The calendar is one ICS file on this computer, `calendar.ics` in Sakura's data folder. Other programs can read it. Sakura
sends no invitations and is not connected to an online calendar.

```bash
sakura calendar add "Dentist" --start 2026-12-29T10:00 --end 2026-12-29T11:00 --location "Clinic"
sakura calendar list
sakura calendar free --duration 90 --period next_week
sakura calendar edit UID --start 2026-12-29T11:00 --end 2026-12-29T12:00 --dry-run
sakura calendar delete UID
sakura calendar check                       # duplicates, unreadable events, series that ended
sakura whatif 2027-01-08 10:00 2h           # what one more event would do to that day
sakura undo                                 # takes back the last calendar change
```

`calendar free` looks at Monday to Friday from 9:00 to 17:00, with 15 minutes of air around events. Options change all of
that: `--from`, `--to`, `--work-start`, `--work-end`, `--buffer`, `--weekends`.

Or ask: "when am I free for 90 minutes next week", "move the dentist to wednesday same time", "cancel the team call",
"when do I have to leave". For the last one, tell Sakura how long the way takes: `sakura records add place Office minutes=25`.

## Reminders

```bash
sakura remind "call home" at 18:00            # also: in 20m, tomorrow 9:30, "friday 9am", tonight
sakura remind "water the plants" at 8:00 --every 1d
sakura remind "pay rent" at 9:00 --nag 30m    # asks again, up to five times, until Done
sakura remind "call home" in 20m --phone      # on the phone too
sakura remind                                 # what is coming
sakura remind --drop "plants"                 # cancel one, by its words or the code in the list
sakura tuning                                 # which reminders you act on, and which to drop or move
```

The notification has buttons: Done, in 10 minutes, in an hour, tomorrow. Reminders that should depend on something, such as
new mail or a full disk, are [rules](automation.md#rules).

## Focus and quiet

```bash
sakura focus start "Tax form" --for 25m       # nothing pops up until then
sakura focus stop
sakura focus spent --days 7                   # where the time went
sakura rounds start "Tax form"                # four times 25 minutes with pauses
sakura rounds stop
sakura quiet 2h                               # no notifications for a while; sakura quiet off
sakura mute "disk is" --days 30               # never show messages with these words
sakura sick                                   # ill today: away drafts, quiet, what to move; sakura sick off
```

What was held back is not lost: `sakura jobs notifications` lists it.

`sakura prompt` prints a few words for your shell prompt, when a timer runs or an event is within the hour.

## Goals

```bash
sakura goals add "Run 5k" --area health --horizon month --target 2027-03-01 --progress 20
sakura goals update 1 --progress 45 --note "3 runs done"
sakura goals list --within-days 7
sakura goals done 1                           # also: pause, resume, drop, reopen, delete
sakura evidence                               # what you did for your goals, from what is written down anyway
sakura buddy 3 --every 7d                     # be asked about one goal; --off ends it
sakura review weekly                          # goals, promises, waiting, renewals, calendar: what needs you
```

Areas are `health`, `work`, `finance`, `learning`, `relationships`, `personal` and `other`. Horizons are `week`, `month`,
`quarter`, `year` and `someday`.

## Wellbeing

```bash
sakura wellbeing add --mood 4 --energy 3 --sleep 7.5 --stress 2 --note "good day"
sakura wellbeing trend --days 14
sakura wellbeing list
```

One entry a day, from 1 to 5, sleep in hours. The trend compares with the time before. Notes never show up in the trend, and there
is no medical advice in it.

## Meetings

```bash
sakura keep together Priya --minutes 45       # times within everybody's working day
sakura after Standup --decided "Ship on Monday" --todo "Write the notes"
```

Before one, ask "prepare my next meeting". More under [People and mail](people-and-mail.md).
