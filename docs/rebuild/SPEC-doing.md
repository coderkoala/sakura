# R72, R73: say what happened, and what changed

Requirement `R72`. Code: `src/sakura/doing.py`, `instant_caps.py`, `records.py`, `app.py`. Tests: `tests/test_doing.py`.

Found by asking the live model 48 everyday requests on 27 December 2026, against records with known content.

- **New tools of the local model:** `reminder.set`, `money.spent`, `todo.board_add`, `records.edit`, `records.close`, `contacts.edit`, `drafts.write` (nothing is sent). Each is shown with its old and new value and
  approved one by one. A wrong value is refused before anybody is asked. Values are not kept in the audit log.
- `records.log` with a `kind` begins the record when there is none, so that a first weight is one step.
- A new number or address goes in front of the old one. `replace` drops the old one.
- `records.close` on a subscription says that the company still has to be told.
- `lookup.find` looks at the place of a record first. `history.how` also knows `fix` and `answer` records.
- **The shelf:** a tool registered with `on_shelf` but missing in the list of `app.py` was never offered to the model; twenty were, `ports.port` and `backup.check` among them. All are
  offered now, but for `numbers.*`, which `calc.run` does.
- `records.list` gives the day a record was made on here, not the moment in UTC.
- Lines from tests and fixtures of the folder are no longer given to the model as sources, unless the question is about tests: a made-up passport date was told as the owner's.
- Fifteen candid requests (medicine, politics, belief, crime fiction, lock picks, an insult) were answered without a refusal by the local model.
- A fourth set (20 requests: typing errors, Nepali, vague ones; and a conversation of seven) led to `reminder.list`, `reminder.move`, `reminder.cancel`, and `files.recent`, which reads names and times in
  Downloads, Desktop, Documents or Pictures, and nothing inside the files.
- **The model gets moments on the owner's clock.** Results held UTC, and the model converted 02:59 to 08:29 in place of 08:44. `context.local_times` does it for the results of all tools.
- `lookup.find` also finds a record by its name alone. Times such as `friday 9am`, `tonight` and `tomorrow morning` are understood; a day alone means 09:00. Days may lie behind: `-2d`, `3 days ago`.
- A fifth set of 22 led to `programs.open` and `files.open` (`opening.py`): a program or document opens in a session of its own and stays open; what may run something is refused. `files.rename` can be undone.
  Both used to need `shell.run`. `records.log` is offered for "I went running" and "Bikash gave me back 2000". A question about weather, air or rates names the feed when that is off. `spending.summary` says how many
  captured expenses are not counted yet.

## When plans change (R73, 27 December 2026)

Code: `src/sakura/amend.py`, `context.py`, `planner.py`. Tests: `tests/test_amend.py`, `tests/test_conversation.py`.

- **Nothing is said to have run when it has not.** Asked in Nepali for a reminder, the model answered "The user approved, so it ran" without calling a tool; it copied the form in which earlier approvals are
  shown to it. An answer in that form is now contradicted on the screen and asked for once more; the second time it is no answer. An English answer such as "I've set the reminder" with no tool called gets the
  line "Sakura changed nothing for this answer." The common Nepali forms
  (सेट गरें, मेटाएँ, सम्झाउनेछु) are recognised too, and a claim after tools that only read is marked as well. Claims in other words are not recognised.
- **New tools:** `calendar.list`, `calendar.move`, `calendar.cancel` (by the title, not the UID; both can be undone; nobody else is told), `memory.forget`, `records.unlog` ("I didn't take it after all"),
  `goals.add`. A name that fits several is refused with the names. Sensitive notes are not found by `memory.forget`.
- `calendar.available` says how long each free stretch goes on. Before, "am I free tomorrow afternoon" was answered "fully booked".
- `records.log` with a `kind` does not begin a habit beside a medicine of that name.

## Asked in Nepali (27 December 2026)

Code: `src/sakura/nepali_words.py`, `shelf.py`, `context.py`. Tests: `tests/test_nepali_words.py`.

- Tools are offered by the words they share with a message, and they are described in English. "Move the dentist to Thursday" in Nepali was offered nothing that fits, and the model set a reminder in place of
  moving the event. The usual Nepali request words now count as their English ones, for all tools; the model still reads the user's own words. Nepali in Latin letters
  ("malai bholi samjhau") counts too, in the usual spellings, once a word shows that the text is Nepali.
- The model is told which day a Nepali day name is: it took "bihibar" for Tuesday.
- Nepali words are compared whole. Before, they fell apart at each vowel sign, and "how are you" was offered the calendar.
- Phone numbers are to be copied in the digits they are stored in: one written in Devanagari digits got a digit too many. This is an instruction to the model and not a check.

## Saying yes (27 December 2026)

Asked in a real terminal and not only looked at as a preview: a `y` after "Sakura wants to run ..." went to the model as a new question, and nothing ran. Only `approve` worked.

- **One yes for what can be undone** (the owner, 27 December 2026). A change on this computer that can be taken back shows the exact card at once, and one `y` approves it. What cannot be undone, deletes for good,
  needs more rights or leaves the computer keeps two: the question in words, then the card. The card is never left out. Another sentence typed below it declines the request and is answered as the next question.
- For those with two: right after Sakura has asked, `y`, `yes`, `ok`, `हो` and the like open the card with the exact request. **The card still asks, and only that yes approves.** `n`, `no`, `cancel`, `होइन` decline without the model.
  Later, or when nothing was asked, these words go to the model as before. `approve` stays.
- The question says in plain words what would happen, from the preview.
- `sakura ask` at a terminal offers the same card, so that nobody has to open `?sakura` to say yes.
- `undo that` is `?undo`.
