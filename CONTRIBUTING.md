# Contributing

Read [AGENTS.md](AGENTS.md) before you change code. It says what is in which file, and which rules the code keeps. It is written for people and for
coding agents alike.

## Set up

```bash
git clone https://github.com/coderkoala/sakura.git
cd sakura
export SAKURA_HOME=$(mktemp -d)       # never work in your own data
./bin/sakura
```

There is nothing to install for the program itself. The full check also uses `shellcheck`, `bwrap` and `strace`, and Node for the tests of the browser window:

```bash
(cd browser && npm ci --ignore-scripts)
```

`SAKURA_HOME` is important: without it, an experiment writes into your real database.

## Check your work

```bash
bash scripts/check.sh                 # everything: tests, evals, browser driver, lint; about two minutes
PYTHONPATH=src:tests python3 -m unittest test_jobs        # one file
python3 -m compileall -q src tests
./bin/sakura eval                     # safety checks, without a model or network
```

GitHub runs the tests on Python 3.11, 3.12 and 3.14. Newer syntax breaks the older ones: no backslash inside the braces of an f-string, and
`from __future__ import annotations` in a file with a class that has a method called `list`.

A test brings what it needs: its own clock, folder and programs. It must not rely on what is installed on your computer. When you add a safety rule, add it to
`scripts/break_rules.py` as well, which takes out one rule at a time and says whether a test notices.

## What fits

- Python's standard library only. No new dependency for the program.
- Local first. Whatever sends something is off until somebody switches it on, and is listed in
  [Privacy and safety](docs/privacy-and-safety.md#what-can-leave-your-computer).
- Every change to the computer has a preview, an approval where a model or a risk is involved, and a check afterwards that does not trust the exit
  code. If it can be undone, it has an undo.
- Models never get a way around that.

## Add a capability

Most new things Sakura can do are one file in `src/sakura/library/`. The guide with examples is
[examples/capabilities/README.md](examples/capabilities/README.md).

```bash
./bin/sakura kit new lamp.status --like look
./bin/sakura kit check lamp
./bin/sakura kit try lamp             # says its phrases to a local model; runs nothing
```

## Documentation

- `docs/guide/` is for people who use Sakura. Say what somebody wants to do, show the command, then the rules.
- `docs/reference/` is made from the program. Do not edit it. After a change to a command or capability, run `python3 scripts/build_docs.py`.
- `docs/rebuild/` is the record of the rebuild. New decisions may go there; old ones are not rewritten.

`tests/test_docs.py` reads every `sakura` example in the documentation with the real command line, follows every link, and notices when the reference is
out of date.

## Send it

Keep a pull request to one subject, say what you tried for real, and add a line to [CHANGELOG.md](CHANGELOG.md) when people will notice the
change. Security problems do not belong in a public issue: see [SECURITY.md](SECURITY.md#reporting).
