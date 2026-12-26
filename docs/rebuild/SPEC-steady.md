# R66: muting, a trial of the rules, goals, old papers

Requirement `R66`. Code: `src/sakura/steady.py`, `steady_cli.py`, `jobs.py`, `rules.py`. Tests: `tests/test_steady.py`.

- **Mute** hides pop-ups and phone alerts that have the words, also the owner's own reminders with them. The message is still kept.
- **Trial:** while it is on, no rule tells, notes or runs anything; what it would have done is kept and can be rated. After the days the owner is told once, and the
  rules go on only noting until `sakura trial off`. Reminders and jobs are not part of it.
- **Evidence** compares words: one telling word of the goal's title, or two of its title and notes. It changes no progress.
- **Retire** goes by the time of the last change. It leaves out hidden files, links, keys, and every folder with a git repository. At most 500 files at once, always to the
  trash, and undone as one step.
