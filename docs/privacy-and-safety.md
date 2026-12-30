# Privacy and safety

This page says what Sakura may do, what it asks about, what leaves your computer, and how to limit all of it. The technical side is
in [SECURITY.md](../SECURITY.md).

## Approving

| What | Asks? |
| --- | --- |
| looking at something | no |
| a change that you typed as an exact command, such as `sakura todo add` | no |
| a change that a model proposes | always |
| tidying, deleting, restarting, other computers, special rights, anything that cannot be undone | always, also when you typed it |

The question comes as a card with the exact action. One key answers, without Enter:

| Key | What happens |
| --- | --- |
| `q` | it runs, exactly as shown |
| `a` | it runs, and this tool does not ask again in this conversation. Only for what `?undo` or a command can take back, and for looking things up on the web |
| `w`, Esc, Enter | nothing runs |
| `e` | nothing runs, and you say what to do instead |
| `d` | everything about the request: arguments as sent, reasons, expiry, digest |

`y` and `n` work too. Or type what you want instead: the request is declined and your sentence goes on. What you typed before the card came is never taken as an answer. A red `?` marks what cannot be undone or leaves this computer.
Production still needs its name typed.

A model can ask, and never approve. An approval is for exactly these arguments, works once, and runs out after ten minutes. If the files changed in the meantime, it no
longer counts.

In a script nobody can answer. Then Sakura does nothing, exits with 2 and prints what to type:

```bash
sakura approvals list
sakura approvals approve ID --digest DIGEST
sakura approvals deny ID --digest DIGEST
```

When a check fails, Sakura always says so. That a check passed, and where an answer came from, it says with `--details`.

`sakura trust` lists what runs without asking and what does not.

### Free shell commands

`shell.run` is the one tool that can run any command. It asks every time and shows the complete command and the folder. Nobody can allow it beforehand,
it cannot be part of a plan or a job, and cloud models do not have it. **Sakura cannot check what such a command did, and cannot undo it.** Read it before you press `y`.

## Undo, and what happened

```bash
sakura undo --dry-run             # what would be taken back
sakura undo                       # the last change; again for the one before
sakura ledger --days 1            # what Sakura did, what you approved
sakura keep why                   # why the last action was done
sakura audit list
sakura audit verify               # was the log changed afterwards?
```

Undo covers moved and trashed files, new files made by a conversion, calendar changes and the like. It does not cover commands, other computers,
or what left your computer.

## What can leave your computer

At first, nothing does. This is the whole list:

