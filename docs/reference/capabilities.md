# Capabilities

<!-- Made by scripts/build_docs.py from the program. Do not edit. -->

The 296 things Sakura can do out of the box, for you and for a local model. Commands that you declare for this or other computers, routines of
your own and tools of MCP servers come on top.

```bash
sakura capabilities sound                 # what fits a word
sakura capabilities sound.set_volume      # everything about one
sakura preview sound.set_volume --args '{"percent": 40}'
sakura do sound.set_volume --args '{"percent": 40}'
```

**Risk.** `read` only looks. `modify` changes something. `privileged` needs special rights, `external` reaches beyond this computer, `destructive` and
`irreversible` cannot be taken back. **Asks**: `always` means also when you run it yourself; `model` means when a model wants it; `no` means never. What
is `external` can be allowed beforehand in a few cases: see [Privacy and safety](../privacy-and-safety.md#approving).

An argument with `*` is needed.

[backup](#backup) · [battery](#battery) · [brief](#brief) · [calc](#calc) · [calendar](#calendar) · [camera](#camera) · [captures](#captures) · [chance](#chance) · [code](#code) · [commitments](#commitments) · [contacts](#contacts) · [disk](#disk) · [docs](#docs) · [drafts](#drafts) · [files](#files) · [focus](#focus) · [git](#git) · [goals](#goals) · [history](#history) · [keys](#keys) · [ledger](#ledger) · [log](#log) · [lookup](#lookup) · [mail](#mail) · [media](#media) · [memory](#memory) · [money](#money) · [nepal](#nepal) · [network](#network) · [numbers](#numbers) · [pa](#pa) · [packages](#packages) · [pdf](#pdf) · [persona](#persona) · [pictures](#pictures) · [plan](#plan) · [player](#player) · [ports](#ports) · [power](#power) · [privacy](#privacy) · [programs](#programs) · [project](#project) · [radio](#radio) · [records](#records) · [reference](#reference) · [reminder](#reminder) · [renewals](#renewals) · [repos](#repos) · [review](#review) · [routine](#routine) · [screen](#screen) · [service](#service) · [shell](#shell) · [sound](#sound) · [spending](#spending) · [system](#system) · [temperature](#temperature) · [tidy](#tidy) · [time](#time) · [todo](#todo) · [tools](#tools) · [trash](#trash) · [trust](#trust) · [undo](#undo) · [voice](#voice) · [waiting](#waiting) · [watchers](#watchers) · [wellbeing](#wellbeing) · [windows](#windows)

## backup

| Capability | What it does | Arguments | Risk | Asks |
| --- | --- | --- | --- | --- |
| `backup.check` | Find the last backup and check read-only whether it can be opened (JSON checksum, zip, tar, sqlite). | `path` | read | no |

## battery

| Capability | What it does | Arguments | Risk | Asks |
| --- | --- | --- | --- | --- |
| `battery.status` | Show how full the battery is, whether it is charging and how long it lasts |  | read | no |

## brief

| Capability | What it does | Arguments | Risk | Asks |
| --- | --- | --- | --- | --- |
| `brief.ahead` | The coming days one by one: appointments, reminders, bills and tasks that are due, holidays, days that are too full. The place to look for anything coming up. | `days`, `from_day` | read | no |
| `brief.daily` | Build a deterministic daily brief from local calendar, reminders, commitments, goals, waiting replies, renewals, mail, captures, watchers, wellbeing and pending approvals. | `on`, `days` | read | no |
| `brief.dash` | One small screen: the rest of today, tasks, what is due, approvals. |  | read | no |
| `brief.deadlines` | Every deadline in one dated list: records, promises, goals, renewals, answers, and days read in mail, notes and documents. | `days` | read | no |
| `brief.missed` | What came in and fell due while the user was away. | `since` | read | no |

## calc

| Capability | What it does | Arguments | Risk | Asks |
| --- | --- | --- | --- | --- |
| `calc.run` | Calculate with Python; last expression returned. Use for arithmetic, dates and statistics, not computer facts. | `code`\* | read | no |

## calendar

| Capability | What it does | Arguments | Risk | Asks |
| --- | --- | --- | --- | --- |
| `calendar.add_event` | Add a local ICS calendar event (no invitations, preview and undo). | `summary`\*, `start`\*, `end`, `description`, `location`, `timezone`, `repeats` | modify | model |
| `calendar.available` | Find free slots in the local calendar inside working hours, respecting events and a buffer. One slot for each free stretch; free_until says how long it goes on. | `duration_minutes`, `period`, `from_date`, `to_date`, `timezone`, `work_start`, `work_end`, `buffer_minutes`, `max_results`, `include_weekends` | read | no |
| `calendar.cancel` | Take an event out of the calendar, and its own reminders with it. | `what`\*, `all` | modify | model |
| `calendar.check` | What is wrong or old in the calendar file: doubles, events that cannot be read, series that ended. |  | read | no |
| `calendar.delete_event` | Delete a local ICS calendar event by UID (preview and undo). | `uid`\* | modify | model |
| `calendar.edit_event` | Edit a local ICS calendar event by UID (preview and undo). | `uid`\*, `summary`, `start`, `end`, `description`, `location`, `timezone` | modify | model |
| `calendar.import` | Import events from a calendar file (.ics): an invitation, a timetable, or a calendar that Google or Outlook exported. | `path` | modify | model |
| `calendar.leave` | When to leave for the next events, by the known way to their place. |  | read | no |
| `calendar.list` | The events in the calendar with their titles and times: a day, this week, or between two days. | `from_day`, `to_day` | read | no |
| `calendar.load` | Overlapping events, long runs without a pause and days without lunch, for seven days. | `week` | read | no |
| `calendar.move` | Change an event in the calendar: another day, time, length, place or title. What is not said stays as it is. Its own reminders move with it. | `what`\*, `day`, `time`, `minutes`, `place`, `title`, `all` | modify | model |
| `calendar.next` | The next event, with what is known about the people in it. |  | read | no |
| `calendar.slot` | The first free times for a task before a day, within working hours. Writes nothing. | `minutes`\*, `by` | read | no |
| `calendar.together` | Times that suit you and people in other time zones. | `people`\*, `minutes`, `days` | read | no |

## camera

| Capability | What it does | Arguments | Risk | Asks |
| --- | --- | --- | --- | --- |
| `camera.photo` | Take one photo with the webcam and keep it on this computer |  | modify | model |

## captures

| Capability | What it does | Arguments | Risk | Asks |
| --- | --- | --- | --- | --- |
| `captures.inbox` | List untriaged quick-capture items and what destination they suggest. | `limit` | read | no |

## chance

| Capability | What it does | Arguments | Risk | Asks |
| --- | --- | --- | --- | --- |
| `chance.coin` | Toss a coin. |  | read | no |
| `chance.number` | Draw random numbers, or roll dice. | `low`, `high`, `count` | read | no |

## code

| Capability | What it does | Arguments | Risk | Asks |
| --- | --- | --- | --- | --- |
| `code.try` | Run a short program to test an idea, check a calculation or work through a file: python, bash or node. No network, nothing is kept, and only the file in `path` is there, read-only as /data/NAME. Print what you want to see. | `language`, `code`\*, `path` | read | no |

## commitments

| Capability | What it does | Arguments | Risk | Asks |
| --- | --- | --- | --- | --- |
| `commitments.list` | List open local commitments and promised tasks with their deadlines. | `within_days` | read | no |

## contacts

| Capability | What it does | Arguments | Risk | Asks |
| --- | --- | --- | --- | --- |
| `contacts.birthdays` | Whose birthday is near. | `days` | read | no |
| `contacts.card` | Show the local contact card for a person: contact details, last spoke, timezone, language and things to remember. | `name`\* | read | no |
| `contacts.due` | List local contacts whose reach-out cadence is due or coming due soon. | `within_days` | read | no |
| `contacts.edit` | Set a phone number, mail address, birthday, job or note for a person, or that the user spoke with them. A relative needs no name: who="Mother". A name that is new begins a contact; otherwise the old number stays behind the new one. | `who`\*, `field`\*, `value`\*, `replace` | modify | model |
| `contacts.find` | Search the owner's local contacts by name, email, phone, organisation or private details. | `query`\*, `limit` | read | no |
| `contacts.import` | Import people from a contacts file (vCard, .vcf), as a phone or Google exports them. | `path` | modify | model |
| `contacts.remove` | Delete a person from the owner's contacts for good, with number, mail address and notes. | `who`\* | irreversible, modify | always |

## disk

| Capability | What it does | Arguments | Risk | Asks |
| --- | --- | --- | --- | --- |
| `disk.space` | Show what fills a disk or folder: largest directories and files, read-only. | `path` | read | no |

## docs

| Capability | What it does | Arguments | Risk | Asks |
| --- | --- | --- | --- | --- |
| `docs.compare` | Compare two documents (text/PDF/DOCX/EPUB) or two spreadsheets (CSV/TSV/XLSX) read-only. | `left`\*, `right`\*, `max_changes` | read | no |
| `docs.search` | Search the explicit opt-in local document index with citations. | `query`\*, `limit`, `root`, `embeddings` | read | no |

## drafts

| Capability | What it does | Arguments | Risk | Asks |
| --- | --- | --- | --- | --- |
| `drafts.change` | Change the text, subject or address of a draft that waits: "make it more friendly", "add that I am sorry". Never write a second one for that. | `id`, `body`, `subject`, `to` | modify | model |
| `drafts.check` | Run the pre-send guard on one local draft: attachments, links, placeholders, recipients and dates. | `id`\* | read | no |
| `drafts.delete` | Delete a draft that waits in the outbox, for good. | `id`\* | irreversible, modify | always |
| `drafts.open` | Open a draft in the owner's mail program, where the owner reads it and presses Send. Sakura itself sends no mail. | `id` | modify | model |
| `drafts.queue` | List drafts waiting in the local outbox for review and approval. |  | read | no |
| `drafts.write` | Write a mail to somebody as a draft for the owner's outbox. It is not sent. A landlord or a boss needs no name and no address: to="Landlord". The text has only what the owner told. | `to`\*, `subject`\*, `body`\* | modify | model |

## files

| Capability | What it does | Arguments | Risk | Asks |
| --- | --- | --- | --- | --- |
| `files.chart` | A chart of one column of a CSV file, drawn as text, with its highest, lowest and average value and when they were. | `path`\*, `column`, `kind` | read | no |
| `files.checksum` | Show the SHA-256 checksum and size of a file | `path`\* | read | no |
| `files.copy` | Copy a file or folder of the owner into another folder, or beside itself under another name. Nothing is overwritten. | `path`\*, `folder`, `name` | modify | model |
| `files.duplicates` | Files that are there more than once, by their content, and the room that they take. | `path` | read | no |
| `files.edit` | Change one passage of a text file that is there: a port in a compose file, a line of a script, a word in notes. Nothing else in it is touched. Read it with files.read before. | `path`\*, `old`\*, `new`\* | modify | model |
| `files.filament` | A 3D print: how much filament it takes in grams and metres, and its cost. For G-code also how long it prints, the temperatures and the retraction, as the slicer wrote them; an STL or 3MF is estimated before slicing. | `path`\*, `material`, `infill`, `copies`, `price` | read | no |
| `files.folder` | Make a new, empty folder. To put a file into a new folder, files.move alone does both. | `path`\* | modify | model |
| `files.kind` | Show what kind of file this is (its MIME type and size) | `path`\* | read | no |
| `files.move` | Move a file or folder of the owner into another folder. The folder is made when it is not there. Nothing is overwritten. | `path`\*, `folder`\* | modify | model |
| `files.open` | Open a document, picture, film or folder of the owner in the program that is meant for it. To answer a question about it, read it in place of opening it. | `path`\* | modify | model |
| `files.pack` | Make a zip file from files or folders. | `path`\*, `more` | modify | model |
| `files.print` | Print a PDF, a text or a picture of the owner on the usual printer. | `path`\*, `copies` | modify | model |
| `files.read` | Read what a document says, to answer about it or sum it up: text, PDF, Word, EPUB, spreadsheet. A long one comes in parts. For one question about a long one give `find`: only the passages with these words come. It also counts the words. | `path`\*, `part`, `find` | read | no |
| `files.recent` | The newest files in the owner's Downloads, Desktop, Documents or Pictures folder: "the pdf I downloaded yesterday". Names and times only. | `folder`, `ending`, `words`, `days` | read | no |
| `files.rename` | Give a file or folder another name in the same folder. Nothing is overwritten. | `path`\*, `name`\* | modify | model |
| `files.rename_all` | Give many files in one folder new names by a pattern, with one yes for all: photos by their day, scans with a number. Nothing is overwritten. | `folder`\*, `name`\*, `only`, `since`, `until` | modify | always |
| `files.search` | Search files on this computer by extension, size, name and depth, and folders by name. | `root`, `extensions`, `min_size`, `name_contains`, `max_depth`, `limit` | read | no |
| `files.size` | How big a file or a folder is. | `path`\* | read | no |
| `files.stop_printing` | Take back what waits for the printer and is not on paper yet. |  | modify | model |
| `files.to_pdf` | Make a PDF from a Word document, a spreadsheet, slides, a text or a picture. It lands beside the file. | `path`\* | modify | model |
| `files.unpack` | Unpack a zip or tar file into a new folder beside it. | `path` | modify | model |
| `files.write` | Write a new text file for the owner: a list, a letter or notes that they want as a file. An existing file is never changed, except one that you wrote (again). | `path`\*, `text`\*, `again` | modify | model |

## focus

| Capability | What it does | Arguments | Risk | Asks |
| --- | --- | --- | --- | --- |
| `focus.loud` | End do not disturb: messages pop up again. |  | modify | model |
| `focus.quiet` | Do not disturb: no message pops up for a while. | `minutes` | modify | model |
| `focus.spent` | How long you worked on what, and whether your estimates hold. | `days` | read | no |
| `focus.start` | Start the clock for a focus session or for work on something. With minutes it ends by itself, and Sakura keeps quiet until then. | `what`, `minutes` | modify | model |
| `focus.stop` | End the running focus session or work, and note the minutes. | `drop`, `worked` | modify | model |

## git

| Capability | What it does | Arguments | Risk | Asks |
| --- | --- | --- | --- | --- |
| `git.status` | Read git working tree status for a directory on this computer. | `path` | read | no |

## goals

| Capability | What it does | Arguments | Risk | Asks |
| --- | --- | --- | --- | --- |
| `goals.add` | Begin a goal of the owner: "I want to read 12 books this year". | `title`\*, `until`, `horizon` | modify | model |
| `goals.evidence` | What was done lately for each goal, from finished tasks and time worked. | `days` | read | no |
| `goals.list` | Show local goals with progress, target dates and due states. | `status`, `area`, `horizon`, `within_days` | read | no |

## history

| Capability | What it does | Arguments | Risk | Asks |
| --- | --- | --- | --- | --- |
| `history.about` | All that is kept about a person, project or topic, what is still open first. | `name`\* | read | no |
| `history.again` | What the owner learned, decided or noted before on a subject. | `about`\* | read | no |
| `history.day` | What the user did and what happened on one day or in one week, from everything kept here and their git commits. | `day` | read | no |
| `history.how` | Look here first for how the owner did or set up something before: the steps from lessons, notes, finished tasks, documents and jobs. | `what`\* | read | no |
| `history.pages` | Search web pages that the user kept to read later. | `words`\* | read | no |
| `history.review` | A month or year in review: finished, decided, learned, spent, worked, mood, against the time before. | `period` | read | no |
| `history.search` | Search everything kept here at once: notes, mail, events, promises, records, documents. | `words`\* | read | no |
| `history.trip` | One trip: dates, events, tickets, packing, papers that end too early, reminders, birthdays on the way, debts, spending. | `trip` | read | no |
| `history.trips` | Where the user has been: trips and stays abroad with their dates. |  | read | no |
| `history.watched` | What the pages that the owner has watched said last. Looks at no site. |  | read | no |
| `history.years` | What happened around this day in the years before. |  | read | no |

## keys

| Capability | What it does | Arguments | Risk | Asks |
| --- | --- | --- | --- | --- |
| `keys.press` | Scroll, change the tab or the page in the window in front. | `which`\*, `times` | modify | model |
| `keys.write` | Write a text into the window in front, without pressing Enter. | `text`\* | modify | model |

## ledger

| Capability | What it does | Arguments | Risk | Asks |
| --- | --- | --- | --- | --- |
| `ledger.actions` | Show what Sakura did from the action ledger (audit, approvals, undo, jobs). | `on`, `days`, `since`, `until`, `capability`, `actor`, `status`, `limit`, `approvals_only` | read | no |

## log

| Capability | What it does | Arguments | Risk | Asks |
| --- | --- | --- | --- | --- |
| `log.check` | Say what an app's log says: summarize errors and warnings from a log file or systemd unit. | `target`\* | read | no |

## lookup

| Capability | What it does | Arguments | Risk | Asks |
| --- | --- | --- | --- | --- |
| `lookup.find` | Where or what something is: a thing, task or bill of the owner by its name, a file, a note or a line in a document. | `query`\* | read | no |

## mail

| Capability | What it does | Arguments | Risk | Asks |
| --- | --- | --- | --- | --- |
| `mail.brief` | A mail thread in brief: decided, not answered, dates, last word. | `thread`\* | read | no |
| `mail.newest` | The newest message in the inbox, with its text. |  | read | no |
| `mail.papers` | Receipts, bills, tickets and invitations that came by mail. | `days` | read | no |
| `mail.promises` | Promises in mail that are not in the list of commitments yet. | `days` | read | no |
| `mail.read` | One message of the inbox with its whole text, by who wrote it or what it is about. Finds read ones too. | `who`, `about` | read | no |
| `mail.triage` | Show the local mail triage queue: unread messages grouped as needs-you, waiting, FYI or junk with a one-line reason. | `limit` | read | no |
| `mail.trouble` | Mail that was not delivered, and warnings about a full mailbox. | `days` | read | no |
| `mail.unread` | How many messages are unread, and who the newest is from. |  | read | no |

## media

| Capability | What it does | Arguments | Risk | Asks |
| --- | --- | --- | --- | --- |
| `media.album` | Make an album of the user's own photos: a page to look at or give away, with smaller copies that do not say where they were taken. The originals stay. | `title`\*, `place`, `since`, `until`, `person`, `folder` | modify | model |
| `media.convert` | Convert audio, video or image files with ffmpeg. | `input`\*, `format`\*, `output`, `force` | modify | model |
| `media.cut` | Cut a part out of a film or a recording, as a new file beside it: "without the first 10 seconds", "from 1:20 to 2:05". The original stays. | `path`\*, `start`, `end` | modify | model |
| `media.person` | The photos in which a person is seen, by a name that the owner gave to a face. It knows faces only, not what else is in a photo. | `person`\* | read | no |
| `media.photos` | The user's own photos by day, place and person: "the photos from Pokhara in March", "when was I at the lake". It knows when and where they were taken, not what is in them. | `place`, `since`, `until`, `person`, `folder` | read | no |
| `media.shelve` | Move finished downloads into the owner's libraries: photos into Pictures by month, films and series with subtitles into Videos, songs into Music. | `source` | modify | always |
| `media.smaller` | Smaller copies of the user's own photos, to mail or upload them, in a new folder. They do not say where they were taken. The originals stay. | `title`\*, `pixels`, `place`, `since`, `until`, `person`, `folder` | modify | model |
| `media.suggest` | Name media files here and print a conversion command, running nothing. | `format` | read | no |

## memory

| Capability | What it does | Arguments | Risk | Asks |
| --- | --- | --- | --- | --- |
| `memory.change` | Change the text of one of the owner's saved notes. | `what`\*, `text`\* | modify | model |
| `memory.forget` | Delete one of the owner's saved notes, for "forget my ...". | `what`\* | irreversible, modify | always |
| `memory.save` | Suggest a note; saved only after the user approves it. | `content`\* | modify | always |
| `memory.saved` | Read out what the owner had saved, the newest first. |  | read | no |
| `memory.search` | Search explicit local user/project memory with SQLite FTS5. | `query`\*, `scope`, `limit` | read | no |

## money

| Capability | What it does | Arguments | Risk | Asks |
| --- | --- | --- | --- | --- |
| `money.afford` | Whether a purchase fits: its price against what the user has and all that is due in the next 30 days. Do not work that out yourself. | `amount`\*, `currency`, `have` | read | no |
| `money.budget` | This month's budgets against what was spent. |  | read | no |
| `money.correct` | Correct an expense that is noted already: "sorry, that was 400". Never note it a second time with money.spent. | `what`\*, `amount`, `note`, `currency`, `day` | modify | model |
| `money.dearer` | Subscriptions that cost more than the time before. |  | read | no |
| `money.forget` | Take out an expense that was noted by mistake. | `what`\* | modify | model |
| `money.import` | Import a bank or card statement (CSV): what was spent becomes expenses. For "import my bank statement". | `path`, `currency`, `leave_out` | modify | model |
| `money.invoices` | Invoices that are not paid yet, and how late they are. |  | read | no |
| `money.month` | A month in money: spending next to the month before, what costs more, subscriptions by the year. | `month` | read | no |
| `money.outlook` | Bills, subscriptions and debts of the next weeks, with sums. | `days` | read | no |
| `money.rates` | Exchange rates of Nepal Rastra Bank, and amounts in another currency. | `amount`, `source`, `target` | read | no |
| `money.spent` | Write down money that was spent: "I spent 350 rupees on a taxi". To correct one that is noted, money.correct. | `amount`\*, `what`\*, `currency`, `day` | modify | model |
| `money.unusual` | Charges that came twice or are much larger than usual. | `days` | read | no |
| `money.year` | A tax year in sums: spending by budget, paid invoices, receipts in mail. | `year` | read | no |

## nepal

| Capability | What it does | Arguments | Risk | Asks |
| --- | --- | --- | --- | --- |
| `nepal.abroad` | The weather for seven days in a city outside Nepal. The owner approves each city, because its name goes to a weather service. | `city`\* | external | always |
| `nepal.air` | The air outside in Kathmandu: fine dust, whether a mask helps, and whether sports outside are fine. |  | read | no |
| `nepal.amount` | An amount in lakh and crore, in thousands, in words and in Nepali numerals. | `amount`\* | read | no |
| `nepal.calendar` | Show upcoming Nepal festivals with lead-up windows from a local calendar. | `within_days`, `query`, `today_only` | read | no |
| `nepal.date` | Convert between Gregorian (AD) and Bikram Sambat (BS) dates and format both scripts. | `date`, `bs_date` | read | no |
| `nepal.feed` | Switch a feed on or off: weather, air, rates or news. Only when the owner asks for that, or says yes to it. | `name`\*, `on`\* | modify | model |
| `nepal.news` | The newest headlines from Nepal. |  | read | no |
| `nepal.tax` | The next usual dates for VAT, TDS, tax instalments and the income tax return in Nepal. |  | read | no |
| `nepal.towns` | The weather in a town of Nepal other than Kathmandu, for seven days, such as before a trip. | `town`\* | read | no |
| `nepal.weather` | The weather in Kathmandu for the coming days. |  | read | no |
| `nepal.world_news` | The newest headlines from the world. |  | read | no |

## network

| Capability | What it does | Arguments | Risk | Asks |
| --- | --- | --- | --- | --- |
| `network.reach` | Whether another computer or device in the user's own network answers, by its name or address: a home server, a printer, a Raspberry Pi. Also whether one port is open on it. Never guess an address: that of the router comes from network.trouble. | `host`\*, `port` | read | no |
| `network.status` | Show whether this computer is online, its network connections and its addresses |  | read | no |
| `network.trouble` | Where a network problem is: connection, router, names or provider. |  | read | no |

## numbers

| Capability | What it does | Arguments | Risk | Asks |
| --- | --- | --- | --- | --- |
| `numbers.arithmetic` | Add, subtract, multiply or divide numbers. | `left`\*, `right`\*, `operation`\* | read | no |
| `numbers.days` | Count days between dates or until a date. | `start`, `end`\* | read | no |
| `numbers.letters` | Count letters in text or a chosen letter in it. | `text`\*, `letter` | read | no |
| `numbers.percent` | Work out a percentage of a number. | `percent`\*, `value`\* | read | no |
| `numbers.sum` | Add two numbers together. | `a`\*, `b`\* | read | no |
| `numbers.units` | Convert common units of length, mass, time, volume, data or temperature. | `amount`\*, `from`\*, `to`\* | read | no |
| `numbers.words` | Count words in a phrase. | `text`\* | read | no |

## pa

| Capability | What it does | Arguments | Risk | Asks |
| --- | --- | --- | --- | --- |
| `pa.health` | Check the assistant's own health: jobs timer/worker, model/embedding endpoints, overdue/failed jobs and reminder delivery. | `grace_seconds`, `lookback_days` | read | no |

## packages

| Capability | What it does | Arguments | Risk | Asks |
| --- | --- | --- | --- | --- |
| `packages.info` | Show whether a Debian package is installed and which version it has | `name`\* | read | no |
| `packages.owner` | Show which Debian package owns a file | `path`\* | read | no |
| `packages.updates` | Waiting updates, security ones among them, and whether a restart is needed. |  | read | no |

## pdf

| Capability | What it does | Arguments | Risk | Asks |
| --- | --- | --- | --- | --- |
| `pdf.merge` | Merge two or more PDF files into a new PDF with pdfunite; preview, approval, verification and undo | `inputs`\*, `output`\* | modify | always |
| `pdf.split` | Split a PDF into one PDF per page with pdfseparate; preview, approval, verification and undo | `input`\*, `output` | modify | always |

## persona

| Capability | What it does | Arguments | Risk | Asks |
| --- | --- | --- | --- | --- |
| `persona.list` | List installed local personas/skills and what each is for. |  | read | no |
| `persona.show` | Show the instructions of one installed local persona/skill (read-only). | `name`\* | read | no |

## pictures

| Capability | What it does | Arguments | Risk | Asks |
| --- | --- | --- | --- | --- |
| `pictures.make` | Draw a new picture from words, on this computer: a painting, a drawing, an illustration, a logo, a photo of a thing or a place. It takes half a minute to two minutes and lands in Pictures/Sakura. It cannot change a picture that is there, and it does not know what the user or their friends look like, except for a portrait that the user trained. Never draw another real person, living or dead, famous or not, and nothing sexual: say so and offer something else. | `words`\*, `shape`, `size`, `name`, `like`, `portrait`, `number` | modify | model |

## plan

| Capability | What it does | Arguments | Risk | Asks |
| --- | --- | --- | --- | --- |
| `plan.run` | Run several steps in order and stop at the first one that fails. Use this when the user asks for one thing and then another and any of them changes something: they approve the whole plan once. | `steps`\* | read | no |

## player

| Capability | What it does | Arguments | Risk | Asks |
| --- | --- | --- | --- | --- |
| `player.control` | Play, pause or skip the music or video | `action`\* | modify | model |
| `player.now` | Show what music or video is playing |  | read | no |
| `player.play` | Play songs from the owner's music folder: a title, a singer, an album, or any. | `what`, `minutes` | modify | model |
| `player.playlist` | Write a playlist into the owner's music folder, that every music player can open. It copies and moves no song. | `name`\*, `songs`\* | modify | model |
| `player.songs` | Which songs are in the owner's music folder, by title, singer or album, with who they are by and how long they last. It reads what is written inside the files. | `what` | read | no |

## ports

| Capability | What it does | Arguments | Risk | Asks |
| --- | --- | --- | --- | --- |
| `ports.listening` | List the TCP ports that are listening on this computer. |  | read | no |
| `ports.port` | Show which process is listening on a TCP port on this computer. | `port`\* | read | no |

## power

| Capability | What it does | Arguments | Risk | Asks |
| --- | --- | --- | --- | --- |
| `power.off` | Shut this computer down or restart it, a minute from now or later. | `how`, `minutes` | modify | model |
| `power.profile` | Show which power profile this computer is using |  | read | no |
| `power.set_profile` | Switch this computer between performance, balanced and power-saver | `profile`\* | modify | model |
| `power.sleep` | Put this computer to sleep. |  | modify | model |
| `power.stay` | Cancel a shutdown or restart that is planned. |  | modify | model |

## privacy

| Capability | What it does | Arguments | Risk | Asks |
| --- | --- | --- | --- | --- |
| `privacy.map` | How much Sakura keeps about the owner, by sort, and in which file. |  | read | no |
| `privacy.status` | Show local privacy and encryption boundaries: storage modes, sensitive data, egress, secrets and encrypted exports. |  | read | no |

## programs

| Capability | What it does | Arguments | Risk | Asks |
| --- | --- | --- | --- | --- |
| `programs.container` | What is wrong with one Docker container here: how it is, why it stopped, what its log complains about. | `name`\* | read | no |
| `programs.container_restart` | Restart one Docker container on this computer, or start it when it is stopped. | `name`\* | modify | always |
| `programs.installed` | Show whether a program is installed and where it is. | `program`\* | read | no |
| `programs.open` | Open a program with a window, such as Firefox or the calculator. | `program`\* | modify | model |
| `programs.running` | Show which running programs use the most processor time or memory right now | `sort` | read | no |
| `programs.servers` | Programs you started from a folder that still listen on a port. |  | read | no |
| `programs.site` | Open a well-known website in the owner's browser, such as YouTube, or a search on it. What the page says does not come back. Only on the owner's own words, never for a model. | `site`\*, `search` | modify | model |
| `programs.timers` | Timers and containers on this computer, with the last and next run. |  | read | no |

## project

| Capability | What it does | Arguments | Risk | Asks |
| --- | --- | --- | --- | --- |
| `project.overview` | Summarize what is going on in a project folder: git branch, latest commits, uncommitted changes, recent files. | `path` | read | no |

## radio

| Capability | What it does | Arguments | Risk | Asks |
| --- | --- | --- | --- | --- |
| `radio.device` | Connect or disconnect a Bluetooth device that is already paired, by its name | `device`\*, `connect`\* | modify | model |
| `radio.status` | Show whether Wi-Fi and Bluetooth are on, and which Bluetooth devices are connected |  | read | no |
| `radio.switch` | Turn Wi-Fi or Bluetooth on or off | `kind`\*, `on`\* | modify | model |

## records

| Capability | What it does | Arguments | Risk | Asks |
| --- | --- | --- | --- | --- |
| `records.add` | Add a bill, habit, medicine or other dated record. A wrong field is answered with the right ones. | `kind`\*, `title`\*, `fields`, `due`, `every`, `note` | modify | model |
| `records.close` | End a record without its being done: a task that is deleted or dropped, a cancelled subscription, a habit that is given up, something sold. What was done or paid is records.log. | `what`\* | modify | model |
| `records.cook` | Which of the user's own recipes to cook: with what is in the kitchen, in the time there is, else what was not cooked for longest. | `have`, `minutes` | read | no |
| `records.due` | What is late, due or coming up: bills, habits, medicine, warranties, promises, renewals. | `days` | read | no |
| `records.edit` | Change a record: move a task or bill to another day, a new title, amount or place. | `what`\*, `due`, `title`, `fields` | modify | model |
| `records.last` | When something was last done, and when it is next: dentist, haircut, a bill, a backup. | `what`\* | read | no |
| `records.list` | List records of one kind, or those with certain words in them. | `kind`, `words` | read | no |
| `records.log` | Log that something was done, paid, taken or measured: "I paid the internet bill", "I weigh 71 kg". | `what`\*, `value`, `on`, `note`, `kind` | modify | model |
| `records.needs` | Which parts of a project (a record of the kind build) are in the user's drawers and which are missing. Give `needs` for a list the user just named. | `build`, `needs` | read | no |
| `records.recipe` | One of the user's own recipes with its amounts worked out for a number of people, and what named guests cannot eat. Look here first when the user asks how they make a dish or whether somebody can eat it. Never work out the amounts yourself. A new recipe: `records.add`, kind recipe. | `name`\*, `people`, `guests` | read | no |
| `records.stock` | The user's own parts and material in the workshop (resistors, boards, screws, solder, filament): how many there are, in which drawer, and which have to be bought again. | `words` | read | no |
| `records.stock_in` | Write down parts or material that the user has or bought: "I have 12 ESP32 boards and 40 10k resistors in the blue drawer". All of them in one call. | `what`\*, `place`, `low` | modify | model |
| `records.stock_out` | Write down parts that the user used up, and for which project: "I used 3 of the 10k resistors for the plant waterer". The number goes down. | `what`\*, `build` | modify | model |
| `records.unlog` | Take back what was logged last for a medicine, bill, habit or other record: "I didn't take it after all", "I have not paid that". | `what`\* | irreversible, modify | always |

## reference

| Capability | What it does | Arguments | Risk | Asks |
| --- | --- | --- | --- | --- |
| `reference.read` | Read on in the documentation, from a passage that reference.search found. | `id`\* | read | no |
| `reference.search` | Look in what is kept on this computer to look things up: manuals of commands, programming documentation, and the encyclopedia, medicine, travel or repair guides if the user has them. Works without internet. | `query`\*, `set`, `limit` | read | no |

## reminder

| Capability | What it does | Arguments | Risk | Asks |
| --- | --- | --- | --- | --- |
| `reminder.cancel` | Cancel a reminder that is set, or skip one time of it. | `all`, `only`, `what`\* | modify | model |
| `reminder.list` | Which reminders and alarms are set, what is planned with time.later, and when each comes. |  | read | no |
| `reminder.move` | Move a reminder that is set to another time or other days: "not on Friday" is every mon,tue,wed,thu. | `only`, `what`\*, `when`, `every`, `between` | modify | model |
| `reminder.set` | Remind the owner of something at a time: a message pops up then. Also every day, week, month or year, such as a medicine at eight. For "remind me to ...", not the calendar. | `message`\*, `when`\*, `every`, `between`, `until`, `alarm`, `no_holidays` | modify | model |

## renewals

| Capability | What it does | Arguments | Risk | Asks |
| --- | --- | --- | --- | --- |
| `renewals.add` | Record that a document or subscription expires on a date, so Sakura warns before it lapses: a passport, visa, licence, insurance, domain or warranty. | `item`\*, `expires_on`\*, `kind`, `lead_days` | modify | always |
| `renewals.radar` | Show renewals and document expiries inside their lead-time alert window. | `within_days`, `kind` | read | no |
| `renewals.sweep` | Papers in a folder whose file name says when they end. | `folder` | read | no |

## repos

| Capability | What it does | Arguments | Risk | Asks |
| --- | --- | --- | --- | --- |
| `repos.branch` | Make a new branch in a git repository and go to it, or go to one that is there. | `repo`, `name`\* | modify | model |
| `repos.broke` | Find the commit since which a test fails: runs the tests at older commits, in a sandbox, like git bisect. Needs no approval and touches no file. | `repo`, `test` | read | no |
| `repos.commit` | Commit changes in a git repository of the owner, for "commit the fix". All that changed, or only `files`. It is not pushed. | `repo`, `message`\*, `files` | modify | always |
| `repos.deploys` | What was changed on other computers and when. | `days` | read | no |
| `repos.fixes` | Whether an error was solved before, and how. | `error`\* | read | no |
| `repos.follow` | Keep an eye on one of the user's git repositories from now on: "keep an eye on my repository ~/code/atlas". Then its commits, branches and tests are found by its name, in the brief and the standup too. | `repo`\*, `name` | modify | model |
| `repos.handover` | A page for somebody who goes on with a repository. | `repo` | read | no |
| `repos.look` | The changes that are not committed yet, or each line that has some words, such as TODO. For this no shell command is needed. | `repo`, `words` | read | no |
| `repos.overview` | How all named git repositories stand: branch, changes, to push, old branches, TODO. |  | read | no |
| `repos.release` | What a release contains: the commits since the last tag, sorted, and files that need care. | `repo` | read | no |
| `repos.review` | This branch before a review: size, files without tests, leftovers. | `repo` | read | no |
| `repos.test` | Run the tests of a git repository and say which fail and why. On a copy, in a sandbox without a network; needs no approval. For this always better than a shell command. | `repo` | read | no |
| `repos.tidy` | Delete local git branches whose commits are all in the main branch. | `repo` | destructive, modify | always |
| `repos.uncommit` | Take back the last commit of a git repository; its changes stay in the files, ready to be committed again. For "undo my last commit". Not for one that was pushed. | `repo` | modify | always |
| `repos.week` | Your own commits of the last days, in the repositories you named and those in your code folders. | `days` | read | no |
| `repos.who` | Who changed a line of the code last, when and with which commit, and when the words first came in. | `repo`, `words`\* | read | no |

## review

| Capability | What it does | Arguments | Risk | Asks |
| --- | --- | --- | --- | --- |
| `review.answered` | Keep how a quiz on the user's own cards went, so that each card comes back at the right time. Call it ONCE, at the end of the quiz or when the user stops, with all cards that were asked. | `knew`, `missed` | modify | model |
| `review.cards` | The user's cards for learning: how many are due in which deck, and the next ones with their answers. To quiz the user, ask one at a time, never show the answer first, and wait for theirs. At the end call `review.answered` once with the `card` numbers. To make a card, `records.add`: kind fact, the question as title, fields {"answer": ..., "deck": ...}; several cards go into one plan. | `deck` | read | no |
| `review.memory` | Remembered notes that are double, end soon or lost their project. |  | read | no |
| `review.plan` | The user's study plan up to an exam: what to learn today, the topics that are left with their days, how many are done. For a new exam use `records.add`: kind exam, due the date, fields {"steps": [its topics], "minutes": a day}; ask for the topics or propose some. A topic is ticked off with `records.log`. | `exam` | read | no |
| `review.reminders` | Which reminders get done, put off or closed, and which to drop. |  | read | no |
| `review.weekly` | Build a weekly review of local goals, commitments, waiting replies, renewals, captures, watchers and calendar. | `on` | read | no |

## routine

| Capability | What it does | Arguments | Risk | Asks |
| --- | --- | --- | --- | --- |
| `routine.full-disk` | Routine full-disk: Find what fills the disk: computer check-up and the largest folders/files under a path | `path` | read | no |
| `routine.morning` | Routine morning: Morning brief: check this computer, whether the last backup is readable, and this project |  | read | no |
| `routine.share` | Routine share: Prepare a folder to share: overview and size, then sort files into kind folders (asks approval) | `path` | read | no |

## screen

| Capability | What it does | Arguments | Risk | Asks |
| --- | --- | --- | --- | --- |
| `screen.brightness` | Show how bright each screen is |  | read | no |
| `screen.copied` | Read the text that the owner copied. Asked for each time. |  | read | always |
| `screen.copy` | Copy a text to the clipboard, so that the owner can paste it. | `text`\* | modify | model |
| `screen.lock` | Lock the screen |  | modify | model |
| `screen.set_brightness` | Set the built-in screen brightness | `percent`\* | modify | model |
| `screen.set_size` | Show the text and everything else on the screen bigger or smaller | `size`\* | modify | model |
| `screen.set_theme` | Switch the desktop to dark or light colours: dark mode, night mode | `look`\* | modify | model |
| `screen.shot` | Take a screenshot and keep it as a picture on this computer | `what` | modify | model |

## service

| Capability | What it does | Arguments | Risk | Asks |
| --- | --- | --- | --- | --- |
| `service.restart` | Restart a systemd service on this computer and verify it is active. | `service`\*, `scope` | modify, privileged | always |
| `service.status` | Read the state of a systemd service on this computer. | `service`\*, `scope` | read | no |

## shell

| Capability | What it does | Arguments | Risk | Asks |
| --- | --- | --- | --- | --- |
| `shell.run` | Run a free-form shell command on this computer when no typed tool can do the job. The exact command and folder are shown for your approval every time; it cannot be put in a plan, task or job. | `command`\*, `cwd`, `timeout_s` | modify | always |

## sound

| Capability | What it does | Arguments | Risk | Asks |
| --- | --- | --- | --- | --- |
| `sound.mute` | Mute the sound, or turn it on again | `muted`\* | modify | model |
| `sound.output` | Choose what the sound comes out of: speakers, headphones, a screen | `name`\* | modify | model |
| `sound.set_volume` | Set how loud this computer plays | `percent`\* | modify | model |
| `sound.step` | Turn the sound a little louder or quieter | `direction`\* | modify | model |
| `sound.volume` | Show how loud this computer plays and whether it is muted |  | read | no |
| `sound.why` | Why nothing is heard from this computer: muted, too quiet, another output, or nothing plays |  | read | no |

## spending

| Capability | What it does | Arguments | Risk | Asks |
| --- | --- | --- | --- | --- |
| `spending.summary` | Summarize local expenses by currency for a local-date window with previous-period comparison, today's total, largest expense and recent entries. | `days`, `on`, `currency` | read | no |

## system

| Capability | What it does | Arguments | Risk | Asks |
| --- | --- | --- | --- | --- |
| `system.backups` | How old each named backup is, and when one was last read back. |  | read | no |
| `system.board` | What is wrong with this computer, what changed since yesterday, and when a disk is full. |  | read | no |
| `system.checkup` | Check this computer's disk, memory, temperature, failed services and recent log errors; verdict first. |  | read | no |
| `system.heat` | How warm the processor is now, and how warm this computer got day by day. |  | read | no |
| `system.keys` | Age and end of the SSH and GPG keys here, never their content. |  | read | no |
| `system.status` | Collect this computer's status: CPU, memory, disk and optional GPU facts. | `include_gpu` | read | no |
| `system.support` | Until when this Ubuntu gets updates. |  | read | no |

## temperature

| Capability | What it does | Arguments | Risk | Asks |
| --- | --- | --- | --- | --- |
| `temperature.now` | Show how hot the processor, graphics, disks and other sensors are, and the fan speed |  | read | no |

## tidy

| Capability | What it does | Arguments | Risk | Asks |
| --- | --- | --- | --- | --- |
| `tidy.clean` | Clean old or matching files from a folder by moving them to the trash; preview, approval, verification and undo | `path`\*, `older_than_days`, `extensions`, `max_files` | modify | always |
| `tidy.clear` | Free disk space: empty the trash, or delete one cache that its program builds again. What there is to clear says tidy.leftovers. | `what`\* | destructive, irreversible, modify | always |
| `tidy.convert` | Convert many media files in one folder to a format with ffmpeg; preview, approval, verification and undo | `root`, `format`\* | modify | always |
| `tidy.duplicates` | Move the extra copies of files that are there more than once to the trash. One of each stays. | `path` | modify | model |
| `tidy.leftovers` | What takes room on this computer and can go: caches, trash, logs. |  | read | no |
| `tidy.old` | Files that nobody changed for years, by folder. Moves nothing. | `folder`, `years` | read | no |
| `tidy.sort` | Sort files in a folder into subfolders by kind, extension or month; preview, approval, verification and undo | `path`\*, `by` | modify | always |

## time

| Capability | What it does | Arguments | Risk | Asks |
| --- | --- | --- | --- | --- |
| `time.convert` | Convert a clock time or date-time from one time zone to another (default: this computer's zone). | `when`\*, `from_zone`\*, `to_zone` | read | no |
| `time.each_day` | What is looked up and shown by itself every day, as time.every has set it up, and when. |  | read | no |
| `time.every` | Look something up and show it by itself every day or on some days: "every morning at eight tell me the weather and my appointments". Not for a sentence to be reminded of. | `wants`\*, `at`\*, `days`\* | modify | model |
| `time.later` | Do one of these later and not now: "lock the screen in five minutes", "stop the music in half an hour". | `what`\*, `when`\* | modify | model |
| `time.not_every` | Stop something that is shown by itself every day, which time.every has set up. | `what` | modify | model |
| `time.not_later` | Drop what time.later has planned. | `what` | modify | model |
| `time.now` | Tell the current date and time here or in another time zone. | `timezone` | read | no |
| `time.stopwatch` | A stopwatch: start it, read it, or stop it and hear how long it ran. | `do`\* | modify | model |

## todo

| Capability | What it does | Arguments | Risk | Asks |
| --- | --- | --- | --- | --- |
| `todo.board` | What is on a shared list, such as Shopping. | `name`\* | read | no |
| `todo.board_add` | Put things on a shared list, such as Shopping. For things to buy, not a task. All that a dish or a trip needs in one call. | `what`\*, `more`, `name`\* | modify | model |
| `todo.board_done` | Tick something off a shared list, such as Shopping, once it is bought or taken care of, or take it off because it is not wanted. | `what`\*, `name` | modify | model |
| `todo.next` | Tasks that can be done now, by the time at hand and the place. | `minutes`, `context` | read | no |
| `todo.plan` | Put due tasks into the free time of today or tomorrow, and say whether they fit. | `day` | read | no |
| `todo.stale` | Tasks, habits, lists and goals without a sign of life, to keep or drop. |  | read | no |
| `todo.top` | The one to three tasks chosen for today or tomorrow. |  | read | no |

## tools

| Capability | What it does | Arguments | Risk | Asks |
| --- | --- | --- | --- | --- |
| `tools.find` | Find a further tool by subject, to run it with cap_use | `about`\* | read | no |

## trash

| Capability | What it does | Arguments | Risk | Asks |
| --- | --- | --- | --- | --- |
| `trash.put` | Move a file or folder to the trash | `path`\* | modify | model |

## trust

| Capability | What it does | Arguments | Risk | Asks |
| --- | --- | --- | --- | --- |
| `trust.levels` | Show capability trust levels and usage, approval, undo and job history from local records. |  | read | no |
| `trust.why` | Why Sakura did something: who asked, which rule, whether it was checked. | `action` | read | no |

## undo

| Capability | What it does | Arguments | Risk | Asks |
| --- | --- | --- | --- | --- |
| `undo.last` | Undo the last change Sakura made: a reminder, expense, contact, note, list or event goes back to how it was, and files go back to where they were. |  | modify | model |

## voice

| Capability | What it does | Arguments | Risk | Asks |
| --- | --- | --- | --- | --- |
| `voice.actions` | Show deterministic action suggestions (tasks with deadlines and explicit capture lines) from recent local voice/phone transcripts. | `days`, `on`, `source`, `limit` | read | no |
| `voice.keep` | Keep what the owner just dictated as a voice memo: its words, not the sound. | `text`\*, `seconds` | modify | model |
| `voice.memos` | Show recent explicit local voice/phone memo transcripts and their action suggestion counts. | `days`, `on`, `source`, `limit` | read | no |
| `voice.set` | Change how Sakura herself speaks: speed (slow, normal, fast), voice (bella, nicole, sarah, sky, emma, isabella), or reminders read out loud (on, off). | `setting`\*, `value`\* | modify | model |

## waiting

| Capability | What it does | Arguments | Risk | Asks |
| --- | --- | --- | --- | --- |
| `waiting.add` | Keep in mind that the owner waits for an answer: "I am waiting for an answer from the landlord about the heating". Nobody is written to. | `who`\*, `what`\*, `until` | modify | model |
| `waiting.answered` | Take something off the list of open answers, because it came. | `what`\* | modify | model |
| `waiting.list` | List questions or requests sent to people that are still waiting for a reply. | `person`, `older_than_days` | read | no |

## watchers

| Capability | What it does | Arguments | Risk | Asks |
| --- | --- | --- | --- | --- |
| `watchers.inbox` | Show pending new, changed or missing files in explicitly watched local folders. | `folder`, `limit`, `folders_only` | read | no |

## wellbeing

| Capability | What it does | Arguments | Risk | Asks |
| --- | --- | --- | --- | --- |
| `wellbeing.add` | Write down how the owner feels today and how long they slept: "I slept six hours", "I feel tired". Once a day; more is added to it. | `mood`, `sleep_hours`, `energy`, `stress`, `note` | modify | model |
| `wellbeing.trends` | Show self-reported wellbeing check-in trends (mood, energy, sleep, stress) from local records. | `days`, `on` | read | no |

## windows

| Capability | What it does | Arguments | Risk | Asks |
| --- | --- | --- | --- | --- |
| `windows.arrange` | Show, minimize, maximize or restore a window | `action`\*, `program` | modify | model |
| `windows.close` | Close a window. Its program asks first when something is not saved, as far as it does so | `program` | modify | model |
| `windows.list` | Show which windows are open |  | read | no |
