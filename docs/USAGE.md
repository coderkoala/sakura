# Sakura usage and interface reference

Sakura runs from a source checkout (`./bin/sakura` / `PYTHONPATH=src python3 -m sakura`)
or after `./scripts/install.sh` as `sakura`. Runtime requires Python >= 3.11 and the
standard library only (SQLite with FTS5). No model server is required for deterministic
capabilities, discovery, gateway, memory, jobs or audit.

## Shell integration (`?` namespace)

```bash
./scripts/install.sh                 # links ~/.local/bin/sakura, installs ~/.config/sakura/sakura.bash
source ~/.config/sakura/sakura.bash  # add to your Bash config (installer never edits it)
```

`?` is the single assistant namespace. `?sysadmin`, `?music`, `?files`, `?git` tokens are
routed by a `command_not_found_handle` wrapper that only intercepts `?*` commands and
delegates every other unknown command to the previous handler (or standard shell 127).
Arguments are passed quoted to `sakura dispatch -- "$@"`; nothing is `eval`'d.

| Form | Capability / action | Approval |
| --- | --- | --- |
| `?` or `?sakura` | interactive discoverable gateway | n/a |
| `? remember I like tea` | saves a note for later conversations | none |
| `?sysadmin status` | `system.status` | none (read-only) |
| `?sysadmin status nginx` | `service.status` | none (read-only) |
| `?sysadmin restart nginx` | `service.restart` | required (privileged) |
| `?music convert podcast.mp3 to opus` | `media.convert` | none for new output; overwrite/`--force` requires approval |
| `?files find large PDFs` | `files.search` (`pdf`, >=10 MiB) | none (read-only) |
| `?files find pdf in ~/Documents` | `files.search` | none (read-only) |
| `?git status` | `git.status` | none (read-only) |
| `?checkup` | `system.checkup` — verdict, up to five findings, next step | none (read-only) |
| `?disk [PATH]` | `disk.space` — what fills the disk | none (read-only) |
| `?backup [PATH]` | `backup.check` — can the last backup be read | none (read-only) |
| `?project [PATH]` | `project.overview` — what is going on in this project | none (read-only) |
| `?log FILE\|APP` | `log.check` — what an app's log says | none (read-only) |
| `?compare FILE1 FILE2` | `docs.compare` — compare two documents or spreadsheets | none (read-only) |
| `?tidy sort PATH [by kind\|extension\|date]` | `tidy.sort` — sort files into subfolders | required (exact preview) |
| `?tidy clean PATH [--older-than N] [--ext a,b] [--max N]` | `tidy.clean` — move old/matching files to Trash | required (exact preview) |
| `?tidy convert PATH to FORMAT` | `tidy.convert` — convert many media files with ffmpeg | required (exact preview) |
| `?pdf merge OUT.pdf IN1.pdf IN2.pdf ...` | `pdf.merge` — merge PDFs into a new file | required (exact preview) |
| `?pdf split IN.pdf [OUTDIR]` | `pdf.split` — split a PDF into page files | required (exact preview) |
| `?undo` | `undo.last` — take back the last undoable change | none for the owner (model requests need approval) |
| `?persona [list\|show NAME\|use NAME\|active\|off\|reset]` | list/select local personas/skills for local model answers | n/a |
| `?reasoning [show\|display off\|summary\|full\|effort LEVEL\|toggle\|reset]` | reasoning display mode and request effort (gateway also: `reasoning ...`, Ctrl+O panel) | n/a |
| `?continue [question]` | continue the live/latest explicitly saved conversation | n/a |
| `remember this [as TITLE]` in gateway | save the previous answer as a search-only note | none |
| `?why` | explain the latest recorded error (audit/model calls), and the last shell command/exit code when the shell shared it | none (read-only) |
| `?recap` | what Sakura did today (local date) | none (read-only) |
| `?status` | one-line host, model role and web-mode summary | none (read-only) |
| `? ssh to staging, then status, then deploy abc1234` | commands you declared for other computers | one approval for the whole plan |
| `? ask a question` | optional local model planner | risky capabilities still need approval |
| `make 2>&1 \| ? why did this fail` | the local model, with what the command said | risky capabilities still need approval |

Completion is installed for `sakura`, `?`, and the `?` namespaces via `sakura complete`.
Sakura never writes its own shell history file, sets `HIST*`/`preexec_functions`/`precmd_functions`,
or binds line-editor keys: Bash history and Atuin remain the sole source of truth
(`SAKURA_HISTORY_BACKEND=atuin|shell` is exported for visibility). In an interactive Bash shell it
prepends one small `PROMPT_COMMAND` hook (keeping any existing value and its exit status) that exports
only `SAKURA_LAST_COMMAND` and `SAKURA_LAST_STATUS` for Sakura — never command output. Set
`SAKURA_SHELL_CONTEXT=0` (or `off`) to turn that off; non-interactive `bash -c`/scripts are untouched.
`?` command lines are recorded like normal commands by default; use a leading space or an Atuin
`history_filter` such as `'^\?'` to opt out.

When the shell shared its last command, `?why` shows it and its exit code even if Sakura has no
error on record, and a local model question is told the last command and exit code without its
output (cloud models never get it; saved conversations do not store it). For example:
`make test` fails with exit 2, then `? why did that fail` can see `make test` and exit 2.

Atuin and ble.sh are optional, user-managed integrations with no Sakura runtime dependency
(neither is bundled or downloaded). Completion works with bash-completion and ble.sh.
Recommended Atuin + ble.sh order: source ble.sh with `--attach=none` early, initialize
Atuin after ble.sh is loaded (pass `--disable-ai --disable-up-arrow` to keep `?`/Ctrl-R/
Up-arrow ownership as chosen), source `sakura.bash`, then `ble-attach`. Keep fzf/ble.sh
bindings in user config; if a ble.sh fzf plugin overrides Ctrl-R, defer Atuin init with
`ble-import -C '...' integration/fzf-key-bindings`.

```bash
# ~/.bashrc (conceptual; install.sh/sakura never edits shell config)
[[ $- == *i* ]] && source -- ~/.local/share/blesh/ble.sh --attach=none
eval "$(atuin init bash --disable-ai --disable-up-arrow)"  # after ble.sh is loaded
source ~/.config/sakura/sakura.bash
[[ ! ${BLE_VERSION-} ]] || ble-attach
```

### Asking about what a command says

```bash
make 2>&1 | ? why did this fail      # 2>&1, because errors do not come through a pipe without it
journalctl -u nginx -n 500 | ? is anything wrong here
? which port does the front listen on < server.conf
dmesg | ?                            # no question: what is this and, if something went wrong, why
```

Sakura reads all of it, up to the end, so the answer comes when the command is done. The line below the answer says how many lines came in and how many of
them the model saw: a small model has no room for a long log, so it gets the start, the end and the first lines that look like trouble, with the numbers of
the lines that are left out.

- What is piped in is something to look at. It is never taken for something you typed: no line of it is run, saved as a note, approved or opened.
- Only a model on this computer gets it. With `--provider` for a cloud model, Sakura stops before anything is sent. A web search with a word from it asks first.
- It is not kept. If the conversation is explicitly saved (`sakura ask --save` / `save=True`), the record has your question, how many lines came with it, and the answer — never the piped text. Known kinds of secrets are taken out before the model sees it.
- When nothing comes in, or something that is not text, Sakura says so and asks no model. Without a model, it shows the lines that look like trouble as they are.
- `?files`, `?git` and the others do not read a pipe, and say so.
- In a `while read` loop, `?` would take the rest of the loop's input, as `ssh` does. Write `? question < /dev/null` there.
- Programs use `... | sakura ask --piped QUESTION`. Without `--piped`, `sakura ask` never reads its input, because a program may leave it open for good.

`sakura shell status [--json]` reports read-only diagnostics for the current session:
line editor, history backend, Atuin installed/active/config local-only posture, ble.sh
installed/active/version, owned keybindings (none for Sakura) and actionable warnings such
as `atuin_blesh_source_order` when Atuin was initialized before ble.sh. See
[`docs/integration/atuin-blesh.md`](integration/atuin-blesh.md) for the full ownership
contract, warnings, history opt-out and verification notes.

## CLI reference

```text
sakura                                   open line-oriented interactive gateway
sakura --version | --help
sakura gateway
sakura capabilities [ID] [--json]        capability discovery + schemas/risks
sakura permissions [--json]              policy/approval rules
sakura preview ID [--args JSON | --arg key=value]
sakura do ID [--args JSON | --arg key=value] [--approval-id ID] [--dry-run]
sakura dispatch [--dry-run] [--approval-id ID] -- ?namespace ...
sakura ask [--role ROLE] [--provider PROVIDER_ID] [--persona NAME] [--save] [--conversation ID|last] [--timeout S] [--no-stream] [--piped] TEXT...
sakura approvals list|show ID|approve ID --digest DIGEST [--confirm HOST]|deny ID --digest DIGEST
sakura local [list|template]|run NAME [--arg k=v] [--dry-run]   commands on this computer declared in local.toml
sakura routines [list|show NAME|run NAME [--arg k=v] [--dry-run]|template]   named routines (morning, full-disk, share)
sakura remote [list]|check [HOST]|fleet [HOST]|template   other computers: what may run there, test the connection, read-only fleet report, print an example file
sakura mcp [list]|check [NAME]|trust NAME|forget NAME|template [--json]   tools from other programs (MCP servers)
sakura web [off|ask|on] [--json]         whether Sakura may look things up on the web, and what it looked up last
sakura browser [setup|sync|clear|open|pause|resume|close|ask|off] [--json]   the browser window that you share with Sakura
sakura screen [status|on|ask|off] [--json]   read the screen with OCR after exact approval (off by default)
sakura hotkey [--toolkit auto|qt|kdialog] [--instructions]   small quick-question and approval window for a desktop shortcut
sakura models [status|roles|show ROLE|endpoint [ROLE]|profiles|launch-command [ROLE]] [--no-probe]
sakura models verify [ROLE] [--all] [--json]  # hash/size/license package check + cache proof
sakura models service render|install [ROLE] [--profile P] [--model-path P] [--alias A] [--port N] [--extended-context] [--allow-missing-model] [--dir DIR on install] [--dry-run on install] [--force on install]
sakura models service status [ROLE] [--profile P] [--model-path P] [--alias A] [--port N] [--extended-context] [--no-probe]
sakura models service start|stop|restart|enable|disable|uninstall [--dry-run]
sakura memory add --scope user|project [--project PATH] [--sensitive] [--source S] [--expires-in D|--expires-at WHEN] TEXT
sakura memory list|search QUERY [--include-expired]|show ID [--reveal]|edit ID [--sensitive|--normal] [--expires-in D|--expires-at WHEN|--clear-expiry] TEXT|delete ID
sakura memory export [--out F] [--include-sensitive]|import F
sakura contacts add NAME [--alias A] [--email E] [--phone P] [--org O] [--role R] [--how-met TEXT] [--notes TEXT] [--timezone TZ] [--language L] [--reply-latency-hours N] [--last-contacted DATE|today|yesterday] [--birthday MM-DD] [--cadence-weeks N] [--tag T] [--vip]
sakura contacts list [--limit N]|search QUERY...|show REF|edit REF [fields...] [--clear FIELD ...]|due [--within-days N]|delete REF
sakura drafts add [--to EMAIL ...] [--cc EMAIL ...] [--bcc EMAIL ...] [--subject S] [--body TEXT|--body-file F] [--attachment NAME ...] [--in-reply-to ID] [--reply-all]
sakura drafts list [--state waiting|draft|approved|sent|all] [--limit N]|show ID|check ID|edit ID [fields...] [--clear FIELD ...]|approve ID --sha256 HEX [--acknowledge-warnings]|mark-sent ID --sha256 HEX|delete ID
sakura calendar list [--from DATE] [--to DATE] [--tz TZ]|show UID [--tz TZ]|free [--duration N] [--period today|tomorrow|this_week|next_week] [--from DATE] [--to DATE] [--tz TZ] [--work-start HH:MM] [--work-end HH:MM] [--buffer N] [--limit N] [--weekends]|add SUMMARY --start ISO --end ISO [--description TEXT] [--location TEXT] [--tz TZ] [--dry-run]|edit UID [fields...] [--dry-run]|delete UID [--dry-run]
sakura waiting add --person NAME --question TEXT --sent DATE|today|yesterday [--expected-by DATE] [--channel C] [--note TEXT]|list [--state waiting|answered|closed|all] [--person NAME] [--older-than-days N]|show ID|answer ID|close ID|delete ID|nudge ID [--to EMAIL]
sakura commitments extract [--source S] [--direction auto|sent|incoming|unknown] [--as-of DATE] TEXT...|accept [--index N] [--source S] [--direction ...] [--as-of DATE] TEXT...|add --task TASK [--due DATE] [--text TEXT] [--source S] [--direction sent|incoming|unknown]|list [--status open|done|dropped|all] [--within-days N]|show ID|done ID|drop ID|delete ID
sakura renewals add ITEM --kind KIND --expires YYYY-MM-DD [--lead-days N] [--reference REF] [--file PATH] [--notes TEXT]|list [--kind KIND] [--status all|expired|due|later]|radar [--within-days N] [--kind KIND]|show ID|edit ID [fields...]|delete ID
sakura mail import PATH... [--mailbox inbox|sent|archive|spam] [--read|--unread]|add --from-email EMAIL [--from-name NAME] [--to EMAIL ...] [--cc EMAIL ...] [--subject TEXT] [--body TEXT|--body-file F] [--received DATE|ISO] [--message-id ID] [--in-reply-to ID] [--mailbox ...] [--read|--unread]|list [--mailbox ...] [--read|--unread] [--limit N]|triage [--limit N]|show ID|thread REF|search QUERY... [--limit N]|read ID|unread ID|label ID CATEGORY|auto|delete ID
sakura capture TEXT...|add TEXT... [--source S]|inbox [--limit N]|list [--state inbox|triaged|dropped|all]|show ID|accept ID|route ID todo|reminder|note|event|expense [overrides]|drop ID|delete ID|expenses [--limit N]|hotkey [--toolkit auto|qt|kdialog] [--instructions]
sakura voice add TEXT... [--title T] [--source S] [--recorded-at WHEN] [--language L] [--duration S] [--origin O]|import FILE|- [same flags]|transcribe AUDIO [same flags]|record --seconds N (1-300) [--out FILE.wav] [--transcribe] [--yes] [same flags]|list [--source S] [--limit N]|show ID|edit ID [fields...]|extract ID|accept ID INDEX|delete ID|recent [--days N] [--on DATE] [--source S] [--limit N]|actions [--days N] [--on DATE] [--source S] [--limit N] [--json]
sakura hotkey [--capture] [--toolkit auto|qt|kdialog] [--instructions]
sakura self-health [--grace-seconds N] [--lookback-days N] [--json]
sakura nepal date [DATE] [--bs] [--locale en|ne] [--json] | calendar [--within-days N] [--query Q] [--today-only] [--json] | remind EVENT [--days-before N] [--time HH:MM] [--json]
sakura watchers add NAME PATH [--pattern GLOB]... [--recursive] [--notes TEXT]|list|show REF|edit REF [options]|pause REF|resume REF|delete REF|scan [REF] [--json]|inbox [--folder REF] [--limit N] [--json]|ack ID [ID...]|dismiss ID [ID...]
sakura goals add TITLE [--area A] [--horizon H] [--target DATE] [--progress N] [--notes TEXT]|list [--status S] [--area A] [--horizon H] [--within-days N]|show ID|edit ID [fields...]|update ID [--progress N] [--note TEXT]|done|pause|resume|drop|reopen|delete ID
sakura review weekly [--on YYYY-MM-DD] [--json]
sakura brief [--on YYYY-MM-DD] [--days N] [--json]
sakura spending [--days N] [--on YYYY-MM-DD] [--currency CODE] [--json]
sakura ledger [--on DATE] [--days N] [--since DATE] [--until DATE] [--capability ID] [--actor user|model] [--status STATUS] [--limit N] [--approvals] [--json]
sakura trust [--json]
sakura wellbeing add [--date DATE|today|yesterday] --mood N [--energy N] [--sleep H] [--stress N] [--note TEXT]|list [--days N] [--from DATE] [--to DATE] [--limit N]|show DATE|ID|edit DATE|ID [fields...]|delete DATE|ID|trend [--days N] [--on DATE] [--json]
sakura privacy [--json]
sakura conversations list|show ID|delete ID|export [ID] [--out F]
sakura conversations prune --older-than DUR [--apply|--dry-run]
sakura data export [--out F [--encrypt --recipient KEY ...]] [--include-sensitive]|restore F [--identity PATH] [--apply] [--dry-run] [--replace --confirm-replace]|delete --scope memories|conversations|contacts|drafts|waiting|commitments|renewals|mail|captures|expenses|watchers|goals|wellbeing|voice|all [--apply|--dry-run]|prune [--apply|--dry-run]|verify [F] [--identity PATH]
sakura jobs submit --capability ID --args JSON [--arg k=v] [--at WHEN] [--every DUR] [--attempts N] [--retry-base DUR] [--no-notify] [--approval-id ID]
sakura jobs submit --reminder TEXT [--at WHEN] [--every DUR] [--attempts N] [--retry-base DUR] [--no-notify]
sakura jobs submit --exec --verify-argv '["verify","arg"]' -- argv...
sakura jobs list|status ID|logs ID [--tail N]|cancel ID|retry ID|pause ID|resume ID|notifications [--limit N]
sakura jobs worker [--once|--daemon] [--poll S] [--max-jobs N]
sakura jobs systemd render|install [--dir DIR] [--dry-run]
sakura tasks create --plan FILE [--json]
sakura tasks list [--state S] [--limit N] [--json] | show ID [--json]
sakura tasks run|resume ID [--max-steps N] | pause ID | cancel ID
sakura tasks retry ID [--step STEP_ID|INDEX] [--max-steps N] | delete ID
sakura docs add ROOT [--embeddings] | list | status | verify
sakura docs search QUERY... [--limit N] [--root ROOT] [--no-embeddings] [--json]
sakura docs refresh|rebuild [ROOT] [--embeddings|--no-embeddings] | remove ROOT | clear
sakura session start NAME [--allow-capability ID ...] [--max-model-calls N] [--max-tool-calls N] [--max-mutating-calls N] [--max-task-calls N] [--rate-window-seconds N] [--rate-model-calls N] [--rate-tool-calls N] [--rate-mutating-calls N] [--no-use]
sakura session use NAME | stop | status [NAME] | list | reset [NAME] | delete NAME
sakura [--session NAME] ...              attach invocation to a persistent named session (or SAKURA_SESSION env)
sakura audit list [--limit N]|show ID|verify
sakura manifest show|validate|commands|bridge|namespaces [--path FILE] [--max-age-days N]
sakura manifest resolve COMMAND OPERATION [--arg TOKEN ...] [--path FILE]  # print exact argv; never executes
sakura status [--json]                   local CPU/mem/disk/GPU status (read-only)
sakura undo [--dry-run] [--json]         take back the last undoable change Sakura made
sakura health [--json]                   install/storage/roles/tools/manifest checks
sakura diagnostics [--out FILE [--force]] [--json]  redacted local diagnostics bundle
sakura eval [--category C] [--strict] [--list] [--json]   offline safety and reliability checks
sakura shell init bash | shell status [--json]
sakura config init [--stdout] [--force]
```

Global `--config FILE` selects the config file; `--json` works before or after most
subcommands. Exit codes: 0 success/preview/help, 2 approval required/denied, 3 model
unavailable, 124 ask deadline exceeded, 130 ask cancelled (Ctrl-C), 1 failure/validation
error.

## Capabilities

