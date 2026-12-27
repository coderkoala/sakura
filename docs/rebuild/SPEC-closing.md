# R70: what was only partly there

Requirement `R70`. Code: `src/sakura/closing.py`, `rules.py`, `journeys_cli.py`, `upkeep.py`. Tests: `tests/test_closing.py`.

- `slot` looks at the owner's calendar from 9 to 17 and leaves out Saturday. Only `--take` writes an event.
- `journal --draft` lists what the day left behind. It is written down only with `--yes`, and entries are never changed afterwards.
- `month` compares a month that still runs with the same days of the month before.
- `deploys` reads Sakura's own log: every approved command on another computer, also a failed one, and the `deploy` records written by hand.
- `dash` shows the other computers from the last report that a job made (`jobs submit --capability remote.fleet --every 7d`), with its age. It asks none of them.
- `sick --move` moves tasks and never a bill or a paper.
- A rule on a folder says where a new file seems to belong. It moves nothing.
- **Not built, because a rule forbids it:** old logs and briefs are not pruned by themselves (`AGENTS.md`: only an explicit prune or delete removes data). `machine clean` names the command
  that clears something and leaves running it to the owner, because emptying the trash or a cache cannot be undone.

## Clearing, and photos in a review (27 December 2026)

- `sakura machine clear WHAT` and the tool `tidy.clear` (`clearing.py`) empty the trash or one cache from a fixed list, always after an exact approval. A folder in `~/.cache` may hold somebody's work, so nothing
  outside the list is touched, and links are left alone. A yes holds for the trash as it was shown. Only the trash of this home is emptied, not that of other disks: `gio trash --empty` would do so
  whatever `HOME` says, so it is not used. What needs `sudo` stays a command for the owner.
- `history.review` counts the photos in `~/Pictures` by the date of the file, without screenshots. None is opened.

## Old technical logs (27 December 2026)

Off until `sakura logs keep DAYS` (7 to 3650); `off` ends it. Then the jobs worker deletes once a day what is older from `model_calls`, `notifications` and the output of jobs that ended (`keeping.py`). The words of reminders stay. Notes, records, conversations, approvals and the audit log are never touched.
