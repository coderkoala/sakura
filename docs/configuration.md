# Configuration

Sakura works without any configuration. `sakura config init` writes the defaults to `~/.config/sakura/config.toml`, and
`sakura config init --stdout` only prints them. Leave out what you do not want to change.

After a change, `sakura health` says whether the file can be read.

## The files

All of them are in `~/.config/sakura/`. You write them; Sakura changes `config.toml` only for switches such as `sakura web on`.

| File | What it is for | Start with |
| --- | --- | --- |
| `config.toml` | settings, see below | `sakura config init` |
| `remote.toml` | [other computers](guide/other-computers.md) and what may run there | `sakura remote template` |
| `local.toml` | [commands of your own](guide/automation.md#commands-of-your-own) | `sakura local template` |
| `routines.toml` | [routines](guide/automation.md#routines) | `sakura routines template` |
| `rules.toml` | [rules](guide/automation.md#rules) | `sakura rules template` |
| `mcp.toml` | [MCP servers](guide/web-and-programs.md#tools-from-other-programs-mcp-servers) | `sakura mcp template` |
| `never.txt` | [what Sakura may never touch](privacy-and-safety.md#what-sakura-may-never-touch) | `sakura never PATH` |
| `personas/` | [personas](guide/asking.md#personas) | a Markdown file |

A mistake in `remote.toml`, `local.toml`, `rules.toml` or `mcp.toml` switches the whole file off, and the command of that name says what is wrong. A
half-understood file would be worse. Files that other users can write to are refused.

## `config.toml`

### `[assistant]`: how it answers

| Key | Default | Meaning |
| --- | --- | --- |
| `language` | `"auto"` | `auto` (English or Nepali, like the question), `english`, `nepali` |
| `style` | `"concise"` | `concise`, `normal`, `detailed` |
| `active_projects` | `[]` | up to 20 folders whose text files may be searched for an answer, besides the current one |
| `persona` | `""` | the name of a [persona](guide/asking.md#personas) |
| `reasoning_effort` | `"default"` | `default` (what the provider says), `none`, `minimal`, `low`, `medium`, `high` |

### `[gateway]`: how it looks

| Key | Default | Meaning |
| --- | --- | --- |
| `style` | `"auto"` | `plain` for no colour, no live line and no Markdown |
| `width` | `88` | widest line, 40 to 200 |
| `page_lines` | `20` | shortest page before `-- more --` |
| `preload_model` | `true` | load the model when the gateway opens |
| `reasoning` | `"summary"` | how much of the model's thinking is shown: `off`, `summary`, `full` |
| `control_o` | `true` | Ctrl+O opens the panel for this |

`NO_COLOR` in the environment drops the colour and keeps the layout.

### `[models]`: which model does what

| Key | Default | Meaning |
| --- | --- | --- |
| `default_role` | `"primary"` | the role that answers questions |
| `context_mode` | `"default"` | `extended` uses `context_extended` of the model |
| `inference_profile` | `"expert-cache-32k"` | how the model service starts the server: `sakura models profiles` |

`[models.providers.NAME]`, `[models.catalog.NAME]` and `[models.roles]` say where a model runs, which models there are, and who does what. See
[Models](models.md).

### `[planner]`: how long a question may take

| Key | Default | Meaning |
| --- | --- | --- |
| `max_steps` | `4` | rounds with the model that may lead nowhere. Each one that gets further adds one, up to 8 more (12 with the browser) |
| `ask_timeout_s` | `300.0` | longest time for one question |
| `max_tool_output_chars` | `12000` | how much of a result the model gets to read |

### Switches for what goes out or looks in

| Key | Default | Meaning |
| --- | --- | --- |
| `[web] mode` | `"off"` | `ask` (once in each conversation) or `on` |
| `[web] search_url` | `"http://127.0.0.1:8888"` | your SearXNG, which must allow `format=json` |
| `[browser] mode` | `"off"` | set with `sakura browser setup` |
| `[browser] channel` | `"chromium"` | or `chrome`, for an installed Google Chrome |
| `[screen] mode` | `"off"` | `ask`: every picture needs its own yes |

### Talking

| Key | Default | Meaning |
| --- | --- | --- |
| `[voice] reply` | `"off"` | `on` reads answers out |
| `[voice] reminders` | `"off"` | `on` reads reminders out |
| `[voice] voice` | `"bella"` | `nicole`, `sarah`, `sky`, `emma` or `isabella` |
| `[voice] speed` | `"normal"` | `slow` or `fast` |
| `[voice] name` | `"sakura"` | one word: what you [call it](guide/talking.md#hands-free) |

### The rest

| Key | Default | Meaning |
| --- | --- | --- |
| `[policy] approval_ttl_seconds` | `600` | how long an approval counts |
| `[jobs] poll_interval` | `1.0` | seconds between two looks of `sakura jobs worker --daemon` |
| `[jobs] default_timeout_s` | `300.0` | longest run of a job |
| `[privacy] memory_default_ttl_days` | `0` | new notes run out after this many days; 0 is never |
| `[privacy] conversation_retention_days` | `0` | what `sakura data prune` takes as the limit for saved conversations; 0 is none |
| `[session] ...` | `0`, `[]` | defaults of `sakura session start`: [sessions](guide/automation.md#sessions-a-smaller-sakura) |

## Environment variables

| Variable | What it changes |
| --- | --- |
| `SAKURA_HOME` | one folder for configuration and data together. The way to try things out |
| `SAKURA_CONFIG`, `SAKURA_DB`, `SAKURA_CALENDAR` | the settings file, the database, the calendar file |
| `SAKURA_REMOTE`, `SAKURA_LOCAL`, `SAKURA_ROUTINES`, `SAKURA_RULES`, `SAKURA_MCP` | the file of that name |
| `SAKURA_PERSONAS_DIR` | folders with personas, separated by `:` |
| `SAKURA_SESSION` | the [session](guide/automation.md#sessions-a-smaller-sakura) to use |
| `SAKURA_SHELL_CONTEXT` | `0` keeps your last command from Sakura |
| `SAKURA_DETAILS` | `1` always says how an answer came about and was checked, like `--details` |
| `SAKURA_BIN` | the program that `?` starts |
| `SAKURA_DOTFILES_SECRETS_DIR` | the folder for [secrets](privacy-and-safety.md#secrets) |
| `SAKURA_SYSTEMD_DIR` | where units are written |
| `SAKURA_MACHINE_PROFILE` | the optional [machine profile](integration/dotfiles-manifest.md) |
| `XDG_CONFIG_HOME`, `XDG_DATA_HOME` | respected as usual |

`--config FILE` on the command line goes before `SAKURA_CONFIG`.