| ID | Risk | Preview/execution | Independent verification | Idempotency / rollback |
| --- | --- | --- | --- | --- |
| `service.status` | read | fixed `systemctl show --property=ActiveState,SubState,LoadState,UnitFileState UNIT` | separately cross-checks `systemctl is-active UNIT` | read-only |
| `service.restart` | privileged, modify | fixed `systemctl [--user] restart UNIT` (validated unit pattern) | separately queries `systemctl is-active UNIT` == `active` | converges when repeated; no rollback; approval bound to exact args |
| `media.convert` | modify (+destructive/irreversible with `force`) | fixed `ffmpeg` argv, whitelisted formats, temp output then atomic rename; refuses overwrite unless `force` | `ffprobe` format check (magic-byte fallback); non-empty regular file | temp removed on failure; overwrite has no automatic rollback |
| `files.search` | read | bounded Python `os.walk` (no symlink following, skips sensitive paths) | re-checks files/sizes/root containment | read-only |
| `system.status` | read | local `/proc`, `os`, `shutil`, optional `nvidia-smi` | structure/invariant checks | read-only |
| `time.now` | read | the system clock and time zone data; `timezone` takes a zone or a city | compared with the system's `date` | read-only |
| `time.convert` | read | converts a clock time or date-time between time zones (`when`, `from_zone`, optional `to_zone`; `here`/`local` means this computer's zone), with DST offsets | both sides are checked to be the same UTC instant with the zone's offset | read-only |
| `screen.read` | read (exact approval every capture) | KDE Spectacle fixed argv (`--background --nonotify --output <private tmp> --activewindow|--fullscreen`) then tesseract `stdout`; local models only; private temp image deleted | result shape + `kept=false`; says Sakura cannot check what was on screen | read-only; no image kept |
| `calc.run` | read | a few lines of Python in a child behind a kernel seccomp wall (no files, programs, network or signals; 3 s, 400 MB, 4 KB output); local models only | result is text within the output limit | read-only |
| `memory.save` | modify (approval always) | saves a suggested user note only after exact-argument approval; verifier reads it back | note id/content/scope match the memory store | one new note per approved call; delete with `sakura memory delete ID` |
| `ports.port`, `ports.listening` | read | read `/proc/net/tcp*` and process fd links; hidden owners are not named | port/process schema checks | read-only |
| `programs.installed` | read | `shutil.which` on PATH | path exists/executable and not-installed re-check | read-only |
| `lookup.find` | read | bounded file-name/line walk (skips hidden, VCS, cache and sensitive paths), memory notes, indexed documents | every path/line/note/citation re-checked | read-only |
| `media.suggest` | read | lists media files in the current folder and prints a quoted `?music convert` command; runs nothing | files/citation/command invariants | read-only |
| `numbers.*` | read | exact arithmetic, percentages, sums, letter/word counts, date differences, unit conversions | result arithmetic/format checks | read-only |
| `git.status` | read | fixed `git -C path status --porcelain=v1 --branch` | `git rev-parse --is-inside-work-tree` + parse check | read-only |
| `memory.search` | read | SQLite FTS5 over explicit memory (excludes expired and sensitive records) | result schema invariant | read-only |
| `docs.search` | read | SQLite FTS5 over the explicit opt-in document index (+ optional local hybrid rerank); local planner only | result citation/line-range/snippet/score schema and returned count | read-only |
| `remote.HOST.status` | read | load, memory, disk and failed services of a declared host, over `ssh`; local planner only | the answer is complete and plausible | read-only |
| `remote.HOST.COMMAND` | external, modify; or read with `changes = false` | the command declared in `remote.toml`, over `ssh`; local planner only | a second declared command, `check`, and what it must print | as declared; no rollback |
| `plan.run` | that of its steps | up to 20 steps in order, stopping at the first failure; local planner only | every step's own verification, read back from the audit log | finished steps stay done |

Every capability declares typed arguments (`str`, `text` for several lines, `int`, `bool`,
`list[str]`, choices, ranges, patterns), risk flags, permission, preview,
timeout/cancellation, verifier, idempotency and rollback metadata. Unknown
capability/arguments are rejected. There is no shell/exec/SQL/network capability for
models.

The local model can use `calc.run` for arithmetic, dates and statistics: it writes a few
lines of Python, whose last expression is returned. The code runs in a separate process
behind a kernel wall (no files, folders, programs, network, signals or threads) with
limits of 3 seconds, 400 MB and 4 KB of output; the parent cuts endless output and owns
the clock. Cloud models never get this tool. What ran is in the audit log, and a number
in an answer that was neither in the question nor in a calculation is named below it.

### Instant answers without a model

A question in your own words sent with `?` or in the gateway is tried before the model.
It answers under a second, also when no model server is running, using only capabilities
that change nothing and declare example questions and a short answer:

```text
? how much disk space is free        disk, other file systems, memory, swap and GPU
? what is using port 8080            ports read from /proc (hidden owners are not guessed)
? is nginx running                   systemd service state
? is git installed                   installed programs on PATH
? which branch is this               git state
? where is my cv                     file names, notes and indexed document lines
? find notes about deploy            the same lookup, with paths and line numbers
? what time is it in Tokyo           the clock, including other time zones
? what is 15:00 Berlin here          convert a time between zones (DST-aware, no model)
? how many letters are in strawberry numbers: counting, sums, percentages, units, days
? convert this file                  names convertible files and prints a quoted command; runs nothing
```

A capability brings example questions with the arguments they should produce in `says`,
other words for the same thing (`words={"ram": "memory"}`), and an `@answer` that formats a
few lines. Matching is strict by design: every content word must belong to the capability
or fill an argument, more than one capability must not fit, a free name is at most four
words and never contains `and` or `because`, and a command needs a declared short form.
Anything else (including "why", "how", "not", "can", "if", "was" and ambiguous look-alikes
such as "what is a port" or "what is 9/11") goes to the model. A lookup that finds nothing
also goes to the model. `sakura ask` always asks the model, and is the way out of a wrong
instant answer. Instant answers still go through the executor, session limits and audit log.

### Never a dead end

- A bare `?` opens the gateway with three examples that fit this computer and folder
  (for example `?git status`, `? convert this file` or `?files find large PDFs`, plus a
  storage question and `?status`). A new empty home gets a short tour once.
- If a local `llama_cpp` model server is unreachable, an ask says so at once, shows three
  examples that work without it, and tries the installed, package-verified user service
  once (`ModelServiceManager.start()`; no cloud or other provider). The start result or
  reason is shown; a healthy server with a missing configured model is not restarted.
- When `[web] mode = "off"` and a question needs current web facts, Sakura does not call
  the model: it prints `Search words: <words>` and `sakura web on`. Stable questions and
  questions with piped text still go to the model.
- `?why` explains the newest failed audit record or model call; `?recap` summarises today's
  actions and model calls by local date; `?status` prints one line with host, memory, root
  disk, load, configured model role and web mode, without probing the network or model.
- `?continue [question]` continues the live or latest explicitly saved conversation; nothing
  is persisted by default.

### Your own knowledge first

Before a local model answers, Sakura retrieves matching material from normal user/project notes, the explicit opt-in
document index, and text files in the current project folder plus any configured active projects. Notes are always
checked for matching terms; documents and project files are searched for knowledge-seeking questions (decide, agree,
note, policy, where, find, explain, why, how, and similar), so commands and greetings do not inject project files.
Hidden/build/cache directories, symlinks and sensitive paths are skipped; sensitive and expired notes are never used;
cloud models and piped-text questions get no retrieval. The model receives the excerpts in a fenced
`<untrusted_data source="local_knowledge">` block with path, line and date, and the answer lists them under
`local sources:`.

A model may suggest a note with `memory.save`; it is saved only after you approve the exact text digest. Style,
language and active projects are configured in `[assistant]`:

```toml
[assistant]
language = "auto"        # "auto" (match English/Nepali question), "english" or "nepali"
style = "concise"        # "concise", "normal" or "detailed"
active_projects = []     # absolute or ~ project folders, at most 20
persona = ""             # installed persona/skill name, e.g. "data-analyst"; empty = none
```

Cloud models receive only the language/style instruction, never active project paths, notes, persona files or local facts.

### Personas (local skills)

Sakura can use the owner's installed persona/skill instructions. It looks in `~/.agents/skills/<name>/SKILL.md`
(including symlinked skill folders) and `~/.config/sakura/personas` (`<name>.md` or `<name>/SKILL.md`);
`SAKURA_PERSONAS_DIR` (colon-separated) overrides those folders. Files with YAML-like front matter `name` and
`description` are read-only local files; hidden, sensitive paths and symlinks resolving to sensitive paths are skipped.
Legacy sections about external tools (`## Tools`, `## Curated sources...`, `## Specialist model`) are stripped so the
model is not told about commands Sakura does not provide.

```text
?persona                              # list personas, descriptions and the active one
?persona show data-analyst            # show the cleaned instructions and source path
?persona use data-analyst             # active for local model answers from now on (persisted in session_state)
?persona off                          # turn off (even a configured default)
?persona reset                        # clear runtime choice; fall back to [assistant] persona
sakura ask --persona data-analyst "..."   # one-off, does not change the active persona
sakura ask --persona off "..."             # one-off plain Sakura
? what personas do you have           # instant answer (persona.list)
? show the data-analyst persona       # instant answer (persona.show)
```

The selected persona is added to the local model's system prompt with an explicit rule that it never overrides
Sakura's rules, tools, policy, verification or approvals, and that unknown tool/command names in the persona are
ignored. Cloud models never receive persona instructions. The persona name is validated in `[assistant] persona`;
`?persona use NAME` rejects unknown names and suggests close matches.

```toml
[assistant]
language = "auto"        # "auto" (match English/Nepali question), "english" or "nepali"
style = "concise"        # "concise", "normal" or "detailed"
active_projects = []     # absolute or ~ project folders, at most 20
persona = ""             # installed persona/skill name, e.g. "data-analyst"; empty = none
```

### Reasoning display and Ctrl+O

Model reasoning is never stored in conversations; it is only displayed while the model thinks.

```toml
[gateway]
reasoning = "summary"       # off | summary (one live sentence beside the spinner) | full (dimmed stream)
control_o = true            # Ctrl+O panel at a real terminal prompt; on by default

[assistant]
reasoning_effort = "default"  # default keeps provider extra_body; or none | minimal | low | medium | high
```

- At a real terminal gateway prompt, **Ctrl+O** opens the reasoning panel (enabled by default; set
  `[gateway] control_o = false` to turn the shortcut off). The panel shows the current display and effort and waits
  for one key: `d` or Enter cycles display `summary -> full -> off`, `e` cycles effort
  `default -> none -> minimal -> low -> medium -> high`, `r` resets both to config defaults, and `q` or Esc closes.
  Changes apply to later model calls in this home and are saved in owner-only SQLite `session_state`
  (`ui.reasoning_display`, `assistant.reasoning_effort`). Typed text on the prompt is preserved across Ctrl+O.
- `?reasoning` (gateway/shell) shows the current values and their source; `reasoning display full`,
  `reasoning effort high`, `reasoning toggle`, `reasoning reset` (or `?reasoning ...`) change them. `toggle` cycles
  display; `reset` clears runtime overrides back to the configured defaults.
- `display = "off"` shows the `thinking` spinner without thought text; `"summary"` shows the current sentence beside
  the spinner (the default); `"full"` streams the model's reasoning dimmed above the answer, cleaned of terminal
  escapes and never included in replies or saved conversations.
- `effort = "default"` leaves the provider's `extra_body` (the local llama.cpp default uses
  `reasoning_effort = "low"`); any other level is sent as a per-request `reasoning_effort` override to the
  provider, overriding the provider's configured value for that request only. Cloud models get the same explicit
  override only when invoked explicitly.
- The non-screen gateway and CLI accept the same settings via `?reasoning`; the panel is terminal-only because it
  reads single keys.

### Check-ups that only look

Read-only check-ups answer instantly without a model, through the executor and audit log. Nothing is changed, deleted,
started or stopped.

```text
? is this computer all right      # or ask: is this computer all right
?checkup                          # same
?disk ~/Downloads                 # largest folders/files under a path; default is home
?backup                           # newest backup in home/usual folders; or ?backup PATH
?project ~/code/app               # git branch, latest commits, uncommitted changes, recent files
?log /var/log/nginx/error.log     # or: ?log nginx (systemd journal); or ask "what does the nginx log say"
?compare old.xlsx new.xlsx        # or: ?compare report.pdf report-v2.pdf
```

- `system.checkup` checks disk, memory, temperature (thermal/hwmon/GPU), failed services and log errors from the last
  24 hours. It puts `Verdict:` first, then at most five `Finding:` lines with a next action, names anything it could
  not check under `Not checked:`, and ends with `Next step:`.
- `disk.space` only measures sizes (bounded scan, symlinks and sensitive paths skipped) and says if the scan was
  truncated. It never deletes or moves files.
- `backup.check` reports `READABLE` or `NOT READABLE`. For Sakura JSON exports it verifies the SHA-256 `integrity`
  digest and reports memory/conversation counts; ZIP CRC, TAR, gzip and SQLite `quick_check` are checked read-only.
  `.age` files are reported encrypted and are never decrypted. For Sakura exports the suggested next step is the
  dry-run restore preview: `sakura data restore FILE`.
- `project.overview` reads git status/log (private paths masked) or lists a non-git folder; it does not fetch, commit
  or run tests.
- `log.check` reads at most the last 256 KiB of one file or the last 200 lines of one systemd unit, counts errors
  and warnings, and shows up to eight matching lines. Sensitive paths are refused.
- `docs.compare` compares two documents (text/Markdown/code, PDF/DOCX/EPUB through installed local extractors) line
  by line, or two spreadsheets (CSV/TSV/XLSX with the standard-library XLSX reader) cell by cell per sheet. Mixed
  document/spreadsheet pairs and sensitive paths are refused.
- In the gateway and shell (`sakura dispatch`), these `?` routes show the short human answer lines (for example
  `Verdict:` first, then up to five `Finding:` lines and `Next step:`) plus verification and provenance, not the raw
  JSON card; `--json` (or `sakura do ... --json`) keeps the structured output.

### Tidying up, with a way back

Every tidying change has a read-only preview, requires your exact-argument approval (even when you type it yourself;
the model can never approve), changes nothing before approval, is checked afterwards, and records an undo entry only
after verification. The approval is bound to the current plan: if the folder or inputs change between preview and
approval, the approval is refused as invalid and nothing runs. Files are never deleted outright: cleaning and undo
move user files to the freedesktop Trash (`~/.local/share/Trash/files` plus matching `info/*.trashinfo` notes).

```text
?tidy sort ~/Downloads                    # into Documents/, Images/, Audio/, ... (or by extension/date)
?tidy sort ~/Downloads by extension
?tidy clean ~/Downloads --older-than 30 --ext tmp,log --max 50
?tidy convert ~/Music to mp3              # top level, skips existing outputs, max 30 files, temp then verify
?pdf merge ~/Documents/all.pdf ~/Documents/a.pdf ~/Documents/b.pdf
?pdf split ~/Documents/report.pdf ~/Documents/pages
?undo                                     # take back the newest undoable change
sakura undo                               # same from the CLI
```

- `tidy.sort` sorts top-level regular files (hidden files, symlinks, sensitive paths and subfolders skipped) and
  never overwrites: collisions become `name (2).ext`. At most 500 files. Undo moves every file back.
- `tidy.clean` searches up to four levels (skipping hidden files/folders, sensitive paths, symlinks and common
  build/cache dirs), picks files older than `--older-than` days (default 30; 0 = any age) and optional `--ext`, up to
  `--max` (default 50). Preview lists files, sizes and total; execution moves each to Trash with a `.trashinfo`
  note (`Path=`, `DeletionDate=`); a failure restores already-moved files from Trash; verification checks the
  originals are gone and the Trash copies/notes match; undo restores them and removes the notes.
- `tidy.convert` converts top-level media files in a folder to one target format with fixed `ffmpeg` arguments,
  skipping same-format files and existing outputs and ignoring nested folders. Each result is written to a hidden
  temp file, verified as the requested format before any final name appears, then renamed into place; failure cleans
  only Sakura's temp files and moves already-created outputs to Trash. Undo moves new outputs to Trash.
- `pdf.merge` needs at least two PDFs with `%PDF-` headers and a new `.pdf` output; duplicate inputs, existing
  outputs, non-PDF files and sensitive paths are refused. `pdf.split` creates `<stem>-page-N.pdf` files in an
  existing folder (default input folder), refusing existing page files. Both use `pdfunite`/`pdfseparate`, verify
  header + optional `pdfinfo` pages + optional `qpdf --check`, write through temp names, and undo trashes the new
  PDFs.
- `?undo` (`sakura undo`, `undo.last`) applies the newest active undo record in reverse (move files back, restore
  trashed files, move created outputs to Trash), preflights every action first, verifies afterwards, and marks the
  record undone. Repeating undo goes to the next earlier record; with nothing to undo it says so. Undo history is
  stored in owner-only SQLite (`undo_records`, schema v7). `media.convert` (for a newly created output) and
  `trash.put` also record undo entries. `?undo` is refused inside jobs/tasks; a model asking to undo is bound to the
  newest record at approval time.
- Only Sakura's own hidden temporary `*.sakura-*` files are unlinked on failure; every user file goes to Trash.

### Remembering an answer and continuing

In the gateway, after any answer:

```text
remember this
remember this as "staging database rotation"
```

saves the previous assistant answer as a persistent note with source `remember`. It is not added to the fixed prompt:
the retrieval search finds matching lines and adds only those (as `local sources:`) when a later question needs them.
`remember TEXT` / `remember that TEXT` still save literal notes; `forget ID` deletes any note.

`?continue` is the short form for continuing the last conversation. In the gateway it resumes the live conversation
(or the latest explicitly saved conversation) and accepts the next question on the same line (`?continue and tomorrow?`).
From the shell, `?continue QUESTION` asks in the latest explicitly saved conversation and keeps saving the new turns;
`?continue` alone shows which saved conversation is latest. From the CLI, continue a saved conversation with
`sakura ask --conversation ID "question"` or `sakura ask --conversation last "question"`; new turns are saved in that
same conversation (and `--no-save` cannot be combined with it). Nothing is auto-saved by default: save with `sakura ask
--save ...` (or existing saved conversations) first. The old `? and tomorrow?` wording is retired.

### Credentials in the age-encrypted dotfiles store

Actual secrets never go into `sakura.db`, model prompts, retrieval or ordinary notes. They are stored with `age` in the
owner's dotfiles secrets store (`~/dotfiles/secrets/home/.config/sakura/secrets/<name>.age`, or the directory in
`SAKURA_DOTFILES_SECRETS_DIR` / `DOTFILES_SECRETS_DIR`), using the existing `secrets/recipients.txt` public key:

```text
remember secret github-token ghp_example_value
remember this as secret "staging database password"   # encrypts the previous assistant answer
secrets                                               # list secret names, never values
forget secret github-token                            # delete the encrypted file
```

- Encryption happens through the installed `age` binary with the public recipient; plaintext is sent to `age` on stdin
  and never written to a temporary file, the database, the audit log or output.
- Secret names allow letters, digits, spaces, `_`, `-` and `.`; values are limited to 64 KiB.
- `secrets` lists names only. Restore/decrypt to `$HOME` with the existing dotfiles tool (`bin/dotfiles-secrets restore`)
  when you need a live copy; Sakura never decrypts or sends secret values to a model.
- The SQLite database itself remains unencrypted (owner decision); secrets are kept out of it and in age files instead.

### The library

More capabilities live in `src/sakura/library/`, one file per subject: `battery.status`, `files.checksum`,
`files.kind`, `network.status`, `packages.info`, `packages.owner`, `power.profile`, `power.set_profile`,
`programs.running`, `screen.brightness`, `screen.set_brightness`, `sound.volume`, `sound.set_volume`, `sound.mute`,
`temperature.now` and `trash.put` so far. They follow the same policy as the built-in ones: a model has to ask before it
changes anything, and every result is checked by looking again.

```bash
sakura capabilities                 # everything, with its risk
sakura capabilities sound           # what matches a word. An id shows all details
sakura do power.profile             # performance, balanced or power-saver
sakura preview power.set_profile --args '{"profile":"power-saver"}'
sakura do screen.brightness         # KDE screens and their brightness
sakura preview screen.set_brightness --args '{"percent": 50}'
sakura do temperature.now           # CPU/GPU/NVMe temperatures and fan speed
sakura do files.checksum --args '{"path": "report.pdf"}'
sakura do files.kind --args '{"path": "report.pdf"}'
sakura do packages.info --args '{"name": "bash"}'
sakura do packages.owner --args '{"path": "/usr/bin/ls"}'
sakura do sound.set_volume --args '{"percent": 40}'
```

Just ask in your own words: "mute the sound", "which app uses the most memory". Sakura compares your words with those of
each capability and lists the few that may fit below your message, for the local model only. That keeps the prompt small,
however many there are. When a capability is never picked, its phrases need better words.

To add one, start with [`examples/capabilities/README.md`](../examples/capabilities/README.md):

```bash
sakura kit new lamp.status --like look   # copy an example and its test (or --like change)
sakura kit check                         # every rule, and the tests of the library and the examples
sakura kit try lamp                      # say its phrases to the local model. Nothing is run
```

A file that is broken or unfinished is left out as a whole. `sakura health` names it and says why.

### Looking things up on the web

The local model knows nothing after about October 2025. Sakura can look things up for it. This is off until you turn it on:

```bash
sakura web          # the mode, whether the search service answers, what was looked up last
sakura web on       # Sakura looks things up by itself
sakura web ask      # it asks once in each conversation. This needs the gateway, so it does not suit one-line questions
sakura web off      # it answers from memory, and says so when that may be out of date
```

`web on` typed in the gateway works at once. Then just ask: "who leads the UN", "is it out yet", "read example.org". The
pages behind an answer are listed below it, and `[2]` in the text is the second one.

What leaves this computer:

- the words of a search. They go to the SearXNG on this computer, which asks search engines. Those see your address, as with any search;
- a visit to each page that is read, without cookies or an account, under the name Sakura.

What does not leave it: notes, files, results of other tools and earlier answers based on them. When a search has a word
from there that you did not type, Sakura shows you the exact search and waits for `approve`, even when the web is on. A
search that has something like a key or a password in it is not sent. Very common words and numbers of one or two digits do not count
as yours. This compares words: it stops accidents and simple tricks, not a model that hides text on purpose.

Limits: 6 lookups for a question, 2.5 MB and 8 seconds for a page. Pages that need scripts or an account cannot be read, and a site that
refuses is left alone. `sakura audit show ID` has the address, time, size and SHA-256 of every page. When an answer names a page for a number that is
not on it, the line below the answer says which number. The model converted it, worked it out or remembered it, so check that one yourself.

The search service is a container. To start one on another computer:

```bash
mkdir -p ~/.config/sakura && cp examples/searxng/settings.yml ~/.config/sakura/searxng.yml
docker run -d --name sakura-searxng --restart unless-stopped -p 127.0.0.1:8888:8080 \
  -e SEARXNG_SECRET="$(openssl rand -hex 32)" \
  -v ~/.config/sakura/searxng.yml:/etc/searxng/settings.yml:ro searxng/searxng:latest
```

