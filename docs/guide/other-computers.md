# Other computers

Sakura can run commands on other computers over `ssh`, but only commands you declared. Nothing is declared at first.

```bash
sakura remote template > ~/.config/sakura/remote.toml    # an example with comments; edit it
sakura remote                                            # what Sakura understood
sakura remote check                                      # connect to each host and show its status
```

```toml
[hosts.staging]
ssh = "staging"                                   # a Host from ~/.ssh/config, or user@address
environment = "staging"                           # left out, it counts as production

[hosts.staging.commands.deploy]
description = "Deploy {ref}"
run = ["/srv/app/deploy.sh", "{ref}"]             # one word each, no shell
check = ["/srv/app/deploy.sh", "--current"]       # run afterwards; this decides whether it worked
expect = "{ref}.*"                                # what one line of the check's output must look like
args = { ref = "[0-9a-f]{7,40}" }                 # the exact shape an argument may have
```

Then ask for it, in the gateway or after `?` in the shell:

```text
ssh to staging, then status, then deploy abc1234
```

- **Who reads the line.** When every part of it is declared, no model is involved, so it also works with the model
  stopped. In other words ("how is staging doing? then put abc1234 on it") the local model turns it into the same plan.
- **Only there.** Every step after `ssh to HOST` has to be declared for that host. `ssh to staging, then git.status` is
  refused: `git.status` would look at this computer.
- **One approval.** You see every step, the command it runs and the address it runs on, and answer once. The steps then
  run in order and stop at the first failure. What was not run cannot run later on that approval.
- **Production.** A change on a production host is approved by typing the host's name instead of `y`.
- **Success.** Exit code 0 is not enough: `check` must pass. With `check_wait_s = 30` it is repeated for up to 30 seconds.
- **Unknown is not success.** If the connection drops, time runs out or you press Ctrl-C, the command may still be running
  there. Sakura says so, and after a dropped connection or a timeout it runs the check and tells you how it stands.
- **Every host has `status`.** `changes = false` marks a command that only reads: it runs without asking.

| Key | Meaning | Left out |
| --- | --- | --- |
| `ssh` | where to connect | the host's name in the file |
| `environment` | `development`, `staging` or `production` | `production` |
| `run`, `check` | the command, one word per item. `{name}` stands for an argument | `check` is required for a change |
| `changes` | `false` for a command that only reads | `true` |
| `expect` | regular expression that must match one whole line of the check's output | exit code 0 of the check |
| `args` | a regular expression for each argument | no arguments |
| `timeout_s` | longest run, up to 3600 | 600 for a change, 60 otherwise |
| `check_wait_s` | how long to repeat the check, up to 600 | 0 |

The login must work without a password (`ssh-agent` or a key file), and the host key must be known: connect once by hand
first. Sakura never accepts a new or changed host key, forwards your agent or opens tunnels. Arguments reach the other
computer as plain text whatever they contain. A mistake in the file disables the whole file, and `sakura remote` says what
it is; so does a file that other users can write to. The file is read when Sakura starts. `SAKURA_REMOTE` points to
another one.

## A report on all of them

`sakura remote fleet` asks each declared computer for its `status` and shows a verdict first. It changes nothing. A computer that does not answer is named, and
the others are shown all the same.

```text
Fleet report (2 computers): 1 ok, 1 warning, 0 unreachable.
staging (staging): ok
  memory: 5.2 GiB free of 15.6 GiB; disk /: 42.1 GiB free of 100.0 GiB
  load: 0.42 on 8 CPUs; up 2d 4h 10m
live (production): warning
  memory: ...
  ! failed services: backup.service
```

A plan is not limited to other computers. `sakura do plan.run --args '{"steps": ["git.status", "service.restart service=nginx"]}'`
works the same way. Each run is kept as a task (`sakura tasks show ID`).

## More

```bash
sakura remote pick train --look           # which computer has the most free graphics memory
sakura deploys web --days 90              # what was changed there, and when
sakura send report.pdf staging            # copies a file there, and compares the copy
sakura jobs submit --capability remote.fleet --every 7d     # the report, every week
```

`remote pick` without `--look` runs the declared command on the computer it picked, after your yes. A job for another computer
waits while there is no network.