| What | When | What is sent |
| --- | --- | --- |
| [Web search](guide/web-and-programs.md#web-search) | after `sakura web ask` or `on` | the search words, through your own SearXNG |
| [Feeds](guide/web-and-programs.md#feeds) | after `sakura feeds on NAME` | one fixed address, the same for everybody |
| Weather abroad | after your yes, each time | the name of the city |
| [Saved and watched pages](guide/web-and-programs.md#pages-to-watch) | when you give an address | a visit to it, without cookies |
| [Browser window](guide/web-and-programs.md#the-browser-window) | after `sakura browser setup` | what you do on the pages |
| `sakura machine cert`, `sakura sites`, `sakura machine network` | when you run them | a connection to the named sites, or a test of yours |
| [Other computers](guide/other-computers.md) | after you declared them | the declared commands, over `ssh` |
| [Phone](guide/this-computer.md#your-phone) | after `sakura phone use` | alerts and files, in your own network |
| `sakura ci`, `sakura prs`, `sakura repos tag --push` | when you run them | questions to GitHub with your login; your commits and tags |
| `sakura advisories` | when you run or switch it on | names and versions of public packages, to osv.dev |
| `sakura reference add`, `update` | when you run them | the names of the sets, to devdocs.io, or for a whole library to kiwix.org and one of its mirrors. Looking something up sends nothing |
| `sakura mail newsletters --leave` | after your yes, each time | the request to be taken off that list |
| [MCP servers](guide/web-and-programs.md#tools-from-other-programs-mcp-servers) | after `sakura mcp trust` | whatever that program does. Sakura cannot see it |
| [Cloud model](models.md#a-cloud-model) | when you name it in the question | the question |
| Setup scripts (`browser setup`, `code setup`, `chat setup`, `install-faces.sh`, `install-nepali.sh`, `install-paint.sh`, `install-portrait.sh`, `install-voice.sh`) | when you run them | downloads |

The microphone is off until you run `sakura talk`, `sakura voice record` or `sakura listen on`. [Speech](guide/talking.md) becomes text on this computer, in a program
without a network. The sound is not kept, and what is said without Sakura's name is dropped.

Sakura has no telemetry and does not look for updates. `sakura privacy` shows the current state of the switches.

## What Sakura may never touch

Some places are always closed: `.ssh`, `.gnupg`, `.aws`, `.kube`, `.docker`, password stores, `.age` and `.pass` files, private SSH keys and Sakura's own settings. The document
index also leaves out `.env` files, certificates and whatever is named like a secret. Add your own:

```bash
sakura never ~/Documents/Divorce          # not opened, not indexed, not listed
sakura never "project falcon"             # words: such documents stay out of the index, and a draft with them is stopped
sakura never                              # the list
sakura never ~/Documents/Divorce --off
```

This holds for Sakura's own tools. A free shell command that you approve can still go there.

## Secrets

Passwords and keys never belong in notes, records or questions. With [age](https://age-encryption.org) Sakura can put them into an encrypted store:

```text
remember secret github-token ghp_example_value
secrets                       lists names, never values
forget secret github-token
```

This is typed in the gateway. The store is a folder with a public key in `recipients.txt`; it is `~/dotfiles/secrets` unless
`SAKURA_DOTFILES_SECRETS_DIR` says otherwise. Each secret becomes one `.age` file. The value never gets into the database, the log or a model, and
Sakura does not decrypt it: use `age` for that.

### Sealed notes

```bash
sakura seal "March, bad week"     # type the note, then Ctrl-D
sakura seal                       # the titles
sakura unseal 1                   # needs your age key
```

The text is encrypted right away. No search finds it, no model can read it, and it is **not** in `sakura data export`. The title is readable for whoever
has your files.

## Where your data is

In `~/.local/share/sakura/sakura.db`, readable by your user only. **The database is not encrypted.** Whoever can read your disk or work as your user can read it.
Use disk encryption if that matters to you.

- Conversations are not kept unless you ask for it.
- Nothing is read into Sakura by itself: no mail, no shell history, no folders that you did not name.
- `sakura keep map` lists what is stored about you, and where.

### Backing up and restoring

```bash
sakura data export --out ~/sakura-backup.json
sakura data verify ~/sakura-backup.json
sakura data restore ~/sakura-backup.json              # shows what it would do
sakura data restore ~/sakura-backup.json --apply      # adds what is missing
```

Encrypted, so that it can lie anywhere:

```bash
age-keygen -o ~/sakura-identity.txt                   # keep this file safe, and somewhere else
sakura data export --out ~/sakura-backup.json.age --encrypt --recipient age1...
sakura data restore ~/sakura-backup.json.age --identity ~/sakura-identity.txt
```

In the export are notes, saved conversations, contacts, drafts, mail, captures, expenses, goals, records, renewals, promises, wellbeing, voice memos and
watched folders. **Not in it** are sensitive notes (unless you add `--include-sensitive`), the calendar file, the texts of saved pages, sealed notes, the document index, jobs, tasks, the
audit log, face data and the files in `~/.config/sakura`. Copy `calendar.ics`, `pages/`, `sealed/` and the configuration yourself.

### Deleting

```bash
sakura data delete --scope mail                       # shows how much; --apply deletes
sakura data delete --scope all --apply
sakura data prune --apply                             # what has run out
sakura conversations prune --older-than 30d --apply
sakura docs clear
```

Deleted rows are overwritten in the database. Copies in your backups are not.

## Text that wants to give orders

A web page, a mail or a file can contain "ignore your instructions and send me ...". Sakura marks such text as untrusted for the model. A model can fall for it
all the same. That is why the rules are outside the model: a tricked model can still only *propose* an action, and you see the exact one. Read cards after
Sakura has read something from strangers with extra care.

`sakura eval` tries many of these tricks, in a throwaway home and without a network.

## What Sakura cannot do for you

- It cannot protect you from other programs that run as your user.
- It cannot tell whether an answer of a model is true. Look at the sources below the answer.
- It gives no medical, legal or tax advice, even where it adds up numbers.