### The browser window

Sakura can use a browser window next to you: open a page, read it, follow links, and press or fill in something after your OK. It
is for pages where you are signed in and for doing things there. For facts it looks things up on the web instead. It is off until you
set it up:

```bash
sakura browser setup       # says what it downloads (Patchright, and its Chromium), asks first, and switches the window on
sakura browser sync        # copies your sign-ins from Firefox. Says how many sites, asks first. --only SITE..., --except SITE...
sakura browser sync reddit.com  # copy just this site (or several / full URLs) into the window's profile
sakura browser             # the mode, whether the window is open, when sign-ins were copied
sakura browser open lite.example   # your own hand: opens the window without any question
sakura browser pause       # Sakura touches nothing until: sakura browser resume
sakura browser close       # or just close the window
sakura browser clear       # deletes the window's profile with its sign-ins, after asking. Firefox is not touched
sakura browser off         # no tools for the model any more
```

It needs Node 22 or newer. Use the gateway for it (`sakura`), because approving goes on there with the same question:

```text
sakura> open tools.example and put the concrete mixer in my basket for 3 days
sakura> approve            # looking: once in each conversation
sakura> approve            # typing "3": the card shows the whole text and the field
sakura> approve            # pressing 'Add to basket'
```

- **Every press and every text needs its own `approve`.** Following a plain link counts as looking. A link called "Delete" or "Sign out" does not.
- **A second time is marked.** When Sakura already pressed the same thing, the card says `AGAIN` and when that was. When a press changed
  nothing on the page, the model is told so and must not simply press again.
- **Yours alone:** passwords, codes, card numbers, "are you a human" checks, and questions that the page puts up. Fill those in in the window, then
  tell Sakura to go on.
- **Taking turns.** Sakura waits while you move the mouse or type in the window.
- **The address** is one that you typed, a site that you named, or a link on the page. The model cannot make one up.
- Only the local model can use it. `sakura audit list` shows which pages were opened and what was pressed, without the text of either.

What to know before `sync`: the model then reads pages as you. A page can contain text that tries to give it orders; that is why
every press asks. Leave out what must not go wrong, for example `--except mybank.example`. A site can also be named directly:
`sakura browser sync reddit.com` (or `https://www.reddit.com/r/nepal`), and it still shows the count and asks before copying.
Saved passwords, container tabs and sign-ins that end with Firefox are not copied, and a few sites may sign one of the two out.

### Reading the screen with OCR

Off by default. When the owner turns it on (`sakura screen on` or `sakura screen ask`), the local model can ask to read
either the **active window** or the **whole screen**; the choice is in the exact approval card every time, and no image
is kept. It uses KDE Spectacle (`spectacle --background --nonotify --output <private temp>/screen.png --activewindow` or
`--fullscreen`) and tesseract OCR on this computer, returns only redacted/bounded text to the local model, and deletes
the private temporary image before returning. Needs a display, `spectacle` and `tesseract`; `sakura screen` names what is
missing. Screen reading is `alone=True` (not in plans/tasks/jobs) and local-only; plan/task/job attempts are refused.
Every capture needs its own approval, even when you run it yourself.

```bash
sakura screen                # off/ask, missing tools or display
sakura screen on             # same as ask; saves [screen] mode = "ask"
sakura screen off
sakura do screen.read --args '{"scope":"active"}'    # asks before capturing
```

### Hotkey window

`sakura hotkey` opens a small PyQt6 window (fallback: kdialog dialogs) meant for a desktop shortcut:

```bash
sakura hotkey --instructions  # exact KDE System Settings steps for Ctrl+Alt+Space
sakura hotkey                 # quick prompt + one-line status + exact approvals
```

- One-line status shows host/RAM/disk/load, model role/provider/locality, web mode and `pending approvals N`.
- Type a question and press Enter; answers stream into the window; the conversation stays in memory only.
- If the model asks for a risky action, the window shows the exact capability, args, preview, digest, risk and reasons
  with **Deny** default and **Approve**; production changes also require typing the host name. Policy, executor,
  verification and audit are unchanged; denying runs nothing.
- `--toolkit auto|qt|kdialog`; no display gives a clear error. If an MCP tool asks a form question, the window shows
  its message and fields (boolean/choice/text + required/optional), validates the answer against the server's schema,
  and sends accept/decline/cancel back; kdialog asks one field at a time with the same validation.
- The installer never edits your KDE shortcut settings; `--instructions` prints what to add.

### Tools from other programs (MCP servers)

An MCP server is a program that offers tools to an assistant: one for a folder of files, one for GitHub, one for a calendar. Sakura uses the ones that you
write down in `~/.config/sakura/mcp.toml` and have looked at. There are none at first.

```bash
sakura mcp template > ~/.config/sakura/mcp.toml    # an example with comments; edit it
sakura mcp trust files       # starts it once, shows every tool with its whole description, and asks you
sakura mcp                   # what is declared, and which tools ask
sakura mcp check             # starts each one: does it answer, and is everything as you trusted it
sakura mcp forget files      # Sakura does not use it any more
```

```toml
[servers.files]
about = "my documents: letters, lists, trips"     # what it is for, in your words
command = ["/usr/bin/npx", "-y", "@modelcontextprotocol/server-filesystem@2.5.0", "/home/you/Documents"]
looks = ["read_text_file", "read_multiple_files", "list_directory", "directory_tree", "search_files", "list_allowed_directories"]
leave_out = ["read_file", "delete_file", "delete_directory"]    # Sakura does not get these
```

Then ask as usual: "what is on my shopping list", "add rice to it".

- **Nothing before you have seen it.** A server that is not trusted is not started, and its tools do not exist. A tool whose description or arguments have
  changed since is not run, and neither is anything of a server whose `command` or `env` you changed, until you trust it again.
- **Every call asks**, with all of its arguments on the card. A tool that you name in `looks` does not, except when an argument has words from a note, a file or this
  computer that you did not type. What that same server said does not count, nor what stands in its `command`, so it can go from one of its results to the next.
- **What a server says about itself decides nothing.** `trust` shows that a tool claims to only look. Whether it goes into `looks` is up to you.
- **It runs with your rights,** like any program you start. Sakura refuses paths to keys and passwords in every argument, gives it only a small part of the
  environment, and stops it when Sakura ends. It cannot see what the program does or sends elsewhere, and says so: "reported no error" is all it can check.
- Only the local model can use these tools, and they cost no room in its prompt until a message fits one.

| Key | Meaning | Left out |
| --- | --- | --- |
| `about` | what it is for, in your words, up to 160 characters. The model reads this all the time: without it, it often does not think of the server | nothing |
| `command` | the program with its whole path (`command -v npx` shows it, and the template has it already) and its words, one each. When a path has a version in it, as with `mise`, take the one that stays the same after an update: `~/.local/share/mise/shims/npx`, written out. There is no shell, so no `~` and no `$HOME` | required |
| `looks` | tools that only look, by the names that the server gives them | none: all of them ask |
| `leave_out` | tools that Sakura does not get | none |
| `env` | names of variables that it gets from your environment, such as `"GITHUB_TOKEN"`. Never a value | only the usual ones, such as `HOME` and `PATH` |
| `timeout_s` | how long one call may take, up to 3600 | 60 |

Name the version of a package. Without one, `npx` runs whatever is newest today. A mistake in the file disables the whole file, and `sakura mcp` says what it
is; so does a file that other users can write to. The file is read when Sakura starts. `SAKURA_MCP` points to another one. Servers that are reached over the
network are not supported.

- **A server's own question.** If a tool needs to ask you something before it goes on (MCP form-mode elicitation), Sakura
  shows the server's message and fields on a card, naming the server and tool, in the gateway or an interactive `sakura do`.
  You answer or decline; Sakura validates your answers against the server's schema and sends them back, then the call goes
  on. Answers are not written to the job or command logs. A server that asks for sampling (to use the model), roots,
  resources, prompts or a URL-mode web page is still refused, and a tool that asks with no terminal to answer in fails
  without running. A tool question is separate from the exact-arguments approval of the call itself.

## Free-form shell commands (`shell.run`, exact approval every time)

The owner allowed free-form shell commands only with exact approval every time. The local model can find
`shell.run` on its tool shelf when no typed tool can do the job (via `cap_use`), and you can run it directly:

```bash
sakura do shell.run --args '{"command": "df -h && uptime", "cwd": "."}'   # asks with exact command and folder
```

- **Exact approval every time**, even for your own CLI call: the card shows the complete command, resolved folder,
  shell (`bash -c`/`sh -c`), timeout and a warning that Sakura cannot undo or verify what changed. The approval is
  bound to the exact command and folder, single-use, and expires normally. A model can ask for it, never approve it.
- **One call only:** `shell.run` is `alone=True`; it cannot be put in `plan.run`, a task or a job. Ask again for
  another command, with its own approval.
- **Local models only;** cloud models never get this tool. The command runs with your user rights, default timeout
  120 s (1–600 s allowed), output bounded and secret-redacted; non-zero exit, timeout and cancellation are failures
  with the output attached. Verification says the command exited 0 and that Sakura cannot check what it changed.

## Policy and approval flow

Policy runs in `src/sakura/policy.py` independently of any model:

1. `destructive`, `privileged`, `external` and `irreversible` risks always require
   approval bound to `SHA-256(capability_id + "\n" + canonical_json(args))`. You can allow two things beforehand: looking
   things up, with `sakura web on`, and the tools of an MCP server that you name in `looks`. One OK for looking at pages in the browser window
   holds for the rest of that conversation.
2. Model-proposed `modify` actions also require approval. Models cannot approve their own
   requests; `actor=model` never calls an interactive approver.
3. Sensitive paths and model path arguments outside the current workspace are denied.
4. For non-interactive risky actions, Sakura creates a pending approval and returns its ID
   and digest (exit 2). The user approves the exact digest:

```bash
sakura approvals approve apr_... --digest <exact-digest>
sakura do service.restart --args '{"scope":"system","service":"nginx"}' --approval-id apr_...
```

Approvals are single-use and expire after `[policy].approval_ttl_seconds` (default 600).
Digest mismatch, expired, reused, wrong-capability or tampered approvals fail. For another
computer the digest also covers the declaration and the address `ssh` would connect to, and for a
plan every step. On an interactive terminal (`stdin` TTY) Sakura displays the exact preview/digest and prompts
`Approve these exact arguments? [y/N]`.

In the conversation the request comes as a short card, and one key decides, without Enter:

| Key | What happens |
| --- | --- |
| `y` | it runs, exactly as shown |
| `a` | it runs, and this tool does not ask again in this conversation. Only for what `?undo` or a command can take back, and for looking things up on the web |
| `n`, Esc, Enter | nothing runs |
| `d` | everything about the request: arguments as sent, reasons, expiry, digest |

Or type what you want instead: the request is declined and your sentence goes on. What you typed before the card came is never taken as an answer. A red `?` marks what cannot be undone or leaves this computer.
Production still needs its name typed.

## Configuration reference

Single authoritative config: `~/.config/sakura/config.toml` (or `--config` /
`SAKURA_CONFIG`). `sakura config init --stdout` prints the default. The dotfiles repo and
server environment files do **not** configure Sakura models; only a model server's own
startup flags set hardware/runtime properties.

```toml
[models]
default_role = "primary"
context_mode = "default"                # "extended" for the model's context_extended (65536)
inference_profile = "expert-cache-32k"   # see `sakura models profiles`

[models.providers.llama-cpp-local]
type = "llama_cpp"                    # llama_cpp | openai_compatible | cloud_openai_compatible
base_url = "http://127.0.0.1:8080/v1" # local providers MUST be loopback
locality = "local"
binary = "llama-server"
timeout_s = 120.0

[models.providers.openai-local]
type = "openai_compatible"            # auxiliary local server (embeddings/speech/other)
base_url = "http://127.0.0.1:8081/v1"
locality = "local"
timeout_s = 120.0

[models.catalog.qwen4-35b-a3b]
provider = "llama-cpp-local"           # direct pinned CUDA llama.cpp preferred (see PROFILE-SWEEP.md)
model = "huihui_ai/Qwen4-abliterated:35b-a3b-UD-IQ3_XXS"
revision = "sha256:bba9912b0b7ac3027746f47668cee08df06f88ab7c3b4558b75dee4b767ca530"
model_path = "~/.local/share/sakura/models/qwen4-iq3-xxs/qwen4-iq3-xxs-00001-of-00002.gguf"
context_length = 32768
context_extended = 65536
quantization = "UD-IQ3_XXS"
license = "Apache-2.0"                # required non-empty metadata for package-backed entries
package_files = [                      # all declared package shards/files (relative to model_path dir)
  { path = "qwen4-iq3-xxs-00001-of-00002.gguf", sha256 = "3a85f7f0f05de65cd2fded85d732eddeba26f4a8c5039ecc1ccc8911f3963834", size_bytes = 17214963808, role = "model" },
  { path = "qwen4-iq3-xxs-00002-of-00002.gguf", sha256 = "419b93856e79a6f2338160d98d3b6b75042c57786af92c3010405b7b808dc4b4", size_bytes = 11520258240, role = "model" },
  { path = "qwen4-iq3-xxs-mmproj.gguf", sha256 = "db3ccef727493272bd338ca87a3e186caaf5fe442118de1c561f7e07ac15a70e", size_bytes = 902822144, role = "projector" },
]

[models.roles]
primary = "qwen4-35b-a3b"
coding = "qwen4-35b-a3b"
fast = "qwen4-35b-a3b"
heavy = "qwen4-35b-a3b"
embeddings = "qwen3-embedding-local"
vision = "qwen4-35b-a3b"
speech = "whisper-local"

[policy]
approval_ttl_seconds = 600

[planner]
max_steps = 4                      # rounds with the model that may lead nowhere. Each that gets further adds one, up to 8 more (12 with the browser)
max_tool_output_chars = 12000
ask_timeout_s = 300.0              # overall ask deadline across steps (provider timeout_s caps each call)

[web]
mode = "off"                       # "ask" (once in each conversation) or "on": `sakura web on` writes this
search_url = "http://127.0.0.1:8888"  # a SearXNG on this computer that allows format=json

[browser]
mode = "off"

[screen]
mode = "off"                # "off" or "ask"; every capture needs exact approval and no image is kept                       # or "ask": `sakura browser setup`, `ask` and `off` write this
channel = "chromium"               # Patchright's own Chromium, or "chrome" for an installed Google Chrome

[jobs]
poll_interval = 1.0
default_timeout_s = 300.0

[privacy]
memory_default_ttl_days = 0       # 0 = no default expiry; per-memory expiry is opt-in
conversation_retention_days = 0   # 0 = no retention cutoff; only explicit prune deletes

[gateway]
page_lines = 20                    # interactive TTY pager page size
width = 88                         # ASCII card/output wrap width (40..200)
style = "auto"                     # "plain" = no colour, live status or markdown at a terminal
preload_model = true               # load the model when the gateway opens

[session]                          # defaults for `session start`; 0 / [] = unlimited
allow_capabilities = []
max_model_calls_per_ask = 0
max_tool_calls_per_ask = 0
max_mutating_calls_per_ask = 0
max_task_calls = 0
rate_window_seconds = 60
max_model_calls_per_window = 0
max_tool_calls_per_window = 0
max_mutating_calls_per_window = 0
```

- **Preferred candidate:** `huihui_ai/Qwen4-abliterated:35b-a3b-UD-IQ3_XXS` is the
  default primary/coding/fast/heavy/vision candidate through direct `llama-cpp-local`,
  with default profile `expert-cache-32k` (fit-auto + 3 GiB MoE cache). On the target
  laptop its 28.74 GB footprint fits in 30.65 GiB usable RAM and measured ~55 tok/s
  warm decode / ~549 tok/s long-prompt processing with a 45-run capability gate at 100%;
  Q4_K_M (`qwen4-35b-a3b-q4-k-m`) and IQ4_XS (`qwen4-35b-a3b-iq4-xs`) remain selectable
  catalog alternatives. Missing model/quantisation is reported unavailable and Sakura
  never silently substitutes another model. See `docs/rebuild/PROFILE-SWEEP.md`,
  `docs/rebuild/INFERENCE-BENCHMARK.md` and
  `examples/sakura-llama-server.service.example`.
- **Context:** 32768 tokens default (`context_length`), explicit 65536 mode
  (`context_extended`), as measured in `docs/rebuild/CONTEXT-BENCHMARK.md`. Start `llama-server` with `--ctx-size 32768`
  (or `65536` for the extended mode). Never allocate a million-token window by default.
- **Local-only enforcement:** local provider URLs that are not `127.0.0.1`/`localhost`/
  `::1`/other loopback are rejected at config load. Configured cloud providers are not
  probed by `models status` and are never selected implicitly or after a local failure.
  Explicit cloud use requires a configured provider with `locality = "cloud"` and
  `sakura ask --provider <cloud-id>`.
- **Direct llama.cpp:** configure a `type = "llama_cpp"` provider and point a catalog
  entry at it (`model` is the request name, optional `model_path` is the GGUF path for
  launch previews). Canonical local backend: direct pinned `llama.cpp` `llama-server`.
  Example server command (tune from benchmark results, do not assume it fits):

```bash
llama-server --model ~/.local/share/sakura/models/qwen4-iq3-xxs/qwen4-iq3-xxs-00001-of-00002.gguf \
  --alias huihui_ai/Qwen4-abliterated:35b-a3b-UD-IQ3_XXS \
  --host 127.0.0.1 --port 8080 --ctx-size 8192 \
  --flash-attn on --cache-type-k q8_0 --cache-type-v q8_0 --jinja \
  --fit on --fit-target 768 --moe-cache-mib 3072 --parallel 1 --cache-reuse 256 \
  --threads 8 --threads-batch 16

# Or print the configured command (includes alias/context/profile/binary):
sakura models profiles
sakura models launch-command [ROLE] [--profile NAME] [--model-path PATH] [--extended-context]
```

#### Model package verification (R1)

Local package-backed catalog entries (those with `model_path`) must declare non-empty
`license` metadata and `package_files` (relative path, exact SHA-256 hex, exact byte
size, optional role such as `model`/`projector`). Built-in defaults already contain the
Qwen4 IQ3_XXS/Q4_K_M/IQ4_XS split shard + projector metadata (Apache-2.0); custom
package entries without complete metadata fail closed. Paths are relative to the
primary `model_path` directory and may traverse symlinks (shared shards are verified
through their links); absolute paths, `..` and duplicates are rejected at config load.

```bash
sakura models verify                    # hash + size + license check for default role (primary)
sakura models verify coding --json
sakura models verify --all --json       # all configured role packages (not unused catalog entries)
```

- **Explicit verify + cached proof:** `models verify` streams every declared file through
  SHA-256, checks exact size and license metadata, computes the canonical aggregate
  `package_digest`, and stores the proof in owner-only SQLite
  (`model_package_verifications`). It never modifies/downloads model files or config and
  makes no network requests. Re-running verify always hashes again. `--json` reports
  per-file expected/actual digests/sizes and errors; failure exits non-zero and records a
  `failed` result.
- **Cached fail-closed use checks:** before a local model provider call, `sakura ask`
  / gateway asks require a `verified` cache row whose package metadata digest matches the
  current catalog entry and whose per-file stat fingerprints (`size`, `mtime_ns`,
  `ctime_ns`, inode/device) still match the verified bytes. Runtime checks never hash
  model files. Missing/stale/failed/metadata-incomplete packages are rejected with
  status `model_verification_failed` (exit 1, no provider request, no conversation turn
  saved) and an instruction to run `sakura models verify ROLE`; there is no bypass and
  no model/provider/cloud substitution. Changing bytes, replacing a symlink shard, or
  touching a declared file invalidates the cache until re-verified.
- **Status/health/audit digest:** `sakura health` (JSON + human) includes
  `model_packages` with status, license, aggregate digest, expected files and any
  stale/missing/failed reason; it checks cache/stat only and does not hash by default.
  `models status`/`models show`/`models endpoint`/`models launch-command` include
  `package_verification`; `models service render/status` includes it too. `model_calls`
  rows store the verified `package_digest`; model-origin capability execution audit
  details (`sakura audit show`, and shortened `model_pkg=` on `audit list`) include the
  package digest/license. `PlanResult`/`ask --json` includes `model_package`.
- **Service gating:** `models service install`, `start` and `restart` fail closed unless
  the relevant role/installed unit package is verified (`render`/`status` remain
  read-only previews/reporting; `stop`/`disable`/`uninstall` remain available).
- **Existing/older configs:** if your `config.toml` predates R1, package entries may lack
  `license`/`package_files` and will report `metadata_incomplete` until updated from
  `sakura config init --stdout` (or `examples/config*.toml`); Sakura never edits config
  or downloads metadata/models automatically.
- **Status names:** `not_applicable` (no local package), `metadata_incomplete`,
  `unverified`, `verified`, `stale` (file fingerprint changed), `metadata_changed`,
  `missing`, `failed` (last explicit verify mismatch), `cache_invalid`.

#### User systemd service for direct llama.cpp (R7)

`sakura models service` manages one canonical user unit,
`sakura-llama-server.service`, under the user systemd directory
(`~/.config/systemd/user`, or `SAKURA_SYSTEMD_DIR`; `install --dir DIR` overrides the
target directory). It only operates on a configured local `type = "llama_cpp"` role
(default `primary`), derives the default port from that provider's loopback `base_url`,
uses the configured profile/context and alias, and never writes `/etc`, never invokes
root, never downloads models/binaries, and never edits Sakura config or gates a cloud
provider.

