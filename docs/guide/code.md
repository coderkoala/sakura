# Code

## Your repositories

```bash
sakura repos add ~/code/atlas             # name a repository once
sakura repos                              # branch, changes, what to push, old branches
sakura repos week                         # your own commits
sakura repos review                       # this branch, before somebody else looks at it
sakura repos handover atlas               # a page for whoever takes over
sakura repos release atlas                # release notes since the last tag
sakura repos tidy atlas                   # delete finished branches, after your yes
```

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
