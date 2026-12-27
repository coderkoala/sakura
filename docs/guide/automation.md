# Automation

| You want | Use |
| --- | --- |
| to be told at a time | a [reminder](your-day.md#reminders) |
| something to run at a time, or again and again | a [job](#jobs) |
| to be told when something happens | a [rule](#rules) |
| several steps under one name | a [routine](#routines) |
| Sakura to run a script of yours | a [declared command](#commands-of-your-own) |
| a long sequence that survives a restart | a [task](#durable-tasks) |

Jobs, rules and reminders run while the [timer](../getting-started.md#switch-on-reminders) is on.

Whatever needs your approval by hand needs it here as well. You give it when you set the job up.

## Rules

A rule says when, and what to do. It can only tell you something, note a task, or look something up.

```bash
sakura every friday 17:00 "what is due" "call home"         # shows the rules it would write; --yes writes them
sakura rules template > ~/.config/sakura/rules.toml         # or start from an example with comments
sakura rules check                        # what each rule would do now, without doing it
sakura rules log                          # what fired, what was held back, and why
sakura trial on 7                         # for a week, rules only note what they would do
sakura trial good 3 4                     # rate them; also: bad 5, off
```

A rule can wait for a time, an event, new mail, a new file in a [watched folder](#watched-folders), something that falls due, a full disk, a low battery, a
failed service, a network, bad air, an exchange rate, or for you sitting too long. During your sleep hours nothing pops up, except your own
reminders and rules with `through = true`. A mistake in the file switches all rules off, and `sakura rules` says where it is.

## Watched folders

```bash
sakura watchers add Downloads ~/Downloads --pattern "*.pdf"
sakura watchers scan                      # the first time only remembers what is there
sakura watchers inbox                     # new, changed and missing files
sakura watchers ack 1
sakura watchers delete Downloads
```

Only names, sizes and dates are read, never the contents.

## Jobs

```bash
sakura jobs submit --capability files.search --args '{"root": "~/Documents", "extensions": ["pdf"]}' --at "tomorrow 9:30"
sakura jobs submit --capability routine.morning --at "at 07:30" --every 1d --attempts 2
sakura jobs submit --exec --verify-argv '["test", "-s", "/tmp/done"]' -- touch /tmp/done
sakura jobs submit --online --exec --verify-argv '["true"]' -- rsync -a a/ box:b/
sakura jobs list
sakura jobs logs JOB_ID --tail 50
sakura jobs pause JOB_ID                  # also: resume, retry, cancel
sakura jobs notifications
```

A command needs a second command that checks whether it worked (`--verify-argv`). With `["true"]` you say that you do not want a
check. `--online` waits for a network.

- **When.** `--at` takes `2026-12-22T09:00`, `+10m`, `in 2 hours`, `22:00`, `10pm` or `tomorrow 9:30`. `--every 1d` repeats it after each success.
- **Again after a failure.** `--attempts 3` tries up to three times, with a longer pause each time. `--retry-base` sets the first pause, 60 seconds if left out.
- **Pause.** `pause` holds a waiting job. A running one finishes first.
- **You are told** when a job ends, on the desktop and in `sakura jobs notifications`. `--no-notify` turns that off.
- **Approval beforehand.** "Deploy at 22:00" can be approved now. The approval counts for that one job with exactly these arguments, until 24 hours after its
  time. If it has run out by then, nothing runs and you are told.

## Routines

Routines are reusable named task plans. Three built-ins exist: `morning` (computer check-up, backup readability,
project overview), `full-disk` (check-up + largest folders/files under `path`, default `~`) and `share` (prepare a
folder to share: overview, size and sorting files into kind folders — asks approval). Add your own in
`~/.config/sakura/routines.toml` (`SAKURA_ROUTINES` overrides):

```bash
sakura routines                                        # list built-in and declared routines
sakura routines show full-disk
sakura routines run full-disk --arg path=~/Downloads
sakura routines run share --arg path=~/Pictures
sakura routines template > ~/.config/sakura/routines.toml
sakura jobs submit --capability routine.morning --at 'at 07:30' --every 1d --attempts 2
```

Each routine becomes a typed capability `routine.NAME` (also usable as `?routine NAME key=value ...` in the shell or
`sakura do routine.NAME`). A routine runs as a durable task with checkpoints and independent verification read back
from the audit log; changing steps require one approval for the whole routine, which becomes per-step approvals.
Placeholders `{arg}` in step args are filled from `--arg` values or the routine's `defaults`; routine declarations
are validated and a mistake disables the user file while built-ins still work. `sakura health` reports local command
and routine counts/problems.

## Commands of your own

Like `remote.toml`, but for this computer: declare fixed argv commands in `~/.config/sakura/local.toml`
(`SAKURA_LOCAL` overrides) with optional argument patterns, a required `check` for changing commands, `expect`,
timeouts, and an optional `on_failure` argv.

```bash
sakura local template > ~/.config/sakura/local.toml   # annotated example; edit it
sakura local list                                      # what Sakura understood (warnings if the file is ignored)
sakura local run backup --arg label=notes              # asks for exact approval because changes = true
sakura local run echo --arg text="hello world"         # changes = false: read-only, no approval
```

```toml
[commands.backup]
description = "Back up my notes"
run = ["/home/you/bin/backup-notes", "--label", "{label}"]
changes = true
check = ["/home/you/bin/backup-notes", "--check"]
expect = "backup ok.*"
timeout_s = 300
on_failure = ["/home/you/bin/backup-notes", "--rollback"]

[commands.backup.args]
label = "[a-z0-9-]{1,32}"
```

- Each command becomes a typed capability `local.NAME` (in the model's shelf and `?local NAME arg=value`);
  no shell is used, placeholders are validated with exact regexes, arguments starting with `-` or containing `..`
  or control characters are refused, and shell metacharacters/interpreter code flags are refused in declarations.
- Changing commands (`changes = true`, the default) always require exact approval even when you run them yourself;
  the approval is bound to the declaration (editing `run`, `check`, `on_failure`, etc. invalidates it).
  `changes = false` marks a read-only command.
- A changing command must declare `check` (and optional `expect`, matching one whole line); exit 0 without the check
  passing is `verification_failed`, never success. `check_wait_s` repeats the check up to that many seconds.
- If the run exits nonzero, times out, cannot start, or its check fails, the optional `on_failure` argv runs inside
  the same approval; its return code/output are shown with the failure. A bad declaration disables the whole file
  and is named by `sakura local` and `sakura health`; a file writable by other users is refused.
- `local.NAME` can be scheduled as a job (`sakura jobs submit --capability local.backup ...`) and runs through the
  same executor, audit, policy and verification as every capability.

## Durable tasks

A task is a list of capabilities that run one after the other. Its state is kept after each step, so it survives a restart. Only you can create, approve and run
tasks. A plan of a model becomes one when you approve it.

```json
{
  "name": "weekly PDF check",
  "steps": [
    {"id": "pdfs", "capability_id": "files.search", "args": {"root": "~/Documents", "extensions": ["pdf"]}},
    {"id": "repo", "capability_id": "git.status", "args": {"path": "."}}
  ]
}
```

```bash
sakura tasks create --plan task.json          # validate/normalize all steps atomically
sakura tasks run TASK_ID                      # advance until done/paused/approval/failure
sakura tasks run TASK_ID --max-steps 1        # stop between steps, state stays queued
sakura tasks show TASK_ID                     # per-step checkpoints, attempts, audit IDs
sakura tasks list
```

- **The plan is checked first.** At most 50 steps. One unknown capability or wrong argument, and nothing is created.
- **A step that needs your yes** stops the task. `sakura approvals approve ID --digest DIGEST`, then `sakura tasks run TASK_ID` goes on.
- **A step that fails** stops the task. `sakura tasks retry TASK_ID` tries it again and goes on from there. Steps that are done never run twice.
- **After a crash**, the step that was running counts as `interrupted`, because nobody knows how far it got. Look, then retry.
- `sakura tasks pause`, `resume`, `cancel` and `delete` do what they say. A running step is finished before a pause.

`sakura tasks run` exits with 0 when done, 2 when it waits for your approval, and 1 when it failed.

## Sessions: a smaller Sakura

A session limits what Sakura may do and how much. That is useful for scripts, and for giving a model fewer tools. Without one there are no such limits.

```bash
sakura session start work --allow-capability files.search --allow-capability docs.search \
  --max-model-calls 4 --max-tool-calls 6 --max-mutating-calls 1 --max-task-calls 20 \
  --rate-window-seconds 60 --rate-model-calls 20 --rate-tool-calls 30 --rate-mutating-calls 5
sakura session status                      # limits, and what was used
sakura session use work                    # for all that follows; sakura session stop ends it
sakura --session work do files.search --args '{"root": "~/Documents"}'
SAKURA_SESSION=work sakura ask "find the release notes"
sakura session reset work                  # counts from zero again
sakura session delete work
```

- **What is allowed.** `--allow-capability` can be given several times. Anything else is refused with `capability_not_allowed`. `--allow-none` allows nothing, so Sakura can only talk.
  A session never allows more than Sakura's own rules do, and approvals stay as they are.
- **How much for one question.** `--max-model-calls`, `--max-tool-calls` and `--max-mutating-calls`. Then it stops with `budget_exceeded`.
- **How much in a time.** The `--rate-...` options count within `--rate-window-seconds`, over several questions. Then it stops with `rate_limited`.
- **Tasks and jobs** keep the limits of the session in which they were made, also after it was deleted. `--max-task-calls` counts for a whole task, retries included.
  A command job (`--exec`) cannot be made in a session with a list of allowed capabilities.
- A model cannot make, change or leave a session.

Defaults for new sessions are in `[session]` in the [configuration](../configuration.md).