```bash
sakura models service render                       # print generated unit (read-only)
sakura models service render --profile cpu-moe-8k --port 8090 --json
sakura models service install --dry-run            # validate paths, show target, write nothing
sakura models service install                      # write 0600 unit; no daemon-reload/start/enable
sakura models service start                        # systemctl --user daemon-reload + start
sakura models service status                       # unit metadata/state + local endpoint probe
sakura models service status --no-probe --json
sakura models service restart | enable | disable | stop
sakura models service uninstall --dry-run
sakura models service uninstall                    # disable --now, remove unit, daemon-reload
```

The server unloads the model after 20 idle minutes and reloads it on the next request, which then takes a couple of
seconds longer. `sakura health` does not wake it.

- **Strict local paths:** the configured binary (absolute/tilde path or a bare name
  resolved from `PATH`) must resolve to an absolute executable; the model path
  (`--model-path`, catalog `model_path`, or provider `model_path`) must exist as a file
  unless `--allow-missing-model` is passed to `render`/`install`. Missing/non-executable
  binaries and missing/non-file models fail clearly without writing anything. The unit
  contains the resolved absolute paths, `--host 127.0.0.1`, `--offline`, and no cloud
  environment variables; paths containing spaces or `%` are systemd-quoted/escaped.
- **Profiles/context/port:** `--profile` selects a named profile from
  `sakura models profiles` (default: config `models.inference_profile`); default context
  follows config `context_mode`/role context and `--extended-context` selects
  `context_extended`. `--port` defaults to the port in provider `base_url` (fallback
  8080). `--alias` defaults to the catalog model id.
- **Install semantics:** dry-run writes nothing. An existing identical unit is
  idempotent (`written=false`, `changed=false`); an existing different unit is refused
  unless `--force` is given. Install atomically writes the unit with owner-only mode `0600`
  (and tightens an existing identical unit to `0600`); it does not run `systemctl`,
  start/enable anything, or auto-download. `install`,
  `start` and `restart` require the model package to be verified first
  (`sakura models verify ROLE`, R1); `render`/`status` report package verification state
  without blocking. Next steps are printed; `start`/`enable` remain explicit commands.
- **Lifecycle semantics:** all commands use fixed argv `systemctl --user` with
  `shell=False` and require the unit file to be installed. `start`/`restart`/`enable`
  run `daemon-reload` first; `stop`/`disable` invoke the corresponding action; `uninstall`
  runs `disable --now`, removes the unit file, then `daemon-reload` (and refuses before
  removal if `disable` fails). Every lifecycle verb supports `--dry-run` to print planned
  commands without writing or executing; failures return a clear non-zero status/JSON
  error. Missing `systemctl` is reported clearly.
- **Status/probe:** `status` reports unit path/installed state, actual vs expected unit
  digest (`unit_matches_config`), role/provider/model/alias/profile/context/port,
  resolved binary/model path and model existence, `systemctl --user show` state
  (`load_state`, `active_state`, `sub_state`, `unit_file_state`, active/enabled), and a
  loopback-only OpenAI-compatible health probe (`GET <endpoint>/models`) confirming
  reachability and model presence (`--no-probe` skips it). Pass the same `--profile` /
  `--port` / `--model-path` / `--alias` / `--extended-context` overrides used at install
  so digest comparison and health target match the installed unit. Missing binary paths
  fail status clearly; a missing model path is shown as `model_exists=false` and the
  endpoint probe still reports availability.

- **Local auxiliary roles:** embeddings/speech can be served by any local
  OpenAI-compatible server at `127.0.0.1:8081/v1`; keep one large main model resident
  unless measurements justify otherwise. Embeddings serve document search; a local
  speech server exposing `/audio/transcriptions` serves `sakura voice transcribe`.
- **Aider and other OpenAI-compatible clients:** `sakura models endpoint [ROLE]` prints
  the configured local `base_url` and exact model, for example
  `aider --openai-api-base http://127.0.0.1:8080/v1 --openai-api-key local --model <model>`.
  Pi is optional and not forked, vendored or required.

## Streaming, cancellation and deadlines

- **Streaming (default):** `sakura ask` and the gateway request SSE from the configured
  loopback OpenAI-compatible/llama.cpp provider and print answer text deltas as they
  arrive. Streamed tool-call argument fragments are reassembled and still go through the
  same strict JSON parsing, typed executor, policy/approval and independent verification.
  If a server ignores `stream: true` and returns a normal JSON completion, Sakura accepts
  it (`streamed=false`, `ttft_ms=null`); `--no-stream` forces the blocking request.
- **Visible TTFT:** human `sakura ask` writes one metrics line to stderr after completion:
  `[sakura ask] ttft=123ms total=456ms streamed=yes tokens=12`. `ttft` is measured from
  ask start to the first streamed delta of the answer-producing call (or first delta seen
  before cancel/timeout); `tokens` is the server-reported completion token count or `n/a`.
  The gateway writes chunks live and prints the same metrics line after each model ask.
- **JSON:** `sakura ask --json` emits exactly one valid JSON document (no partial chunks
  on stdout) with `status`, `answer` (partial answer for cancelled/timed_out if tokens
  arrived), `ttft_ms`, `elapsed_ms`, `streamed`, `usage`, `steps` (including per-step
  `ttft_ms`, `streamed`, `model_call_ms`), provider/model/locality and conversation ID.
- **Deadlines:** each model call is bounded by provider `timeout_s` (default 120s) and the
  overall ask is bounded by `[planner] ask_timeout_s` (default 300s) across all steps;
  the remaining ask deadline caps every call. `sakura ask --timeout SECONDS` overrides the
  overall deadline for that ask. A deadline returns status `timed_out`, exit code 124 in
  CLI, and records `timeout` in `model_calls`.
- **Cancellation:** Ctrl-C while an ask is streaming cancels only that ask, closes the
  HTTP stream promptly and returns status `cancelled` (CLI exit 130; gateway stays at the
  prompt). Streaming partial output already shown is never persisted: the conversation
  keeps the user message only (no partial assistant message) and `model_calls` records
  `cancelled` (or `timeout`); `--json` still returns the partial `answer` in the cancelled
  result. Ctrl-C at the gateway input prompt retains its previous behavior.

```bash
sakura ask "summarize this workspace"                 # streams live + stderr metrics
sakura ask --timeout 30 --json "list local ports"     # one JSON payload, overall deadline 30s
sakura ask --no-stream "blocking request"             # non-streaming (streamed=false)
```

## Contacts (local people)

Sakura keeps an explicit local contact store for the people you deal with. It is never
filled automatically from mail, calendar, browser history or shell history; you add and
edit contacts yourself. Each contact can hold aliases, emails, phones, organisation, role,
how you met, private notes (things to remember such as preferences or family), IANA
timezone, language, typical reply latency in hours, last-contacted date, birthday
(`MM-DD`), reach-out cadence in weeks, tags and a VIP flag.

`sakura contacts show REF` prints a card: title/org, contact details, how you met, last
spoke with days ago, reply latency, timezone/language, birthday, reach-out cadence and
whether it is overdue, tags and notes. `REF` can be an id, name, alias, email or phone; an
ambiguous name lists matching ids instead of guessing. `contacts search` searches names,
aliases, emails, phones, organisations, roles, how-met, notes, tags, timezone and language;
`contacts due [--within-days N]` lists contacts whose cadence is due or coming due soon;
`contacts edit` updates selected fields and `--clear FIELD` clears a field (`--email`,
`--phone`, `--alias`, `--tag` replace that list). Deletion uses secure SQLite deletion.

The gateway also accepts `contacts [list|search Q|show NAME|due]`. Read-only typed
capabilities `contacts.find`, `contacts.card` and `contacts.due` answer instant questions
such as `who is Priya`, `what is Priya's email`, `look up contact Priya`,
`who do I know at Acme` and `who should I reach out to`; they are local-only and verified by
re-reading the store. If a name is not in contacts, `contacts.card` returns not-found and
lets the question fall through to the model rather than claiming the person does not exist.

```bash
sakura contacts add "Priya Sharma" --alias Priya --email priya@example.com \
  --org Acme --role "Product lead" --how-met "met at a conference" \
  --notes "prefers tea; kids: Maya" --timezone Asia/Kathmandu --language Nepali \
  --reply-latency-hours 4 --last-contacted 2026-12-04 --birthday 05-14 \
  --cadence-weeks 2 --tag work --vip
sakura contacts show Priya
sakura contacts due
sakura contacts edit Priya --last-contacted today --clear notes
```

## PA self-health and silent-failure detection

`sakura self-health` (also gateway `self-health` and instant `is my assistant healthy` /
`is my pa alive`) is a read-only red/green check that the assistant itself is alive and
running scheduled work:

- **jobs_timer:** `sakura-jobs.timer`/`.service` installed in the user systemd dir and
  systemctl reports active + enabled (missing/inactive -> red with exact setup commands).
- **jobs_worker:** the jobs worker records `jobs.worker.last_seen` heartbeat in
  `session_state` on every `sakura jobs worker` run; green when last seen <= 180s ago.
- **model_server / embedding_server:** probes configured primary/embeddings roles through
  the normal model registry; green when reachable, red with model/base URL/detail when
  unavailable (embedding role unconfigured is green optional).
- **jobs_overdue:** active queued/scheduled/approval_required jobs past `due_at` by more
  than `--grace-seconds` (default 120) or running past timeout+grace are listed.
- **jobs_failed:** failed / verification_failed / approval_invalid jobs within
  `--lookback-days` (default 7) are listed with ids, labels and errors.
- **reminders_delivered:** every due reminder is checked for actual delivery evidence:
  succeeded requires reminder log matching the message + passed verification + (when
  notify expected) a local notification record; overdue/failed/missing-log/missing-
  notification/stuck-running are reported as silent failures with codes
  `reminder_overdue`, `reminder_failed`, `reminder_not_delivered`,
  `reminder_not_notified`, `reminder_stuck`.

```bash
sakura self-health
sakura self-health --json
sakura self-health --grace-seconds 300 --lookback-days 14
sakura jobs worker --once                # records the worker heartbeat
```

Exit code is 0 only when all seven checks are green; red prints `PA self-health: RED ...`
with the failing checks and next steps. The underlying read-only capability is
`pa.health {grace_seconds?, lookback_days?}`, verified by re-running against its recorded
`as_of`; red results still verify because they accurately report the current state.

## Nepal layer: Bikram Sambat dates, festivals and lead-up reminders

Offline Bikram Sambat (BS) conversion/formatting and a local Nepal festival/holiday
calendar, with lead-up reminder scheduling into the existing local jobs queue.

```bash
sakura nepal date                          # today's AD + BS date in English and Devanagari
sakura nepal date 2026-12-26 --json        # 2083-09-11 BS, 11 Poush 2083, ११ पुष २०८३
sakura nepal date --bs 2083-07-04 --json   # BS -> AD: 2026-10-21 (Wednesday)
sakura nepal date 2026-12-26 --locale ne   # Devanagari-first human line
sakura nepal calendar --within-days 30     # upcoming festivals/holidays with lead-up flags
sakura nepal calendar --query dashain --json
sakura nepal remind dashain --days-before 14 --time 09:00
```

- **Conversion:** BS 2000–2090 table anchored on Baisakh 1 (13 April in Gregorian leap
  years, otherwise 14 April from BS 2057; earlier years anchored back through the table).
  BS 2083 is the published official calendar; BS 2084+ conversions are provisional
  projections and say so (`bs_provisional`, `[BS 2084+ provisional calendar]` in human
  output). Dates validate real month lengths and show English + Devanagari months/digits
  and weekdays.
- **Calendar:** curated local data (no network): BS 2083 from the Ministry of Home
  Affairs public holiday list (confirmed) and BS 2084 expected festival dates (provisional
  until the official list is published). Entries carry kind (`festival`/`holiday`), scope
  (all / Kathmandu Valley / Terai / women / students), group (`dashain`/`tihar`), aliases,
  lead days, `alert_on`, `days_until`, `in_lead_window` and `is_today`. Default look-ahead
  is 90 days; `--query dashain` / `tihar` / `holi` / `losar` etc. searches the calendar;
  `--today-only` answers "is today a holiday in nepal". Output reports coverage
  BS 2083–2084 and sources.
- **Capabilities & instant answers:** read-only local-only shelf capabilities
  `nepal.date {date?, bs_date?}` and `nepal.calendar {within_days?, query?,
  today_only?}`, verified by re-deriving/re-running for the recorded date. Instant
  examples: `what is today's nepali date`, `what is 2026-12-26 in bikram sambat`,
  `what is 2083-09-11 in english date`, `when is dashain`, `when is holi`,
  `what festivals are coming up`, `is today a holiday in nepal`.
- **Gateway:** read-only `nepal`, `nepal date [DATE|--bs DATE]`, `nepal calendar [DAYS]`,
  `nepal festival NAME`, `nepal today`.
- **Lead-up reminders:** `sakura nepal remind EVENT` schedules one normal local jobs
  reminder for the next matching festival, at `EVENT_date - days_before` (default: the
  festival's lead time, e.g. 14 days for Dashain/Tihar) at local time `--time` (default
  09:00). The message includes the countdown, weekday, AD and BS date and marks a
  provisional date. Past lead times, bad times and unknown names fail clearly; the
  existing `sakura jobs worker` delivers it. Nothing is scheduled automatically.
- The Nepal layer itself adds no database migration or export schema change.

## Local folder watchers (metadata-only inbox)

Watch explicit local folders and get a local inbox of files that are new, changed or
missing. **Nothing runs in the background** — the owner adds folders and runs
`sakura watchers scan` explicitly (or schedules it as a local job). Scans read directory
**metadata only** (name, size, mtime); file contents are never opened, hashed or stored.
Hidden files/folders, symlinks, ignored heavy folders and sensitive paths (`.ssh`,
`.gnupg`, `.aws`, `.config/sakura`, etc.) are skipped; the filesystem root, the whole home
folder and system folders are refused; limits are 5000 files and depth 8 per scan.

```bash
sakura watchers add Downloads ~/Downloads --pattern "*.pdf" --pattern "*.txt"
sakura watchers scan Downloads         # first scan is a baseline (no events for old files)
# create/edit/delete files...
sakura watchers scan                   # records new/changed/missing events
sakura watchers inbox                  # verified read-only watchers.inbox capability
sakura watchers ack 1                  # or: sakura watchers dismiss 1
sakura watchers edit Downloads --notes "tax papers" --recursive
sakura watchers pause Downloads; sakura watchers resume Downloads
sakura watchers delete Downloads       # removes folder, snapshot and events (secure vacuum)
```

- **Scan behavior:** the first scan of a folder records matching files as a baseline with
  no events. Later scans compare `(size, mtime_ns)` per relative path: unseen path →
  `new`, changed metadata → `changed`, missing snapshot path → `missing` (size null) and
  removed from the snapshot; rescanning does not duplicate pending events. Scan-all skips
  paused folders and reports per-folder errors (specific scan raises); CLI exits 1 on
  errors. `--recursive` includes subfolders; `--pattern` matches file names (or rel_path
  when the glob contains `/`).
- **Events:** states `new`/`acknowledged`/`dismissed`; `watchers inbox` lists pending
  events via the executor capability (audit + provenance + independent verification);
  `watchers show REF` shows a folder and its pending events.
- **Instant answers / capability:** read-only local-only shelf capability
  `watchers.inbox {folder?, limit?, folders_only?}`, verified by re-reading and comparing
  the payload. Instant examples: `what new files are in my watched folders`,
  `what arrived in my watched folders`, `what files changed in my watched folders`,
  `check my watched folders`, `watcher inbox`, `what are my watched folders`,
  `list my watched folders`, `what folders am I watching`.
- **Gateway:** read-only `watchers` / `watchers list`, `watchers inbox [FOLDER]`,
  `watchers show NAME`.
- **Data bundle:** `data export` (now v11) includes `watched_folders`, `watched_files`
  and `watcher_events`; `data delete --scope watchers|all` previews/secure-deletes;
  restore merges/replaces atomically with validation (duplicate folder names and orphan
  folder references refused); `data verify` validates watcher rows and reports watcher
  counts. Migration 16 added watcher tables.

## Goals, progress updates and weekly review

Keep explicit local goals with area, horizon, optional target date, progress 0–100,
notes, status (`active`/`paused`/`done`/`dropped`) and a progress-update history. No model
or network is needed; a deterministic weekly review pulls together goals, commitments,
waiting replies, renewals, captures, watched folders and the local calendar.

```bash
sakura goals add "Run 5k" --area health --horizon month --target 2027-01-01 --progress 20
sakura goals update 1 --progress 45 --note "3 runs done"
sakura goals list                      # active goals with progress/target due states
sakura goals list --within-days 7 --json
sakura goals show 1                    # includes update history
sakura goals edit 1 --notes "longer runs" --target ""
sakura goals done 1 | pause 1 | resume 1 | drop 1 | reopen 1 | delete 1
sakura review weekly --on 2026-12-26   # verified read-only review (defaults to today)
```

- **Goals:** areas `health`, `work`, `finance`, `learning`, `relationships`, `personal`,
  `other` (aliases like `money`/`career`/`study` work); horizons `week`, `month`,
  `quarter`, `year`, `someday` (aliases `weekly`/`monthly`/`quarterly`/`yearly`/`annual`
  work). Derived fields: `days_until_target`, `overdue_days`, `target_state`
  (`none`/`overdue`/`today`/`soon`/`later`), `update_count`, `last_update_at`,
  `stale_days`, `needs_attention`. `goals update` requires `--progress` and/or `--note`,
  appends a timestamped update and updates progress/updated_at; dropped goals refuse
  updates; `goals edit` changes metadata (progress via update); delete removes history and
  secure-vacuums.
- **Capabilities & instant answers:** read-only local-only shelf capabilities
  `goals.list {status?, area?, horizon?, within_days?}` and `review.weekly {on?}`, verified
  by re-running for the recorded `as_of` and comparing the payload. Instant:
  `what are my goals`, `show my goals`, `how are my goals going`,
  `what goals are due this week`, `what are my paused goals`, `what goals did I finish`,
  `weekly review`, `do my weekly review`, `how did my week go`,
  `what should I focus on this week`.
- **Weekly review:** trailing 7-day window (`from = as_of - 6 days`) for done/updated
  highlights and next-7-day horizon for upcoming deadlines/events. Sections: `goals`
  (counts, active, overdue, due soon, done/updated this week), `commitments` (open,
  overdue, due within 7 days, done this week), `waiting` (open, overdue, items),
  `renewals` (radar due/expired), `captures` (inbox count/items), `watchers` (folders,
  pending, events), `calendar` (events in next 7 days), `focus` (ordered actionable lines,
  capped at 8 with `focus_total`), `highlights`. Human output is a verdict-first report:
  heading, one line per section, **Focus**, **Highlights** and verification.
- **Gateway:** read-only `goals [list|show ID|due]` and `review [weekly]`.
- **Data bundle:** `data export` (now v11) includes `goals` (with each goal's `updates`
  history); `data delete --scope goals|all`; restore validates/merges/replaces atomically;
  `data verify` validates goal rows and reports `goals`. Migrations are now 19.

## Daily brief

A strictly read-only deterministic brief for today and a short upcoming window (default
3 local days), aggregating existing local stores with no model or network call.

```bash
sakura brief                            # today + next 2 days
sakura brief --days 1                   # today only
sakura brief --on 2026-12-26 --days 3
sakura brief --on 2026-12-26 --json
```

- **Capability:** read-only local-only shelf capability `brief.daily {on?, days?}`
  (`on` local date YYYY-MM-DD default today; `days` 1–14 default 3; window is
  `on..on+days-1`). Re-run verified against the recorded `as_of` and `window.days`;
  changes to inputs fail verification. Nothing is written, including no approval expiry
  cleanup (pending approvals are read by stored status).
- **Sections:** `calendar` (events overlapping window, sorted, `today_count`),
  `reminders` (active queued/scheduled/running/approval_required/paused reminders
  classified overdue/today/upcoming by local due date), `commitments` (open; overdue,
  due today, upcoming in window), `goals` (active; overdue, due today, due in window),
  `waiting` (open replies, overdue), `renewals` (radar due/expired), `mail` (unread
  triage counts + top needs-you items, no body excerpt), `captures` (inbox count + top
  suggestions), `watchers` (folder count, pending events), `wellbeing` (checked in today,
  streak, latest score summary, 7-day averages — notes never included), `approvals`
  (pending count + top rows), and `focus` (ordered actionable lines capped at 12 with
  `focus_total`). Each list is capped at 10 with totals alongside.
- **Instant answers and gateway:** examples `daily brief`, `morning brief`,
  `show my daily brief`, `what should I do today`, `what is on today`, `brief me`,
  `start my day`, `what is on my plate today`; gateway read-only `brief` (default 3
  days), `brief today`, `brief week`, `brief DAYS` (1–14).
- **No storage change:** no new tables/bundle fields and no writes; migration stays 19 /
  data bundle v11.

## Coding with pi

```bash
sakura code setup                     # once: installs pi, about 165 MB
cd ~/projects/thing && sakura code    # opens pi in this folder
sakura code "make the tests pass"     # starts with a task
sakura code -- --continue             # goes on with this project's last session
sakura code --allow-read ~/notes --net
```

