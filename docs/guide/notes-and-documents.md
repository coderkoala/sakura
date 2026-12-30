# Notes and documents

## Notes

```bash
sakura memory add --scope user "The spare key is with Asha"
sakura memory add --scope project --project ~/code/atlas "Deploys only on Tuesdays"
sakura memory search key
sakura memory list
sakura memory delete 3
```

In a conversation, `remember TEXT` and `forget ID` do the same, and `remember this` keeps the last answer.

- A **user** note counts everywhere. A **project** note counts only in that folder.
- `--sensitive` hides a note from lists, from search and from the model. `sakura memory show ID --reveal` shows it.
- `--expires-in 30d` lets it run out. It is then ignored, and deleted for good with `sakura data prune --apply`.
- A model can suggest a note. It is saved only after your yes.

Passwords do not belong in notes: see [Secrets](../privacy-and-safety.md#secrets). A note that nobody but you may ever read can be
[sealed](../privacy-and-safety.md#sealed-notes).

## Capture now, sort later

```bash
sakura capture "todo: call Priya by Friday"
sakura capture "remind: stretch @ 2030-01-01 09:00"
sakura capture "event: Team meeting @ 2030-01-02 10:00-11:00"
sakura capture "expense: 450 NPR lunch"
sakura capture "a thought without a label"
sakura capture inbox
sakura capture accept 1                       # do what is suggested
sakura capture route 2 reminder --at "tomorrow 09:00"     # or decide yourself
sakura capture drop 3
```

Nothing happens with a capture before you accept it. `sakura hotkey --capture --instructions` says how to open a small window
for it with a key.

## Search your documents

Sakura looks only into folders that you name.

```bash
sakura docs add ~/notes
sakura docs search "deployment checklist"     # with file and line
sakura docs refresh                           # after files changed
sakura docs list
sakura docs remove ~/notes                    # forgets the folder and all it read there
sakura docs verify
```

- **What is read:** text, Markdown, source code, configuration and data files up to 2 MB. PDF needs `pdftotext`; DOCX, ODT and EPUB need `pandoc`. Spreadsheets (XLSX, ODS) need nothing. At most 2000 files in
  a folder.
- **What is left out:** hidden files, links, build folders such as `node_modules`, and whatever looks like a secret (`.env`, `*.pem`, `*.key`, `credentials*`). `sakura docs add` and
  `sakura docs refresh` say how many files were skipped, and why.
- **Results come from the index**, so a file that changed since then shows its old text until `sakura docs refresh`.
- **A folder that is gone**, such as a disk that is not plugged in, keeps its entries.
- `sakura docs rebuild` reads everything again. `sakura docs clear` forgets all folders. `sakura docs verify` checks the index.

With `--embeddings` it also finds passages that say the same in other words. That needs a local server for embeddings: see
[Models](../models.md#embeddings-and-speech). Without one, search by words goes on working.

One document, one question:

```bash
sakura paper lease.pdf "how much notice do I have to give"
```

The answer comes with the passages it is from. Each passage is looked up in the text, and an answer without one is marked as not proven. This needs a
model.

## Manuals and documentation, without internet

```bash
sakura reference add usual            # the manual pages of this computer, Python, Git, JavaScript and more
sakura reference offered rust         # what else there is: 885 sets
sakura reference add rust react
sakura reference find tar extract to a folder
sakura reference find --in python str.removeprefix
sakura reference read 1234            # read on from a passage
sakura reference update               # when you are online again
```

`usual` downloads about 100 MB and takes a few minutes, once. After that everything is on your computer: a search takes less than a tenth of a second and needs neither a
connection nor a model. When you ask Sakura about a command or a language, she looks there first and says where a fact is from.
The texts come from [devdocs.io](https://devdocs.io); `sakura reference --credits` names who wrote them and their licences.

### Whole libraries

For the day when the internet is gone: an encyclopedia, medicine, travel, repair. They come from [kiwix.org](https://kiwix.org), whole and packed.

```bash
sakura reference add travel medicine  # goes on where it broke off when you type it again
sakura reference find emergency number in Norway
sakura reference find --in medicine how do I treat a burn
sakura reference remove travel
```

| Name | What it is | Download |
| --- | --- | --- |
| `medicine` | Wikipedia's articles on medicine | 1.0 GB |
| `wikipedia-simple` | Wikipedia in simple English | 1.1 GB |
| `wikipedia` | the articles of Wikipedia that are read most | 3.5 GB |
| `travel` | Wikivoyage | 0.3 GB |
| `repair` | iFixit's repair guides | 4.3 GB |
| `cooking`, `gardening`, `house` | questions and answers from Stack Exchange | 0.2, 0.9 and 2.1 GB |

With `repair`, say what is broken: "my dishwasher is not draining", "how do I replace the battery of a ThinkPad T480?" Sakura gives the steps, tools and warnings of the guide.

Ask in a conversation, typed or spoken: "How do I treat a burn?", "Do I have to tip in Berlin?" Sakura looks here first and says which part is from the library and which from memory.

With `wikipedia` or `wikipedia-simple`, "Who was Marie Curie?" and "What is inflation?" are answered at once with the first sentences of the article, also when the
language model is not running. Your own contacts and notes come first.

Text only: pictures in them are not shown. Sakura makes an index of every word once, which takes some more room and a few seconds to minutes. An encyclopedia
is no doctor: in an emergency call for help first.

## Search everything

```bash
sakura history search passport                # notes, mail, events, promises, records, documents
sakura everywhere passport                    # also saved pages and past conversations
sakura again database migration               # old lessons, decisions and notes that fit
sakura lasttime deploy the website            # how you did it the last time
sakura links                                  # people, projects and places, and what names them
sakura palette                                # one window over all of it, and all commands
```

## Looking back

```bash
sakura journal "Finished the wall."
sakura journal --draft                        # a page from what the day left behind; --yes keeps it
sakura history day yesterday
sakura history years                          # around this day in other years
sakura history review 2026-11                 # a month or a year
```

## Pages to read later

```bash
sakura pages save https://example.org/article
sakura records list reading                   # the reading queue
sakura pages show 12
sakura pages find "solar panels"
sakura pages short 12                         # in short, by the model
sakura pages clip https://example.org/article battery life     # only the passages with these words
sakura bookmarks                              # folders of Firefox bookmarks; --folder NAME --take reads one in
```

Saving visits that one address, without cookies. The text is kept on this computer.

## Voice

Memos are for what was said and should be kept. You give Sakura a text, an audio file, or an explicit order to record. To speak with Sakura instead of typing, see
[Talking](talking.md).

```bash
sakura voice add "I'll send the report by Friday." --source voice
sakura voice import ~/phone-recorder/meeting.srt --source phone     # also .txt and .vtt
sakura voice transcribe ~/recordings/call.wav --language en
sakura voice record --seconds 10 --transcribe                       # asks before it records
sakura voice extract 2                        # what is in there to do
sakura voice accept 2 1                       # keep suggestion 1 of memo 2
sakura voice actions --days 7
```

Speech is recognised by a [local speech server](../models.md#embeddings-and-speech), never by a service on the internet. The audio is not
kept unless you name a file with `--out`.

## Keep it tidy

```bash
sakura keep stale                             # tasks, habits, lists and goals without a sign of life
sakura keep notes                             # double notes, notes that end soon
sakura keep map                               # what Sakura keeps about you, and where
```

## Learn with cards

```bash
sakura study make lecture4.pdf --deck biology   # drafts cards from your notes; you choose which to keep
sakura study                                    # ask me what is due
sakura study plan biology 2027-02-14            # how many new cards a day until the exam
```

The model on your computer writes the drafts, and each card is shown with the passage it rests on. Sakura looks the passage up in your file, and drops cards whose passage is not there. The answer can still say more than its passage, so read them before you keep them.

What you know comes back after 3 days, then after 7, 16, 35 and more. What you missed comes back tomorrow, and once more in the same round. The daily brief has one line for all cards that are due.

By hand: `sakura study add "Capital of Bhutan?" Thimphu --deck geography`. `sakura study decks` shows how far you are. `sakura study import deck.txt` reads a text export of Anki or a table with two columns, and `sakura study export cards.txt` writes a file for Anki.

In a conversation: "Explain glycolysis, then quiz me on my biology cards." At the end she asks once whether to keep how you did, and the cards come back at the right time.

**Up to an exam.** Say "I have a chemistry exam on 20 January: acids, salts, metals and gases, 40 minutes a day". She spreads the topics over the days and keeps the last fifth of them for going over it again. "What should I study today?" or `sakura study plan` shows the plan, and the daily brief has a line for it. Say "I learned acids" when a topic is done. A missed day is no drama: the rest is spread anew.

**Explain it back.** `sakura study explain lecture4.pdf` lets you explain a subject from memory. Then she compares it with your notes and shows what you left out and what your notes say differently, each with the passage from your file. Points without such a passage are dropped. She compares with the one part of a long file that fits best, and the small model can misjudge a point, so trust the passage more than the verdict.
