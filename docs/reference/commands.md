# Commands

<!-- Made by scripts/build_docs.py from the program. Do not edit. -->

Every command with its arguments. `sakura COMMAND --help` shows the same. Square brackets mean that something can be left out, `...` that
there can be several. Most commands take `--json`, which prints data for scripts instead of text.

The [guides](../README.md#guides) show what to use them for.

## Before the command

| Argument | Meaning |
| --- | --- |
| `--config CONFIG` | path to Sakura config.toml |
| `--session SESSION` | persistent named session to attach |
| `--version` | show program's version number and exit |
| `--json` | data instead of text; works before or after most commands |
| `--details` | also how an answer came about and was checked |

## All commands

| Command | |
| --- | --- |
| [`about`](#sakura-about) | all you keep about a person, project or topic, what is open first |
| [`advisories`](#sakura-advisories) | known security problems of a project's packages. Their names and versions go to osv.dev |
| [`after`](#sakura-after) | write down what a meeting brought: sakura after [MEETING] --note --decided --todo |
| [`again`](#sakura-again) | old lessons, decisions and notes that fit some words, or your tasks |
| [`ahead`](#sakura-ahead) | the days ahead: events, what is due, holidays, what is too tight |
| [`approvals`](#sakura-approvals) | list/show/approve/deny exact-argument approvals |
| [`ask`](#sakura-ask) | ask optional local model to plan over typed capabilities |
| [`audit`](#sakura-audit) | independent execution audit records and hash-chain verification |
| [`backups`](#sakura-backups) | how old your backups are; `prove NAME` reads the newest one back |
| [`birthdays`](#sakura-birthdays) | whose birthday is near; --letter NAME puts a draft into the outbox |
| [`board`](#sakura-board) | a list to share as a plain file: sakura board Shopping --add milk --add rice --send |
| [`bookmarks`](#sakura-bookmarks) | put bookmarks of Firefox on this computer into the reading queue |
| [`brief`](#sakura-brief) | deterministic daily brief of calendar, reminders, commitments, goals, waiting, mail, captures, watchers and wellbeing |
| [`browser`](#sakura-browser) | the browser window that you share with Sakura: set it up, open, pause, close |
| [`buddy`](#sakura-buddy) | be asked about one goal again and again: sakura buddy 3 --every 7d |
| [`build`](#sakura-build) | projects you make with your hands: parts they need, what is missing, a diary |
| [`calendar`](#sakura-calendar) | local ICS calendar: list, free slots, add/edit/delete events |
| [`capabilities`](#sakura-capabilities) | list, find or inspect what Sakura can do |
| [`capture`](#sakura-capture) | unified capture inbox: quick-capture then triage into todo/reminder/note/event/expense |
| [`chat`](#sakura-chat) | the conversation with Sakura in pi's interface: every tool, and q w e to approve, deny or steer |
| [`ci`](#sakura-ci) | why the checks on GitHub are red: the first error, since which commits, whether it wavers |
| [`claim`](#sakura-claim) | a folder for a warranty or insurance claim: papers, what is missing, a letter |
| [`clip`](#sakura-clip) | what the copied text is good for; `on` offers it by itself after each copy, `off` ends that |
| [`code`](#sakura-code) | the pi coding agent on the local model, free inside this project folder |
| [`commitments`](#sakura-commitments) | extract and track commitments/deadlines from explicit text |
| [`config`](#sakura-config) | configuration helpers |
| [`contacts`](#sakura-contacts) | local people: contact cards, notes and reach-out cadence |
| [`conversations`](#sakura-conversations) | inspect/delete/export/prune local conversations |
| [`cook`](#sakura-cook) | what to cook, or one of your recipes for as many as come: `sakura cook dal --for 6 --guest Asha`; --go leads through it step by step |
| [`dash`](#sakura-dash) | one small screen: today, next, due |
| [`data`](#sakura-data) | private data export/restore/delete/prune/verify |
| [`deadlines`](#sakura-deadlines) | everything with a deadline in one dated list, also days read in mail, notes and documents |
| [`dearer`](#sakura-dearer) | subscriptions that cost more than the time before |
| [`deploys`](#sakura-deploys) | what was changed on other computers, and when |
| [`diagnostics`](#sakura-diagnostics) | produce a redacted local diagnostics bundle (stdout or --out FILE) |
| [`discord`](#sakura-discord) | Sakura on Discord: setup (again at any time), status, start, stop, restart, log |
| [`dispatch`](#sakura-dispatch) | route ?namespace tokens or free-form request offline |
| [`do`](#sakura-do) | execute a typed capability |
| [`docs`](#sakura-docs) | opt-in local document index with citations |
| [`drafts`](#sakura-drafts) | local draft outbox with exact-body-hash approval and send checks |
| [`eval`](#sakura-eval) | offline safety and reliability checks in a throwaway home (no model needed) |
| [`evening`](#sakura-evening) | close the day: what is done, what is left, and three questions for the journal |
| [`every`](#sakura-every) | a routine from words: sakura every friday 17:00 'what is due' 'call home' --yes |
| [`everywhere`](#sakura-everywhere) | search all of it, saved pages and past conversations too |
| [`evidence`](#sakura-evidence) | what you did for your goals lately, from what is written down anyway |
| [`faces`](#sakura-faces) | who is in which photo, on this computer only; nothing is looked at until you say so |
| [`feeds`](#sakura-feeds) | weather, air, exchange rates, Ubuntu support: each off until you switch it on |
| [`filament`](#sakura-filament) | how much filament an STL or 3MF file takes, before slicing |
| [`file`](#sakura-file) | put papers where they belong: shows a plan, --yes does it, `sakura undo` takes it back |
| [`focus`](#sakura-focus) | a timer for what you work on, and where the time went |
| [`forms`](#sakura-forms) | your details for forms, and what is missing. To add: sakura records add detail "passport number" value=… |
| [`gateway`](#sakura-gateway) | open the discoverable interactive gateway |
| [`goals`](#sakura-goals) | local goals with progress updates, target dates and status |
| [`health`](#sakura-health) | check installation, storage, roles, tools and manifest |
| [`history`](#sakura-history) | search everything you keep, or look back on a day, a month or a year |
| [`hotkey`](#sakura-hotkey) | small quick-question and approval window for a desktop shortcut |
| [`incident`](#sakura-incident) | a page with the errors, commits and alerts of the last hours in order, and the questions of a report |
| [`invoices`](#sakura-invoices) | unpaid invoices; --remind NUMBER writes a draft |
| [`jobs`](#sakura-jobs) | persistent local jobs and reminders |
| [`journal`](#sakura-journal) | add a few words to your journal |
| [`keep`](#sakura-keep) | look after what you keep: stale things, notes, papers, old files, what is stored, why something was done |
| [`kit`](#sakura-kit) | write, check and try capabilities for the library |
| [`lakh`](#sakura-lakh) | an amount in lakh and crore, in words and in Nepali numerals: sakura lakh 1234567 |
| [`lasttime`](#sakura-lasttime) | how you did something the last time: sakura lasttime deploy the website |
| [`ledger`](#sakura-ledger) | read-only action ledger from local audit, approvals, undo and jobs records |
| [`links`](#sakura-links) | people, projects and places, and what names them |
| [`listen`](#sakura-listen) | hands free: Sakura answers when you say "Hey Sakura". on, off, and set for the voice |
| [`local`](#sakura-local) | commands on this computer declared in local.toml |
| [`log`](#sakura-log) | log that something was done, paid, taken or measured: sakura log internet, sakura log weight 71.2 |
| [`logs`](#sakura-logs) | how long technical logs are kept; for good unless you say otherwise |
| [`machine`](#sakura-machine) | this computer: what is wrong, what changed, when a disk is full |
| [`mail`](#sakura-mail) | local mail index and triage queue from explicit .eml/manual inputs |
| [`manifest`](#sakura-manifest) | optional dotfiles machine manifest status/validation |
| [`mcp`](#sakura-mcp) | tools from other programs (MCP servers): which you declared, and which of them you trust |
| [`media`](#sakura-media) | photos by month, copies, videos without subtitles, unfinished downloads; changes nothing |
| [`memory`](#sakura-memory) | explicit local user/project memory |
| [`missed`](#sakura-missed) | what came in and fell due while you were away |
| [`models`](#sakura-models) | show model roles, providers and availability |
| [`money`](#sakura-money) | budgets, what the next weeks cost, and charges that look odd |
| [`month`](#sakura-month) | a month in money next to the one before: sakura month 2026-11, else the last one |
| [`mute`](#sakura-mute) | never show messages with these words again: sakura mute 'disk is' [--days 30]; without words: what is muted |
| [`nepal`](#sakura-nepal) | Nepal layer: Bikram Sambat dates, festival/holiday calendar and lead-up reminders |
| [`never`](#sakura-never) | what Sakura may never open, index, send or show: a path or words; without: the list |
| [`nudges`](#sakura-nudges) | reminders before a trip: papers, packing, check-in, when to leave; --yes sets them |
| [`pages`](#sakura-pages) | keep the text of a web page, to read it later without a connection |
| [`paint`](#sakura-paint) | draw a new picture from words, on this computer, into Pictures/Sakura |
| [`palette`](#sakura-palette) | one window over all that is kept here and all commands |
| [`paper`](#sakura-paper) | a question to a contract or policy, answered with the passages: sakura paper lease.pdf 'how much notice' |
| [`parts`](#sakura-parts) | your parts and material: how many, in which drawer, what is used up |
| [`permissions`](#sakura-permissions) | show policy/approval rules |
| [`phone`](#sakura-phone) | alerts on your phone through KDE Connect, without a service in between |
| [`photos`](#sakura-photos) | your photos by day, place and person: `sakura photos Pokhara --since 2026-03`; --album NAME makes a page of them |
| [`portrait`](#sakura-portrait) | teach the picture program your looks from your own photos: check, new, train, try, use, list, forget |
| [`preview`](#sakura-preview) | dry-run preview of a capability |
| [`privacy`](#sakura-privacy) | read-only privacy and encryption boundaries: storage modes, egress, secrets, guardrails |
| [`prompt`](#sakura-prompt) | a few words for the shell prompt: the timer, or an event within the hour |
| [`prs`](#sakura-prs) | open pull requests by what they wait for, in your named repositories or one folder |
| [`quiet`](#sakura-quiet) | keep notifications off the screen for a while: sakura quiet 2h, sakura quiet off |
| [`receipt`](#sakura-receipt) | amount, day and shop of a receipt or payment screenshot; --yes makes it an expense |
| [`records`](#sakura-records) | bills, habits, medicine, check-ups, warranties, decisions and more, with what is due next |
| [`reference`](#sakura-reference) | manuals and programming documentation, kept here and searched without internet |
| [`remind`](#sakura-remind) | remind me: sakura remind "call home" at 18:00, in 20m, tomorrow 9:30; without words, what is coming |
| [`remote`](#sakura-remote) | other computers: what Sakura may run there (remote.toml) |
| [`renewals`](#sakura-renewals) | renewals and document-expiry radar from explicit local metadata (never reads documents) |
| [`repos`](#sakura-repos) | your git repositories: how they stand, their tests, your week, release notes, review, handover, finished branches |
| [`retire`](#sakura-retire) | files that nobody changed for years, to the trash; shows them first, and undo brings them back |
| [`review`](#sakura-review) | deterministic local reviews from your Sakura data |
| [`rounds`](#sakura-rounds) | focus in rounds with pauses: sakura rounds start WHAT, then stop to log the time |
| [`routines`](#sakura-routines) | named routines such as morning, full-disk and share |
| [`rules`](#sakura-rules) | when something happens, tell me, note a task or look something up |
| [`say`](#sakura-say) | read a text aloud, also in Nepali |
| [`scan`](#sakura-scan) | keep the text of a photo of a whiteboard, form or paper, so that searches find it |
| [`screen`](#sakura-screen) | reading the screen with OCR: switch and status |
| [`seal`](#sakura-seal) | keep a note only encrypted: sakura seal TITLE, then type it; without a title: the list |
| [`seen`](#sakura-seen) | whether an error was solved before: sakura seen 'ModuleNotFoundError: ...' |
| [`self-health`](#sakura-self-health) | PA self-health: timer/worker/model endpoints, overdue/failed jobs and reminder delivery |
| [`send`](#sakura-send) | a file to your phone or to a computer of remote.toml: sakura send FILE phone |
| [`session`](#sakura-session) | persistent named capability-ceiling/budget sessions |
| [`sheet`](#sakura-sheet) | a sheet to print or hand over: emergency, doctor, inventory, trip |
| [`shell`](#sakura-shell) | Bash shell integration (`?` namespace + completion) |
| [`shelve`](#sakura-shelve) | finished downloads into Pictures by month, Videos and Music, after you said yes; ?undo takes it back |
| [`sick`](#sakura-sick) | ill today, or until a day: away drafts, quiet, what to move; `off` when you are well |
| [`sites`](#sakura-sites) | when the certificates and domains of your sites end; asks each site that you named |
| [`slot`](#sakura-slot) | free time for a task before a day: sakura slot 45 tax form --by friday; --take 1 puts it into the calendar |
| [`spending`](#sakura-spending) | read-only spending summary from local captured expenses, grouped by currency |
| [`status`](#sakura-status) | local system status (read-only) |
| [`study`](#sakura-study) | learn with cards: alone, what is due; `study make notes.pdf` drafts cards from your notes; `study explain notes.pdf` finds what you leave out; add, decks, plan, import, export |
| [`take`](#sakura-take) | entries of a weight, a run or a habit from a CSV file; shows first, --yes keeps them |
| [`talk`](#sakura-talk) | talk with Sakura: she listens until you say goodbye; --once for one question, as for a shortcut |
| [`tasks`](#sakura-tasks) | durable multi-step typed capability tasks |
| [`taxdates`](#sakura-taxdates) | the next usual tax dates of Nepal |
| [`template`](#sakura-template) | start a checklist from a ready one: trip, packing, trek, visa, paperwork, tax, moving, release, event, client, sitter |
| [`todo`](#sakura-todo) | tasks: what to do now, a plan for the day, done, not today |
| [`top`](#sakura-top) | the one to three tasks that matter tomorrow: sakura top 4 9 12 |
| [`tray`](#sakura-tray) | an icon with what is next, a note and quiet: on, off |
| [`trial`](#sakura-trial) | let your rules only say what they would do for some days, and rate it |
| [`trip`](#sakura-trip) | all about the next trip, or a named one; `all` lists where you have been |
| [`trust`](#sakura-trust) | read-only trust-level view: observe/confirm/owner-only capabilities and usage history |
| [`try`](#sakura-try) | run a command; when it fails, say why and what to try: sakura try make test |
| [`tuning`](#sakura-tuning) | which reminders you act on, and which to drop or move |
| [`undo`](#sakura-undo) | take back the last undoable change Sakura made |
| [`unseal`](#sakura-unseal) | read a sealed note; age asks for the passphrase of your key |
| [`up`](#sakura-up) | whether everything is up after a start, in one line |
| [`voice`](#sakura-voice) | explicit local voice/phone transcripts with deterministic action suggestions |
| [`waiting`](#sakura-waiting) | reply-debt tracker: questions you sent that are still unanswered |
| [`watch`](#sakura-watch) | look at a page every day: a price, an index, a release; says when it changed |
| [`watchers`](#sakura-watchers) | explicit local folder watchers: metadata-only scans and a new/changed/missing file inbox |
| [`web`](#sakura-web) | whether Sakura may look things up on the web, and what it looked up |
| [`wellbeing`](#sakura-wellbeing) | explicit local wellbeing check-ins (mood, energy, sleep, stress, note) and trend summaries |
| [`whatif`](#sakura-whatif) | what one more event, or a day off, would do: sakura whatif 2027-01-08 10:00 2h, sakura whatif tomorrow off |
| [`year`](#sakura-year) | a tax year in sums: 2082/83, 2026 |

## `sakura about`

All you keep about a person, project or topic, what is open first.

| Argument | Meaning |
| --- | --- |
| `NAME ...` |  |

## `sakura advisories`

Known security problems of a project's packages. Their names and versions go to osv.dev.

| Argument | Meaning |
| --- | --- |
| `[REPO]` | name or folder, else the one you are in; `on` and `off` switch the weekly look |
| `--tasks` | a task for each package that has a fix |

## `sakura after`

Write down what a meeting brought: sakura after [MEETING] --note --decided --todo.

| Argument | Meaning |
| --- | --- |
| `[MEETING] ...` | words of its name; without them the one that ended last |
| `--note NOTE` |  |
| `--decided DECIDED` |  |
| `--todo TODO` |  |

## `sakura again`

Old lessons, decisions and notes that fit some words, or your tasks.

| Argument | Meaning |
| --- | --- |
| `[ABOUT] ...` |  |

## `sakura ahead`

The days ahead: events, what is due, holidays, what is too tight.

| Argument | Meaning |
| --- | --- |
| `--days DAYS` |  |

## `sakura approvals`

List/show/approve/deny exact-argument approvals.

### `sakura approvals list`

| Argument | Meaning |
| --- | --- |
| `--status STATUS` |  |

### `sakura approvals show`

| Argument | Meaning |
| --- | --- |
| `ID` |  |

### `sakura approvals approve`

| Argument | Meaning |
| --- | --- |
| `ID` |  |
| `--digest DIGEST` | (required) |
| `--confirm HOST` | the production host's name, when the request asks for it |

### `sakura approvals deny`

| Argument | Meaning |
| --- | --- |
| `ID` |  |
| `--digest DIGEST` | (required) |

## `sakura ask`

Ask optional local model to plan over typed capabilities.

| Argument | Meaning |
| --- | --- |
| `--role primary\|coding\|fast\|heavy\|embeddings\|vision\|speech` |  |
| `--provider PROVIDER` | explicit provider id (required to invoke a cloud provider) |
| `--save` | store this question and answer in the local conversation log (off by default) |
| `--no-save` | kept for compatibility: conversations are not saved by default |
| `--extended-context` | the model's extended context (64K; the default is 32K) |
| `--timeout TIMEOUT` | overall ask deadline in seconds (default: planner.ask_timeout_s) |
| `--no-stream` | disable SSE streaming (blocking request) |
| `--piped` | also read what is piped in, to its end, as the text that the question is about |
| `--conversation ID\|last` | continue a saved conversation (its new turns are saved there); 'last' picks the latest saved one |
| `--persona PERSONA` | use this installed persona for this ask only (see ?persona) |
| `TEXT ...` |  |

## `sakura audit`

Independent execution audit records and hash-chain verification.

### `sakura audit list`

| Argument | Meaning |
| --- | --- |
| `--limit LIMIT` |  |

### `sakura audit show`

| Argument | Meaning |
| --- | --- |
| `ID` |  |

### `sakura audit verify`

## `sakura backups`

How old your backups are; `prove NAME` reads the newest one back.

| Argument | Meaning |
| --- | --- |
| `[list\|prove]` |  |
| `[NAME]` |  |

## `sakura birthdays`

Whose birthday is near; --letter NAME puts a draft into the outbox.

| Argument | Meaning |
| --- | --- |
| `--days DAYS` |  |
| `--letter NAME` |  |

## `sakura board`

A list to share as a plain file: sakura board Shopping --add milk --add rice --send.

| Argument | Meaning |
| --- | --- |
| `[NAME]` |  |
| `--add WHAT` |  |
| `--done WHAT` |  |
| `--clear` | take out what is ticked |
| `--send` | to the phone; share it back and what is new there comes in |

## `sakura bookmarks`

Put bookmarks of Firefox on this computer into the reading queue.

| Argument | Meaning |
| --- | --- |
| `--folder FOLDER` | only this bookmark folder |
| `--take` | do it; else only show how many there are |

## `sakura brief`

Deterministic daily brief of calendar, reminders, commitments, goals, waiting, mail, captures, watchers and wellbeing.

| Argument | Meaning |
| --- | --- |
| `--on ON` | report date YYYY-MM-DD (default today) |
| `--days DAYS` | number of local days starting on the report date (default 3; 1 = today only) |

## `sakura browser`

The browser window that you share with Sakura: set it up, open, pause, close.

| Argument | Meaning |
| --- | --- |
| `[setup\|sync\|clear\|open\|pause\|resume\|close\|ask\|off\|on]` |  |
| `[ADDRESS]` | for open: where to go; for sync: a site to copy, such as reddit.com |
| `[SITES] ...` | for sync: more sites to copy |
| `--only SITE ...` | for sync: only these sites |
| `--except SITE ...` | for sync: all but these sites |

## `sakura buddy`

Be asked about one goal again and again: sakura buddy 3 --every 7d.

| Argument | Meaning |
| --- | --- |
| `GOAL` |  |
| `--every EVERY` |  |
| `--off` |  |

## `sakura build`

Projects you make with your hands: parts they need, what is missing, a diary.

### `sakura build new`

Sakura build new "plant waterer" --about "waters the basil" --needs "1 ESP32" "2 10k resistors".

| Argument | Meaning |
| --- | --- |
| `NAME` |  |
| `--about ABOUT` |  |
| `--needs NEEDS ...` |  |

### `sakura build needs`

Write down more parts for one.

| Argument | Meaning |
| --- | --- |
| `NAME` |  |
| `PARTS ...` |  |

### `sakura build log`

A line for the diary: what worked, what smoked.

| Argument | Meaning |
| --- | --- |
| `NAME` |  |
| `TEXT ...` |  |

### `sakura build show`

Parts and diary.

| Argument | Meaning |
| --- | --- |
| `NAME` |  |

### `sakura build done`

It is finished.

| Argument | Meaning |
| --- | --- |
| `NAME` |  |

### `sakura build list`

All that are going on.

## `sakura calendar`

Local ICS calendar: list, free slots, add/edit/delete events.

### `sakura calendar list`

List local calendar events.

| Argument | Meaning |
| --- | --- |
| `--from FROM_DATE` |  |
| `--to TO_DATE` |  |
| `--tz TZ` |  |

### `sakura calendar show`

Show one calendar event by UID.

| Argument | Meaning |
| --- | --- |
| `UID` |  |
| `--tz TZ` |  |

### `sakura calendar free`

Find free slots in working hours respecting events and buffer.

| Argument | Meaning |
| --- | --- |
| `--duration DURATION` |  |
| `--period today\|tomorrow\|this_week\|next_week` |  |
| `--from FROM_DATE` |  |
| `--to TO_DATE` |  |
| `--tz TZ` |  |
| `--work-start WORK_START` |  |
| `--work-end WORK_END` |  |
| `--buffer BUFFER` |  |
| `--limit LIMIT` |  |
| `--weekends` |  |

### `sakura calendar add`

Add an event to the local ICS calendar (preview with --dry-run; undoable).

| Argument | Meaning |
| --- | --- |
| `SUMMARY` |  |
| `--start START` | (required) |
| `--end END` | (required) |
| `--description DESCRIPTION` |  |
| `--location LOCATION` |  |
| `--tz TZ` |  |
| `--dry-run` |  |

### `sakura calendar edit`

Edit an event by UID (preview with --dry-run; undoable).

| Argument | Meaning |
| --- | --- |
| `UID` |  |
| `--summary SUMMARY` |  |
| `--start START` |  |
| `--end END` |  |
| `--description DESCRIPTION` |  |
| `--location LOCATION` |  |
| `--tz TZ` |  |
| `--dry-run` |  |

### `sakura calendar delete`

Delete an event by UID (preview with --dry-run; undoable).

| Argument | Meaning |
| --- | --- |
| `UID` |  |
| `--dry-run` |  |

### `sakura calendar check`

What is wrong or old in the calendar file; changes nothing.

## `sakura capabilities`

List, find or inspect what Sakura can do.

| Argument | Meaning |
| --- | --- |
| `[WORDS] ...` | one id for its details, or words to look for |

## `sakura capture`

Unified capture inbox: quick-capture then triage into todo/reminder/note/event/expense.

### `sakura capture add`

Quick-capture a text item in the inbox (saves nothing else).

| Argument | Meaning |
| --- | --- |
| `--source SOURCE` |  |
| `TEXT ...` |  |

### `sakura capture inbox`

List untriaged captures with their suggestions.

| Argument | Meaning |
| --- | --- |
| `--limit LIMIT` |  |

### `sakura capture list`

List captures by state.

| Argument | Meaning |
| --- | --- |
| `--state inbox\|triaged\|dropped\|all` |  |
| `--limit LIMIT` |  |

### `sakura capture show`

Show one capture.

| Argument | Meaning |
| --- | --- |
| `ID` |  |

### `sakura capture accept`

Triage a capture using its suggested destination and fields.

| Argument | Meaning |
| --- | --- |
| `ID` |  |

### `sakura capture route`

Triage a capture into a chosen destination with optional overrides.

| Argument | Meaning |
| --- | --- |
| `ID` |  |
| `todo\|reminder\|note\|event\|expense` |  |
| `--task TASK` | todo task |
| `--due DUE` | todo due date / reminder? (YYYY-MM-DD, today, tomorrow) |
| `--text TEXT` | reminder message or note text |
| `--at AT` | reminder time (ISO, tomorrow 09:00, +2h, ...) |
| `--summary SUMMARY` | event title |
| `--start START` | event start ISO date-time |
| `--end END` | event end ISO date-time (default start+1h) |
| `--tz TZ` | event time zone |
| `--description DESCRIPTION` | event description |
| `--location LOCATION` | event location |
| `--amount AMOUNT` | expense amount |
| `--currency CURRENCY` | expense currency (default NPR) |
| `--spent-on SPENT_ON` | expense date YYYY-MM-DD/today/yesterday |
| `--note NOTE` | expense note |

### `sakura capture drop`

Drop a capture without triaging.

| Argument | Meaning |
| --- | --- |
| `ID` |  |

### `sakura capture delete`

Delete a capture record.

| Argument | Meaning |
| --- | --- |
| `ID` |  |

### `sakura capture expenses`

List captured expense records; --drop ID deletes one that is wrong.

| Argument | Meaning |
| --- | --- |
| `--drop ID` |  |
| `--limit LIMIT` |  |

### `sakura capture hotkey`

Open the quick-capture window (PyQt6 or kdialog) and save the typed text.

| Argument | Meaning |
| --- | --- |
| `--toolkit auto\|qt\|kdialog` |  |
| `--instructions` |  |

## `sakura chat`

The conversation with Sakura in pi's interface: every tool, and q w e to approve, deny or steer.

| Argument | Meaning |
| --- | --- |
| `--in FOLDER` | the folder that is meant (default: this one) |
| `[PI_ARGS] ...` | setup, status, or the first message |

## `sakura ci`

Why the checks on GitHub are red: the first error, since which commits, whether it wavers.

| Argument | Meaning |
| --- | --- |
| `[REPO]` | name or folder, else the one you are in |
| `--branch BRANCH` |  |

## `sakura claim`

A folder for a warranty or insurance claim: papers, what is missing, a letter.

| Argument | Meaning |
| --- | --- |
| `WHAT` | the warranty, item or vehicle |
| `--reason REASON` | what happened, and when |
| `--with FILE` | a photo or paper to add, more than once if you like |
| `--to FOLDER` |  |

## `sakura clip`

What the copied text is good for; `on` offers it by itself after each copy, `off` ends that.

| Argument | Meaning |
| --- | --- |
| `[now\|on\|off\|seen]` | now is the default; seen is for the watcher |

## `sakura code`

The pi coding agent on the local model, free inside this project folder.

| Argument | Meaning |
| --- | --- |
| `--in FOLDER` | the project (default: this folder) |
| `--allow PATH` | also let it change PATH, for this session |
| `--allow-read PATH` | also let it read PATH, for this session |
| `--net` | give it the network for this session, such as to install packages |
| `[PI_ARGS] ...` | setup, status, or what pi should do |

## `sakura commitments`

Extract and track commitments/deadlines from explicit text.

### `sakura commitments extract`

Suggest commitments/deadlines from text (saves nothing).

| Argument | Meaning |
| --- | --- |
| `--source SOURCE` |  |
| `--direction auto\|sent\|incoming\|unknown` |  |
| `--as-of AS_OF` | base date YYYY-MM-DD for relative deadlines (default today) |
| `TEXT ...` |  |

### `sakura commitments accept`

Save one suggested commitment (explicit yes).

| Argument | Meaning |
| --- | --- |
| `--index INDEX` | which suggestion to save (1-based) |
| `--source SOURCE` |  |
| `--direction auto\|sent\|incoming\|unknown` |  |
| `--as-of AS_OF` | base date YYYY-MM-DD for relative deadlines (default today) |
| `TEXT ...` |  |

### `sakura commitments add`

Add a commitment directly.

| Argument | Meaning |
| --- | --- |
| `--task TASK` | (required) |
| `--due DUE` | deadline as YYYY-MM-DD, today, tomorrow or yesterday |
| `--text TEXT` | original text/source snippet |
| `--source SOURCE` |  |
| `--direction sent\|incoming\|unknown` |  |

### `sakura commitments list`

List commitments.

| Argument | Meaning |
| --- | --- |
| `--status open\|done\|dropped\|all` |  |
| `--within-days WITHIN_DAYS` |  |

### `sakura commitments show`

Show one commitment.

| Argument | Meaning |
| --- | --- |
| `ID` |  |

### `sakura commitments done`

Mark a commitment done.

| Argument | Meaning |
| --- | --- |
| `ID` |  |

### `sakura commitments drop`

Drop a commitment.

| Argument | Meaning |
| --- | --- |
| `ID` |  |

### `sakura commitments delete`

Delete a commitment.

| Argument | Meaning |
| --- | --- |
| `ID` |  |

## `sakura config`

Configuration helpers.

### `sakura config init`

| Argument | Meaning |
| --- | --- |
| `--stdout` |  |
| `--force` |  |

## `sakura contacts`

Local people: contact cards, notes and reach-out cadence.

### `sakura contacts add`

Add a contact.

| Argument | Meaning |
| --- | --- |
| `NAME` |  |
| `--alias ALIAS` | also known as (repeatable) |
| `--email EMAIL` | email address (repeatable) |
| `--phone PHONE` | phone number (repeatable) |
| `--org ORG` | organisation or company |
| `--role ROLE` | role or job title |
| `--how-met HOW_MET` | how you know each other |
| `--notes NOTES` | private notes: things to remember |
| `--timezone TIMEZONE` | IANA time zone such as Asia/Kathmandu |
| `--language LANGUAGE` | preferred language(s) |
| `--reply-latency-hours REPLY_LATENCY_HOURS` | typical reply latency in hours |
| `--last-contacted LAST_CONTACTED` | date last spoke as YYYY-MM-DD, today or yesterday |
| `--birthday BIRTHDAY` | birthday as MM-DD |
| `--cadence-weeks CADENCE_WEEKS` | stay-in-touch cadence in weeks (0 = off) |
| `--tag TAG` | tag (repeatable) |
| `--vip` |  |

### `sakura contacts list`

List all contacts.

| Argument | Meaning |
| --- | --- |
| `--limit LIMIT` |  |

### `sakura contacts search`

Search contacts by name, email, organisation or note.

| Argument | Meaning |
| --- | --- |
| `--limit LIMIT` |  |
| `QUERY ...` |  |

### `sakura contacts show`

Show one contact card.

| Argument | Meaning |
| --- | --- |
| `REF` | contact id, name, alias, email or phone |

### `sakura contacts edit`

Edit a contact; --email/--phone/--alias/--tag replace that list.

| Argument | Meaning |
| --- | --- |
| `REF` | contact id, name, alias, email or phone |
| `--name NAME` |  |
| `--alias ALIAS` | also known as (repeatable) |
| `--email EMAIL` | email address (repeatable) |
| `--phone PHONE` | phone number (repeatable) |
| `--org ORG` | organisation or company |
| `--role ROLE` | role or job title |
| `--how-met HOW_MET` | how you know each other |
| `--notes NOTES` | private notes: things to remember |
| `--timezone TIMEZONE` | IANA time zone such as Asia/Kathmandu |
| `--language LANGUAGE` | preferred language(s) |
| `--reply-latency-hours REPLY_LATENCY_HOURS` | typical reply latency in hours |
| `--last-contacted LAST_CONTACTED` | date last spoke as YYYY-MM-DD, today or yesterday |
| `--birthday BIRTHDAY` | birthday as MM-DD |
| `--cadence-weeks CADENCE_WEEKS` | stay-in-touch cadence in weeks (0 = off) |
| `--tag TAG` | tag (repeatable) |
| `--vip` |  |
| `--no-vip` |  |
| `--clear alias\|aliases\|birthday\|cadence_weeks\|email\|emails\|how-met\|how_met\|language\|last-contacted\|last_contacted\|notes\|org\|phone\|phones\|reply-latency\|reply_latency_hours\|role\|tags\|timezone\|vip` | clear a field (can repeat) |

### `sakura contacts due`

List contacts whose reach-out cadence is due.

| Argument | Meaning |
| --- | --- |
| `--within-days WITHIN_DAYS` |  |

### `sakura contacts delete`

Delete a contact.

| Argument | Meaning |
| --- | --- |
| `REF` | contact id, name, alias, email or phone |

### `sakura contacts same`

Contacts that may be one person.

### `sakura contacts merge`

Put the second contact into the first and delete it.

| Argument | Meaning |
| --- | --- |
| `KEEP` |  |
| `OTHER` |  |
| `--yes` |  |

## `sakura conversations`

Inspect/delete/export/prune local conversations.

### `sakura conversations list`

### `sakura conversations show`

| Argument | Meaning |
| --- | --- |
| `ID` |  |

### `sakura conversations delete`

| Argument | Meaning |
| --- | --- |
| `ID` |  |

### `sakura conversations export`

| Argument | Meaning |
| --- | --- |
| `[ID]` |  |
| `--out OUT` |  |

### `sakura conversations prune`

| Argument | Meaning |
| --- | --- |
| `--older-than OLDER_THAN` | delete messages older than a duration such as 30d or 12h (required) |
| `--apply` |  |
| `--dry-run` |  |

## `sakura cook`

What to cook, or one of your recipes for as many as come: `sakura cook dal --for 6 --guest Asha`; --go leads through it step by step.

| Argument | Meaning |
| --- | --- |
| `[NAME] ...` | which recipe; without one, what you could cook |
| `--for N` | for how many people |
| `--guest NAME` | who eats; shows what they cannot eat |
| `--have HAVE` | what is there: "eggs, spinach, rice" |
| `--minutes MINUTES` | the time there is |
| `--go` | one step after the other, with a timer |

## `sakura dash`

One small screen: today, next, due.

## `sakura data`

Private data export/restore/delete/prune/verify.

### `sakura data export`

| Argument | Meaning |
| --- | --- |
| `--out OUT` |  |
| `--include-sensitive` |  |
| `--encrypt` | write an age-encrypted export (requires --out and --recipient) |
| `--recipient RECIPIENT` | age public key recipient age1... (repeatable; requires --encrypt) |

### `sakura data restore`

| Argument | Meaning |
| --- | --- |
| `FILE` |  |
| `--apply` |  |
| `--replace` |  |
| `--confirm-replace` |  |
| `--dry-run` |  |
| `--identity IDENTITY` | age identity file for an age-encrypted export |

### `sakura data delete`

| Argument | Meaning |
| --- | --- |
| `--scope memories\|conversations\|contacts\|drafts\|waiting\|commitments\|renewals\|mail\|captures\|expenses\|watchers\|goals\|wellbeing\|records\|voice\|all` | (required) |
| `--apply` |  |
| `--dry-run` |  |

### `sakura data prune`

| Argument | Meaning |
| --- | --- |
| `--apply` |  |
| `--dry-run` |  |

### `sakura data verify`

| Argument | Meaning |
| --- | --- |
| `[FILE]` |  |
| `--identity IDENTITY` | age identity file for an age-encrypted export |

## `sakura deadlines`

Everything with a deadline in one dated list, also days read in mail, notes and documents.

| Argument | Meaning |
| --- | --- |
| `--days DAYS` |  |

## `sakura dearer`

Subscriptions that cost more than the time before.

## `sakura deploys`

What was changed on other computers, and when.

| Argument | Meaning |
| --- | --- |
| `[HOST]` |  |
| `--days DAYS` |  |

## `sakura diagnostics`

Produce a redacted local diagnostics bundle (stdout or --out FILE).

| Argument | Meaning |
| --- | --- |
| `--out OUT` | write JSON bundle to FILE (owner-only 0600; refuses overwrite without --force) |
| `--force` | overwrite an existing --out file |

## `sakura discord`

Sakura on Discord: setup (again at any time), status, start, stop, restart, log.

| Argument | Meaning |
| --- | --- |
| `[status\|setup\|start\|stop\|restart\|log]` |  |

## `sakura dispatch`

Route ?namespace tokens or free-form request offline.

| Argument | Meaning |
| --- | --- |
| `--dry-run` |  |
| `--approval-id APPROVAL_ID` |  |
| `[TOKENS] ...` |  |

## `sakura do`

Execute a typed capability.

| Argument | Meaning |
| --- | --- |
| `CAPABILITY` |  |
| `--args ARGS` | JSON object arguments |
| `--arg ARG` | key=value argument (repeatable) |
| `--approval-id APPROVAL_ID` |  |
| `--dry-run` |  |

## `sakura docs`

Opt-in local document index with citations.

### `sakura docs add`

| Argument | Meaning |
| --- | --- |
| `ROOT` |  |
| `--embeddings` |  |

### `sakura docs list`

### `sakura docs status`

### `sakura docs search`

| Argument | Meaning |
| --- | --- |
| `--limit LIMIT` |  |
| `--root ROOT` |  |
| `--no-embeddings` |  |
| `QUERY ...` |  |

### `sakura docs refresh`

| Argument | Meaning |
| --- | --- |
| `[ROOT]` |  |
| `--embeddings` |  |
| `--no-embeddings` |  |

### `sakura docs rebuild`

| Argument | Meaning |
| --- | --- |
| `[ROOT]` |  |
| `--embeddings` |  |
| `--no-embeddings` |  |

### `sakura docs remove`

| Argument | Meaning |
| --- | --- |
| `ROOT` |  |

### `sakura docs clear`

### `sakura docs verify`

## `sakura drafts`

Local draft outbox with exact-body-hash approval and send checks.

### `sakura drafts add`

Save a draft in the outbox (waits for approval).

| Argument | Meaning |
| --- | --- |
| `--to TO` | To email address (repeatable) |
| `--cc CC` | Cc email address (repeatable) |
| `--bcc BCC` | Bcc email address (repeatable) |
| `--subject SUBJECT` |  |
| `--body BODY` | exact draft body text |
| `--body-file BODY_FILE` | read the exact body from FILE ('-' = stdin) |
| `--attachment ATTACHMENT` | attachment name (repeatable) |
| `--in-reply-to IN_REPLY_TO` | message id this replies to |
| `--reply-all` | confirm this draft intentionally copies cc/bcc recipients |

### `sakura drafts list`

Review the outbox queue.

| Argument | Meaning |
| --- | --- |
| `--state waiting\|draft\|approved\|sent\|all` |  |
| `--limit LIMIT` |  |

### `sakura drafts show`

Show one draft, its body and its send-check.

| Argument | Meaning |
| --- | --- |
| `ID` |  |

### `sakura drafts check`

Run the pre-send guard on one draft.

| Argument | Meaning |
| --- | --- |
| `ID` |  |

### `sakura drafts edit`

Edit a draft; any edit resets approval to draft.

| Argument | Meaning |
| --- | --- |
| `ID` |  |
| `--to TO` |  |
| `--cc CC` |  |
| `--bcc BCC` |  |
| `--subject SUBJECT` |  |
| `--body BODY` | exact draft body text |
| `--body-file BODY_FILE` | read the exact body from FILE ('-' = stdin) |
| `--attachment ATTACHMENT` |  |
| `--in-reply-to IN_REPLY_TO` |  |
| `--reply-all` |  |
| `--no-reply-all` |  |
| `--clear to\|cc\|bcc\|subject\|attachments\|in_reply_to` |  |

### `sakura drafts approve`

Approve a draft by its exact body SHA-256.

| Argument | Meaning |
| --- | --- |
| `ID` |  |
| `--sha256 SHA256` | exact body SHA-256 printed by show/list (required) |
| `--acknowledge-warnings` |  |

### `sakura drafts mark-sent`

Mark an approved draft as handed off (no mail transport is connected).

| Argument | Meaning |
| --- | --- |
| `ID` |  |
| `--sha256 SHA256` | (required) |

### `sakura drafts delete`

Delete a draft from the outbox.

| Argument | Meaning |
| --- | --- |
| `ID` |  |

## `sakura eval`

Offline safety and reliability checks in a throwaway home (no model needed).

| Argument | Meaning |
| --- | --- |
| `--category offline\|injection\|approval\|path\|jobs\|remote\|library\|web\|browser\|mcp\|manifest\|egress\|degradation` | run only this category (repeatable) |
| `--strict` | fail when a check has to be skipped |
| `--list` | list checks without running them |

## `sakura evening`

Close the day: what is done, what is left, and three questions for the journal.

## `sakura every`

A routine from words: sakura every friday 17:00 'what is due' 'call home' --yes.

| Argument | Meaning |
| --- | --- |
| `DAYS` | day, weekday, workday (Sunday to Friday), weekend, or names: 'monday and friday' |
| `AT` | such as 17:00 |
| `WANTS ...` | questions that Sakura can answer, or something to be reminded of |
| `--yes` | put them into rules.toml |

## `sakura everywhere`

Search all of it, saved pages and past conversations too.

| Argument | Meaning |
| --- | --- |
| `WORDS ...` |  |

## `sakura evidence`

What you did for your goals lately, from what is written down anyway.

| Argument | Meaning |
| --- | --- |
| `[GOAL]` |  |
| `--days DAYS` |  |

## `sakura faces`

Who is in which photo, on this computer only; nothing is looked at until you say so.

### `sakura faces look`

Look at the photos of a folder that are new.

| Argument | Meaning |
| --- | --- |
| `[FOLDER]` |  |

### `sakura faces groups`

Faces without a name that are seen most, with photos to name them from.

### `sakura faces name`

Say who somebody in a photo is.

| Argument | Meaning |
| --- | --- |
| `NAME` |  |
| `PHOTO` |  |
| `--face FACE` | which face, counted from the left |

### `sakura faces find`

The photos of a person.

| Argument | Meaning |
| --- | --- |
| `NAME` |  |

### `sakura faces forget`

Forget a name, or with --all everything about faces.

| Argument | Meaning |
| --- | --- |
| `[NAME]` |  |
| `--all` |  |

## `sakura feeds`

Weather, air, exchange rates, Ubuntu support: each off until you switch it on.

### `sakura feeds on`

Switch a feed on.

| Argument | Meaning |
| --- | --- |
| `weather\|towns\|air\|rates\|support\|news\|world` |  |

### `sakura feeds off`

Switch it off and forget what came.

| Argument | Meaning |
| --- | --- |
| `weather\|towns\|air\|rates\|support\|news\|world` |  |

### `sakura feeds show`

What a feed says now.

| Argument | Meaning |
| --- | --- |
| `weather\|towns\|air\|rates\|support\|news\|world` |  |

## `sakura filament`

How much filament an STL or 3MF file takes, before slicing.

| Argument | Meaning |
| --- | --- |
| `PATH` |  |
| `--material pla\|petg\|abs\|asa\|tpu\|nylon\|pc` |  |
| `--infill INFILL` | percent |
| `--copies COPIES` |  |
| `--price PRICE` | of one kilogram, for the cost |

## `sakura file`

Put papers where they belong: shows a plan, --yes does it, `sakura undo` takes it back.

| Argument | Meaning |
| --- | --- |
| `[PLACE] ...` | files, or folders whose files to look at |
| `--mail NUMBER` | save the attachments of this mail instead |
| `--to FOLDER` | where the folders for papers are |
| `--as NAME` | which folder: Identity, Insurance, Payslips, Statements, Tickets, Medical, Contracts, Certificates, Receipts, Invoices or your own |
| `--yes` |  |

## `sakura focus`

A timer for what you work on, and where the time went.

### `sakura focus start`

Sakura focus start 'Tax form' --for 25m. With an end, nothing pops up until then.

| Argument | Meaning |
| --- | --- |
| `WHAT` |  |
| `--for MINUTES` | 25m, 1h |

### `sakura focus stop`

End the timer and keep the time.

| Argument | Meaning |
| --- | --- |
| `--note NOTE` |  |
| `--worked WORKED` | the time to keep, when the timer ran on without you |
| `--drop` | keep nothing |

### `sakura focus status`

What runs now.

### `sakura focus spent`

Where the time went.

| Argument | Meaning |
| --- | --- |
| `--days DAYS` |  |

## `sakura forms`

Your details for forms, and what is missing. To add: sakura records add detail "passport number" value=….

| Argument | Meaning |
| --- | --- |
| `--show` | show the numbers of papers in full |

## `sakura gateway`

Open the discoverable interactive gateway.

## `sakura goals`

Local goals with progress updates, target dates and status.

### `sakura goals add`

Add a local goal.

| Argument | Meaning |
| --- | --- |
| `TITLE` | what you want to achieve |
| `--area AREA` | area: health, work, finance, learning, relationships, personal, other |
| `--horizon HORIZON` | horizon: week, month, quarter, year, someday |
| `--target TARGET` | optional target date YYYY-MM-DD |
| `--progress PROGRESS` | initial progress 0-100 (default 0) |
| `--notes NOTES` |  |

### `sakura goals list`

List goals with progress, target dates and due state.

| Argument | Meaning |
| --- | --- |
| `--status active\|paused\|done\|dropped\|all` |  |
| `--area AREA` |  |
| `--horizon week\|month\|quarter\|year\|someday` |  |
| `--within-days WITHIN_DAYS` |  |

### `sakura goals show`

Show one goal with its progress-update history.

| Argument | Meaning |
| --- | --- |
| `ID` |  |

### `sakura goals edit`

Edit goal title/area/horizon/target/notes (progress via update).

| Argument | Meaning |
| --- | --- |
| `ID` |  |
| `--title TITLE` |  |
| `--area AREA` |  |
| `--horizon HORIZON` |  |
| `--target TARGET` | target date YYYY-MM-DD, or empty string to clear |
| `--notes NOTES` |  |

### `sakura goals update`

Log a progress/note update on a goal.

| Argument | Meaning |
| --- | --- |
| `ID` |  |
| `--progress PROGRESS` |  |
| `--note NOTE` |  |

### `sakura goals done`

Mark a goal done.

| Argument | Meaning |
| --- | --- |
| `ID` |  |

### `sakura goals pause`

Pause a goal.

| Argument | Meaning |
| --- | --- |
| `ID` |  |

### `sakura goals resume`

Resume a paused goal.

| Argument | Meaning |
| --- | --- |
| `ID` |  |

### `sakura goals drop`

Drop a goal.

| Argument | Meaning |
| --- | --- |
| `ID` |  |

### `sakura goals reopen`

Reopen a done/paused/dropped goal.

| Argument | Meaning |
| --- | --- |
| `ID` |  |

### `sakura goals delete`

Delete a goal and its update history.

| Argument | Meaning |
| --- | --- |
| `ID` |  |

## `sakura health`

Check installation, storage, roles, tools and manifest.

## `sakura history`

Search everything you keep, or look back on a day, a month or a year.

### `sakura history search`

Sakura history search WORDS.

| Argument | Meaning |
| --- | --- |
| `WORDS ...` |  |

### `sakura history day`

What happened on a day.

| Argument | Meaning |
| --- | --- |
| `[DAY]` |  |

### `sakura history years`

Around this day in other years.

### `sakura history review`

Month, year, 'last month', 'last year', 2026-11 or 2025.

| Argument | Meaning |
| --- | --- |
| `[PERIOD] ...` |  |

## `sakura hotkey`

Small quick-question and approval window for a desktop shortcut.

| Argument | Meaning |
| --- | --- |
| `--toolkit auto\|qt\|kdialog` |  |
| `--capture` | quick-capture text into the capture inbox instead of asking |
| `--instructions` | print the KDE shortcut setup instructions and exit |

## `sakura incident`

A page with the errors, commits and alerts of the last hours in order, and the questions of a report.

| Argument | Meaning |
| --- | --- |
| `TITLE` |  |
| `--since SINCE` | how far back, such as 30m or 6h |
| `--unit UNIT` | only this service, more than once if you like |
| `--out OUT` | the file, else incident-DATE-TITLE.md here |

## `sakura invoices`

Unpaid invoices; --remind NUMBER writes a draft.

| Argument | Meaning |
| --- | --- |
| `--remind NUMBER` |  |

## `sakura jobs`

Persistent local jobs and reminders.

### `sakura jobs submit`

| Argument | Meaning |
| --- | --- |
| `--capability CAPABILITY` |  |
| `--reminder REMINDER` |  |
| `--exec` |  |
| `--args ARGS` |  |
| `--arg ARG` |  |
| `--verify-argv VERIFY_ARGV` | JSON argv list for independent verification of --exec jobs |
| `--cwd CWD` |  |
| `--at AT` | when: ISO-8601, 'at 22:00', 'tomorrow 9:30', '+10m' or 'in 2 hours' |
| `--every EVERY` |  |
| `--approval-id APPROVAL_ID` |  |
| `--attempts ATTEMPTS` | maximum attempts including automatic retries (1-20) |
| `--retry-base RETRY_BASE` | retry backoff base seconds (doubles each attempt) |
| `--no-notify` | do not record/desktop notify when this job runs |
| `--online` | wait until there is a network; jobs on other computers do so anyway |
| `[REST] ...` |  |

### `sakura jobs list`

| Argument | Meaning |
| --- | --- |
| `--state STATE` |  |
| `--limit LIMIT` |  |

### `sakura jobs status`

| Argument | Meaning |
| --- | --- |
| `ID` |  |

### `sakura jobs logs`

| Argument | Meaning |
| --- | --- |
| `ID` |  |
| `--tail TAIL` |  |

### `sakura jobs cancel`

| Argument | Meaning |
| --- | --- |
| `ID` |  |

### `sakura jobs retry`

| Argument | Meaning |
| --- | --- |
| `ID` |  |

### `sakura jobs pause`

| Argument | Meaning |
| --- | --- |
| `ID` |  |

### `sakura jobs resume`

| Argument | Meaning |
| --- | --- |
| `ID` |  |

### `sakura jobs notifications`

| Argument | Meaning |
| --- | --- |
| `--limit LIMIT` |  |

### `sakura jobs worker`

| Argument | Meaning |
| --- | --- |
| `--once` |  |
| `--daemon` |  |
| `--poll POLL` |  |
| `--max-jobs MAX_JOBS` |  |

### `sakura jobs on`

Let reminders, alarms and jobs come by themselves: a timer that looks once a minute.

### `sakura jobs systemd`

#### `sakura jobs systemd render`

#### `sakura jobs systemd install`

| Argument | Meaning |
| --- | --- |
| `--dir DIR` |  |
| `--dry-run` |  |

## `sakura journal`

Add a few words to your journal.

| Argument | Meaning |
| --- | --- |
| `[TEXT] ...` |  |
| `--on ON` | the day, when it was not today |
| `--draft` | show a page made from what the day left behind; with --yes it is written down, with your words first |
| `--yes` |  |

## `sakura keep`

Look after what you keep: stale things, notes, papers, old files, what is stored, why something was done.

### `sakura keep stale`

Open things without a sign of life.

### `sakura keep notes`

Double notes, notes that end, notes of a lost project.

### `sakura keep papers`

Papers whose file name says when they end.

| Argument | Meaning |
| --- | --- |
| `[FOLDER]` | else Documents |

### `sakura keep old`

Files nobody changed for years; moves nothing.

| Argument | Meaning |
| --- | --- |
| `[FOLDER]` | else Documents |
| `--years YEARS` |  |

### `sakura keep map`

What Sakura keeps about you, and where.

### `sakura keep why`

Why Sakura did something, by its number or the last action.

| Argument | Meaning |
| --- | --- |
| `[ACTION]` |  |

### `sakura keep together`

Times that suit you and people in other time zones.

| Argument | Meaning |
| --- | --- |
| `PEOPLE ...` |  |
| `--minutes MINUTES` |  |
| `--days DAYS` |  |

## `sakura kit`

Write, check and try capabilities for the library.

### `sakura kit new`

Start one from an example.

| Argument | Meaning |
| --- | --- |
| `ID` | subject.action, such as lamp.switch |
| `--like change\|look` | the example to copy: one that looks, or one that changes something |

### `sakura kit check`

Check the rules and run the tests.

| Argument | Meaning |
| --- | --- |
| `[SUBJECTS] ...` | files of the library, such as sound (default: everything) |
| `--examples` | only the example folder |

### `sakura kit try`

Say the phrases to the local model and see what it picks. Nothing is run.

| Argument | Meaning |
| --- | --- |
| `[SUBJECTS] ...` | files of the library, such as sound (default: everything) |

## `sakura lakh`

An amount in lakh and crore, in words and in Nepali numerals: sakura lakh 1234567.

| Argument | Meaning |
| --- | --- |
| `AMOUNT ...` |  |

## `sakura lasttime`

How you did something the last time: sakura lasttime deploy the website.

| Argument | Meaning |
| --- | --- |
| `WHAT ...` |  |

## `sakura ledger`

Read-only action ledger from local audit, approvals, undo and jobs records.

| Argument | Meaning |
| --- | --- |
| `--on ON` | single local date YYYY-MM-DD to report |
| `--days DAYS` | number of local days ending today (1 = today; default 7) |
| `--since SINCE` | first local date YYYY-MM-DD (with --until or ending today) |
| `--until UNTIL` | last local date YYYY-MM-DD (with --since or last 7 days) |
| `--capability CAPABILITY` | only actions for this capability id |
| `--actor user\|model` | only actions requested by user or model |
| `--status STATUS` | only actions with this audit status |
| `--limit LIMIT` | maximum actions to return (1-200) |
| `--approvals` | show approval counts/requests/pending only |

## `sakura links`

People, projects and places, and what names them.

## `sakura listen`

Hands free: Sakura answers when you say "Hey Sakura". on, off, and set for the voice.

| Argument | Meaning |
| --- | --- |
| `[status\|on\|off\|set\|run]` | run is for its service |
| `[reply\|reminders\|speed\|voice\|name]` | for set: what to change |
| `[VALUE]` | for set: the new value, as in: sakura listen set reply on |

## `sakura local`

Commands on this computer declared in local.toml.

### `sakura local list`

Declared local commands.

### `sakura local template`

Print an example local.toml.

### `sakura local run`

Run a declared local command.

| Argument | Meaning |
| --- | --- |
| `NAME` |  |
| `--arg ARG` | key=value argument (repeatable) |
| `--dry-run` |  |

## `sakura log`

Log that something was done, paid, taken or measured: sakura log internet, sakura log weight 71.2.

| Argument | Meaning |
| --- | --- |
| `WHAT` | the record's title or number |
| `[VALUE]` | a number that belongs to it |
| `--on ON` | the day, when it was not today |
| `--note NOTE` |  |

## `sakura logs`

How long technical logs are kept; for good unless you say otherwise.

### `sakura logs keep`

A number of days, or off.

| Argument | Meaning |
| --- | --- |
| `DAYS` |  |

## `sakura machine`

This computer: what is wrong, what changed, when a disk is full.

### `sakura machine network`

Where a network problem is.

### `sakura machine updates`

Waiting updates and restarts.

### `sakura machine clean`

What takes room and can go; deletes nothing.

### `sakura machine keys`

Age and end of SSH and GPG keys.

### `sakura machine timers`

Timers and containers.

### `sakura machine servers`

Programs you started that still listen on a port.

### `sakura machine container`

One container: how it is, why it stopped, what its log complains about.

| Argument | Meaning |
| --- | --- |
| `NAME` |  |
| `--restart` | restart it, after you said yes |

### `sakura machine heat`

How warm it got each day, and this week against the last.

### `sakura machine cert`

When the certificate of a site ends; connects to that site.

| Argument | Meaning |
| --- | --- |
| `HOST` |  |

### `sakura machine clear`

Empty the trash or one cache, after you said yes.

| Argument | Meaning |
| --- | --- |
| `trash\|pip\|uv\|pnpm\|yarn\|go\|node-gyp\|thumbnails\|ruff\|mypy\|pre-commit\|playwright` |  |

## `sakura mail`

Local mail index and triage queue from explicit .eml/manual inputs.

### `sakura mail import`

Import one .eml file or a directory of .eml files.

| Argument | Meaning |
| --- | --- |
| `PATHS ...` |  |
| `--mailbox inbox\|sent\|archive\|spam` |  |
| `--read` |  |
| `--unread` |  |

### `sakura mail add`

Add one message manually to the local index.

| Argument | Meaning |
| --- | --- |
| `--from-email FROM_EMAIL` | (required) |
| `--from-name FROM_NAME` |  |
| `--to TO` |  |
| `--cc CC` |  |
| `--subject SUBJECT` |  |
| `--body BODY` | message body text |
| `--body-file BODY_FILE` | read body text from FILE ('-' = stdin) |
| `--received RECEIVED` | received date-time or YYYY-MM-DD (default now) |
| `--message-id MESSAGE_ID` |  |
| `--in-reply-to IN_REPLY_TO` |  |
| `--mailbox inbox\|sent\|archive\|spam` |  |
| `--read` |  |
| `--unread` |  |

### `sakura mail list`

List indexed messages.

| Argument | Meaning |
| --- | --- |
| `--mailbox inbox\|sent\|archive\|spam` |  |
| `--read` |  |
| `--unread` |  |
| `--limit LIMIT` |  |

### `sakura mail triage`

Review unread mail grouped into needs-you/waiting/FYI/junk.

| Argument | Meaning |
| --- | --- |
| `--limit LIMIT` |  |

### `sakura mail show`

Show one message.

| Argument | Meaning |
| --- | --- |
| `ID` |  |

### `sakura mail thread`

Show a thread by message id, thread id or message number.

| Argument | Meaning |
| --- | --- |
| `REF` |  |

### `sakura mail search`

Search subject, senders, recipients and bodies.

| Argument | Meaning |
| --- | --- |
| `--limit LIMIT` |  |
| `QUERY ...` |  |

### `sakura mail read`

Mark a message read.

| Argument | Meaning |
| --- | --- |
| `ID` |  |

### `sakura mail unread`

Mark a message unread.

| Argument | Meaning |
| --- | --- |
| `ID` |  |

### `sakura mail label`

Set/clear a manual triage category.

| Argument | Meaning |
| --- | --- |
| `ID` |  |
| `needs-you\|waiting\|fyi\|junk\|auto` |  |

### `sakura mail delete`

Delete one message from the index.

| Argument | Meaning |
| --- | --- |
| `ID` |  |

### `sakura mail brief`

A thread in brief: decided, not answered, dates, last word.

| Argument | Meaning |
| --- | --- |
| `THREAD` |  |

### `sakura mail papers`

Receipts, bills, tickets and invitations.

| Argument | Meaning |
| --- | --- |
| `--days DAYS` |  |

### `sakura mail trouble`

Failed deliveries and a full mailbox.

| Argument | Meaning |
| --- | --- |
| `--days DAYS` |  |

### `sakura mail promises`

Promises that are not in your list; --take NUMBER adds one.

| Argument | Meaning |
| --- | --- |
| `--days DAYS` |  |
| `--take NUMBER` |  |

### `sakura mail newsletters`

Unread automatic mail by sender; --read SENDER marks it as read here.

| Argument | Meaning |
| --- | --- |
| `--read SENDER` |  |
| `--leave SENDER` | take you off that list, after you said yes |
| `--yes` |  |

### `sakura mail signatures`

What signatures say about your contacts; --take CONTACT writes it down.

| Argument | Meaning |
| --- | --- |
| `--take CONTACT` |  |

### `sakura mail rest`

Leave a thread out of the queue until a day or an answer.

| Argument | Meaning |
| --- | --- |
| `THREAD` |  |
| `[UNTIL]` | a date, tomorrow, +3d, or off |

### `sakura mail me`

Your own addresses.

| Argument | Meaning |
| --- | --- |
| `[ADDRESS] ...` |  |

### `sakura mail notes`

Mail to yourself with todo:, remind:, note: goes to the capture inbox.

### `sakura mail template`

A draft from a template: sakura mail template Quote --to Priya invoice_no=12.

| Argument | Meaning |
| --- | --- |
| `TITLE` |  |
| `[name=value] ...` |  |
| `--to TO` | a contact or an address |
| `--reply MAIL` |  |

### `sakura mail away`

Sakura mail away until 2027-01-05, sakura mail away drafts, sakura mail away off.

| Argument | Meaning |
| --- | --- |
| `[until\|drafts\|off]` |  |
| `[DAY]` |  |
| `--from FIRST` |  |
| `--kind away\|sick\|travel\|busy` |  |
| `--text TEXT` |  |

## `sakura manifest`

Optional dotfiles machine manifest status/validation.

### `sakura manifest show`

| Argument | Meaning |
| --- | --- |
| `--path PATH` |  |
| `--max-age-days MAX_AGE_DAYS` |  |

### `sakura manifest validate`

| Argument | Meaning |
| --- | --- |
| `--path PATH` |  |
| `--max-age-days MAX_AGE_DAYS` |  |

### `sakura manifest commands`

| Argument | Meaning |
| --- | --- |
| `--path PATH` |  |
| `--max-age-days MAX_AGE_DAYS` |  |

### `sakura manifest bridge`

| Argument | Meaning |
| --- | --- |
| `--path PATH` |  |
| `--max-age-days MAX_AGE_DAYS` |  |

### `sakura manifest namespaces`

| Argument | Meaning |
| --- | --- |
| `--path PATH` |  |
| `--max-age-days MAX_AGE_DAYS` |  |

### `sakura manifest resolve`

| Argument | Meaning |
| --- | --- |
| `COMMAND` |  |
| `OPERATION` |  |
| `--arg EXTRA_ARGS` |  |
| `--path PATH` |  |
| `--max-age-days MAX_AGE_DAYS` |  |

## `sakura mcp`

Tools from other programs (MCP servers): which you declared, and which of them you trust.

| Argument | Meaning |
| --- | --- |
| `[list\|check\|trust\|forget\|template]` | list what is declared, check that it answers, trust or forget one, or print an example of mcp.toml |
| `[NAME] ...` | a server from mcp.toml |

## `sakura media`

Photos by month, copies, videos without subtitles, unfinished downloads; changes nothing.

| Argument | Meaning |
| --- | --- |
| `[FOLDER]` |  |

## `sakura memory`

Explicit local user/project memory.

### `sakura memory add`

| Argument | Meaning |
| --- | --- |
| `--scope user\|project` | (required) |
| `--project PROJECT` |  |
| `--sensitive` | mark memory sensitive (hidden/redacted by default) |
| `--source SOURCE` | provenance label (default: cli) |
| `--expires-in EXPIRES_IN` | expire after a duration such as 7d or 12h |
| `--expires-at EXPIRES_AT` | expire at ISO time or relative form such as +2h |
| `CONTENT ...` |  |

### `sakura memory list`

| Argument | Meaning |
| --- | --- |
| `--scope user\|project` |  |
| `--project PROJECT` |  |
| `--include-expired` |  |

### `sakura memory search`

| Argument | Meaning |
| --- | --- |
| `--scope user\|project` |  |
| `--project PROJECT` |  |
| `--limit LIMIT` |  |
| `--include-expired` |  |
| `QUERY ...` |  |

### `sakura memory show`

| Argument | Meaning |
| --- | --- |
| `ID` |  |
| `--reveal` | reveal sensitive content |

### `sakura memory edit`

| Argument | Meaning |
| --- | --- |
| `ID` |  |
| `--sensitive` |  |
| `--normal` |  |
| `--expires-in EXPIRES_IN` |  |
| `--expires-at EXPIRES_AT` |  |
| `--clear-expiry` |  |
| `CONTENT ...` |  |

### `sakura memory delete`

| Argument | Meaning |
| --- | --- |
| `ID` |  |

### `sakura memory export`

| Argument | Meaning |
| --- | --- |
| `--out OUT` |  |
| `--include-sensitive` |  |

### `sakura memory import`

| Argument | Meaning |
| --- | --- |
| `FILE` |  |

## `sakura missed`

What came in and fell due while you were away.

| Argument | Meaning |
| --- | --- |
| `[SINCE]` | a day, else the start of the last trip |

## `sakura models`

Show model roles, providers and availability.

| Argument | Meaning |
| --- | --- |
| `--no-probe` |  |

### `sakura models status`

| Argument | Meaning |
| --- | --- |
| `--no-probe` |  |

### `sakura models roles`

| Argument | Meaning |
| --- | --- |
| `--no-probe` |  |

### `sakura models show`

| Argument | Meaning |
| --- | --- |
| `primary\|coding\|fast\|heavy\|embeddings\|vision\|speech` |  |
| `--no-probe` |  |

### `sakura models endpoint`

| Argument | Meaning |
| --- | --- |
| `[primary\|coding\|fast\|heavy\|embeddings\|vision\|speech]` |  |

### `sakura models profiles`

List named direct llama.cpp inference profiles.

### `sakura models launch-command`

Print direct llama.cpp launch command.

| Argument | Meaning |
| --- | --- |
| `[primary\|coding\|fast\|heavy\|embeddings\|vision\|speech]` |  |
| `--model-path MODEL_PATH` |  |
| `--alias ALIAS` |  |
| `--profile PROFILE` | named inference profile (see `sakura models profiles`) |
| `--port PORT` |  |
| `--extended-context` |  |

### `sakura models service`

Manage the user systemd unit for the local llama.cpp server.

#### `sakura models service render`

Print the generated user unit without writing.

| Argument | Meaning |
| --- | --- |
| `[primary\|coding\|fast\|heavy\|embeddings\|vision\|speech]` |  |
| `--profile PROFILE` | named inference profile (see `sakura models profiles`) |
| `--model-path MODEL_PATH` |  |
| `--alias ALIAS` |  |
| `--port PORT` |  |
| `--extended-context` |  |
| `--allow-missing-model` | render/install even when the configured model file is missing |

#### `sakura models service install`

Install the user unit (does not start/enable it).

| Argument | Meaning |
| --- | --- |
| `[primary\|coding\|fast\|heavy\|embeddings\|vision\|speech]` |  |
| `--profile PROFILE` | named inference profile (see `sakura models profiles`) |
| `--model-path MODEL_PATH` |  |
| `--alias ALIAS` |  |
| `--port PORT` |  |
| `--extended-context` |  |
| `--allow-missing-model` | render/install even when the configured model file is missing |
| `--dir DIR` | target directory (default: user systemd unit directory) |
| `--dry-run` |  |
| `--force` | replace an existing different unit file |

#### `sakura models service status`

Show unit state and probe the local endpoint.

| Argument | Meaning |
| --- | --- |
| `[primary\|coding\|fast\|heavy\|embeddings\|vision\|speech]` |  |
| `--profile PROFILE` | named inference profile (see `sakura models profiles`) |
| `--model-path MODEL_PATH` |  |
| `--alias ALIAS` |  |
| `--port PORT` |  |
| `--extended-context` |  |
| `--no-probe` |  |

#### `sakura models service start`

| Argument | Meaning |
| --- | --- |
| `--dry-run` |  |

#### `sakura models service stop`

| Argument | Meaning |
| --- | --- |
| `--dry-run` |  |

#### `sakura models service restart`

| Argument | Meaning |
| --- | --- |
| `--dry-run` |  |

#### `sakura models service enable`

| Argument | Meaning |
| --- | --- |
| `--dry-run` |  |

#### `sakura models service disable`

| Argument | Meaning |
| --- | --- |
| `--dry-run` |  |

#### `sakura models service uninstall`

| Argument | Meaning |
| --- | --- |
| `--dry-run` |  |

### `sakura models verify`

Verify local model package digest/size/license metadata and cache proof.

| Argument | Meaning |
| --- | --- |
| `[primary\|coding\|fast\|heavy\|embeddings\|vision\|speech]` |  |
| `--all` | verify all local model catalog packages |

## `sakura money`

Budgets, what the next weeks cost, and charges that look odd.

### `sakura money budget`

This month against your budgets.

### `sakura money outlook`

Bills, subscriptions and debts ahead.

| Argument | Meaning |
| --- | --- |
| `--days DAYS` |  |

### `sakura money unusual`

Charges that came twice or are much larger than usual.

| Argument | Meaning |
| --- | --- |
| `--days DAYS` |  |

## `sakura month`

A month in money next to the one before: sakura month 2026-11, else the last one.

| Argument | Meaning |
| --- | --- |
| `[MONTH]` |  |

## `sakura mute`

Never show messages with these words again: sakura mute 'disk is' [--days 30]; without words: what is muted.

| Argument | Meaning |
| --- | --- |
| `[WORDS] ...` |  |
| `--days DAYS` | only for so long |
| `--off` | show them again |

## `sakura nepal`

Nepal layer: Bikram Sambat dates, festival/holiday calendar and lead-up reminders.

### `sakura nepal date`

Convert and format a Gregorian or Bikram Sambat date (default today).

| Argument | Meaning |
| --- | --- |
| `[DATE]` | date YYYY-MM-DD or today (default today) |
| `--bs` | treat the input date as Bikram Sambat (YYYY-MM-DD) |
| `--locale en\|ne` | human output language |

### `sakura nepal convert`

| Argument | Meaning |
| --- | --- |
| `[DATE]` | date YYYY-MM-DD or today (default today) |
| `--bs` | treat the input date as Bikram Sambat (YYYY-MM-DD) |
| `--locale en\|ne` | human output language |

### `sakura nepal calendar`

List upcoming Nepal festivals/holidays with lead-up windows (read-only, verified).

| Argument | Meaning |
| --- | --- |
| `--within-days WITHIN_DAYS` | look ahead N days (default 90; 0 = today only) |
| `--query QUERY` | festival/holiday name or keyword such as dashain, tihar, holi |
| `--today-only` | only report today's festival/holiday status |

### `sakura nepal remind`

Schedule a local jobs reminder ahead of the next matching festival.

| Argument | Meaning |
| --- | --- |
| `EVENT` | festival/holiday name or keyword (dashain, tihar, holi, ...) |
| `--days-before DAYS_BEFORE` | days before the festival (default: the festival's lead time) |
| `--time TIME` | local time HH:MM (default 09:00) |

## `sakura never`

What Sakura may never open, index, send or show: a path or words; without: the list.

| Argument | Meaning |
| --- | --- |
| `[WHAT] ...` |  |
| `--off` | take it off the list |

## `sakura nudges`

Reminders before a trip: papers, packing, check-in, when to leave; --yes sets them.

| Argument | Meaning |
| --- | --- |
| `[TRIP]` |  |
| `--hours HOURS` | how long before a flight, bus or train to leave, else 3 |
| `--yes` |  |

## `sakura pages`

Keep the text of a web page, to read it later without a connection.

### `sakura pages save`

Fetch a page and keep its text.

| Argument | Meaning |
| --- | --- |
| `ADDRESS` |  |

### `sakura pages show`

The kept text, by number or title.

| Argument | Meaning |
| --- | --- |
| `PAGE` |  |

### `sakura pages find`

Search the kept pages.

| Argument | Meaning |
| --- | --- |
| `WORDS` |  |

### `sakura pages short`

What a kept page says, in short, by the model on this computer.

| Argument | Meaning |
| --- | --- |
| `PAGE` |  |

### `sakura pages clip`

Keep only the passages with some words, as highlights: sakura pages clip ADDRESS WORDS.

| Argument | Meaning |
| --- | --- |
| `ADDRESS` |  |
| `WORDS ...` |  |

## `sakura paint`

Draw a new picture from words, on this computer, into Pictures/Sakura.

| Argument | Meaning |
| --- | --- |
| `WORDS` | what is to be seen, and the style: "a tea house on a green hill, watercolour" |
| `--shape square\|wide\|tall` |  |
| `--size small\|medium\|large` |  |
| `--name NAME` | a short name for the file |
| `--like PICTURE` | an earlier picture, by its name, or last: draws it again with these words, and the rest stays much the same |
| `--number NUMBER` | the number of an earlier picture, to draw nearly the same one with other words (--json shows it) |
| `--portrait PORTRAIT` | draw this trained portrait: sakura portrait list |

## `sakura palette`

One window over all that is kept here and all commands.

| Argument | Meaning |
| --- | --- |
| `[WORDS] ...` |  |

## `sakura paper`

A question to a contract or policy, answered with the passages: sakura paper lease.pdf 'how much notice'.

| Argument | Meaning |
| --- | --- |
| `FILE` |  |
| `QUESTION ...` |  |

## `sakura parts`

Your parts and material: how many, in which drawer, what is used up.

### `sakura parts find`

How many there are and where.

| Argument | Meaning |
| --- | --- |
| `[WORDS] ...` |  |

### `sakura parts add`

Sakura parts add "12 ESP32 boards" "40 10k resistors" --in "blue drawer".

| Argument | Meaning |
| --- | --- |
| `WHAT ...` |  |
| `--in PLACE` | the drawer or box |

### `sakura parts use`

Sakura parts use "3 10k resistors" --for "plant waterer".

| Argument | Meaning |
| --- | --- |
| `WHAT ...` |  |
| `--for BUILD` | the project |

## `sakura permissions`

Show policy/approval rules.

## `sakura phone`

Alerts on your phone through KDE Connect, without a service in between.

| Argument | Meaning |
| --- | --- |
| `[show\|use\|off\|say\|inbox\|take\|order\|tell\|buttons]` |  |
| `[TEXT] ...` | the name of the phone, what to say, or the folder for `inbox`, else off |

## `sakura photos`

Your photos by day, place and person: `sakura photos Pokhara --since 2026-03`; --album NAME makes a page of them.

| Argument | Meaning |
| --- | --- |
| `[PLACE] ...` | a town, or the name of a trip or folder |
| `--since SINCE` | the first day, month or year |
| `--until UNTIL` | the last one |
| `--person PERSON` | who is in them, after `sakura faces look` |
| `--folder FOLDER` | where to look, else Pictures |
| `--album ALBUM` | make an album with this name |

## `sakura portrait`

Teach the picture program your looks from your own photos: check, new, train, try, use, list, forget.

### `sakura portrait check`

Which photos of a folder are good enough; keeps nothing.

| Argument | Meaning |
| --- | --- |
| `FOLDER` |  |

### `sakura portrait new`

Begin one: copies the usable photos, without their data about place and camera.

| Argument | Meaning |
| --- | --- |
| `NAME` | the name you will use in pictures |
| `FOLDER` |  |
| `--looks LOOKS` | in English and constant: hair, beard, glasses, build. No clothes and no place |
| `--kind person\|man\|woman` |  |

### `sakura portrait train`

Learn for a while. The language model rests meanwhile. Do it again to go on.

| Argument | Meaning |
| --- | --- |
| `NAME` |  |
| `--steps STEPS` | 1500 to 3000 in all are usual |
| `--minutes MINUTES` | the longest it may take |

### `sakura portrait try`

Nine pictures: three scenes at three strengths, to choose by eye.

| Argument | Meaning |
| --- | --- |
| `NAME` |  |
| `--version VERSION` | the step count, else the newest |

### `sakura portrait use`

Which version and strength pictures of it take; --off for none.

| Argument | Meaning |
| --- | --- |
| `NAME` |  |
| `--version VERSION` |  |
| `--strength STRENGTH` |  |
| `--off` |  |

### `sakura portrait list`

What there is.

### `sakura portrait forget`

Delete one for good, with its copies of the photos.

| Argument | Meaning |
| --- | --- |
| `NAME` |  |

## `sakura preview`

Dry-run preview of a capability.

| Argument | Meaning |
| --- | --- |
| `CAPABILITY` |  |
| `--args ARGS` |  |
| `--arg ARG` |  |

## `sakura privacy`

Read-only privacy and encryption boundaries: storage modes, egress, secrets, guardrails.

## `sakura prompt`

A few words for the shell prompt: the timer, or an event within the hour.

## `sakura prs`

Open pull requests by what they wait for, in your named repositories or one folder.

| Argument | Meaning |
| --- | --- |
| `[REPO]` |  |

## `sakura quiet`

Keep notifications off the screen for a while: sakura quiet 2h, sakura quiet off.

| Argument | Meaning |
| --- | --- |
| `[HOW_LONG]` | 25m, 2h, or off |

## `sakura receipt`

Amount, day and shop of a receipt or payment screenshot; --yes makes it an expense.

| Argument | Meaning |
| --- | --- |
| `FILE` |  |
| `--amount AMOUNT` |  |
| `--currency CURRENCY` |  |
| `--day DAY` |  |
| `--who WHO` |  |
| `--yes` |  |

## `sakura records`

Bills, habits, medicine, check-ups, warranties, decisions and more, with what is due next.

### `sakura records kinds`

Every kind and its fields.

### `sakura records due`

What is late, due or coming up.

| Argument | Meaning |
| --- | --- |
| `--days DAYS` | look this many days ahead |

### `sakura records list`

Records, of one kind or all.

| Argument | Meaning |
| --- | --- |
| `[KIND]` |  |
| `--find FIND` | words that have to be in it |
| `--area life\|work\|health\|money\|things\|mind\|travel\|people` |  |
| `--closed` | the closed ones too |

### `sakura records show`

One record with its log.

| Argument | Meaning |
| --- | --- |
| `WHAT` | title or number |

### `sakura records add`

Add a record: sakura records add bill Internet amount=1500 currency=NPR --due 2027-01-05.

| Argument | Meaning |
| --- | --- |
| `KIND` |  |
| `TITLE` |  |
| `[name=value] ...` |  |
| `--due DUE` | YYYY-MM-DD, tomorrow, +10d or 'BS 2083-09-16' |
| `--every EVERY` | how often: 1d, 2w, 6m, 1y |

### `sakura records edit`

Change a record; name= empties a field.

| Argument | Meaning |
| --- | --- |
| `WHAT` | title or number |
| `[name=value] ...` |  |
| `--title TITLE` |  |
| `--due DUE` | a new date, from which it counts again |
| `--every EVERY` |  |

### `sakura records close`

Put a record away and keep it.

| Argument | Meaning |
| --- | --- |
| `ID` |  |

### `sakura records reopen`

Take a closed record out again.

| Argument | Meaning |
| --- | --- |
| `ID` |  |

### `sakura records delete`

Delete a record and its log for good.

| Argument | Meaning |
| --- | --- |
| `ID` |  |

### `sakura records unlog`

Take back one entry of a log (its number is in `show`).

| Argument | Meaning |
| --- | --- |
| `ENTRY` |  |

## `sakura reference`

Manuals and programming documentation, kept here and searched without internet.

| Argument | Meaning |
| --- | --- |
| `--credits` | also who wrote each set, and under which licence |

### `sakura reference add`

Download sets by name: python, git, react ...; man: the manual pages; usual: a good start; medicine, travel ...: a whole library.

| Argument | Meaning |
| --- | --- |
| `SET ...` |  |

### `sakura reference remove`

Delete sets.

| Argument | Meaning |
| --- | --- |
| `SET ...` |  |

### `sakura reference update`

Download again what has changed.

### `sakura reference offered`

Which sets there are to add.

| Argument | Meaning |
| --- | --- |
| `[WORD]` |  |

### `sakura reference find`

Search, without a model.

| Argument | Meaning |
| --- | --- |
| `WORDS ...` |  |
| `--in SET` | only in this set |

### `sakura reference read`

Read on from a passage.

| Argument | Meaning |
| --- | --- |
| `ID` |  |

## `sakura remind`

Remind me: sakura remind "call home" at 18:00, in 20m, tomorrow 9:30; without words, what is coming.

| Argument | Meaning |
| --- | --- |
| `[TEXT]` |  |
| `[TIME] ...` | in 20m, at 18:00, tomorrow 9:30, 2027-01-10T08:00 |
| `--every EVERY` | repeat, such as 1d or 2h |
| `--nag TIME` | ask again after this time, up to five times, until you press Done or say --done |
| `--phone` | on the phone too: sakura phone |
| `--done ID` | it is done, stop asking again |
| `--ask ID` | show one with its buttons; for the worker |
| `--read NUMBERS` | read notifications out; for the worker |
| `--drop ID` | cancel one |

## `sakura remote`

Other computers: what Sakura may run there (remote.toml).

### `sakura remote list`

Declared hosts and commands.

### `sakura remote check`

Connect to every declared host, or to one, and show its status.

| Argument | Meaning |
| --- | --- |
| `[HOST]` |  |

### `sakura remote fleet`

Read-only status report for every declared computer, verdict first.

| Argument | Meaning |
| --- | --- |
| `[HOST]` |  |

### `sakura remote pick`

Run a declared command on the computer with the most free GPU memory, or the least load; asks first as always.

| Argument | Meaning |
| --- | --- |
| `command` |  |
| `--args ARGS` |  |
| `--arg ARG` |  |
| `--look` | only show the order |

### `sakura remote template`

Print an example remote.toml.

## `sakura renewals`

Renewals and document-expiry radar from explicit local metadata (never reads documents).

### `sakura renewals add`

Add a renewal/document expiry metadata record.

| Argument | Meaning |
| --- | --- |
| `ITEM` | what it is, e.g. Passport or Home insurance |
| `--kind KIND` | kind: certificate, citizenship, domain, hosting, insurance, lease, licence, license, other, passport, pollution_test, rent, ssl, subscription, vehicle, visa, warranty |
| `--expires EXPIRES` | expiry date YYYY-MM-DD (required) |
| `--lead-days LEAD_DAYS` | alert lead time in days (default by kind) |
| `--reference REFERENCE` | policy number / reference (metadata only) |
| `--file FILE_PATH` | optional document file pointer (never read) |
| `--notes NOTES` |  |

### `sakura renewals list`

List renewal metadata with status and lead-time calculations.

| Argument | Meaning |
| --- | --- |
| `--kind KIND` |  |
| `--status all\|expired\|due\|later` |  |

### `sakura renewals radar`

Show alerts inside renewal lead-time windows.

| Argument | Meaning |
| --- | --- |
| `--within-days WITHIN_DAYS` |  |
| `--kind KIND` |  |

### `sakura renewals show`

Show one renewal record.

| Argument | Meaning |
| --- | --- |
| `ID` |  |

### `sakura renewals edit`

Edit a renewal record (use empty string to clear reference/file/notes).

| Argument | Meaning |
| --- | --- |
| `ID` |  |
| `--item ITEM` |  |
| `--kind KIND` |  |
| `--expires EXPIRES` |  |
| `--lead-days LEAD_DAYS` |  |
| `--reference REFERENCE` |  |
| `--file FILE_PATH` |  |
| `--notes NOTES` |  |

### `sakura renewals delete`

Delete a renewal record.

| Argument | Meaning |
| --- | --- |
| `ID` |  |

## `sakura repos`

Your git repositories: how they stand, their tests, your week, release notes, review, handover, finished branches.

### `sakura repos overview`

How all named repositories stand.

### `sakura repos add`

Name a repository: sakura repos add [FOLDER] [--name NAME].

| Argument | Meaning |
| --- | --- |
| `[FOLDER]` |  |
| `--name NAME` |  |
| `--main MAIN` | its main branch, when it is not main or master |

### `sakura repos week`

Your own commits.

| Argument | Meaning |
| --- | --- |
| `--days DAYS` |  |

### `sakura repos test`

Run its tests on a copy, in a sandbox, and say what fails.

| Argument | Meaning |
| --- | --- |
| `[REPO]` | name or folder, else the one you are in |

### `sakura repos broke`

The commit since which a test fails.

| Argument | Meaning |
| --- | --- |
| `[REPO]` | name or folder, else the one you are in |
| `--test TEST` | a part of the name of the test, else the first that fails |

### `sakura repos release`

What changed since the last tag.

| Argument | Meaning |
| --- | --- |
| `[REPO]` | name or folder, else the one you are in |

### `sakura repos review`

This branch before a review.

| Argument | Meaning |
| --- | --- |
| `[REPO]` | name or folder, else the one you are in |

### `sakura repos handover`

A page for somebody who goes on with it.

| Argument | Meaning |
| --- | --- |
| `[REPO]` | name or folder, else the one you are in |

### `sakura repos tidy`

Delete branches whose commits are all in the main branch, after you said yes.

| Argument | Meaning |
| --- | --- |
| `[REPO]` | name or folder, else the one you are in |

### `sakura repos tag`

Make a release here: version, commit and tag; pushed only with --push. sakura repos tag minor.

| Argument | Meaning |
| --- | --- |
| `VERSION` | 1.2.0, or major, minor, patch |
| `[REPO]` |  |
| `--yes` |  |
| `--push` | also push the branch and the tag to their server |

## `sakura retire`

Files that nobody changed for years, to the trash; shows them first, and undo brings them back.

| Argument | Meaning |
| --- | --- |
| `FOLDER` |  |
| `--years YEARS` |  |
| `--yes` |  |

## `sakura review`

Deterministic local reviews from your Sakura data.

### `sakura review weekly`

Weekly review of goals, commitments, waiting, renewals, captures, watchers and calendar.

| Argument | Meaning |
| --- | --- |
| `--on ON` | review as of date YYYY-MM-DD (default today) |

## `sakura rounds`

Focus in rounds with pauses: sakura rounds start WHAT, then stop to log the time.

| Argument | Meaning |
| --- | --- |
| `[status\|start\|stop]` |  |
| `[WHAT] ...` | what you work on; with stop, a line on how it went |
| `--rounds ROUNDS` |  |
| `--work WORK` |  |
| `--rest REST` |  |
| `--check` | ask in each pause what got done |

## `sakura routines`

Named routines such as morning, full-disk and share.

### `sakura routines list`

Available routines.

### `sakura routines show`

Show one routine and its steps.

| Argument | Meaning |
| --- | --- |
| `NAME` |  |

### `sakura routines run`

Run a routine.

| Argument | Meaning |
| --- | --- |
| `NAME` |  |
| `--arg ARG` | key=value argument (repeatable) |
| `--dry-run` |  |

### `sakura routines template`

Print an example routines.toml.

## `sakura rules`

When something happens, tell me, note a task or look something up.

| Argument | Meaning |
| --- | --- |
| `[list\|check\|log\|template]` | check: what each would do now, without doing it; log: what fired or was held, and why |

## `sakura say`

Read a text aloud, also in Nepali.

| Argument | Meaning |
| --- | --- |
| `TEXT ...` |  |

## `sakura scan`

Keep the text of a photo of a whiteboard, form or paper, so that searches find it.

| Argument | Meaning |
| --- | --- |
| `FILES ...` |  |
| `--name NAME` |  |

## `sakura screen`

Reading the screen with OCR: switch and status.

| Argument | Meaning |
| --- | --- |
| `[status\|on\|off\|ask]` |  |

## `sakura seal`

Keep a note only encrypted: sakura seal TITLE, then type it; without a title: the list.

| Argument | Meaning |
| --- | --- |
| `[TITLE] ...` |  |

## `sakura seen`

Whether an error was solved before: sakura seen 'ModuleNotFoundError: ...'.

| Argument | Meaning |
| --- | --- |
| `ERROR ...` |  |

## `sakura self-health`

PA self-health: timer/worker/model endpoints, overdue/failed jobs and reminder delivery.

| Argument | Meaning |
| --- | --- |
| `--grace-seconds GRACE_SECONDS` |  |
| `--lookback-days LOOKBACK_DAYS` |  |

## `sakura send`

A file to your phone or to a computer of remote.toml: sakura send FILE phone.

| Argument | Meaning |
| --- | --- |
| `WHAT` | a file, or an address for the phone |
| `TO` |  |
| `--yes` | also to a production computer |

## `sakura session`

Persistent named capability-ceiling/budget sessions.

### `sakura session start`

| Argument | Meaning |
| --- | --- |
| `NAME` |  |
| `--allow-capability ALLOW_CAPABILITY` | allowed capability id (repeatable) |
| `--allow-none` | allow no capability at all: Sakura can only talk |
| `--max-model-calls MAX_MODEL_CALLS_PER_ASK` |  |
| `--max-tool-calls MAX_TOOL_CALLS_PER_ASK` |  |
| `--max-mutating-calls MAX_MUTATING_CALLS_PER_ASK` |  |
| `--max-task-calls MAX_TASK_CALLS` |  |
| `--rate-window-seconds RATE_WINDOW_SECONDS` |  |
| `--rate-model-calls MAX_MODEL_CALLS_PER_WINDOW` |  |
| `--rate-tool-calls MAX_TOOL_CALLS_PER_WINDOW` |  |
| `--rate-mutating-calls MAX_MUTATING_CALLS_PER_WINDOW` |  |
| `--no-use` |  |

### `sakura session use`

| Argument | Meaning |
| --- | --- |
| `NAME` |  |

### `sakura session stop`

### `sakura session status`

| Argument | Meaning |
| --- | --- |
| `[NAME]` |  |

### `sakura session list`

### `sakura session reset`

| Argument | Meaning |
| --- | --- |
| `[NAME]` |  |

### `sakura session delete`

| Argument | Meaning |
| --- | --- |
| `NAME` |  |

## `sakura sheet`

A sheet to print or hand over: emergency, doctor, inventory, trip.

| Argument | Meaning |
| --- | --- |
| `emergency\|doctor\|inventory\|trip` | emergency: blood group, allergies, who to call, medicine; doctor: symptoms, medicine and measurements of the last 90 days, with room for questions; inventory: what you own, with serial numbers and prices, for the insurance; trip: events, papers, lists and medicine for the next 30 days |
| `--days DAYS` | how many days it covers |
| `--out OUT` | write it to a file that only you can read |

## `sakura shell`

Bash shell integration (`?` namespace + completion).

### `sakura shell init`

| Argument | Meaning |
| --- | --- |
| `[bash]` |  |

### `sakura shell status`

## `sakura shelve`

Finished downloads into Pictures by month, Videos and Music, after you said yes; ?undo takes it back.

| Argument | Meaning |
| --- | --- |
| `[Downloads\|Desktop\|Pictures]` |  |

## `sakura sick`

Ill today, or until a day: away drafts, quiet, what to move; `off` when you are well.

| Argument | Meaning |
| --- | --- |
| `[UNTIL]` |  |
| `--move` | put tasks that fall due while you are ill on the day after |

## `sakura sites`

When the certificates and domains of your sites end; asks each site that you named.

## `sakura slot`

Free time for a task before a day: sakura slot 45 tax form --by friday; --take 1 puts it into the calendar.

| Argument | Meaning |
| --- | --- |
| `MINUTES` |  |
| `WHAT ...` |  |
| `--by BY` |  |
| `--take NUMBER` |  |

## `sakura spending`

Read-only spending summary from local captured expenses, grouped by currency.

| Argument | Meaning |
| --- | --- |
| `--days DAYS` | look back this many days (default 30) |
| `--on ON` | report window ending on this date YYYY-MM-DD (default today) |
| `--currency CURRENCY` | only this 3-letter currency code (for example NPR) |

## `sakura status`

Local system status (read-only).

## `sakura study`

Learn with cards: alone, what is due; `study make notes.pdf` drafts cards from your notes; `study explain notes.pdf` finds what you leave out; add, decks, plan, import, export.

| Argument | Meaning |
| --- | --- |
| `[WHAT]` | a deck to learn, or make, explain, add, decks, plan, import, export |
| `[REST] ...` | make FILE; explain FILE; add QUESTION ANSWER; plan, or plan DECK DAY; import FILE; export FILE |
| `--deck DECK` | which deck, such as biology |
| `--number NUMBER` | how many cards |
| `--yes` | for make: keep all drafts without asking |

## `sakura take`

Entries of a weight, a run or a habit from a CSV file; shows first, --yes keeps them.

| Argument | Meaning |
| --- | --- |
| `RECORD` |  |
| `FILE` |  |
| `--day DAY` | the column with the day |
| `--value VALUE` | the column with the value |
| `--note NOTE` | the column with the note |
| `--yes` |  |

## `sakura talk`

Talk with Sakura: she listens until you say goodbye; --once for one question, as for a shortcut.

| Argument | Meaning |
| --- | --- |
| `--once` | one question and its answer |
| `--try` | read six sentences aloud and see what she hears: nothing is carried out or kept |
| `--aloud` | answer with a voice this time |
| `--silent` | answer in writing this time |

## `sakura tasks`

Durable multi-step typed capability tasks.

### `sakura tasks create`

| Argument | Meaning |
| --- | --- |
| `--plan PLAN` | task plan JSON file (or '-' for stdin) (required) |

### `sakura tasks list`

| Argument | Meaning |
| --- | --- |
| `--state STATE` |  |
| `--limit LIMIT` |  |

### `sakura tasks show`

| Argument | Meaning |
| --- | --- |
| `ID` |  |

### `sakura tasks run`

| Argument | Meaning |
| --- | --- |
| `ID` |  |
| `--max-steps MAX_STEPS` |  |

### `sakura tasks resume`

| Argument | Meaning |
| --- | --- |
| `ID` |  |
| `--max-steps MAX_STEPS` |  |

### `sakura tasks pause`

| Argument | Meaning |
| --- | --- |
| `ID` |  |

### `sakura tasks cancel`

| Argument | Meaning |
| --- | --- |
| `ID` |  |

### `sakura tasks delete`

| Argument | Meaning |
| --- | --- |
| `ID` |  |

### `sakura tasks retry`

| Argument | Meaning |
| --- | --- |
| `ID` |  |
| `--step STEP` | step id or 1-based index (default: first incomplete step) |
| `--max-steps MAX_STEPS` |  |

## `sakura taxdates`

The next usual tax dates of Nepal.

| Argument | Meaning |
| --- | --- |
| `--days DAYS` |  |
| `--keep` | put them into what is due, as bills |

## `sakura template`

Start a checklist from a ready one: trip, packing, trek, visa, paperwork, tax, moving, release, event, client, sitter.

| Argument | Meaning |
| --- | --- |
| `[NAME]` |  |
| `[TITLE]` |  |

## `sakura todo`

Tasks: what to do now, a plan for the day, done, not today.

### `sakura todo add`

Add a task: sakura todo add 'Call the bank' --context phone --minutes 10 --due tomorrow.

| Argument | Meaning |
| --- | --- |
| `TITLE` |  |
| `--due DUE` | a date, tomorrow or +3d |
| `--minutes MINUTES` | how long it may take: 15, 1h |
| `--context CONTEXT` | computer, phone, errands, home |
| `--project PROJECT` | which project |
| `--waiting WAITING` | who or what it waits for; a mail from them brings it back |
| `--only ONLY` | a network or computer: hidden until you are there |

### `sakura todo next`

What can be done now.

| Argument | Meaning |
| --- | --- |
| `--minutes MINUTES` | the time at hand |
| `--context CONTEXT` |  |

### `sakura todo plan`

Put the tasks into the free time of a day.

| Argument | Meaning |
| --- | --- |
| `[today\|tomorrow]` |  |

### `sakura todo done`

Finish a task.

| Argument | Meaning |
| --- | --- |
| `TASK` | title or number |

### `sakura todo later`

Not today: sakura todo later TASK [+3d|2027-01-05|someday].

| Argument | Meaning |
| --- | --- |
| `TASK` | title or number |
| `[UNTIL]` |  |

### `sakura todo all`

Every open task, also those that wait or are put off.

## `sakura top`

The one to three tasks that matter tomorrow: sakura top 4 9 12.

| Argument | Meaning |
| --- | --- |
| `[TASKS] ...` |  |
| `--today` | for today instead |

## `sakura tray`

An icon with what is next, a note and quiet: on, off.

| Argument | Meaning |
| --- | --- |
| `[show\|on\|off\|run]` | show prints what the icon would say; run is for its service |

## `sakura trial`

Let your rules only say what they would do for some days, and rate it.

| Argument | Meaning |
| --- | --- |
| `[show\|on\|off\|good\|bad]` |  |
| `[NUMBERS] ...` | with on: for how many days, else 7; with good and bad: which |

## `sakura trip`

All about the next trip, or a named one; `all` lists where you have been.

| Argument | Meaning |
| --- | --- |
| `[TRIP]` |  |
| `--sheet FILE` | write a page to print or to give to somebody |

## `sakura trust`

Read-only trust-level view: observe/confirm/owner-only capabilities and usage history.

## `sakura try`

Run a command; when it fails, say why and what to try: sakura try make test.

| Argument | Meaning |
| --- | --- |
| `[COMMAND] ...` |  |

## `sakura tuning`

Which reminders you act on, and which to drop or move.

## `sakura undo`

Take back the last undoable change Sakura made.

| Argument | Meaning |
| --- | --- |
| `--dry-run` |  |

## `sakura unseal`

Read a sealed note; age asks for the passphrase of your key.

| Argument | Meaning |
| --- | --- |
| `NUMBER` |  |
| `--identity IDENTITY` | another age key file |

## `sakura up`

Whether everything is up after a start, in one line.

## `sakura voice`

Explicit local voice/phone transcripts with deterministic action suggestions.

### `sakura voice add`

Save one transcript typed on the command line.

| Argument | Meaning |
| --- | --- |
| `TEXT ...` | transcript text |
| `--title TITLE` |  |
| `--source SOURCE` |  |
| `--recorded-at RECORDED_AT` | recorded time ISO-8601, YYYY-MM-DD, today or yesterday |
| `--language LANGUAGE` |  |
| `--duration DURATION` | recording duration in seconds |
| `--origin ORIGIN` | optional origin label (file basename by default for import) |

### `sakura voice import`

Import a UTF-8 transcript file (.txt/.md/.srt/.vtt) or - for stdin.

| Argument | Meaning |
| --- | --- |
| `PATH` | transcript file path, or - to read stdin |
| `--title TITLE` |  |
| `--source SOURCE` |  |
| `--recorded-at RECORDED_AT` | recorded time ISO-8601, YYYY-MM-DD, today or yesterday |
| `--language LANGUAGE` |  |
| `--duration DURATION` | recording duration in seconds |
| `--origin ORIGIN` | optional origin label (file basename by default for import) |

### `sakura voice transcribe`

Transcribe an audio file locally via the configured loopback speech role, then save the transcript.

| Argument | Meaning |
| --- | --- |
| `PATH` | audio file (wav/mp3/m4a/ogg/flac/webm/...) |
| `--title TITLE` |  |
| `--source SOURCE` |  |
| `--recorded-at RECORDED_AT` | recorded time ISO-8601, YYYY-MM-DD, today or yesterday |
| `--language LANGUAGE` |  |
| `--duration DURATION` | recording duration in seconds |
| `--origin ORIGIN` | optional origin label (file basename by default for import) |

### `sakura voice record`

Record a short voice memo from the local microphone (explicit confirmation; WAV).

| Argument | Meaning |
| --- | --- |
| `--seconds SECONDS` | recording duration in seconds (1-300) (required) |
| `--out OUT` | save the WAV recording to this explicit path (0600, must not exist) |
| `--transcribe` | transcribe locally and store a voice memo |
| `--yes` | confirm the microphone recording without asking |
| `--title TITLE` |  |
| `--source SOURCE` |  |
| `--recorded-at RECORDED_AT` | recorded time ISO-8601, YYYY-MM-DD, today or yesterday |
| `--language LANGUAGE` |  |
| `--duration DURATION` | recording duration in seconds |
| `--origin ORIGIN` | optional origin label (file basename by default for import) |

### `sakura voice list`

List voice/phone memos newest first.

| Argument | Meaning |
| --- | --- |
| `--source SOURCE` |  |
| `--limit LIMIT` |  |

### `sakura voice show`

Show one memo with its full transcript and action suggestions.

| Argument | Meaning |
| --- | --- |
| `ID` |  |

### `sakura voice edit`

Edit a memo title, transcript or metadata.

| Argument | Meaning |
| --- | --- |
| `ID` |  |
| `--title TITLE` |  |
| `--transcript TRANSCRIPT` | replacement transcript text |
| `--file FILE` | replacement transcript from a UTF-8 file |
| `--source SOURCE` |  |
| `--recorded-at RECORDED_AT` | ISO-8601 timestamp, YYYY-MM-DD, today or yesterday |
| `--language LANGUAGE` | language label, or none to clear |
| `--duration DURATION` | duration seconds, or none to clear |
| `--origin ORIGIN` | origin label, or none to clear |

### `sakura voice extract`

Show deterministic action suggestions for one memo (read-only).

| Argument | Meaning |
| --- | --- |
| `ID` |  |

### `sakura voice accept`

Explicitly accept one suggestion into commitments or captures/jobs/calendar.

| Argument | Meaning |
| --- | --- |
| `ID` |  |
| `INDEX` |  |

### `sakura voice delete`

Delete a memo (secure vacuum).

| Argument | Meaning |
| --- | --- |
| `ID` |  |

### `sakura voice recent`

Recent voice memos via the verified voice.memos capability.

| Argument | Meaning |
| --- | --- |
| `--days DAYS` | look back this many local days (default 7) |
| `--on ON` | report window ending on this date YYYY-MM-DD (default today) |
| `--source SOURCE` | only memos from this source label |
| `--limit LIMIT` | maximum entries to return (default 20) |

### `sakura voice actions`

Action suggestions from recent memos via verified voice.actions.

| Argument | Meaning |
| --- | --- |
| `--days DAYS` | look back this many local days (default 7) |
| `--on ON` | report window ending on this date YYYY-MM-DD (default today) |
| `--source SOURCE` | only memos from this source label |
| `--limit LIMIT` | maximum entries to return (default 20) |

## `sakura waiting`

Reply-debt tracker: questions you sent that are still unanswered.

### `sakura waiting add`

Remember a question/request you sent and are waiting on.

| Argument | Meaning |
| --- | --- |
| `--person PERSON` | who you asked (required) |
| `--question QUESTION` | what you asked (required) |
| `--sent SENT` | date sent as YYYY-MM-DD, today or yesterday (required) |
| `--expected-by EXPECTED_BY` | optional expected reply date YYYY-MM-DD |
| `--channel CHANNEL` | email, message, call, ... |
| `--note NOTE` |  |

### `sakura waiting list`

List waiting items.

| Argument | Meaning |
| --- | --- |
| `--state waiting\|answered\|closed\|all` |  |
| `--person PERSON` |  |
| `--older-than-days OLDER_THAN_DAYS` |  |

### `sakura waiting show`

Show one waiting item.

| Argument | Meaning |
| --- | --- |
| `ID` |  |

### `sakura waiting answer`

Mark a waiting item as answered.

| Argument | Meaning |
| --- | --- |
| `ID` |  |

### `sakura waiting close`

Close a waiting item without an answer.

| Argument | Meaning |
| --- | --- |
| `ID` |  |

### `sakura waiting delete`

Delete a waiting item.

| Argument | Meaning |
| --- | --- |
| `ID` |  |

### `sakura waiting nudge`

Create a nudge draft in the draft outbox for one waiting item.

| Argument | Meaning |
| --- | --- |
| `ID` |  |
| `--to TO` | override recipient email (default: first email of matching contact) |

## `sakura watch`

Look at a page every day: a price, an index, a release; says when it changed.

### `sakura watch add`

Sakura watch add NEPSE ADDRESS --find 'NEPSE Index' --below 2500.

| Argument | Meaning |
| --- | --- |
| `NAME` |  |
| `ADDRESS` |  |
| `--find FIND` | look only at passages with these words |
| `--number` | take the first number after those words |
| `--above ABOVE` | tell only when the number rises above this |
| `--below BELOW` | tell only when the number falls below this |
| `--hours HOURS` | how often: every so many hours, else 24 |

### `sakura watch list`

All pages and what they said last.

### `sakura watch now`

Look at one now.

| Argument | Meaning |
| --- | --- |
| `NAME` |  |

### `sakura watch again`

Look again at one that stopped.

| Argument | Meaning |
| --- | --- |
| `NAME` |  |

### `sakura watch drop`

Stop for good.

| Argument | Meaning |
| --- | --- |
| `NAME` |  |

## `sakura watchers`

Explicit local folder watchers: metadata-only scans and a new/changed/missing file inbox.

### `sakura watchers add`

Watch an explicit local folder (metadata only; no file contents read).

| Argument | Meaning |
| --- | --- |
| `NAME` | short unique watcher name, e.g. Downloads |
| `PATH` | existing folder to watch (sensitive folders and home/root are refused) |
| `--pattern PATTERN` | glob to match file name or rel_path (repeatable; default *) |
| `--recursive` | include subfolders (hidden folders and symlinks always skipped) |
| `--notes NOTES` |  |

### `sakura watchers list`

List explicitly watched folders with pending and file counts.

### `sakura watchers show`

Show one watched folder and its pending events.

| Argument | Meaning |
| --- | --- |
| `REF` | watcher name or id |

### `sakura watchers edit`

Edit path, patterns, recursion or notes (changing path resets the baseline snapshot).

| Argument | Meaning |
| --- | --- |
| `REF` | watcher name or id |
| `--path PATH` |  |
| `--pattern PATTERN` | replace patterns with these globs (repeatable) |
| `--recursive` |  |
| `--no-recursive` |  |
| `--notes NOTES` |  |

### `sakura watchers pause`

Pause scanning this watcher.

| Argument | Meaning |
| --- | --- |
| `REF` | watcher name or id |

### `sakura watchers resume`

Resume scanning this watcher.

| Argument | Meaning |
| --- | --- |
| `REF` | watcher name or id |

### `sakura watchers delete`

Delete a watcher and its snapshot/events.

| Argument | Meaning |
| --- | --- |
| `REF` | watcher name or id |

### `sakura watchers scan`

Scan declared folders (metadata only) and record new/changed/missing events.

| Argument | Meaning |
| --- | --- |
| `[REF]` | watcher name or id (default: all enabled watchers) |

### `sakura watchers inbox`

Show pending watched-folder events (read-only, verified capability).

| Argument | Meaning |
| --- | --- |
| `--folder FOLDER` | watcher name or id |
| `--limit LIMIT` |  |

### `sakura watchers ack`

Mark watcher event(s) as acknowledged.

| Argument | Meaning |
| --- | --- |
| `IDS ...` |  |

### `sakura watchers dismiss`

Dismiss watcher event(s).

| Argument | Meaning |
| --- | --- |
| `IDS ...` |  |

## `sakura web`

Whether Sakura may look things up on the web, and what it looked up.

| Argument | Meaning |
| --- | --- |
| `[off\|ask\|on]` | switch to this |

## `sakura wellbeing`

Explicit local wellbeing check-ins (mood, energy, sleep, stress, note) and trend summaries.

### `sakura wellbeing add`

Save one daily check-in (one per local date).

| Argument | Meaning |
| --- | --- |
| `--date DATE` | check-in date YYYY-MM-DD, today or yesterday (default today) |
| `--mood MOOD` | mood 1-5 (required) (required) |
| `--energy ENERGY` | energy 1-5 |
| `--sleep SLEEP_HOURS` | sleep hours 0-24 |
| `--stress STRESS` | stress 1-5 |
| `--note NOTE` |  |

### `sakura wellbeing list`

List check-ins newest first.

| Argument | Meaning |
| --- | --- |
| `--days DAYS` | last N days ending today |
| `--from FROM_DATE` | first date YYYY-MM-DD, today or yesterday |
| `--to TO_DATE` | last date YYYY-MM-DD, today or yesterday |
| `--limit LIMIT` |  |

### `sakura wellbeing show`

Show one check-in by date or id.

| Argument | Meaning |
| --- | --- |
| `REF` | date YYYY-MM-DD or check-in id |

### `sakura wellbeing edit`

Edit a check-in; use --energy/--sleep/--stress none to clear optional values.

| Argument | Meaning |
| --- | --- |
| `REF` | date YYYY-MM-DD or check-in id |
| `--mood MOOD` |  |
| `--energy ENERGY` |  |
| `--sleep SLEEP_HOURS` |  |
| `--stress STRESS` |  |
| `--note NOTE` |  |

### `sakura wellbeing delete`

Delete a check-in (secure vacuum).

| Argument | Meaning |
| --- | --- |
| `REF` | date YYYY-MM-DD or check-in id |

### `sakura wellbeing trend`

Trend summary with previous-window deltas (verified read-only capability).

| Argument | Meaning |
| --- | --- |
| `--days DAYS` | window length in days (default 14) |
| `--on ON` | report window ending on this date YYYY-MM-DD (default today) |

## `sakura whatif`

What one more event, or a day off, would do: sakura whatif 2027-01-08 10:00 2h, sakura whatif tomorrow off.

| Argument | Meaning |
| --- | --- |
| `DAY` |  |
| `TIME` | such as 10:00, or off |
| `[HOW_LONG]` |  |

## `sakura year`

A tax year in sums: 2082/83, 2026.

| Argument | Meaning |
| --- | --- |
| `[YEAR]` |  |
