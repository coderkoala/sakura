# R54: rules, reminders, sleep hours

Requirement `R54`. Code: `src/sakura/rules.py`, `src/sakura/rules_cli.py`, `JobManager.announce` in `jobs.py`. Tests: `tests/test_rules.py`.

- **The file.** `rules.toml` next to `routines.toml` (`SAKURA_RULES` moves it). Only the owner writes it. A mistake switches all rules off and is named.
- **When it runs.** The jobs worker calls `tick` once a minute, after jobs and reminders, so a broken rule cannot stop a reminder. A lock file keeps
  two workers from acting twice.
- **What happens** (`time`, `event`, `ended`, `mail`, `file`) fires once each. A time that passed while the computer was off fires when it is back, on
  the same day. Mail and files from before the rule was first looked at are left alone.
- **What lasts** (`desk`, `timer`, `protected`, `disk`, `battery`, `unit`, `network`, `air`, `rate`, `due`) fires when it begins, and again after `again`. When it ends and comes back it
  fires again, but not within 30 minutes of the last time.
- **At the desk** (`desk`, `timer`, `protected`). `desk` counts minutes since the screen was locked or the computer slept: Plasma on Wayland does not
  tell how long nobody typed, so leaving without locking counts as sitting. It is silent while it is quiet. `timer` asks about a focus timer without an
  end. `protected` names events of the next two weeks that lie in hours to keep free; it moves nothing.
- **What a rule may do.** Tell, note a task, or run a tool that only reads. The policy is asked each time; whatever needs an approval is refused and
  makes no request. The one exception to "only reads" are the feeds, which the owner switches on by name.
- **Sleep.** Between the hours nothing of rules and jobs pops up. The owner's own reminders do, and so do rules with `through = true`. `sakura quiet` and a
  focus timer hold reminders too, as before. Afterwards one line says how much waits.
- **The log** keeps the last 200 entries: told, held (asleep, quiet), noted, failed, with the reason. The same failure is written once. It is deleted
  together with mail, commitments, watchers or records, which it quotes.
- **`sakura rules check`** changes nothing in the rules' state. It may fetch a feed that is on and scan the watched folders.
- Tags in a notification are escaped, for a mail subject can bring some.

Not covered: phone and mail as further steps, and buttons in the pop-up.
