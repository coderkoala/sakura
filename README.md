# Sakura

[![ci](https://github.com/coderkoala/sakura/actions/workflows/ci.yml/badge.svg)](https://github.com/coderkoala/sakura/actions/workflows/ci.yml)

A personal assistant that lives in your terminal and on your own computer.

Sakura keeps track of your tasks, calendar, bills, papers and people. It looks after this computer and, over `ssh`, your
others. You ask in plain words. Simple questions are answered at once, without a language model; the rest goes to a model
that runs locally. Anything that would change something is shown to you first.

```console
$ ? how much disk space is free
$ ? remind me to call mum at 7 this evening
$ ? what is due this week
$ make 2>&1 | ? why did this fail
$ ? ssh to staging, then status, then deploy abc1234
```

> **2.0.0-rc.2 is a release candidate.** It is a complete rewrite, and not an upgrade of 1.0.0: see
> [Coming from 1.x](docs/getting-started.md#coming-from-1x). Sakura is developed and tested on Linux.

## Why Sakura

- **It is yours.** Your data is in files on your computer that only your user can read. Sakura needs no account. A cloud model is used only
  if you configure one and name it in the question.
- **It works without a model.** Tasks, reminders, records, search, check-ups and everyday questions are ordinary, predictable code.
- **It asks before it acts.** You see the exact action and answer with one key. A model can ask for something; it can never
  approve it. In a conversation, small things that you say plainly, such as a reminder, an appointment or moving one of them, are done
  at once and told to you, and "undo that" takes them back.
- **It checks what it did.** After a change Sakura looks again, in a second way where there is one. "The command returned 0" does not count.
- **It can go back.** Files go to the trash and are not deleted, and `?undo` takes back the last change that can be undone.
- **It is small.** Python and shell, with nothing to install from PyPI.

## Install

You need Python 3.11 or newer, with SQLite's FTS5 (most builds have it), and Bash for the `?` shortcut.

```bash
git clone --depth 1 --branch v2.0.0-rc.2 https://github.com/coderkoala/sakura.git
cd sakura
./scripts/install.sh
```

Then add this line to your `~/.bashrc`, and open a new terminal:

```bash
source ~/.config/sakura/sakura.bash
```

This is one fixed version, and it stays that version until you [update](docs/getting-started.md#update).
Keep the folder: the `sakura` command is a link into it. Check the result with `sakura health`. More in
[Getting started](docs/getting-started.md).

A language model is optional. [Models](docs/models.md) explains how to connect a local `llama.cpp` server or another
OpenAI-compatible server. Sakura never downloads a model by itself.

## First steps

```bash
sakura                                          # talk to it; Ctrl-D leaves
sakura todo add "Call the bank" --due tomorrow
sakura remind "stretch" in 20m
sakura records add bill Internet amount=1500 currency=NPR --due 2027-01-05
sakura brief                                    # today and the next two days
sakura docs add ~/notes                         # let it search a folder
sakura machine                                  # is this computer all right
```

Reminders and alarms need something that wakes Sakura when it is time. Switch it on once: `sakura jobs on`.

To talk instead of typing, with everything staying on this computer:

```bash
bash scripts/install-voice.sh                   # once, 900 MB
sakura talk --aloud                             # "wake me at seven", "what is due this week", "goodbye"
```

## What it can do

| You want to | Look at |
| --- | --- |
| ask questions, pipe in a log, have a conversation | [Asking](docs/guide/asking.md) |
| talk instead of typing, and hear the answer | [Talking](docs/guide/talking.md) |
| plan a day: tasks, calendar, reminders, focus, briefs | [Your day](docs/guide/your-day.md) |
| keep bills, habits, medicine, warranties, budgets, invoices | [Records and money](docs/guide/records-and-money.md) |
| remember people, sort mail, write drafts, follow up | [People and mail](docs/guide/people-and-mail.md) |
| learn for an exam with cards made from your own notes | [Notes and documents](docs/guide/notes-and-documents.md#learn-with-cards) |
| keep notes, search documents, capture ideas, transcribe speech | [Notes and documents](docs/guide/notes-and-documents.md) |
| tidy folders, merge PDFs, file papers, find photos, draw pictures | [Files and media](docs/guide/files-and-media.md) |
| check this computer, its backups, and your phone | [This computer](docs/guide/this-computer.md) |
| run declared commands on other computers | [Other computers](docs/guide/other-computers.md) |
| let things happen by themselves: jobs, rules, routines | [Automation](docs/guide/automation.md) |
| use the web, a shared browser window, MCP servers | [Web and other programs](docs/guide/web-and-programs.md) |
| look after repositories, or code with a local agent | [Code](docs/guide/code.md) |
| talk to Sakura on Discord, and let friends ask her library | `sakura discord setup`, and the [guide](discord-bot/README.md) |
| use Bikram Sambat dates, festivals, lakh and crore | [Nepal](docs/guide/nepal.md) |

`sakura capabilities WORDS` finds what fits some words, and `sakura COMMAND --help` explains a command.

## How a request is handled

```text
your words
   │
   ├─ a known command or question ───────────► a capability          (no model)
   │
   └─ anything else ──► the local model ──► proposes a capability
                                                   │
                          rules ──► your yes, if it changes something
                                                   │
                               runs ──► is checked ──► is written to the audit log
```

A *capability* is one thing Sakura can do, with typed arguments, such as `files.search` or `sound.set_volume`. There are 288
of them out of the box ([list](docs/reference/capabilities.md)). A model can only choose among these. The one that runs a free shell
command, `shell.run`, needs your approval of the exact command, every time.

## What can leave your computer

Nothing does until you switch something on or ask for it. Web search, feeds, the browser window, screen reading, the phone and MCP servers all start
switched off or empty. `sakura privacy` shows how things stand, and [Privacy and safety](docs/privacy-and-safety.md) lists every way out.

## Documentation

- [Getting started](docs/getting-started.md): install, set up, update, remove
- [All guides](docs/README.md), by subject
- [Configuration](docs/configuration.md) and [Models](docs/models.md)
- [Commands](docs/reference/commands.md) and [capabilities](docs/reference/capabilities.md), generated from the program
- [Troubleshooting](docs/troubleshooting.md)
- [Contributing](CONTRIBUTING.md) and the [security model](SECURITY.md)

## Known limits

- Small local models (around 3B) may set only a reminder when you ask for an appointment and a reminder together.
- Sending to a phone was tried between two copies of KDE Connect on one computer, and not yet with a real phone. Leaving a real mailing list has not been tried either.
- Desktop features (tray, hotkey window, screen reading, brightness) are made for KDE Plasma.

## License

[Apache License 2.0](LICENSE). See [NOTICE](NOTICE).
