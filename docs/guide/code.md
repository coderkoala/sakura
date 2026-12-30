# Code

## Your repositories

```bash
sakura repos add ~/code/atlas             # name a repository once
sakura repos                              # branch, changes, what to push, old branches
sakura repos week                         # your own commits
sakura repos test atlas                   # run its tests: what fails, why and where
sakura repos broke atlas                  # the commit since which a test fails
sakura repos review                       # this branch, before somebody else looks at it
sakura repos handover atlas               # a page for whoever takes over
sakura repos release atlas                # release notes since the last tag
sakura repos tidy atlas                   # delete finished branches, after your yes
```

Or say "keep an eye on my repository ~/code/atlas".

These read git and never go over the network. Making a release:

```bash
sakura repos tag minor                    # shows version, notes and what is in the way
sakura repos tag minor --yes              # commits and tags, pushes nothing
sakura repos tag minor --yes --push       # and pushes both
```

Remember what cost you an afternoon:

```bash
sakura records add fix "Missing wheel" error="No module named wheel" fix="pip install wheel"
sakura seen "ModuleNotFoundError: No module named 'wheel'"
sakura records add benchmark "Cold start" unit=ms
sakura log "Cold start" 420               # says how it compares with the last run
sakura try make test                      # when it fails: why, what to try, how it was solved before
```

### Tests

Or say it: "run the tests in atlas", "which commit broke the discount test?", "what did I do yesterday?" (your commits are part of the day).

- Tests run on a copy, in a sandbox without a network and without your home folder. Your files are not touched, so she does not ask first.
  Files that git ignores and files that look like secrets (`.env`, keys) are not copied. `.venv` and `node_modules` are there, read-only.
- She finds pytest, unittest, the `test` script of `package.json`, `make test`, and cargo or go when they are installed under `/usr`.
  For anything else: `sakura records edit atlas "test=./run-tests.sh"`.
- `broke` looks at older commits in growing steps and then halves the gap. It says so when the change is not committed yet, when the test never
  passed, or when older commits cannot run. One run may take 2 minutes and the search 5. A test that fails only now and then misleads it.

## GitHub

```bash
sakura ci                                 # why the checks are red: first error, since which commit, whether it wavers
sakura prs                                # open pull requests, by what they wait for
```

Both use your `gh` login and change nothing there.

## Known security problems of your packages

```bash
sakura advisories atlas --tasks           # looks once, and notes a task for each
sakura advisories on                      # looks once a week
```

Names and versions of packages from public registries go to osv.dev. Nothing else of your project does.

## When something is down

```bash
sakura incident "Shop is down" --since 3h --unit shop.service --out incident.md
```

This puts errors, commits and alerts into one list by time, and adds the questions that a report has to answer.

## The coding agent

`sakura code` runs [pi](https://pi.dev), a coding agent, with your local model.

```bash
sakura code setup                     # once: installs pi, about 165 MB
cd ~/projects/thing && sakura code    # opens pi in this folder
sakura code "make the tests pass"     # starts with a task
sakura code -- --continue             # goes on with this project's last session
sakura code --allow-read ~/notes --net
```

The rest of your home folder is hidden, and there is no network. It can search your notes and documents.

- **Inside the folder it is free.** It reads, changes and runs what it wants there, without asking.
- **Outside it needs you.** `--allow PATH`, `--allow-read PATH` and `--net` open more from the start. For anything else you get a card with
  the exact command.
- **Never opened:** your whole home folder, system folders, keys and sign-ins, and Sakura's own data.
- `.git/config` and `.git/hooks` are read-only, because git would run what they say outside the sandbox.
- The wall is made by `bubblewrap`, not by the agent.

Two things it cannot protect you from: it can destroy files in the project, so commit first; and a script that it wrote runs without a wall once
*you* run it. The whole contract is in [SPEC-code.md](../rebuild/SPEC-code.md).
