# `sakura code`: pi, only for coding

The owner asked for this on 26 December 2026: "It should also have pi harness specifically JUST for coding", with "access to
memory, relatively unrestricted as opposed to coding agents, so sakura can do its thing within the folder, or outside it with
my say so". Pi is the coding agent from <https://pi.dev> (MIT), pinned in `coding/package-lock.json`.

## Rules

1. **Inside the project, free.** Pi reads, changes and runs what it wants in the one folder that was opened. It asks nothing.
2. **Outside, the owner says so.** Either at the start (`--allow PATH`, `--allow-read PATH`, `--net`), or each time, through pi's
   `outside` tool. That becomes `shell.run`: the exact command and folder on a card, one yes for one run.
3. **The yes is asked for on Sakura's side**, in a window or with `sakura approvals approve` in another terminal. Nothing in the
   sandbox can give it: the broker knows four requests, and approving is not one of them.
4. **Memory.** Pi can search the owner's notes and indexed documents. The owner's own typed notes are in its prompt, as for
   questions to Sakura. It can suggest a note, which is saved after a yes.
5. **The model on this computer, and no other.** No network, so also no telemetry, update check or cloud model.
6. **Never opened, whatever is asked for:** the whole home folder, system folders, keys and sign-ins (`.ssh`, `.gnupg`, browser
   profiles and the like), systemd units, and Sakura's own settings and data.
7. **Nothing waits for the owner's next `git` command.** `.git/config` and `.git/hooks` are read-only, because git runs what they say
   outside the sandbox. `git commit` works; `git config` and `git remote add` do not. If a session makes a new repository, Sakura
   says so at the end.
8. Every request to the broker is in the audit log, with source `code`.

The walls are bubblewrap's (`src/sakura/coding.py`), not pi's: pi itself has no approval for each command, by its own
documentation. `coding/sakura.js` runs inside and is no safety rule.

## Limits, said plainly

- Files in the project can be destroyed. Git is the way back, so commit before a big task.
- What the project's files say (a Makefile, `.envrc`, a test) runs outside the sandbox once the owner runs it.
- A git worktree keeps its data in the main checkout. To commit in one, add `--allow PATH-OF-THE-MAIN-CHECKOUT`, which also opens that
  checkout's hooks.
- With `--net`, pi can reach the internet and also the services on this computer.
- One model, one slot: a question to Sakura during a coding task waits, and each then has to read its text again.

## Tried for real, 26 December 2026

In a throwaway home, with the local model at 32K, through the real sandbox:

- A project with two bugs: it looked up the owner's note about type hints, fixed both bugs with type hints, ran the tests (43 s), and in
  the next run committed.
- A file outside: the owner saw `cat PATH`, said yes, and the right answer came back. Copying a file out: written after a yes, nothing
  written after a no.
- **Three faults showed up and were fixed.** A hidden path looked missing, and the model said it did not exist. A copy to a hidden folder
  "succeeded" into memory and was lost: all of that is read-only now. A folder above the project showed only a part of what
  is there: a result about a hidden path now says so.
- With `-p` pi reads standard input to its end. In a script, add `</dev/null`.

## Other languages and lock files (27 December 2026)

- `repos.review` also has security patterns for Go, Rust, Java and Kotlin, and PHP. They look at one line at a time and do not follow a value, so they miss what is spread over lines and may name something harmless.
  The PHP ones were tuned on real Laravel code: `Model::query()` is no database query, and constants, table names in schema changes and argument lists are left out. The others were only tried on made-up lines.
- The advisories check also reads `yarn.lock`, `pnpm-lock.yaml`, `composer.lock` and `Gemfile.lock` (see [SPEC-outside.md](SPEC-outside.md)).