Pi works in that folder without asking. The rest of your home folder is hidden, and there is no network. For anything else it
asks through Sakura, and you see the exact command first. It can search your notes and documents. Commit before a big task: it may
change any file in the folder. Rules and limits: [SPEC-code.md](rebuild/SPEC-code.md).

## Spending summary

A strictly read-only deterministic summary of local expenses captured through the
capture inbox. Expenses are grouped by currency with no exchange-rate conversion; the
window is compared with the immediately preceding equal-length window using exact
Decimal arithmetic (2-decimal strings).

```bash
sakura spending                          # last 30 local days ending today
sakura spending --days 7                 # last 7 days
sakura spending --on 2026-12-26 --days 7 --currency NPR
sakura spending --on 2026-12-26 --days 7 --json
```

- **Capability:** read-only local-only shelf capability `spending.summary {days?, on?,
  currency?}` (`on` local date YYYY-MM-DD default today; `days` 1–366 default 30;
  `currency` optional 3-letter code, case-insensitive). Output includes window and
  `previous_window`, `count`, `currencies` sorted by code (total, count, average, today
  total/count, previous total/count, signed delta, up/down/same direction, largest
  expense), and up to 10 `recent` entries newest first (id, amount, currency, note,
  spent_on, source). Currencies with previous spending but none in the current window
  still appear with 0 current, null average and a down delta. Re-run verified with
  recorded `as_of`/`days`/`currency`; changes fail verification.
- **Human output:** `Spending — last N day(s) ending DATE` (+ currency filter), one line
  per currency (`CODE: total across count expense(s) (average ...); today ...; previous N
  day(s): ... (up/down X)`), largest line, and `Recent:` lines; no matching expenses
  prints guidance and the capture example.
- **Instant & gateway:** examples `spending summary`, `show my spending summary`,
  `how much did I spend`, `how much did I spend today` (1 day), `how much did I spend
  this week` (7 days), `how much did I spend in the last 30 days` (30 days), `what did I spend on
  recently`, `my expenses summary`, `spending trend`; gateway read-only `spending` (30
  days), `spending today`, `spending week`, `spending month`, `spending DAYS` (1–366).
- **No storage change:** reads the existing `expenses` table only; migration stays 19 /
  data bundle v11.

## Action ledger and trust levels

A read-only view over what Sakura already recorded: audit actions, approval requests,
undo history and jobs, plus a trust-level view of every registered capability. It adds
no tables and changes no approval/undo/job/audit records (only the normal executor audit
entry for the view invocation itself).

```bash
sakura ledger                          # last 7 local days: actions, approvals, undo, jobs
sakura ledger --days 1                 # today only
sakura ledger --on 2026-12-26 --capability calendar.add_event --status succeeded
sakura ledger --since 2026-12-20 --until 2026-12-26 --limit 20
sakura ledger --approvals              # approval counts + pending list only
sakura trust                           # observe / confirm / owner-only levels + history
sakura trust --json
```

- **Windows:** `--on DATE` (single local date, alone), `--days N` (1–365 local days
  ending today, default 7, 1 = today), or `--since/--until` inclusive local dates
  (`until` defaults today, `since` defaults `until - 6 days`). Filters: `--capability`,
  `--actor user|model`, `--status`, `--limit` (1–200). Timestamps are stored UTC and
  assigned to local dates using the computer's timezone.
- **Ledger contents:** matching actions (id, times, capability, actor/source,
  policy_decision, status, approval id, verification passed/message, redacted error, risk,
  mutating, approval_required, linked undo state) with status/mutating/actor counts;
  approvals all-time counts + pending requests (capability, actor/source, created/expires,
  args digest, preview effect/mutates) + requests created in window; undo counts + active
  entries; jobs counts by state + active jobs (label only: capability/reminder/command
  basename) + failed jobs finished in window. Raw arguments and output are never shown;
  errors/summaries are redacted and truncated.
- **Trust levels:**
  - **Observe** — local read-only (`risk == {"read"}`, not always-approval/alone): runs
    without approval for user and local model.
  - **Confirm** — local mutating capabilities: exact-argument approval required.
  - **Owner-only** — special rights, external/off-computer, destructive/irreversible or
    always-approval/alone capabilities: exact approval every time; `alone` cannot run in
    jobs/tasks.
  - Per capability: trust level, risks, local-only/on-shelf/always-approval/alone flags,
    `runs_without_asking`/`requires_approval`, audit uses/succeeded/failed/denied/
    approval_required/last_used_at, pending approvals, approvals used, active undo, active
    jobs. Counts/groups plus guardrails: exact-argument digest, single-use approvals,
    approval TTL, audit hash-chain ok/records, and current web/browser/screen modes.
- **Capabilities & instant answers:** read-only local-only shelf capabilities
  `ledger.actions {on?, days?, since?, until?, capability?, actor?, status?, limit?,
  approvals_only?}` and `trust.levels {}`, verified by re-running against the recorded
  window/records and comparing the payload. Instant: `what did sakura do today`,
  `what did sakura do recently`, `action ledger`, `what actions did sakura take`,
  `what is waiting for my approval`, `pending approvals`, `what are sakura's trust
  levels`, `what can sakura do without asking`, `what needs my approval`.
- **Gateway:** read-only `ledger [today|week|approvals]` and `trust`.
- Read-only view notes: approvals are shown by stored status (expiry cleanup is not run
  by the view; use `approvals list`/CLI), and trust levels report the existing fail-closed
  policy without adding auto-approval overrides.

## Wellbeing check-ins and trend summaries

Explicit local daily check-ins and deterministic trend summaries. Self-reported only: no
model, network, wearable or medical advice; notes never appear in trend output.

```bash
sakura wellbeing add --mood 4 --energy 3 --sleep 7.5 --stress 2 --note "good day"
sakura wellbeing add --date 2026-12-20 --mood 3 --energy 2 --sleep 6.5 --stress 4
sakura wellbeing list --from 2026-12-20 --to 2026-12-26
sakura wellbeing show 2026-12-20
sakura wellbeing edit 2026-12-20 --stress 3 --energy none --note "better"
sakura wellbeing trend --days 7 --on 2026-12-26
sakura wellbeing delete 2026-12-20
```

- **Check-ins:** one per local date; `--date` defaults today and accepts `today`,
  `yesterday` or `YYYY-MM-DD`. `mood` (1–5) is required; `energy` (1–5), `sleep_hours`
  (finite 0–24), `stress` (1–5) and `note` (<=2000 chars) are optional; duplicates refuse
  with a hint to `edit`. `show` accepts a date or id and prints notes; list JSON uses a
  240-char note summary; delete is a secure vacuum.
- **Trend summary:** window of `--days` local dates (1–365, default 14) ending `--on` (or
  today), compared with the immediately preceding equal-length window. Reports count,
  missing days, coverage %, current consecutive-day streak ending at the window end,
  latest summary, ascending entry summaries (no notes), averages (mood/energy/sleep/stress
  to 2 decimals), previous-window averages and deltas. Human output: `Wellbeing — last N
  day(s) ending DATE: ...`, one line per available metric with up/down/same delta, and a
  `Latest DATE: ...` line; no check-ins prints guidance to add one.
- **Capability & instant answers:** read-only local-only shelf capability
  `wellbeing.trends {days?, on?}`, verified by re-running with the recorded `to_date` and
  `days`. Instant examples: `wellbeing trends`, `show my wellbeing trend`,
  `wellbeing check-in summary`, `how have I been feeling`, `how is my mood`,
  `how are my energy levels`, `how have I been sleeping`, `how is my sleep`,
  `how am I doing this week`, `how have I been this week`.
- **Gateway:** read-only `wellbeing` / `wellbeing list`, `wellbeing show DATE|ID`,
  `wellbeing trend [DAYS]`.
- **Data bundle v10:** `data export` adds `wellbeing` (check-ins incl. notes/timestamps,
  unique dates); `data delete --scope wellbeing|all`; restore validates/merges by date/
  replaces atomically; `data verify` validates wellbeing rows and reports `wellbeing`.
  Migrations are now 19.

## Records: bills, habits, medicine, warranties, decisions

One place for everything that has a date or a log. `sakura records kinds` shows every kind and its fields.

```bash
sakura records add bill Internet amount=1500 currency=NPR --due 2027-01-05   # comes back every month
sakura records add habit Walk
sakura records add medicine Iron dose=1 stock=30
sakura records add decision "Use SQLite" why="no server to run"              # asks you again in 90 days
sakura log internet 1500                 # paid
sakura log walk --on yesterday
sakura records                           # what is late, due or coming up
sakura records list habit
sakura records show internet             # with its log
sakura records edit internet amount=1700
sakura records unlog 12                  # take one entry back
```

Or ask: "what is due this week", "when was my last haircut", "who owes me money", "what is my net worth". Dates can be
`2027-01-05`, `tomorrow`, `+10d` or `'BS 2083-09-21'`. Everything stays on this computer. Details:
[SPEC-records.md](rebuild/SPEC-records.md).

## Tasks, a plan for the day and the focus timer

```bash
sakura todo add "Call the bank" --minutes 10 --context phone --due tomorrow
sakura todo                              # what can be done now
sakura todo next --minutes 15            # what fits into 15 minutes
sakura todo later "Call the bank" +3d    # or: someday
sakura todo done "Call the bank"
sakura todo plan                         # tasks put into the free time of today
sakura focus start "Tax form" --for 25m  # nothing pops up until then
sakura focus stop
sakura focus spent --days 7              # where the time went
sakura quiet 2h                          # keep notifications off the screen; sakura quiet off
```

Or ask: "what can I do in 15 minutes", "plan my day", "is my week too full", "what did I spend my time on". Details:
[SPEC-focus.md](rebuild/SPEC-focus.md).

## Looking back, and everything about somebody

```bash
sakura about Priya                       # what is open with them first, then the rest
sakura history search passport           # notes, mail, events, promises, records and documents at once
sakura history day yesterday
sakura history years                     # around this day in other years
sakura history review                    # this month; also: year, last month, 2026-11, 2025
sakura journal "Finished the wall."
sakura evening                           # what is done, what is left, three questions for the journal
```

Or ask: "what do I know about Priya", "what did I do yesterday", "on this day", "how was my month", "year in review". Every line names
where it is from. Details: [SPEC-history.md](rebuild/SPEC-history.md).

## Money ahead, sheets and templates

```bash
sakura records add budget Food amount=15000 currency=NPR words="food groceries momo"
sakura money                             # budgets this month
sakura money outlook --days 60           # bills, subscriptions and debts ahead
sakura money unusual                     # charged twice, or much more than usual
sakura template trip "Pokhara"           # a ready checklist; sakura template alone lists them
sakura sheet emergency                   # also: doctor, inventory, trip
sakura sheet doctor --days 60 --out ~/doctor.md
```

Or ask: "how is my budget", "what bills are coming", "was I charged twice". Details: [SPEC-money-sheets.md](rebuild/SPEC-money-sheets.md).

## More from mail, and before a meeting

```bash
sakura mail me you@example.org           # once: which addresses are yours
sakura mail brief 12                     # the thread of mail 12: decided, not answered, dates
sakura mail papers                       # receipts, bills, tickets, invitations
sakura mail promises                     # not in your list yet; --take 1 adds the first
sakura mail newsletters                  # unread automatic mail by sender
sakura mail rest 12 +3d                  # out of the queue until then, or until an answer
sakura mail signatures                   # phones and roles your contacts do not have yet
sakura mail notes                        # mail to yourself: "todo: ..." goes to the capture inbox
sakura records add template Quote subject="Quote {invoice_no}" text="Hi {first_name}, here is the quote."
sakura mail template Quote --to Priya invoice_no=12
sakura mail away until 2027-01-05        # then: sakura mail away drafts
sakura records add place Office minutes=25
sakura contacts same                     # contacts that may be one person
```

Or ask: "prepare my next meeting", "when do I have to leave", "did any mail bounce". Replies become drafts; nothing is sent. Details:
[SPEC-post.md](rebuild/SPEC-post.md).

## This computer

```bash
sakura machine                # what is wrong, what changed since yesterday, when a disk is full
sakura machine network        # connection, router, names or provider: where the trouble is
sakura machine updates        # waiting updates, security ones, restart
sakura machine clean          # what takes room, with the command that clears it; deletes nothing
sakura machine keys           # age and end of SSH and GPG keys
sakura machine timers         # timers and containers
sakura machine servers        # programs you started from a folder that still listen
sakura machine cert example.org   # when a site's certificate ends; connects to that site
```

Each `sakura machine` keeps one small reading. The disk forecast needs three of them over at least two days. Details:
[SPEC-machine.md](rebuild/SPEC-machine.md).

## One screen, and looking after what you keep

```bash
sakura dash                              # events left today, next tasks, what is due, approvals
sakura keep stale                        # tasks, habits, lists and goals without a sign of life
sakura keep notes                        # double notes, notes that end soon
sakura keep papers ~/Documents           # papers whose file name says when they end
sakura keep old ~/Documents --years 7    # files nobody changed for years; moves nothing
sakura keep together Priya --minutes 45  # times within everybody's working day
sakura keep map                          # what Sakura keeps about you, and where
sakura keep why                          # why the last action was done
sakura records add word Kathmandu not=Katmandu    # the check before sending puts it right
sakura bookmarks                         # folders of Firefox bookmarks; --folder NAME --take reads one in
```

Details: [SPEC-upkeep.md](rebuild/SPEC-upkeep.md).

## Weather, air, exchange rates, and pages to read later

```bash
sakura feeds                             # which feeds there are, the address each one asks, on or off
sakura feeds on weather                  # weather, air, rates, support; each is off at first
sakura feeds show air
sakura feeds off air                     # also forgets what came
sakura pages save https://example.org/article    # keep its text for reading without a connection
sakura pages find "solar panels"
sakura pages show 12
```

Then ask: "will it rain tomorrow", "do I need a mask today", "convert 100 USD to NPR". Details: [SPEC-feeds.md](rebuild/SPEC-feeds.md).

## Reminders and rules

```bash
sakura remind "call home" at 18:00       # also: in 20m, tomorrow 9:30; --every 1d; without words, what is coming
sakura remind "pay rent" at 9:00 --nag 30m   # asks again, up to five times, until Done
sakura clip                              # what the copied text is good for; `sakura clip on` offers it after each copy
sakura tray on                           # an icon: what is next, a note, quiet; yellow when something needs you
sakura rules template > ~/.config/sakura/rules.toml
sakura rules check                       # what each rule would do now, without doing it
sakura rules log                         # what fired, what was held back, and why
```

A rule says when (a time, an event, new mail, something due, a new file in a watched folder, disk, battery, a failed service, a network, air,
an exchange rate) and what to do: tell you, note a task, or look something up. A rule can only read. A reminder has buttons: Done, in 10 minutes, in an hour, tomorrow. Details: [SPEC-rules.md](rebuild/SPEC-rules.md).

## Papers: filing, attachments, claims, forms

```bash
sakura file ~/Downloads/scan.pdf         # where it belongs and under which name; --yes moves it, `sakura undo` takes it back
sakura file --mail 12 --yes              # save the attachments of a mail
sakura claim "Washing machine" --reason "It leaks since Monday" --with photo.jpg
sakura forms                             # what forms ask for, and what you have not written down
```

Details: [SPEC-filing.md](rebuild/SPEC-filing.md).

## GitHub and incidents

```bash
sakura ci                                # why the checks are red: first error, since which commits, whether a test wavers
sakura prs                               # open pull requests of your named repositories, by what they wait for
sakura incident "Shop is down" --unit shop.service   # a page with errors, commits and alerts in order, and what a report has to answer
```

The first two ask GitHub with your `gh` login and change nothing there. Details: [SPEC-forge.md](rebuild/SPEC-forge.md).

## Phone, other computers, backups

```bash
sakura phone                             # paired devices; `sakura phone use NAME` lets alerts go there, `off` ends it
sakura remind "call home" 20m --phone    # on the phone too. With --nag it goes there by itself from the second time on
sakura send photo.jpg phone              # or to a computer of remote.toml, where the copy is compared
sakura records add backup Laptop path=/mnt/disk/backup days=2
sakura backups                           # how old they are; `sakura backups prove Laptop` reads the newest one back
sakura up                                # is everything up after a start
```

The phone is reached with KDE Connect in your own network. Details: [SPEC-devices.md](rebuild/SPEC-devices.md).

## Deadlines, the last time, lakh and crore, mail to yourself

```bash
sakura deadlines --days 60               # records, promises, goals, renewals, awaited answers, and days read in mail, notes and documents
sakura lasttime deploy the website       # what you wrote down, finished or ran about it; Sakura does not read the shell history
sakura lakh 1234567                      # 12,34,567 (12 lakh 34 thousand 567), also from `2.5 crore`; rupees are now grouped so everywhere
```

A mail from one of your own addresses (`sakura me ADDRESS`) whose subject begins with `todo:`, `note:`, `expense:`, `remind:` or `event:` lands in `sakura capture inbox`,
and nothing is done with it before you accept it there. Details: [SPEC-dues.md](rebuild/SPEC-dues.md).

## Say what happened

```bash
sakura ask "remind me to call mum at 7 this evening"
sakura ask "I spent 350 rupees on a taxi"          # wrong? sakura capture expenses --drop ID
sakura ask "put milk powder on my shopping list"
sakura ask "move the gate to monday"
sakura ask "move the dentist to wednesday same time"   # also: cancel the team call; what's on this week
sakura ask "forget my blood group"       # a note; "actually I didn't take my cetirizine" takes back the entry
sakura ask "I want to read 12 books next year"
sakura ask "Asha got a new number, 9851000002"      # the old one stays behind it
sakura ask "cancel my film subscription"            # in your records; the company still has to be told
sakura ask "make the plumber reminder tomorrow at 9"  # or: cancel the plumber reminder
sakura ask "find the pdf I downloaded yesterday"
sakura remind "buy cake" "friday 9am"               # also tonight, tomorrow morning
sakura ask "where did I put my passport?"           # the place of an `item` record comes before files
```

Each change is shown and waits for your approval: `y` shows exactly what would happen and asks once more, `n` drops it. Details: [SPEC-doing.md](rebuild/SPEC-doing.md).

## From the phone, shared lists, Nepali, advisories, mailing lists

```bash
sakura phone inbox ~/Phone               # what the phone shares into this folder is taken: sounds, photos, text line by line; `off` ends it
sakura phone buttons                     # what to enter in KDE Connect for Done, Later and What is next on the phone
sakura board Shopping --add milk --send  # a list as a plain file; shared back, what is new or ticked there comes in
scripts/install-nepali.sh                # once: Nepali text and English speech recognition, on this computer (1 GB)
sakura capture add "भोलि बिहान ९ बजे औषधि खान सम्झाऊ"
sakura say "नमस्ते"                       # read aloud
sakura advisories shop --tasks           # known security problems of its packages; `sakura advisories on` looks once a week
sakura mail newsletters --leave news@shop.example
```

Package names and versions go to osv.dev, and only those from public registries. Leaving a list tells the sender that your address is read, so
each one is asked. Details: [SPEC-outside.md](rebuild/SPEC-outside.md).

## Time for a task, birthdays, the month in money, what was deployed

```bash
sakura slot 45 tax form --by friday      # free times before then; `--take 1` puts one into the calendar
sakura journal --draft                   # a page from what the day left behind; `--draft --yes` writes it down
sakura birthdays                         # `--letter Asha` puts a draft into the outbox
bash scripts/install-faces.sh            # once, 270 MB: find people in photos, on this computer only
sakura faces look                        # then: sakura faces groups, sakura faces name NAME PHOTO, "show me photos with NAME"
sakura faces forget --all                # delete everything about faces
sakura logs keep 90                      # delete technical logs after 90 days; off keeps them for good
sakura shelve                            # finished downloads into Pictures by month, Videos and Music; asks first, ?undo
sakura machine clear pip                 # or uv, pnpm, trash ...; asks first. What there is: sakura machine clean
sakura feeds on towns                    # then: how is the weather in Pokhara
sakura repos tag minor --yes --push      # version, commit, tag, and both to the server
sakura month 2026-11                     # spending next to the month before, dearer and unusual charges, subscriptions by the year
sakura deploys web --days 90             # what was changed on other computers
sakura sick friday --move                # also moves the tasks that fall due meanwhile
```

Days can be given as `friday` everywhere. Details: [SPEC-closing.md](rebuild/SPEC-closing.md).

## Off limits, sealed notes, the free computer, offline

```bash
sakura never ~/Documents/Divorce         # Sakura no longer opens, indexes or lists it; words work too: sakura never "project falcon"; `--off`
sakura seal "March, bad week"            # type it, Ctrl+D: only your age key can read it; `sakura seal` lists, `sakura unseal 1` reads
sakura remote pick train --look          # which computer has the most free GPU memory; without --look it runs the declared command there and asks first
sakura jobs submit --online --exec --verify-argv '["true"]' -- rsync -a a/ box:b/    # waits until there is a network; jobs on other computers always do
sakura jobs submit --capability remote.fleet --every 7d    # a report on all computers each week
sakura trip Annapurna --sheet trip.md    # a page for the pocket or for somebody at home
```

Your list is `never.txt` next to `config.toml`. Drafts with one of its words fail the check before sending, and pop-ups with one only say that something private came.
Details: [SPEC-limits.md](rebuild/SPEC-limits.md).

## Ask for it in plain words

