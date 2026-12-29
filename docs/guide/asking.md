# Asking

There are three ways to talk to Sakura. They do the same things.

| | |
| --- | --- |
| `? your question` | one question, from the shell |
| `sakura` or `?` alone | the *gateway*: a conversation, until Ctrl-D |
| `sakura COMMAND` | an exact command, also for scripts. `--json` gives data instead of text |

## Say it in plain words

```text
? what time is it in Tokyo
? what is using port 8080
? which branch is this
? remind me to call mum at 7 this evening
? I spent 350 rupees on a taxi
? move the dentist to wednesday same time
? put milk on my shopping list
? where did I put my passport
? what did I do yesterday
```

Questions that only look are often answered in under a second, without a model. Sakura does that when your words clearly fit one thing it can do.
When one word does not fit, or two things might be meant, it asks the model instead of guessing. `sakura ask` always asks the
model, which helps when a quick answer missed the point.

A request that changes something shows a card first. `q` does it, `w` does not, and `e` lets you say what to do instead. See
[Approving](../privacy-and-safety.md#approving).

## Shortcuts

Some words after `?` always mean the same thing, without a model:

| | |
| --- | --- |
| `?status` · `?why` · `?recap` | this computer in one line · the last error explained · what Sakura did today |
| `?undo` | take back the last change that can be undone |
| `?checkup` · `?disk [PATH]` · `?backup [PATH]` | is this computer all right · what fills the disk · can the last backup be read |
| `?project [PATH]` · `?git status` | what is going on in this folder |
| `?log FILE` or `?log APP` · `?compare FILE1 FILE2` | what a log says · what differs between two documents or spreadsheets |
| `?files find large PDFs` | find files by kind, size and place |
| `?tidy ...` · `?pdf ...` · `?music convert IN to FORMAT` | [files and media](files-and-media.md) |
| `?sysadmin status [SERVICE]` · `?sysadmin restart SERVICE` | services |
| `?local NAME` · `?routine NAME` | [your own commands and routines](automation.md) |
| `?persona` · `?reasoning` · `?continue` | see below |

Tab completes them.

One thing to know: for Bash, `?` is also a pattern for "any one character". In a folder with a file called `a`, a lone `?` turns into
`a`. Write `'?'` with quotes there, or use `sakura ask`.

## Pipe something in

```bash
make 2>&1 | ? why did this fail      # 2>&1, because errors do not come through a pipe without it
journalctl -u nginx -n 500 | ? is anything wrong here
? which port does this listen on < server.conf
dmesg | ?                            # no question: what is this, and what went wrong
```

- What comes in is only looked at. No line of it is run, saved or approved.
- Only a model on this computer gets it. With a cloud model Sakura stops before sending anything.
- It is not kept. Known kinds of secrets are taken out before the model reads it.
- Of a long text, a small model sees the start, the end and the lines that look like trouble. The answer says how much that was.
- In a `while read` loop, write `? question < /dev/null`, or `?` takes the rest of the loop's input.
- Scripts use `... | sakura ask --piped QUESTION`.

`sakura try make test` runs a command for you and, when it fails, says why and what to try.

## The gateway

`sakura` opens it. It prints line by line, so scrolling, copying and `ssh` work as usual.

| Type | To |
| --- | --- |
| anything | ask; follow-up questions work |
| `new` | start over |
| `remember TEXT` · `remember this` | keep a note · keep the last answer |
| `memory` · `forget ID` | list your notes · delete one |
| `approve` | see again what waits for your yes |
| `status` `jobs` `tasks` `docs` `audit` `contacts` ... | look at things without the model |
| `help` · `help all` | the short list · every command |

Ctrl-C stops an answer. Tab completes, and the up arrow brings back what you asked before. Text that you paste over several lines is one
message.

**Nothing of a conversation is kept** when you close it, except what you told Sakura to remember. To keep one exchange, use
`sakura ask --save "..."`; `sakura ask --conversation last "..."` goes on with it, and so does `?continue`. `sakura conversations`
lists and deletes what was saved.

## `sakura chat`

The same conversation in the interface of [pi](https://pi.dev), for longer work: it keeps the conversation, shows every step, and lets you steer in the middle.

```bash
sakura chat setup                     # once: installs pi, about 170 MB
sakura chat                           # opens it, for this folder
sakura chat -- --continue             # goes on with the last one of this folder
```

- **Every tool that Sakura has.** What only looks at this computer runs without asking, anywhere in your home folder except [private places](../privacy-and-safety.md#what-sakura-may-never-touch).
- **A change waits for a key:** `q` approve, `w` deny, `e` steer. While she works, type and press Enter to steer, or Esc to stop.
- **She tests before she claims.** Short programs run in an empty sandbox without a network and without your files, except one that you name.
- `/look WORDS` searches this computer without the model. `/deep` lets her think longer.
- When pi or the model cannot start, the built-in conversation opens instead.

It has nothing in common with [`sakura code`](code.md#the-coding-agent), which works freely inside one project. The contract is in [SPEC-chat.md](../rebuild/SPEC-chat.md).

## What the model knows

A local model is shown your question, the conversation so far, the time, the current folder, this computer's name and the notes you typed. Before it answers, Sakura
also looks for matching lines in your notes, in the [documents you let it index](notes-and-documents.md#search-your-documents) and
in the text files of the current project, and lists what it used under `local sources:`.

It does not get notes marked sensitive, expired notes, or anything from places where keys and passwords live.

A cloud model gets your question and nothing else. It has no tools either. It is used only when you name it:
`sakura ask --provider ID "..."`.

When an answer has a number in it that was neither in your question nor calculated, Sakura names it below the answer. For arithmetic the model can use
a small calculator (`calc.run`), which runs behind a wall without files, programs or network.

## When there is no model

Instant answers, all commands, reminders and search go on working. A question for the model says at once that none is there, shows a few
things that do work, and, if you installed the [model service](../models.md#run-it-as-a-service), starts it once.

[Documentation that you keep](notes-and-documents.md#manuals-and-documentation-without-internet) is searched without a model and without internet.

With web search off, a question about current facts is not guessed at. You get `Search words:` and the command that
[switches search on](web-and-programs.md#web-search).

## Settings for answers

```toml
[assistant]
language = "auto"             # auto (English or Nepali, like the question), english, nepali
style = "concise"             # concise, normal, detailed
active_projects = []          # folders to search besides the current one
persona = ""                  # see below
reasoning_effort = "default"  # default, none, minimal, low, medium, high

[gateway]
reasoning = "summary"         # off, summary (one line while it thinks), full
control_o = true
```

**Ctrl+O** at the prompt changes how much of the model's thinking you see (`d`) and how hard it thinks (`e`); `r` resets, `q`
closes. `?reasoning` does the same by command. The thinking is never saved.

### Personas

A persona is a text file with instructions, such as "answer as a careful data analyst". Sakura reads
`~/.config/sakura/personas/NAME.md` and `~/.agents/skills/NAME/SKILL.md`, with `name` and `description` at the top:

```markdown
---
name: data-analyst
description: looks at numbers carefully
---
Say which column a number is from. Name what is missing before you conclude anything.
```

```bash
sakura ask --persona data-analyst "what stands out here"    # once
```

`?persona` lists them, `?persona use NAME` keeps one, `?persona off` ends it. A persona cannot change what needs approval, and a cloud model
never gets it.

## In scripts

```bash
sakura ask --json --timeout 30 "summarise this folder"
sakura do files.search --args '{"root": "~/Documents", "extensions": ["pdf"]}' --json
sakura preview sound.set_volume --args '{"percent": 40}'
```

Sakura never asks questions when nobody can answer. It exits with 2 and names the approval that is needed. All
[exit codes](../troubleshooting.md#exit-codes).

## The shell integration

`?` works through Bash's `command_not_found_handle`. An existing handler still gets every other command, and nothing you type is
evaluated a second time. Sakura binds no keys in your shell and writes no history file.

One small `PROMPT_COMMAND` hook tells Sakura your last command and its exit code, never its output, so that "why did that fail" makes sense.
Only a local model sees that. `export SAKURA_SHELL_CONTEXT=0` before the `source` line switches it off.

`sakura shell status` shows how it stands. With Atuin or ble.sh, see [Atuin and ble.sh](../integration/atuin-blesh.md).