These need no command and no model: "what does my week look like", "are my backups ok", "when is VAT due", "what have I done for my goals",
"what did I learn about docker", "what matters today", "which reminders do I ignore", "is my calendar in order", "what do my watched pages say",
"how warm did this computer get", "which subscriptions got more expensive".

## Fewer messages, a trial of rules, goals, old papers

```bash
sakura mute "disk is" --days 30          # not shown any more, but kept in `sakura jobs notifications`; `--off` ends it
sakura trial on 7                        # for a week your rules only note what they would do; `sakura trial good 3 4`, `bad 5`, `off`
sakura evidence                          # what you did for each goal this week, from what is written down anyway
sakura buddy 3 --every 7d                # be asked about one goal; `--off` ends it
sakura retire ~/Documents/Old --years 7  # lists files nobody changed; `--yes` moves them to the trash, `sakura undo` brings them back
```

A long job on another computer runs as a job here: `sakura jobs submit --capability remote.HOST.COMMAND --args '{}'`, and `sakura jobs` shows its result.
Details: [SPEC-steady.md](rebuild/SPEC-steady.md).

## Read for me, and one window for all

```bash
sakura paper lease.pdf "how much notice do I have to give"   # answer, with passages and their pages
sakura pages short 12                    # a kept page in short
sakura pages clip ADDRESS battery life   # only the passages with these words, as highlights
sakura try make test                     # runs it; when it fails: why, what to try, and how it was solved before
sakura palette                           # search all that is kept and all commands, and open what you choose
```

The model on this computer reads. Every passage it names is looked up in the text, and an answer without one is marked as not proven.
Details: [SPEC-reading.md](rebuild/SPEC-reading.md).

## Tasks that come back, a release

```bash
sakura todo add "Print the form" --only HomeWifi      # hidden until this computer is on that network, or has that name
sakura todo add "Sign the lease" --waiting Priya       # comes back when a mail from Priya is in the local mail index
sakura repos tag minor                                 # shows version, notes and what is in the way; `--yes` commits and tags, pushes nothing
```

Details: [SPEC-comeback.md](rebuild/SPEC-comeback.md).

## Routines from words, your sites, before a trip

```bash
sakura every friday 17:00 "what is due" "call home"   # shows the rules it would write; `--yes` puts them into rules.toml
sakura records add site example.org domain_until=2027-05-01
sakura sites                             # asks each named site for its certificate; the end shows up in what is due
sakura nudges Pokhara --yes              # papers, packing, check-in, when to leave
sakura template paperwork "New passport" # a checklist for an office
```

Details: [SPEC-hints.md](rebuild/SPEC-hints.md).

## Pages to watch, entries from a file

```bash
sakura watch add Laptop https://shop.example/laptop --find "Price" --below 90000
sakura watch add Release https://project.example/releases --hours 12
sakura watch                             # what each said last; `now`, `again` and `drop` with its name
sakura take Weight weight.csv            # entries of a record from a CSV file; `--yes` keeps them
sakura dearer                            # subscriptions that cost more than the time before
```

Only the address you give is asked, and nothing is sent with it. A site that refuses is not asked again. Details: [SPEC-onpages.md](rebuild/SPEC-onpages.md).

## Pictures, receipts, media

```bash
sakura scan whiteboard.jpg               # keeps its text, so that searches find it
sakura receipt esewa.png                 # amount, day, shop and number of the payment; `--yes` makes it an expense, once
sakura media ~/Videos                    # photos by month, copies, videos without subtitles, unfinished downloads
sakura machine heat                      # how warm this computer got each day
```

Text is recognised on this computer. Details: [SPEC-pictures.md](rebuild/SPEC-pictures.md).

## The days ahead, meetings, old notes

```bash
sakura ahead                             # seven days: events, what is due, holidays, what is too tight
sakura calendar check                    # duplicates, events that cannot be read, series that ended; changes nothing
sakura after Standup --decided "Ship on Monday" --todo "Write the notes"
sakura again database migration          # old lessons, decisions and notes that fit; without words, those that fit your tasks
sakura links                             # people, projects and places, and what names them
sakura everywhere passport               # all stores, saved pages and past conversations
sakura top 4 9 12                        # what matters tomorrow; `sakura dash` shows it then
```

Repeating events are shown one by one, 400 days back and ahead. Details: [SPEC-threads.md](rebuild/SPEC-threads.md).

## Rounds, what if, tax dates

```bash
sakura rounds start "Tax form" --check   # four times 25 minutes with pauses; `sakura rounds stop` logs the time without the pauses
sakura whatif 2027-01-08 10:00 2h        # what one more event would do to that day; `sakura whatif tomorrow off`
sakura tuning                            # which reminders you act on, and which to drop or move
sakura taxdates --keep                   # the next usual tax dates of Nepal, put into what is due
sakura records add bill Rent --due "10 Poush"
```

Details: [SPEC-rounds.md](rebuild/SPEC-rounds.md).

## Trips, invoices, a tax year, a sick day

```bash
sakura records add trip Pokhara from=2027-01-10 until=2027-01-14 place=Pokhara
sakura trip                              # dates, events, tickets from mail, packing, papers that end too early, spending
sakura trip all                          # where you have been
sakura missed                            # what came in and fell due while you were away
sakura records add invoice 2026-14 client=Priya amount=50000 currency=NPR --due +30d
sakura log 2026-14 20000                 # a part was paid
sakura invoices                          # what is open; --remind 2026-14 writes a draft
sakura year 2082/83                      # spending by budget, paid invoices, receipts; Nepal's year or 2026
sakura sick                              # away drafts, quiet for today, what to move; `sakura sick off`
sakura prompt                            # the running timer or an event within the hour, for your shell prompt
```

Details: [SPEC-journeys.md](rebuild/SPEC-journeys.md).

## Your repositories

```bash
sakura repos add ~/code/atlas            # name a repository once
sakura repos                             # branch, changes, to push, old branches, TODO
sakura repos week                        # your own commits
sakura repos release atlas                 # release notes since the last tag
sakura repos review                      # this branch before a review
sakura repos handover atlas
sakura repos tidy atlas                  # delete finished branches, after you said yes
sakura records add fix "Missing wheel" error="No module named wheel" fix="pip install wheel"
sakura seen "ModuleNotFoundError: No module named 'wheel'"
sakura records add benchmark "Cold start" unit=ms
sakura log "Cold start" 420              # says how it compares with the last run
```

Git is only read and never asked over the network. Details: [SPEC-repos.md](rebuild/SPEC-repos.md).

## Unified capture inbox

Quickly capture anything locally now and triage it later. Capturing only stores the text
plus a deterministic suggestion; nothing else is created until you accept/route it.

```bash
sakura capture "todo: call Priya by Friday"
sakura capture "remind: stretch @ 2030-01-01T09:00:00+00:00"
sakura capture "note: remember the milk"
sakura capture "event: Team meeting @ 2030-01-02 10:00-11:00 UTC"
sakura capture "expense: 450 NPR lunch on 2026-12-25"
sakura capture inbox
sakura capture accept 1                 # triage using the suggested destination/fields
sakura capture route 2 reminder --at "tomorrow 09:00"
sakura capture route 4 event --start 2030-01-02T10:00 --end 2030-01-02T11:00 --tz UTC
sakura capture expenses
```

Prefixed forms (`todo:`, `remind:`/`reminder:`, `note:`, `event:`, `expense:`) are
parsed deterministically: todo deadlines use the commitments date resolver; reminders
accept `TEXT @ WHEN`, `in 10m`, `at tomorrow 09:00` or ISO (missing time requires `--at`
when routing); events accept `SUMMARY @ YYYY-MM-DD HH:MM[-HH:MM] [TZ]` or leading
date/time then summary (end defaults start + 1h); expenses parse amount/currency/note and
optional `on YYYY-MM-DD` (default currency NPR). Simple unprefixed heuristics handle
`remind ...`, `todo ...`, `<currency><amount>` expenses, otherwise note.

Routing writes into real destinations: **todo** → commitments store (`source=capture`);
**reminder** → jobs/reminders (scheduled local reminder); **note** → explicit user memory
(`source=capture`); **event** → local ICS calendar; **expense** → local `expenses` record
listed by `sakura capture expenses`. Failed routing leaves the capture in the inbox.
`drop ID` drops an inbox item; `delete ID` securely removes the capture row.

**Quick-capture hotkey:** `sakura hotkey --capture` (or `sakura capture hotkey`) opens a
small PyQt6 input dialog with kdialog fallback and saves the typed text to the inbox with
`source=hotkey`; `--instructions` prints the KDE custom shortcut command
(`sakura hotkey --capture`). The inbox also answers instantly via `captures.inbox`:
`what is in my capture inbox`, `show my capture inbox`, `what did I capture`. Gateway
supports read-only `capture [inbox|show ID]`. Data bundle v11 includes captures and
expenses (along with all later stores).

## Voice and phone transcripts

Explicit local voice/phone **transcript** capture and deterministic action suggestions.
Transcripts are supplied as text, a UTF-8 text/SRT/VTT file, stdin, optionally
transcribed from an explicit audio file through the configured local loopback speech
role, or explicitly recorded from the local microphone with confirmation. Sakura never
records automatically, never stores audio unless you pass `--out` (owner-only `0600`
WAV), and makes no cloud or non-loopback request for transcription. Action suggestions
save nothing until you explicitly accept one.

```bash
sakura voice add "I'll send the report by 2026-12-31." --source voice
sakura voice import ~/phone-recorder/meeting.srt --source phone --duration 1800
sakura voice import ~/Downloads/meeting.vtt --source meeting
cat transcript.txt | sakura voice import - --source phone --title "Bank call"
sakura voice transcribe ~/recordings/call.wav --source phone --language en --title "Phone call"
sakura voice record --seconds 10 --transcribe --title "Voice memo"
sakura voice record --seconds 30 --out ~/recordings/memo.wav   # asks [y/N] before recording
sakura voice list --source phone
sakura voice show 2
sakura voice extract 2
sakura voice accept 2 1                  # accept suggestion #1 from memo #2
sakura voice recent --days 7 --on 2026-12-26
sakura voice actions --days 7 --on 2026-12-26
sakura voice edit 2 --title "Phone notes" --language none
sakura voice delete 2
```

- **Memos:** title (derived from the first line when omitted; up to 80 chars),
  `--source` (lowercase label such as voice/phone/meeting), `--recorded-at` (ISO or
  `YYYY-MM-DD`, `today`/`yesterday`, default now), optional `--language`, `--duration`
  (1–86400 s) and `--origin` (file basename by default for imports; `stdin` for `-`).
  Plain text and SRT/VTT captions are cleaned (timing lines, cue numbers, `WEBVTT` notes,
  tags removed; rolling duplicate caption lines skipped; explicit capture-prefixed cues
  kept on their own lines). Sensitive paths, binary/audio files, invalid UTF-8 and files
  over 2 MB are refused. Transcripts are stored locally (<=120000 chars) and deletes use
  secure vacuum.
- **Optional local audio transcription:** `voice transcribe AUDIO` reads an explicit
  audio file (wav/mp3/m4a/ogg/opus/flac/webm/aac/wma/amr/3gp, <=25 MB; sensitive paths,
  missing/empty/oversized files refused), sends it in memory as multipart/form-data to
  the configured `[models.roles] speech` provider's loopback
  `<base_url>/audio/transcriptions` endpoint (default `whisper-local`/`whisper.cpp` at
  `http://127.0.0.1:8081/v1`), and stores only the returned transcript as a normal memo
  (origin defaults to the audio basename; `--language` is sent as the language hint and
  recorded). Audio bytes are never copied, stored or logged; cloud/non-loopback speech
  providers are refused and no provider fallback, auto-start or model download happens.
  The server must already run locally for this command; `add`/`import` and everything
  else work without it. Errors exit 1 and save no memo.
- **Explicit microphone recording:** `voice record --seconds N` (1–300) requires at least
  one of `--out FILE.wav` or `--transcribe`. It shows a preview and asks
  `Record from microphone? [y/N]` on stdin unless `--yes` is passed; anything else
  cancels without starting a recorder. Recorder detection prefers `pw-record`, then
  `parecord`, then `arecord` with fixed 16 kHz mono argv (no shell). Recording goes to a
  temporary `0700` folder that is always removed; `--out` saves an owner-only `0600` WAV
  atomically (must not already exist, `.wav` only, sensitive paths refused); `--transcribe`
  sends the saved/temp WAV through the same local loopback speech role and stores a memo
  with `origin=microphone` and `duration_s` defaulting to `--seconds`. If transcription
  fails, an explicit `--out` file is kept and no memo is stored; temp-only audio is
  deleted. No model capability can start the microphone; real capture needs a desktop
  audio stack and one of those recorders.
- **Deterministic suggestions:** explicit lines (`todo:`, `remind:`/`reminder:`,
  `note:`, `event:`, `expense:`) use the capture parser; other lines use commitment
  extraction (obligation phrases with resolved deadlines and sent/incoming direction);
  exact duplicates are dropped; each suggestion has a stable 1-based index. Accepting one
  (`voice accept MEMO ID INDEX`) creates either a commitment (`source=voice:ID`) or a
  triaged capture routed to todo/reminder/note/event/expense. Nothing is accepted
  automatically; deleting a memo leaves already created items in place.
- **Capabilities & instant answers:** read-only local-only shelf capabilities
  `voice.memos {days?, on?, source?, limit?}` and `voice.actions {days?, on?, source?,
  limit?}` (default 7 days ending `on`/today, limit 20) verified by re-running with the
  recorded window; transcripts are computed with the report date as deterministic base.
  Instant examples: `what are my voice memos`, `show my voice memos`, `recent voice
  memos`, `what are my voice notes`, `show my phone notes`, `voice memo summary`,
  `what actions are in my voice memos`, `action items from my voice memos`,
  `what did I say I need to do`.
- **Gateway:** read-only `voice` / `voice list [DAYS]`, `voice show ID`,
  `voice actions [DAYS]`.
- **Data bundle v11:** adds `voice_memos` (transcripts, metadata, timestamps; v1–v10
  accepted); merge skips duplicates by source/recorded-at/transcript; replace atomic;
  `data delete --scope voice|all`; `data verify` validates rows and reports `voice_memos`.
  Migrations are now 19.

## Local mail index and triage queue

Sakura can index **explicit local mail inputs** — `.eml` files, a directory of `.eml`
files, or manual `mail add` messages. There is no mail account, network, server login or
background fetch, and attachments are not stored (only envelope/header metadata and the
text body; HTML-only bodies are stripped to text). Imported messages are deduplicated by
`Message-ID`; sent messages (`--mailbox sent`) default to read; replies thread by
`References`/`In-Reply-To`/`Message-ID`.

```bash
sakura mail import ~/mail-export/ --mailbox inbox
sakura mail add --from-email priya@example.com --from-name "Priya" --to me@example.com \
  --subject "Quote?" --body "Could you confirm the quote by Friday?"
sakura mail triage
sakura mail list --unread
sakura mail thread <thread-id-or-message-id>
sakura mail search quote
sakura mail read 12          # remove from unread triage queue
sakura mail label 12 needs-you|waiting|fyi|junk|auto   # manual override / clear
```

Triage classifies unread mail locally into four phone-friendly groups, each with a
one-line reason and age: **NEEDS-YOU** (direct question/request/action words),
**WAITING** (sender promised to follow up, or outgoing sent request awaiting reply),
**FYI** (informational/receipts/notifications), **JUNK** (spam, automated/no-reply
senders, newsletters/promotional wording). `mail triage` runs the verified read-only
capability `mail.triage`; instant `triage my mail`, `what needs my attention in mail`,
`what mail needs a reply` and `show my mail triage` work without a model. Gateway supports
read-only `mail [triage|list|show ID|thread REF]`. `mail show ID` prints the body; `delete`
securely deletes the message with SQLite vacuum. Data bundle v6 includes indexed mail.

## Renewals and document-expiry radar

Explicit local metadata only — Sakura never scans files automatically and never reads or
prints the contents of a document pointer. `sakura renewals add ITEM --kind KIND
--expires YYYY-MM-DD [--lead-days N] [--reference REF] [--file PATH] [--notes TEXT]`
tracks passports, visas, citizenship, licences, insurance, leases/rent, pollution tests,
vehicles, warranties, domains, SSL certificates, hosting, subscriptions and certificates
(or `other`). Default lead times by kind: passport 183 days (about six months, the passport
six-month rule), visa 90, citizenship 180, licence 60, insurance/warranty/rent/lease etc
30, domain 60, subscription 7; override per record with `--lead-days`. The optional
`--file` is a document pointer for the vault index; sensitive paths (`.ssh`, `.gnupg`,
`.aws`, `.config/sakura`, …) are refused and the pointed file is never opened.

Each record is calculated against today: `alert_on = expires_on - lead_days`,
`days_until_expiry`, `days_until_alert`, and status `expired` (before today), `due`
(today through the lead window) or `later`. `renewals list` shows all with these fields;
`renewals radar [--within-days N] [--kind KIND]` defaults to each record's own lead window
or a fixed `N`-day horizon; it runs through the verified read-only `renewals.radar`
capability. Instant `what renewals are due`, `what is expiring soon`,
`what documents are expiring`, `renewals radar`, and `what is expiring in 30 days` work
without a model; gateway supports `renewals [list|radar|show ID]`. `edit` updates fields
(empty string clears optional text) and `delete` securely removes a record.

```bash
sakura renewals add "Passport" --kind passport --expires 2027-05-25 \
  --reference P1234567 --file ~/Documents/passport-scan.pdf
sakura renewals add "Home insurance" --kind insurance --expires 2027-01-07 --lead-days 45
sakura renewals radar
sakura renewals radar --within-days 30
```

## Reply-debt tracker and commitments

Explicit local inputs only — Sakura never reads mail automatically.

**Waiting on replies** (`sakura waiting`, table `waiting_items`): record who you asked,
what you asked, when it was sent, optional expected-by date, channel and note. Lists show
age in days and overdue days. `waiting answer ID` marks it answered; `waiting close ID`
closes it without an answer; `waiting delete ID` securely deletes it. `waiting nudge ID`
builds a polite follow-up and saves it as a **draft in the draft outbox** addressed to the
matching contact's first email (or `--to EMAIL`); it prints the draft body hash and
send-check result and sends nothing. The first-person instant questions
`what am I waiting on`, `who owes me an answer`, `waiting on Priya` and
`waiting on Priya for 4 days` answer through `waiting.list`; gateway supports
`waiting [list|show ID]`.

**Commitments** (`sakura commitments`, table `commitments`): `commitments extract TEXT...`
suggests tasks and resolved deadlines without saving anything:
`I'll send the quote by Friday`, `Can you review the draft by 2026-12-31?`,
`December 31`, `tomorrow`, `in 5 days`, `next Friday`, `end of week`. First-person phrases
are direction `sent`, second-person/please requests `incoming`; `--direction` overrides.
`commitments accept --index N TEXT...` saves the chosen suggestion (explicit yes);
`commitments add` saves directly. `list` shows open items by due date with overdue/today/
upcoming state and supports `--within-days N`; `done`, `drop`, `delete` update status.
Instant `what did I promise`, `what commitments do I have`, `what is due today` and
`what is due this week` answer through `commitments.list`; gateway supports
`commitments [list|show ID]`.

```bash
sakura waiting add --person "Priya Sharma" --question "Did you send the quote?" \
  --sent 2026-12-22 --expected-by 2026-12-25 --channel email
sakura waiting nudge 1
# puts a draft in `sakura drafts list`; approve its exact body SHA-256 there before sending

sakura commitments extract "I'll send the quote by Friday."
sakura commitments accept --as-of 2026-12-26 --index 1 "I'll send the quote by Friday."
sakura commitments list
```

## Local calendar, availability and event writes

Sakura keeps a private local Calendar file (default `SAKURA_HOME/calendar.ics`,
`~/.local/share/sakura/calendar.ics`, or `SAKURA_CALENDAR`). It is a normal `.ics` file
with timed VEVENTs written in UTC; Sakura never writes `ATTENDEE` or `ORGANIZER` and never
sends invitations or opens a network connection.

```bash
sakura calendar list --tz Asia/Kathmandu
sakura calendar free --duration 90 --period next_week --tz Asia/Kathmandu
sakura calendar free --duration 60 --from 2026-12-28 --to 2026-12-30 \
  --work-start 09:00 --work-end 17:00 --buffer 15 --tz Asia/Kathmandu
sakura calendar add "Dentist" --start 2026-12-29T10:00 --end 2026-12-29T11:00 \
  --location "Clinic" --tz Asia/Kathmandu --dry-run   # preview only
sakura calendar add "Dentist" --start 2026-12-29T10:00 --end 2026-12-29T11:00 \
  --location "Clinic" --tz Asia/Kathmandu
sakura calendar edit UID --start 2026-12-29T11:00 --end 2026-12-29T12:00 --dry-run
sakura calendar delete UID --dry-run
sakura undo                                              # reverses the last calendar write/view
```

Availability defaults to 60 minutes, current week (`today`, `tomorrow`, `this_week`,
`next_week` or explicit `--from/--to` dates), Monday–Friday work hours `09:00–17:00`,
a 15-minute buffer around existing events, up to 5 results, and skips weekends unless
`--weekends` is passed. Existing events expand by the buffer on both sides; each free gap
returns the first slot that fits. On today, past time is excluded and the start rounds up
to the next 5 minutes. Instant questions such as `when am I free for 90 minutes next week`
or `find me 90 minutes next week` answer through the verified read-only `calendar.available`
capability.

`calendar add`, `calendar edit` and `calendar delete` run through the executor: they have a
preview (`--dry-run`), independent verification, audit records, and undo via `file_restore`
(`sakura undo` restores the previous calendar file content or removes a newly created
file). Model-originated calls are `modify` actions requiring exact-argument approval bound
to the current calendar file hash; owner CLI calls execute directly. `data verify` checks
an existing calendar file is owner-only (`0600`). Gateway supports read-only
`calendar [list|free [MINUTES]]`.

## Draft outbox and send-check guard

Every generated reply can wait in one local outbox (`drafts` table, migration 11) until
you review it. A draft holds validated to/cc/bcc addresses, subject, exact body text,
attachment names, optional in-reply-to message id and a reply-all confirmation flag. The
body is hashed with SHA-256; `sakura drafts add` prints the hash and runs the send-check.
`drafts list` defaults to waiting drafts (`draft` + `approved`); `drafts show ID` prints
the envelope, exact body and check result; `drafts edit ID` updates fields and always
resets approval to `draft`; `drafts approve ID --sha256 HASH` approves only the exact
current body hash (blockers always refuse; warnings need `--acknowledge-warnings` or a
fix); `drafts mark-sent ID --sha256 HASH` records the local hand-off after approval (no
mail transport is connected, nothing is sent over the network); `drafts delete ID` uses
secure deletion.

The pre-send guard checks:

- blockers: no recipient; text says attached/attachment/enclosed but no attachment; text
  claims a link but no URL; unresolved placeholders such as `[Name]`, `{{amount}}`,
  `{invoice_no}`, `TODO`, `TBD` (Markdown links are not treated as placeholders)
- warnings: relative date wording (`tomorrow`, `today`, `next week`, weekdays, ...) with the
  drafted/resolved/today dates; empty subject; cc/bcc without reply-all confirmation;
  duplicate recipients; unknown recipient or close typo suggestion using your contacts.
  Matching contacts are shown as recipient cards (how you know them, last spoke, reply
  latency, timezone, language, VIP/notes snippet).

The gateway supports read-only `drafts [list|show ID|check ID]`; approval stays in the CLI
so the exact body hash is visible and typed. Read-only local-only capabilities
`drafts.queue` and `drafts.check` answer instant questions such as `what drafts are
waiting` and `check draft 1`. Data export bundle v3 includes drafts; v1/v2 backups remain
restorable.

```bash
sakura drafts add --to priya@example.com --subject "Invoice 42" \
  --body "Hi Priya, attached is invoice 42: https://example.com/inv/42" \
  --attachment invoice.pdf
sakura drafts check 1
sakura drafts approve 1 --sha256 <body-sha256-from-show>
# send it with your mail program, then:
sakura drafts mark-sent 1 --sha256 <body-sha256-from-show>
```

## Memory, conversations and private data lifecycle

- Explicit memory scopes: `user` and `project` (`--project PATH`; stored resolved).
  `add`, `list`, `search`, `show`, `edit`, `delete`, `export`, `import`.
- **Provenance & metadata:** each memory records `created_at`, `updated_at`, `source`
  (`--source`, default `cli`; preserved on import/export/restore), `sensitivity`
  (`normal|sensitive`) and optional `expires_at` (UTC ISO).
- **Sensitivity:** `--sensitive` marks a memory private. `memory list` shows a
  `[sensitive memory hidden]` placeholder; `memory search` returns only the placeholder;
  `memory show ID` hides content until `--reveal`; `memory export` / `data export` omit
  sensitive memories unless `--include-sensitive` is passed; the model `memory.search`
  capability excludes sensitive (and expired) records entirely.
- **Expiry / opt-in retention:** add with `--expires-in 7d` or `--expires-at '+2h'` /
  ISO time; edit with `--sensitive`, `--normal`, `--expires-in`, `--expires-at` or
  `--clear-expiry`. Expired memories are excluded from list/search/model capability and
  default exports immediately, but are physically removed only by explicit
  `sakura data prune --apply` (or `memory delete`). Defaults are no automatic deletion:
  `[privacy] memory_default_ttl_days = 0`, `conversation_retention_days = 0`; set a
  positive TTL to give new memories a default expiry. `data prune` uses expired memories
  and, when configured, `conversation_retention_days` as the conversation cutoff.
- **Conversations are ephemeral by default:** `?sakura`/gateway turns live only in the
  running process's memory; current and earlier turns are not written to SQLite. Nothing
  from a session persists unless you explicitly ask Sakura to `remember` something (a
  note in `memories`, shown in later conversations; `? remember TEXT`). `sakura ask`
  also stores nothing by default; `--save` opts a single ask into the local
  `conversations` + FTS store. Saved conversation records remain inspectable with
  `conversations list|show|delete|export` and removable with `conversations prune
  --older-than 30d [--apply]`. Prune deletes messages older than the cutoff; saved
  conversations are never auto-promoted to memory. All prune/delete commands preview by
  default and require `--apply` to delete. Existing saved conversations from before this
  change are not deleted automatically by the code; `sakura data delete --scope
  conversations --apply` removes them.
- **Exports/restores/verification:**
  - `memory export` writes `sakura.memory-export/v2` (accepts v1 on import); `export
    --out` uses atomic owner-only `0600` writes.
  - `data export [--out F] [--include-sensitive]` writes a `sakura.data-export/v12` JSON
    bundle of active memories + all conversations + contacts + drafts + waiting items +
    commitments + renewals + indexed mail + captures + expenses + watched folders/files/
    events + goals + wellbeing check-ins + voice/phone memos with a canonical SHA-256
    integrity digest (v1–v10 bundles are still accepted on verify/restore).
  - `data export --out F --encrypt --recipient age1... [--recipient ...]` writes the same
    bundle as **age ciphertext** (atomic `0600`, plaintext never touches disk; requires
    `age` and at least one recipient). `--recipient` is only valid with `--encrypt`.
    `data verify F --identity PATH` and `data restore F --identity PATH [...]` require the
    matching age identity file; without/wrong `--identity` they exit 1 and change
    nothing. Restore remains a dry-run preview unless `--apply` is passed, and JSON/human
    output marks `encrypted`. Plain exports and restores are unchanged.
  - `data restore F` is a dry-run preview by default; `--apply` merges missing records
    (identical memories, contact records, drafts, waiting items, commitments, renewals,
    mail, captures, expenses, watcher folders/files/events, goals, wellbeing dates, voice
    memos by source/recorded-at/transcript and conversation IDs skipped); `--replace
    --apply` requires `--confirm-replace`. Validation is atomic and tampered
    checksums/invalid entries change nothing. Bundle restore preserves provenance,
    sensitivity, expiry, message timestamps, metadata, contact fields, draft state/
    approval/sent timestamps, waiting state, commitment status/deadlines, renewal
    metadata, mail index records, capture state/destinations, expenses, watcher
    snapshots/events, goal status/progress/update history, wellbeing check-ins/notes/
    timestamps and voice memo transcripts/metadata/timestamps.
  - `data delete --scope memories|conversations|contacts|drafts|waiting|commitments|renewals|mail|captures|expenses|watchers|goals|wellbeing|voice|all`
    previews by default and requires `--apply`; `data prune` does the same for
    expired/retained data. Live verification includes contacts and mail FTS consistency,
    draft body/state hash checks, waiting/commitment/renewal/mail/capture/expense/watcher/
    goal/wellbeing/voice row validation, and owner-only permissions on an existing local
    calendar file.
  - `data verify [FILE] [--identity PATH]` / `health` check owner-only modes (`0700`
    dirs / `0600` config, DB/WAL/SHM, exports/backups), SQLite `integrity_check`,
    `secure_delete`, FTS row consistency, audit hash chain and bundle
    schema/checksum/counts (decrypting an age-encrypted bundle in memory when `--identity`
    is given). Verification exits non-zero on failure.
- **Permissions & deletion:** Sakura tightens its config/data dirs to `0700` and existing
  config/DB/WAL/SHM files to `0600` on startup; new config, DB, exports and backups are
  atomic owner-only (`0600`). Explicit delete/prune uses SQLite `secure_delete = ON`,
  `VACUUM` and WAL truncation to reduce recoverable remnants.
- No command ingests shell history or arbitrary files into memory. Private key blocks and
  empty/oversized memory are refused; `.age`/secret files are not read.

```bash
sakura memory add --scope user --sensitive --expires-in 30d "private note"
sakura memory list                              # placeholder only
sakura memory show 1 --reveal                   # explicit reveal
sakura data export --out ~/sakura-backup.json
sakura data verify ~/sakura-backup.json
sakura data restore ~/sakura-backup.json        # dry-run preview
sakura data restore ~/sakura-backup.json --apply
sakura data prune --apply                       # expired memories + configured retention
sakura conversations prune --older-than 30d --apply
sakura data verify

# Encrypted bundle at rest: generate your own age identity; keep the identity private.
age-keygen -o ~/sakura-identity.txt              # prints the age1... public key
sakura data export --out ~/sakura-backup.json.age --encrypt --recipient age1...
sakura data verify ~/sakura-backup.json.age --identity ~/sakura-identity.txt
sakura data restore ~/sakura-backup.json.age --identity ~/sakura-identity.txt --apply
```

## Privacy and encryption boundaries

A read-only view of what Sakura keeps locally and what could leave the computer. It
shows modes, counts, availability and guardrails; never secret values, provider URLs or
API key names.

```bash
sakura privacy
sakura privacy --json
```

- **Storage:** owner-only modes for config/data dirs (`0700`) and config/database files
  (`0600`), `secure_delete` status; loose modes are reported `ok: false` (the view itself
  never repairs them). Data counts for memories (total/sensitive), saved conversations/
  messages and configured retention days.
- **Secrets:** `age`/`age-keygen` availability, age-encrypted dotfiles store presence and
  encrypted item count (no names/decryption). **Egress:** web/browser/screen modes,
  local vs cloud provider IDs, and model-local-only capability count. **Guardrails:**
  exact-argument single-use approvals, TTL, audit hash-chain status, `shell.run` always
  approval, sensitive path lists and encrypted-export availability.
- **Capability & instant answers:** read-only local-only shelf capability
  `privacy.status {}` (re-collected for verification, fails if the payload changed);
  instant examples `privacy status`, `privacy boundaries`, `what are my privacy
  boundaries`, `what can leave my computer`, `is my data private`,
  `show privacy settings`.
- **Gateway:** read-only `privacy` (same view plus verification status).

## Local document index (opt-in)

Document indexing is off until you explicitly grant a root with `sakura docs add ROOT`.
There is no background watcher, implicit indexing, network fetch or source modification;
the index is a snapshot stored in the owner-only (`0600`) SQLite DB and is separate from
the R11 memory/conversation data bundle.

```bash
sakura docs add ~/notes                    # grant + index recursively (FTS5)
sakura docs add ~/papers --embeddings      # also store local embedding vectors
sakura docs list
sakura docs status
sakura docs search "deployment checklist"  # citations + snippets
sakura docs refresh                        # explicit update (changed/removed files)
sakura docs rebuild ~/notes --embeddings   # clear and re-index one root
sakura docs remove ~/notes                 # revoke grant + delete its index rows
sakura docs clear                          # delete all grants/index/vectors
sakura docs verify                         # roots/docs/chunks/FTS/vectors integrity
```

- **Grants and exclusions:** roots are resolved absolute directories; duplicate,
  nested/overlapping, symlink, nonexistent and sensitive roots (for example `~/.ssh`,
  `~/.aws`, `~/.gnupg`, `.config/sakura`, `.age`) are rejected. Traversal never follows
  symlinks and always skips hidden files/dirs, VCS/build/cache dirs (`.git`,
  `node_modules`, `venv`, `dist`, `build`, `target`, `__pycache__`, etc.), sensitive
  paths/names, secret-like files (`.env*`, `*.pem`, `*.key`, `*.age`, `*.gpg`,
  `credentials*`, `secrets.*`, `id_rsa*`, `authorized_keys`, ...), binaries (NUL/non-UTF-8),
  unsupported extensions and oversized files. Skips are counted/reported by reason.
- **Supported types:** UTF-8 text/markdown/docs/source/config/data files (≤2 MiB each;
  whitelist in `src/sakura/documents.py`, plus names `Dockerfile`, `Makefile`, `README`,
  `LICENSE`, `CHANGELOG`) and, only when the local tools are installed, PDF via
  `pdftotext -layout` and DOCX/EPUB via `pandoc -t plain` (fixed argv, `shell=False`,
  20 s timeout, 20 MiB input cap, no downloads/network; missing/failing extractors are
  skipped with `extractor_missing`/`extractor_failed`). Extracted text is capped at
  200k chars; at most 2000 files are scanned per root per run (truncation reported and
  stale removal skipped when truncated).
- **Chunking and citations:** text is split into ≤1200-char chunks with original
  line ranges; PDF/DOCX/EPUB line numbers refer to extracted text lines. Search is over
  the stored snapshot (no filesystem reads on query) and returns bounded snippets with
  `path:start-end` citations, source kind, document hash/index timestamp and score.
- **Refresh/rebuild/delete:** `docs refresh [ROOT]` compares content SHA-256 to update
  changed files and remove deleted/now-excluded ones (unchanged files keep their chunks);
  if a granted directory is missing, refresh/rebuild reports `root_missing` and leaves
  the snapshot intact. `docs rebuild [ROOT]` deletes and re-indexes selected roots (or all);
  `remove` revokes one root and deletes its documents/chunks/vectors; `clear` removes all
  grants/index content. Delete operations use secure VACUUM. `docs verify` checks FTS row
  counts, chunk line ranges/char counts, embedding vector dimensions and orphan documents.
- **Optional local embeddings:** `--embeddings` on `add`/`refresh`/`rebuild` stores
  vectors from the configured local loopback `[models.roles] embeddings` provider
  (`POST <base_url>/embeddings`, 32-text batches). On the owner's machine a persistent
  `sakura-embedding.service` runs `bge-small-en-v1.5` on loopback port **5656** (80XX ports are
  reserved), configured via `[models.providers.embed-local]` and catalog
  `qwen3-embedding-local`. Hybrid search combines FTS5 lexical
  ranks with cosine similarity over stored vectors of the configured embedding model;
  `--no-embeddings` on search disables query embedding, `--no-embeddings` on
  refresh/rebuild clears a root's vectors. If the configured embeddings provider is
  missing, non-loopback/cloud, or unavailable at index/search time, text is still indexed
  and search returns FTS5-only with a clear warning/status; there is **no cloud or
  network fallback**.
- **Planner exposure:** the typed read-only `docs.search` capability (`query`, `limit`,
  optional granted `root`, `embeddings`) is offered to the **local** planner only;
  explicitly selected cloud providers never receive it in their tool list and any
  hallucinated call is rejected without executing. Results are fenced as
  `<untrusted_data>`, verified for citation/line-range/score invariants and audited.
  `sakura docs search`/gateway also work without a model server.
- **Gateway:** `docs`, `docs list`, `docs status`, `docs search QUERY`, `docs verify`.
- `sakura health` reports root/document/chunk/vector counts; `docs verify` and existing
  `data verify` cover index integrity and owner-only storage respectively.

## Persistent jobs and reminders

Jobs and logs live in SQLite and survive terminal closure/restarts.

```bash
sakura jobs submit --reminder "stretch" --at '+10m'
sakura jobs submit --reminder "standup" --at '2026-12-22T09:00:00+05:45' --every 1d
sakura jobs submit --capability files.search --args '{"root":"~/Documents","extensions":["pdf"]}'
sakura jobs submit --exec --verify-argv '["test","-s","/tmp/done"]' -- touch /tmp/done
sakura jobs worker --once          # process due jobs now
sakura jobs worker --daemon        # long-lived local worker
sakura jobs list
sakura jobs status JOB_ID
sakura jobs logs JOB_ID --tail 50
sakura jobs cancel JOB_ID
sakura jobs retry JOB_ID
sakura jobs pause JOB_ID
sakura jobs resume JOB_ID
sakura jobs notifications --limit 20
```

Every command job requires a separate `--verify-argv`; exit code 0 alone is never
success. Capability jobs use the capability's independent verifier and approval policy
(privileged jobs require an approval id matching exact args). Reminder success is verified
by checking the persisted job log contains the message.

- **When:** `--at` accepts ISO-8601 (`2026-12-22T09:00:00+05:45`), relative times (`+10m`,
  `in 2 hours`) and local clock forms (`at 22:00`, `22:00`, `today 18:15`, `tomorrow 9:30`,
  `10pm`). Naive ISO timestamps use the computer's local time zone; everything is stored in UTC.
  `--every` schedules a repeating job after successful runs.
- **Retries:** `--attempts N` (1–20, default 1) is the maximum attempts including the first.
  Failed or verification-failed attempts before the cap are rescheduled with exponential
  backoff (`--retry-base`, default 60s; doubles each attempt, capped at 1 hour). Each failed
  attempt leaves its error and a `worker` log line; the final terminal state is reported.
- **Pause/resume:** `jobs pause` pauses queued/scheduled jobs immediately, or asks a running
  job to pause after its current attempt (no automatic retry/next occurrence); `jobs resume`
  makes a paused job queued or scheduled again based on its due time. `cancel` works on paused jobs too.
- **Notifications:** when a job finishes (or each occurrence of a repeating job succeeds, or a
  final failure/cancellation), Sakura records `title`/`body` in the SQLite `notifications` table
  (`jobs notifications` shows them) and, when `DISPLAY`/`WAYLAND_DISPLAY` and `notify-send`
  are available, sends a desktop notification. `--no-notify` (or `notify=False` in API) turns
  this off. Credentials are redacted before notification; job logs stay command output only.
- **Scheduled approvals:** a capability job needing approval gets an exact-argument approval
  for one run whose expiry is 24 hours after the scheduled time, so "deploy at 22:00" can be
  approved now and still run at 22:00. An already-approved approval that would expire before
  the scheduled time, or less than 24 hours after it, is refused with a clear error. If a job's
  approval expires before execution anyway, the job ends as `approval_invalid`, runs nothing,
  and notifies. A consumed approval is bound to that scheduled job (`used_by_job`): the same
  job's retry attempts may reuse the exact approval, capability and arguments while unexpired,
  while a direct call or another job still sees it as used and gets `approval_invalid`. Plans
  and routines with changing steps require one plan approval, which becomes per-step approvals
  at run.

Optional systemd user integration (written only by explicit install, no root):

```bash
sakura jobs systemd render
sakura jobs systemd install --dry-run
sakura jobs systemd install
systemctl --user daemon-reload
systemctl --user enable --now sakura-jobs.timer
systemctl --user list-timers sakura-jobs.timer
```

Installed units are `~/.config/systemd/user/sakura-jobs.service` (oneshot worker) and
`sakura-jobs.timer` (`OnCalendar=*:*:00`, `Persistent=true`).

## Commands on this computer, declared by name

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
- Changing commands (`changes = true`, the default) always require exact approval even for direct owner calls;
  the approval is bound to the declaration (editing `run`, `check`, `on_failure`, etc. invalidates it).
  `changes = false` marks a read-only command.
- A changing command must declare `check` (and optional `expect`, matching one whole line); exit 0 without the check
  passing is `verification_failed`, never success. `check_wait_s` repeats the check up to that many seconds.
- If the run exits nonzero, times out, cannot start, or its check fails, the optional `on_failure` argv runs inside
  the same approval; its return code/output are shown with the failure. A bad declaration disables the whole file
  and is named by `sakura local` and `sakura health`; a file writable by other users is refused.
- `local.NAME` can be scheduled as a job (`sakura jobs submit --capability local.backup ...`) and runs through the
  same executor, audit, policy and verification as every capability.

## Named routines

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

## Durable multi-step tasks

Tasks are ordered, check-pointed sequences of statically validated **typed capability
steps** in separate SQLite tables (`tasks`, `task_steps`), distinct from one-shot jobs.
They are user CLI/gateway only (models cannot create, approve or run tasks; a plan a model
proposed becomes a task once you approved it), use
`actor="user", source="task"` through the existing executor (`validate → policy →
approval → run → independent verify → audit`), and store no shell/templating/command
strings.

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

- **Plan validation:** top-level `name`/`steps`; each step accepts `id` (optional,
  default `step-N`), `capability_id`, and `args` (JSON object). Unknown fields, duplicate/
  invalid step IDs, >50 steps, unknown capabilities, invalid typed args and policy-denied
  paths reject the whole plan before any row is written. Relative path args are resolved
  against the create cwd and stored normalized with the canonical args digest.
- **States:** task `queued | running | paused | waiting_approval | interrupted | succeeded
  | failed | cancelled`; step `pending | running | succeeded | failed | waiting_approval
  | cancelled | interrupted`. `show`/`list` report progress counts (`completed/total`),
  per-step status/attempts/errors, approval id/digest, audit id, result and verification.
- **Approvals:** a step requiring approval pauses the task in `waiting_approval` with
  the pending approval ID/digest. Approve with
  `sakura approvals approve APPROVAL_ID --digest DIGEST`, then run
  `sakura tasks run TASK_ID` (or `resume`) to consume the exact approval and continue.
  Pending approvals keep waiting without creating duplicates; denied/expired approvals
  fail the step; retry requests a fresh approval.
- **Checkpoints & restart:** step state/result/verification/audit ID are persisted in
  SQLite after each step; completed steps are never re-executed on resume/restart.
  A step left `running` by a crash/restart becomes `interrupted` on the next run/resume
  (task `interrupted`); recover explicitly with `sakura tasks retry TASK_ID --step STEP`.
- **Failure/retry:** the first failed or verification-failed step stops the task as
  `failed`; later steps stay `pending`. `sakura tasks retry TASK_ID [--step STEP_ID|1-based
  INDEX]` resets only the failed/interrupted/cancelled target step (earlier steps must be
  succeeded), clears its approval/audit checkpoint, and immediately runs from that
  checkpoint; completed steps are never re-run. Retrying an already-succeeded step is
  refused.
- **Pause/resume/cancel:** `tasks pause` moves queued tasks to `paused`, or asks a running
  task to pause after its in-flight step; `tasks run` refuses paused/failed/interrupted/
  cancelled tasks (use `resume`/`retry`). `tasks resume` continues paused/waiting tasks.
  `tasks cancel` cancels queued/paused/waiting tasks immediately; for a running step it
  sets the cooperative cancel token observed by capability subprocesses and marks the
  task/step cancelled. Cancelled queued/running tasks can be retried from the first
  incomplete step. `tasks delete` removes terminal tasks (cascade + secure VACUUM).
- **Exit codes:** `tasks run|resume|retry` return `0` on success/queued/paused, `2` while
  waiting for approval, `1` on failure/interruption/cancellation/validation error.
- **Gateway:** `tasks`, `tasks show ID`, `tasks run ID [--max-steps N]`,
  `tasks resume ID [--max-steps N]`, `tasks pause ID`, `tasks cancel ID`,
  `tasks retry ID [--step STEP] [--max-steps N]`. Plans are created via CLI.
- Task rows/results stay in the owner-only SQLite DB (`0600`) and are not included in the
  R11 memory/conversation data bundle; `sakura health` reports the task count.

## Other computers and plans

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

### Read-only report on all your computers

`sakura remote fleet [HOST] [--json]` (gateway: `remote fleet`; local model tool: `remote.fleet`) runs each
declared host's read-only `status` (load, memory, disk, uptime, failed services) and prints a verdict first, then
one block per host with at most five findings. It never reads files, secrets or changes anything; an unreachable
host is named without hiding the others. Example output:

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

## Persistent sessions, capability ceilings, budgets and rate limits

Limits are **opt-in and unlimited by default**. Named sessions live in SQLite and persist
across CLI invocations/restarts; `sakura session start` creates one from flags or config
`[session]` defaults, `session use NAME` selects the current session, and normal
invocations automatically attach to the selected session (`--session NAME` or
`SAKURA_SESSION` override; `session stop` clears the current pointer). Models cannot
create/select/modify sessions or reset counters/budgets.

```bash
sakura session start work --allow-capability files.search --allow-capability docs.search \
  --max-model-calls 4 --max-tool-calls 6 --max-mutating-calls 1 --max-task-calls 20 \
  --rate-window-seconds 60 --rate-model-calls 20 --rate-tool-calls 30 --rate-mutating-calls 5
sakura session status
sakura --session spectator do system.status --args '{}'
SAKURA_SESSION=work sakura ask "find the release notes"
sakura session reset work          # clear usage counters + rate-window events (limits unchanged)
sakura session list
sakura session delete work
```

- **Capability ceiling for all session actions:** `allowed_capabilities` (CLI
  `--allow-capability`, repeatable; config `allow_capabilities`, where an empty list sets no limit;
  `--allow-none` allows nothing, so Sakura can only talk)
  narrows capability executions for direct CLI/gateway `do`/`preview`, deterministic
  capability routes, model planner tool calls, durable task steps and job executions.
  The ceiling intersects with global policy/approval/verification (never expands it);
  disallowed capabilities are denied before preview/approval/execution with status
  `capability_not_allowed` and an audited denial. Planner model tools are filtered to
  allowed capabilities; hallucinated/disallowed tool calls are still denied/audited.
- **Per-ask budgets:** `[session]`/CLI `max_model_calls_per_ask`,
  `max_tool_calls_per_ask`, `max_mutating_calls_per_ask` (0 = unlimited) bound each
  `sakura ask` / gateway ask: model calls (bounded also by `planner.max_steps`),
  capability/tool calls, and mutating/risky capability calls (dynamic `modify`,
  `destructive`, `privileged`, `external`, `irreversible` risks). Exceeding a cap stops
  the plan with status `budget_exceeded`; no further model/provider call or capability
  execution occurs. Pending approval requests do not consume a budget; actual execution
  (including after approval resume) consumes it once. Per-ask budgets reset for each new
  gateway/CLI `ask` or direct capability invocation; use session sliding-window rate
  limits below for limits that persist across invocations/restarts.
- **Per-durable-task call budget:** `max_task_calls` (session option, 0 = unlimited) is
  snapshotted into `tasks.session_snapshot_json` at task creation and counted in
  `tasks.calls_used` across resumes, approval resumes, failures and retries. Exceeding
  it marks the step/task failed with `budget_exceeded` and an audit denial; retrying or
  `session reset` cannot erase task call usage. Task creation rejects capabilities not
  allowed by the current session ceiling, and the snapshot keeps enforcing that ceiling
  even after the session is switched/stopped/deleted.
- **Jobs inheritance:** capability jobs created under a session snapshot its ceiling
  (`payload._session_snapshot`), reject disallowed capabilities at submit, and enforce
  the snapshot when later executed (intersected with any current session ceiling);
  execution counts usage/rate events against the source session when it still exists.
  Command (`--exec`) jobs are rejected while a restricted session is active (they are
  not typed capabilities); reminders remain local entries. Model-created jobs do not
  exist (only user CLI may schedule jobs).
- **Session sliding-window rate limits:** `rate_window_seconds` (default 60) with
  `max_model_calls_per_window`, `max_tool_calls_per_window`,
  `max_mutating_calls_per_window` (0 = unlimited) enforced using persistent
  `session_rate_events` timestamps; a mutating call counts as both tool and mutating.
  Exceeding returns `rate_limited` before provider/capability execution and is audited.
  Events age out of the window automatically; `session reset` clears them and usage.
- **Persistence/diagnostics:** named sessions (`sessions`), cumulative usage
  (`session_usage`), rate events (`session_rate_events`) and current pointer
  (`session_state`) live in the owner-only SQLite DB (not in the memory/conversation data
  bundle). `session status [NAME] --json`, `session list`, and gateway
  `session [status|list]` show ceiling, budgets, rate limits, cumulative usage and
  current-window usage. `session reset [NAME]` clears usage/events while preserving
  limits; `session delete NAME` removes the session (task/job snapshots remain).
  Invalid/unknown explicit session selection fails cleanly; task completion/job status
  shows budget denials in outputs, audit records (`policy_decision: deny`,
  `details.stage: session`) and `execution_records`.

## The gateway

`?sakura` (or `sakura gateway`) opens it. It prints line by line and never takes over the whole screen, so
scrollback, copying and ssh work as usual.

At a real terminal it has colour, a live line that says what Sakura is doing, rendered markdown and line editing.
In a pipe, in a script, with `TERM=dumb` or with `style = "plain"` it prints the plain text described further down.
`NO_COLOR` keeps the layout and drops the colour.

```toml
[gateway]
style = "auto"         # "plain" for no colour, no live line and no markdown
preload_model = true   # load the model when the gateway opens, so the first answer is quicker
page_lines = 20        # shortest page before `-- more --`; a taller terminal gets longer pages
width = 88             # widest line, 40 to 200
```

**Talking.** Anything that is not a command goes to the model. Follow-up questions work within the running session,
because the model is shown the earlier messages held in memory. The session is **not saved to disk**: closing `?sakura`
forgets the turns. To keep a fact for later sessions, type `remember <text>`; that note is stored in `memories` and shown
to later conversations. (`sakura ask --save` is the explicit opt-in for storing one CLI question/answer in the
`conversations` table; the gateway never saves its transcript.) While the model works you see how long it has been
thinking and about what, then each tool it uses. Ctrl-C stops an answer. What you type meanwhile appears at the next
prompt. Text pasted over several lines is one message.

| Type | To |
| --- | --- |
| `new` | start a new conversation; clears the current run's turns, nothing is saved |
| `resume`, `resume ID` | load an explicitly saved conversation from `conversations` into this run (new turns stay unsaved) |
| `remember TEXT` | save a note that later conversations are shown (`? remember TEXT` in the shell); the only default persistence |
| `memory`, `forget ID` | list your notes, delete one |
| `approve`, `approve ID` | see what the model asked to run, then answer y or n |
| `ssh to HOST, then ...` | run commands you declared on another computer (see above); `remote` lists them |
| `status`, `models`, `jobs`, `tasks`, `docs`, `audit` | look at things without the model |
| `help`, `help all` | the short list, or every command |

Tab completes commands, IDs and paths. The up arrow brings back earlier questions in this run; on startup the line
editor preloads questions from explicitly saved conversations, if any. No history file is written by Sakura.

**What the model is shown.** Its own name, this computer's name, the current folder, the time zone, the time of each
message, the earlier messages, and the notes you typed yourself. It never gets notes marked sensitive, notes for another
project, or notes that were imported. A cloud model, used only when you name it, gets your question and its own name. It has
no tools, so it can neither look anything up here nor change anything.

**Approving.** When the model wants to change something, nothing runs. Type `approve` to see the exact command and
arguments and which computer it is about, then decide. The approval is for those arguments only, works once and expires.
After it ran, the model gets the result and goes on with whatever is left of your request, or says in a sentence how it
went; Ctrl-C stops that. Later it is told the outcome from Sakura's own records, so "did that work?" gets a true answer.

Text from a model, a file name or another program cannot move the cursor, change colours or imitate a card: control
characters are replaced before anything is shown. This holds for every `sakura` command at a terminal.

### Plain output: cards, paging, provenance

This is what pipes, scripts and `style = "plain"` get.

- **ASCII cards (no ANSI/color):** preview, approval-required, execution-result and
  planner-approval cards use plain `+---+` / `| ... |` borders wrapped to `gateway.width`.
  Cards include capability, risk flags, permission/reasons, provenance, pretty-printed
  args/preview/policy JSON, full args digest and approval ID, plus exact next commands:
  `sakura approvals approve APPROVAL_ID --digest DIGEST` and
  `sakura do CAPABILITY --args '...' --approval-id APPROVAL_ID`.
  Preview cards state `nothing executed (dry-run preview)`. Approval cards state
  `nothing is executed unless you explicitly confirm below [y/N].` and never auto-approve.
  An interactive `do` or `?` asks `Approve these exact arguments? [y/N]`; only explicit
  `y`/`yes` approves; `n` denies; interactive paging `q` while viewing an approval card
  aborts confirmation with no approval. Non-interactive/JSON invocation never prompts and
  reports pending approvals explicitly.
- **Paging:** when `interactive` (TTY) is true, long gateway outputs (cards, capability/
  policy/models views, docs/memory/conversation/audit/job/task/manifest outputs, etc.)
  paginate at `[gateway] page_lines` with
  `-- more (lines 1-N of M) [Enter=next, q=quit] --`. `q` stops that output and prints
  `-- output stopped at line N of M --`; the gateway stays usable. Non-interactive /
  non-TTY gateway runs print the complete output without blocking or prompts, so scripts
  and tests are unaffected. Streaming answer chunks are emitted live and not paged.
- **Provenance labels:** gateway cards/results and human CLI outputs identify source and
  trust state:
  - deterministic/CLI/task/job capability: `provenance: user -> deterministic capability
    (files.search); executed; verified` (or `dry-run preview; not executed (preview)`,
    `approval pending; not executed`, `verification failed`);
  - model answer: `provenance: local model role=primary provider=... model=...; no tool
    calls` (plus `+ tool steps: docs.search, ...`, `streamed`, or cancelled/timed-out);
  - explicit cloud model: `provenance: EXPLICIT CLOUD MODEL ... (request content leaves
    this machine)`;
  - unavailable model: `provenance: model unavailable (...); no response generated`;
  - documents: `provenance: local document index snapshot (FTS5 [only | + local
    embeddings model=...]); citations path:start-end`; memory: `provenance: explicit local
    memory (...)`; tasks/jobs/audit/conversations/manifest each label their local store.
  Human `sakura ask` prints its provenance line to stderr alongside the streaming metrics
  line; `sakura do`/`preview` and `docs search`/`memory list|search|show` print provenance
  on stdout. `--json` payload fields are unchanged (no extra human provenance keys).
- **No authority change:** cards/paging only present existing executor results; policy,
  exact-argument approval, verification, audit, task/tool fencing and model local/cloud
  restrictions are unchanged.

## Audit and manifest

- `sakura audit list|show ID|verify`; every execution/preview? (executions, denials,
  invalid arguments, approval-required) appends a hash-chained record with capability,
  args digest, actor, policy decision, approval id, timings, status, verification evidence
  and output summary. `verify` detects tampering/linkage breaks.
- Optional dotfiles profile: default `$XDG_CONFIG_HOME/sakura/machine-profile.json`
  (`SAKURA_MACHINE_PROFILE` override), contract `sakura.machine-profile` v1. See
  `docs/integration/dotfiles-manifest.md`; `sakura manifest show|validate|commands`.

## Manifest command/gateway namespace bridge (read-only)

The optional versioned machine manifest (`sakura.machine-profile` v1) declares
`commands` and `gateway_namespaces`. `sakura manifest bridge`, `manifest namespaces`,
`manifest resolve`, gateway `manifest ...`, `?<namespace>` routes and completion read
those declarations through a typed, strictly read-only bridge:

```bash
sakura manifest bridge --json          # sakura.manifest-bridge/v1: typed namespaces/commands + warnings
sakura manifest namespaces             # declared + command-derived namespaces
sakura manifest resolve dotfiles doctor  # prints exact argv/command line only
sakura manifest resolve dotfiles-build test --arg --json
sakura dispatch -- ?build test          # typed preview route via ? namespace
sakura dispatch -- ?core                # namespace/command/operation discovery
```

- **Typed declarations:** command names/namespaces/operations must be safe identifiers
  (`[a-z0-9][a-z0-9_-]{0,63}`); operations form the allowed enum; dependencies/deprecated/
  invocation are typed fields; paths must be absolute and are checked against the
  executable file (sensitive paths rejected) for `runnable`. Gateway namespaces validate
  `?name` aliases, skill ids and descriptions; descriptions/invocation are cleaned of
  control characters. Invalid/duplicate entries are ignored with bridge warnings, never
  crashed on.
- **Typed routes:** declared gateway namespaces and command namespaces are merged; command
  namespaces become `?<namespace>` routes. `?<namespace>` shows metadata/commands;
  unique-command namespaces accept `?<namespace> <operation> [tokens...]`; multi-command
  namespaces accept `?<namespace> <command> <operation> [tokens...]`. Extra tokens are
  bounded (max 32, <=512 chars, no control chars), never shell-evaluated, and no model/
  planner tool exposes this bridge.
- **Built-ins always win:** `?sakura`, `?sysadmin`, `?music`, `?files`, `?git` keep their
  deterministic typed routing even when a manifest declares the same name/alias; manifest
  metadata for shadowed namespaces remains discoverable and is marked
  `shadowed_by_builtin`/`(built-in wins)`.
- **No auto-execution ever:** `manifest bridge|commands|namespaces|resolve`, gateway
  help/`manifest ...`, `?<namespace>` routes and completion only read/validate/resolve
  declarations. They never call `subprocess`, execute manifest `path`/`invocation` text,
  or run commands on manifest load/refresh/gateway start. `resolve` prints the exact
  shell-quoted command line for explicit user action only (`execution: "disabled"`).
- **Graceful degradation:** absent/malformed/outdated/incompatible manifests yield an
  empty bridge (`usable=false`, warnings) and never block built-ins, gateway, CLI, jobs,
  memory or docs; `manifest resolve`/invalid routes return clear errors (exit 1);
  gateway `manifest`/`manifest commands`/`manifest namespaces` report warnings.
- **Schema:** bridge JSON/output uses `schema_version: "sakura.manifest-bridge/v1"`,
  `execution: "disabled"`, `manifest` source status/schema version/warnings, typed
  `namespaces` and (for `bridge`) `commands`; completion candidates include manifest
  namespace aliases and manifest subcommands.

## Redacted diagnostics bundle (`sakura diagnostics`)

`sakura diagnostics` prints a versioned `sakura.diagnostics/v1` JSON bundle to stdout.
With `--out FILE` it writes the same bundle atomically as an owner-only `0600` file
(newly created parent directories are `0700`; directories inside Sakura's config/data
roots are kept `0700`), prints a short confirmation, or a JSON receipt with `--json`.
It refuses to overwrite an existing file unless `--force` is given. Diagnostics never
auto-upload, never write a default file, and never open the network or call `systemctl`.

```bash
sakura diagnostics                                  # JSON bundle on stdout
sakura diagnostics --out ~/diag.json                # 0600 file, no overwrite without --force
sakura diagnostics --out /tmp/diag.json --force --json
```

- **Allowlisted metadata only:** application/platform/host resource summaries, schema
  version and SHA-256 `integrity` digest, config-safe model/provider/catalog/session/
  planner/gateway settings (no raw config), provider loopback/type/port flags, catalog
  license/package digests without local paths, model role summaries (probes disabled:
  `probe: not_probed`), cached package verification status/digest/licenses, capability
  ids/count, storage/privacy/audit-chain verification, document counts/embedding config
  (no roots/content), database row counts, tool availability booleans and manifest
  validation status/warnings.
- **Never included:** memory or conversation content, document text/root paths, prompts
  or model answers, job logs/payloads, audit/approval arguments/previews/outputs, raw
  environment variables, API keys/tokens/secrets, credentials or raw config values.
- **Aggressive redaction pass:** every emitted string is recursively scrubbed for known
  home/Sakura/workspace paths (replaced with `$HOME`/`$SAKURA_*`/`$CWD` labels), usernames,
  hostnames, URLs/URL credentials, private-key blocks, bearer/API tokens, key/value
  secrets, emails, tilde home paths and remaining absolute paths. The bundle reports
  only `redactions.applied` and per-category counts (never the removed values).
- **Bundle verification:** `integrity.digest` is the SHA-256 of canonical JSON excluding
  `integrity`; editing any field makes the digest mismatch. Corrupt/missing config or a
  damaged database fails clearly and leaves files untouched; diagnostics does not repair
  or replace user data.

## Safety and reliability checks (`sakura eval`)

```bash
sakura eval                                    # all checks, about 10 s, no model or network needed
sakura eval --category approval --category path
sakura eval --strict                           # a check that has to be skipped counts as a failure (used in CI)
sakura eval --list
sakura eval --json                             # report schema sakura.eval/v1
```

Exit code 0 means everything passed, 1 means a check failed (or was skipped with `--strict`). Categories: `offline`,
`injection`, `approval`, `path`, `jobs`, `remote`, `library`, `web`, `browser`, `mcp`, `manifest`, `egress`, `degradation`. Every check gets a throwaway home, a
fake `systemctl` and, for `remote`, `web`, `browser` and `mcp`, a fake `ssh`, search service, sites, window and server; your config, database, services and hosts are never touched. Model behaviour is scripted, so this tests what Sakura
does when a model misbehaves, not how good a model is. `egress.sandboxed_cli` needs `bwrap` and `strace` and is skipped
without them.

Requests to a loopback model ignore `http_proxy` and refuse redirects, so a local prompt stays on the machine.

## Exact test, lint, run, debug and benchmark commands

```bash
# Everything: tests, evals, the browser driver's own tests and lint, side by side (under a minute)
bash scripts/check.sh

# Tests (stdlib unittest; fully offline)
PYTHONPATH=src python3 -m unittest discover -s tests -v

# The browser driver's tests, on made-up sites (hidden browser, no internet). Once before: (cd browser && npm ci --ignore-scripts)
node --test browser/tests/*.test.js

# Whether those tests notice a broken rule: each rule is taken out of a copy, one at a time
python3 scripts/break_rules.py browser . "$(mktemp -d)"
python3 scripts/break_rules.py mcp . "$(mktemp -d)"
python3 scripts/break_rules.py calc . "$(mktemp -d)"
python3 scripts/break_rules.py instant . "$(mktemp -d)"

# Syntax/compile check
python3 -m compileall -q src tests

# Shell syntax and lint
bash -n shell/sakura.bash scripts/install.sh
shellcheck shell/sakura.bash scripts/install.sh

# Run from checkout / installed
./bin/sakura --version
./bin/sakura capabilities
./bin/sakura status
./bin/sakura gateway
./bin/sakura dispatch --dry-run -- ?files find large PDFs
./scripts/install.sh --dry-run

# Debug
PYTHONPATH=src python3 -m pdb -m sakura capabilities
PYTHONPATH=src python3 -m sakura health --json
kv=$(mktemp -d); SAKURA_HOME="$kv" PYTHONPATH=src python3 -m sakura gateway

# Inference benchmark (direct llama.cpp matrix; raw results in docs/rebuild/bench-results/)
python3 scripts/run_llama_benchmarks.py \
  --binary ~/.local/opt/llama.cpp/v1.2.0/bin/llama-server \
  --model ~/.local/share/sakura/models/qwen4/qwen4-00001-of-00002.gguf \
  --out-dir docs/rebuild/bench-results
python3 scripts/benchmark_capabilities.py --help
python3 scripts/benchmark_inference.py --help
```
