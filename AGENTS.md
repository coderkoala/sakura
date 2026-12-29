# Sakura repository guide

Sakura is a local-first personal assistant rebuilt from the former Open
Interpreter/Codex checkout. The Rust/Codex engine and all upstream build/install/runtime
paths are intentionally removed. Runtime code is standard-library Python 3.11+ with
SQLite/FTS5; no network dependencies and no Node/Rust toolchain are required. Only the optional browser window (`browser/`) and the coding harness (`coding/`) use Node.

What to build next, and the rules for it: `docs/rebuild/PLAN.md`; answered owner decisions are
recorded in `docs/rebuild/OWNER-DECISIONS.md` (and design proposals for screen reading/hotkey window
in `PROPOSAL-screen-reading.md` / `PROPOSAL-hotkey-window.md`).

## Architecture map

- `src/sakura/runtime.py` — XDG paths and env overrides (`SAKURA_HOME`, `SAKURA_CONFIG`,
  `SAKURA_DB`, `SAKURA_MACHINE_PROFILE`/`SAKURA_MACHINE_MANIFEST`, `SAKURA_SYSTEMD_DIR`).
- `src/sakura/config.py` — single authoritative TOML config; model roles (`primary`,
  `coding`, `fast`, `heavy`, `embeddings`, `vision`, `speech`), providers, loopback/cloud
  enforcement (`load_config`, `config_from_dict`, `default_config`).
- `src/sakura/db.py` — SQLite schema/migrations: `conversations`, `memories`, `jobs`,
  `job_logs`, `execution_records`, `approvals`, `model_calls` + FTS5.
- `src/sakura/capabilities.py` + `builtins.py` — typed capability contract, `ArgSpec`
  validation, preview/run/verify/idempotency/rollback metadata and built-ins
  (`service.restart`, `service.status`, `media.convert`, `files.search`, `system.status`,
  `git.status`, `memory.search`, `time.now`, `calc.run`, `shell.run`, plus instant capabilities from `instant_caps.py`).
- `src/sakura/calc.py` + `calc_child.py` — `calc.run`: a model's Python calculation in a
  child behind a seccomp wall (no files, programs or network; 3 s, 400 MB, 4 KB output),
  parent-owned clock and output limit, and the line naming numbers in an answer that
  were neither in the question nor calculated.
- `src/sakura/instant.py` + `instant_caps.py` — instant answers without a model: matches a
  question against each read-only capability's declared examples (`says` with arguments),
  other words and filler words; one unexplained word, more than one capability fitting, or
  nothing found hands it to the model. `instant_caps.py` has ports, installed programs,
  lookup, media command suggestions and numbers (arithmetic, percentages, sums, counting,
  dates, units). `sakura ask` always asks the model.
- `src/sakura/library/` — more capabilities, one file per subject, written with `kit.py`. The guide is
  `examples/capabilities/README.md`, the rules are code in `kit_check.py`, and `shelf.py` is how a model finds one.
  The fixed prompt names every tool family (the part of an id before the first dot), and in a context of 4096 tokens there is no room left:
  put a new tool into a family that exists.
- `src/sakura/browser.py` + `browser/` — the browser window that the owner shares with the local model, and its Node driver. Both sides check
  the rules of `docs/rebuild/SPEC-browser.md`; `fake_browser.py` has to answer like the driver (`test_both_answer_alike`).
- `src/sakura/coding.py` + `coding_cli.py` + `coding/` — `sakura code`: pi in a bubblewrap sandbox, free in one project, with a broker
  for memory and for what needs the owner's yes. Contract: `docs/rebuild/SPEC-code.md`. The rules are in `coding.py`, never in `sakura.js`.
- `src/sakura/chat.py` + `chat_cli.py` + `chat/` — `sakura chat`: the conversation in another pi, which shares nothing with `sakura code`. Contract: `docs/rebuild/SPEC-chat.md`.
  The rules are in `chat.py` and `policy.py`. Never switch pi's own tools on there: the owner's yes comes from that process.
- `src/sakura/reference.py` — documentation and manual pages in `reference.db`; `src/sakura/tryout.py` — `code.try`, a program in an empty sandbox.
- `src/sakura/policy.py` — model-independent allow/approval/deny rules, canonical args
  digest, path/sensitive-location/workspace restrictions.
- `src/sakura/approvals.py` — exact-args SHA-256 approval requests, approve/deny/consume
  (single-use, expiring).
- `src/sakura/audit.py` — hash-chained `execution_records` append/verify.
- `src/sakura/executor.py` — validate → policy → approval → preview/run → independent
  `verify` → audit. All subprocesses go through `proc.run_process` (`shell=False`, fixed
  argv, timeout, cancellation token).
- `src/sakura/providers.py` + `models.py` + `profiles.py` — provider interface (direct
  llama.cpp, local OpenAI-compatible; explicit cloud only), SSE streaming with TTFT and
  cancel/deadline state, role resolution, named inference profiles, health/status, no
  fallback. Direct `llama-server` is the canonical local backend.
- `src/sakura/model_packages.py` — fail-closed local model package verification:
  catalog `license` + `package_files` (relative shard/projector path, SHA-256, exact
  size), explicit `sakura models verify [ROLE] [--all]` hashing/cache in SQLite
  (`model_package_verifications`, migration v6), stat-fingerprint/metadata cache checks
  before `ask` and model service install/start/restart, digest in `model_calls`,
  model-origin audit details and `health`; previews report state, no bypass/downloads.
- `src/sakura/diagnostics.py` — redacted local diagnostics bundle (`sakura diagnostics
  [--out FILE [--force]] [--json]`): allowlisted metadata only (no memory/conversation/
  document content, prompts, logs, args/previews, raw config/env or secrets), aggressive
  recursive path/username/hostname/URL/credential/private-key/token/secret/email redaction
  with counts only, canonical SHA-256 integrity, stdout or atomic 0600 `--out`, no network/
  systemctl probes.
- `src/sakura/service.py` — user systemd unit management for direct llama.cpp
  (`sakura models service render/install/start/stop/restart/status/enable/disable/
  uninstall`): strict absolute executable/existing model paths (`--allow-missing-model`
  only for render/install), force-to-overwrite, fixed argv `systemctl --user`, dry-run,
  loopback-only unit, status with unit state + local endpoint probe; no downloads/root.
- `src/sakura/planner.py` — optional model planning loop over capability tools; streaming
  callbacks, per-call/overall deadlines, cancellation (partial answer not persisted),
  TTFT/timing fields; fenced untrusted tool results; max steps; shell commands only through
  the exact-approval `shell.run` capability (local models only, never in plans/tasks/jobs).
- `src/sakura/namespace.py` — deterministic offline routing for `?sysadmin`, `?music`,
  `?files`, `?git`, `?tidy`, `?pdf`, `?undo`, `?local`, `?routine`, `?reasoning`, `?persona`,
  `?checkup`, `?disk`, `?backup`, `?project`, `?log`, `?compare`, `?sakura` and CLI dispatch;
  no shell evaluation.
- `src/sakura/gateway.py` — discoverable line-oriented interactive gateway (`sakura` / `?sakura`).
- `src/sakura/memory.py` + `conversations.py` + `data.py` + `privacy.py` — explicit
  user/project memory with FTS5, provenance/sensitivity/opt-in expiry, live gateway
  conversations in memory only (not persisted by default; `ask --save` opts in, prune/export
  for saved rows), versioned memory/conversation data bundle
  export/restore/delete/verify, owner-only 0700/0600 atomic storage, secure delete/VACUUM;
  no implicit ingestion/auto-deletion/auto-export.
- `src/sakura/rules.py` — `rules.toml`: conditions looked at once a minute by the jobs worker. A rule only reads (`why_not_run`); state is kept
  before anything is done, so nothing repeats each minute.
- `src/sakura/jobs.py` — persistent single-shot jobs/reminders, worker, logs,
  cancellation, retry, independent verification, systemd user service+timer render/install.
- `src/sakura/tasks.py` — durable multi-step static typed-capability tasks in separate
  `tasks`/`task_steps` tables (migration v3): atomic plan validation, SQLite checkpoints,
  approval wait/resume, explicit interrupted-step retry, stop-on-failure, pause/resume/
  cancel, terminal delete; user CLI/gateway only; no model creation or shell strings.
- `src/sakura/shell_context.py` — reads the shell's last command and exit code from
  `SAKURA_LAST_COMMAND`/`SAKURA_LAST_STATUS`, cleans/redacts/caps it, and gives the prompt note
  (local models only) and `?why` line; never command output. Interactive Bash hook in
  `shell/sakura.bash` chains `PROMPT_COMMAND` once, opt-out `SAKURA_SHELL_CONTEXT=0`.
- `src/sakura/screen.py` + `screen_cli.py` — optional `screen.read` OCR capture of the active
  window or whole screen with KDE Spectacle + tesseract: off by default (`[screen] mode=off|ask`),
  exact approval every capture, `alone=True`, local-only, private temp image deleted before return,
  OCR text cleaned/redacted/bounded and never stored. `sakura screen [status|on|ask|off]`.
- `src/sakura/hotkey.py` + `hotkey_cli.py` — `sakura hotkey` quick-prompt/status window (PyQt6,
  kdialog fallback) with in-window exact approvals (typed production confirm); same executor/policy/
  audit as gateway, in-memory conversation only, and shows MCP form questions in a dialog (PyQt6 or
  kdialog) with schema validation; `--instructions` prints KDE Ctrl+Alt+Space steps. Does not edit
  KDE shortcut settings.
- `src/sakura/fleet.py` — read-only verdict-first report across declared remote computers
  (`sakura remote fleet`, gateway `remote fleet`, capability `remote.fleet`); uses only
  each host's read-only status facts, at most 5 findings per host, no files/secrets/changes.
- `src/sakura/mcp.py` + `mcp_cli.py` — MCP servers declared in `mcp.toml`, trusted tools as typed
  capabilities, and form-mode elicitation shown on an MCP server question card (`inputResponses` +
  `requestState` retry for 2026-07-28 servers, direct requests from older servers; sampling/URL/roots/
  resources/prompts refused). `sakura mcp list|check|trust|forget|template`.
- `src/sakura/remote.py` — other computers. `remote.toml` declares hosts and commands; each becomes a typed capability
  `remote.HOST.COMMAND`. ssh runs with a fixed set of options. Markers around the command's output tell its exit code from
  ssh's own, so a lost connection is "unknown", never success. Any mistake in the file disables all of it.
- `src/sakura/plans.py` — `plan.run`: several steps, one approval, carried out as a task. Also reads a typed "ssh to HOST,
  then ..." without a model.
- `src/sakura/documents.py` — opt-in local document index (migration v4): explicit root
  grants, strict exclusion rules, local extraction/chunking + line citations, FTS5
  snapshot, optional loopback-only hybrid embeddings, refresh/rebuild/remove/clear/verify;
  read-only `docs.search` capability local-planner-only (`model_local_only`).
- `src/sakura/render.py` — ASCII cards/wrapping, provenance labels and interactive TTY
  pager for gateway/cards and human CLI outputs; no ANSI/color, no authority changes.
- `src/sakura/terminal.py` — the gateway at a real terminal: colour, live status, streaming markdown, line editing.
  Everything it shows that came from a model, file or program goes through `clean` first. Pipes, `--json`, `TERM=dumb`
  and `[gateway] style = "plain"` never reach it. What other commands print at a terminal goes through `safe_output`.
- `src/sakura/context.py` — what the model is shown. Whatever changes with every message (the clock) belongs in the
  newest user message; a change near the start of the prompt makes the server read all of it again. A cloud model gets
  a short prompt of its own, its name and the question: no tools, no facts, no earlier turns.
- `src/sakura/session.py` — persistent named SQLite sessions (`session start/use/stop/
  status/list/reset/delete`, `--session`/`SAKURA_SESSION`, config `[session]` defaults):
  all-action capability allowlist ceiling, per-ask model/tool/mutating budgets, durable
  task call budget, sliding-window rate limits, persistent usage; snapshots inherited by
  tasks/jobs; opt-in/unlimited defaults; model cannot alter/reset.
- `src/sakura/manifest.py` — optional dotfiles `sakura.machine-profile` v1 consumer
  (untrusted JSON, absent/malformed/outdated/incompatible tolerated).
- `src/sakura/manifest_bridge.py` — read-only typed manifest command/gateway namespace
  bridge (`manifest bridge|namespaces|resolve`, gateway `manifest ...`, `?<namespace>`
  previews, completion): safe identifiers/operation enums/absolute executable checks,
  invalid entries skipped with warnings, built-ins win, strict no-execution (prints
  quoted argv preview only; never subprocess/shell/network/model-visible).
- `src/sakura/cli.py` + `cli_common.py`, `cli_data.py`, `cli_models.py`, `cli_shell.py`,
  `cli_system.py`, `cli_tasks.py` — CLI parser/main facade and focused command-handler modules;
  `src/sakura/gateway.py` + `gateway_commands.py`, `gateway_render.py` — gateway core,
  command handlers and terminal rendering/explanation helpers; `app.py`, `system.py`,
  `verify.py` — composition root, read-only host facts and independent verification helpers.
- `src/sakura/reports.py` — deterministic `?why`, `?recap` and one-line `?status` reports
  from the local audit/model-call stores and `/proc`; `src/sakura/suggestions.py` — three
  computer/folder-tailored `?` examples and the once-only first-run tour marker.
- `src/sakura/secrets.py` — owner-invoked age-encrypted credentials in the dotfiles secrets
  store (`remember secret NAME VALUE`, `remember this as secret NAME`, `secrets`,
  `forget secret NAME`); plaintext only via `age` stdin, never in SQLite or model context.
- `src/sakura/local_commands.py` — owner-declared local commands in `local.toml`
  (`SAKURA_LOCAL`): fixed argv, argument regexes, required check/expect for changes,
  optional `on_failure`, timeouts; each becomes typed capability `local.NAME` with
  `always_approval=True` for changes, declaration-binding digest and independent check.
  Bad file disables all local commands and is named by `local list`/health.
- `src/sakura/routines.py` — named routines from built-ins (`morning`, `full-disk`, `share`)
  plus `routines.toml` (`SAKURA_ROUTINES`): validated typed task-plan templates with
  placeholders/defaults, each registered as `routine.NAME` capability with preview, task
  checkpoints, one plan approval (propagated per-step) and audit verification.
- `src/sakura/reasoning.py` — reasoning display/effort settings (`session_state` keys
  `ui.reasoning_display`, `assistant.reasoning_effort`), `?reasoning`/`reasoning` command,
  request override `reasoning_effort`, and Ctrl+O panel text/cycles. Display `off`/`summary`/`full`
  (default summary), effort `default|none|minimal|low|medium|high` (default default).
  `AskView` streams full reasoning dimmed and cleaned without saving it; `LineEditor` binds
  Ctrl+O by default (`[gateway] control_o`) with a private marker and restores typed text via
  the readline pre-input hook; Gateway reads one raw key for the panel. Config defaults:
  `[gateway] reasoning="summary"`, `control_o=true`, `[assistant] reasoning_effort="default"`.
- `src/sakura/tidy.py` — reversible tidying built-ins with `always_approval=True`, previews,
  plan-binding `binding_fn`, independent verification and `_undo` actions: `tidy.sort`,
  `tidy.clean` (Trash only), `tidy.convert` (batch ffmpeg via temp files), `pdf.merge`,
  `pdf.split` (fixed argv temp + header/pdfinfo/qpdf checks). Included in `app.py`'s shelf list.
- `src/sakura/undo.py` — `UndoStore` over SQLite `undo_records` (migration v7), freedesktop
  Trash move/restore under `$HOME/.local/share/Trash`, `undo.last` (`?undo`, `sakura undo`)
  applying newest active actions in reverse with preflight/check; Executor records `_undo`
  only after verification passes. Library `trash.put` and `media.convert` also record undo.
- `src/sakura/personas.py` — local persona/skill access: reads `~/.agents/skills/*/SKILL.md`
  and `~/.config/sakura/personas` (`SAKURA_PERSONAS_DIR` override), strips legacy external-tool
  sections, tracks runtime selection in `session_state['assistant.persona']`, handles
  `?persona [list|show|use|active|off|reset]`, and provides read-only instant capabilities
  `persona.list`/`persona.show`. Selected persona enters only the local system prompt
  (never cloud), bounded, with an explicit no-override rule; config `[assistant] persona`,
  one-off `sakura ask --persona NAME`.
- `src/sakura/checkups.py` — read-only check-ups: `system.checkup` (verdict first, at most
  five findings, next step; disk/memory/temperature/failed services/log errors), `disk.space`
  (what fills a directory, bounded sizes-only scan), `backup.check` (newest backup opened
  read-only, JSON integrity digest/ZIP/TAR/gzip/SQLite checks, never decrypts `.age`),
  `project.overview` (git branch/commits/changes or folder listing), `log.check` (bounded
  file/journal tail error+warning summary). All fixed argv, no mutation.
- `src/sakura/compare.py` — `docs.compare`: line diff for documents (local extractors) and
  cell diff per sheet for CSV/TSV/XLSX (stdlib XML reader), read-only, sensitive paths refused.
- `src/sakura/knowledge.py` — bounded pre-answer retrieval for local models from normal
  user/project notes, indexed documents and project files (current folder + active projects);
  returns path/line/date sources shown in a fenced local-knowledge block and under answers.
  `memory.save` is a built-in `modify` capability with `always_approval`; only an approved exact
  digest saves the note. Assistant style/language/active projects live in `[assistant]` config.
  Gateway `remember this [as TITLE]` saves the previous answer as source `remember` (not in
  `TYPED_SOURCES`, so it is search-only, not fixed-prompt context); `?continue [question]`
  continues the live or latest explicitly saved conversation.
- `shell/sakura.bash` (also packaged as `src/sakura/sakura.bash`) — Bash `?` namespace via
  preserved `command_not_found_handle`, completion, history/keybinding-neutral Atuin/ble.sh
  diagnostics; `sakura shell status` read-only integration checks;
  `scripts/install.sh` — user-local installer (`docs/integration/atuin-blesh.md`).
- `scripts/benchmark_inference.py` + `scripts/run_llama_benchmarks.py` +
  `scripts/run_inference_sweep.py` — direct llama.cpp loopback benchmark harnesses and
  profile/quantisation grid sweep; `scripts/benchmark_capabilities.py` — live
  typed-capability/safety gate through the real Planner+Executor; raw results in
  `docs/rebuild/bench-results/`, reports in `docs/rebuild/INFERENCE-BENCHMARK.md` and
  `docs/rebuild/CAPABILITY-BENCHMARK.md`.
- `schemas/machine-profile.v1.schema.json` — optional integration contract.
- `docs/README.md` is the index of the documentation: `docs/guide/` for users, `docs/reference/` made by `scripts/build_docs.py` (never by hand;
  run it after a change to a command or capability), `docs/rebuild/*` for specifications and records (including the `REQUIREMENTS.md` backlog).
  `tests/test_docs.py` parses every `sakura` example with the real command line and follows every link.
-   `docs/integration/dotfiles-manifest.md`, `tests/`.

## Execution-flow map

1. Shell/CLI: `?ns ...` or `sakura ...` → `namespace.route_argv/route_text` (or argparse)
   → `Executor.execute` for typed capability, or `Gateway.run`, or `Planner.ask`.
2. Execution: `Capability.validate` → `Policy.evaluate` (canonical digest) →
   `ApprovalStore` if destructive/privileged/external/irreversible or model modify →
   `Capability.preview` (dry-run) → `Capability.run` (fixed argv) →
   `Capability.verify` (independent) → `AuditLog.append` hash chain.
3. Model planning: `ModelRegistry.resolve` (never cloud implicitly) → provider `/v1/models`
   health + `/v1/chat/completions` tool call → strict JSON args → `Executor.execute` with
   `actor="model"` (external policy/approval; tool output fenced `<untrusted_data>`).
4. Jobs: submit → SQLite job row → `sakura jobs worker --once`/daemon or systemd user timer
   → claim due job → executor/independent command verifier → logs/status/cancel/retry.
5. Tasks: `sakura tasks create --plan` → validate all typed steps → `tasks`/`task_steps`
   → `tasks run` step checkpoint → executor (`actor=user, source=task`) → approval pause/
   resume, failure/manual retry, crash interruption → explicit step retry.
6. Plans: `plan.run` → one approval whose digest covers every step's own digest → a task, with a single-use approval made
   for each step → the task runs → what is left of those approvals is withdrawn. A model can only ask for a plan.
7. After `approve` in the gateway, `Planner.carry_on` gives the model the result in the prompt it had stopped at.

## Invariants

- No generic SQL/network/filesystem capability for models. Owner decision 14 permits one
  free-form shell capability, `shell.run`, with **exact approval every single time**:
  local models only, `always_approval=True`, `alone=True` (never in plans, tasks or jobs),
  preview shows the exact command and resolved folder, approval digest binds both, stdout/
  stderr are bounded and secret-redacted, and verification says Sakura cannot check what
  changed. All other subprocesses keep fixed argv with `shell=False`; model-written code may
  run only through `calc.run` inside the seccomp/limit wall, never by loosening `kit_rules.py`.
  Instant answers without a model use only read-only capabilities with declared examples
  and answers, through the executor, policy, session limits and audit log; one unexplained
  word, more than one fitting capability, or nothing found hands the question to the model.
  `sakura ask` always asks the model.
- Step 3 never a dead end: when an installed local llama.cpp service is unreachable,
  `Planner` tries `ModelServiceManager.start()` once (fixed `systemctl --user` argv,
  installed unit and verified package only; never cloud/other providers or an absent model
  on a healthy server), returns promptly with the start result and three folder/machine
  examples, and records the failure in `model_calls` for `?why`. Web mode `off` turns a
  changing-world question (without piped text) into `Search words: ...` and
  `sakura web on`, without calling a model; stable and piped questions are unchanged.
  `?why`, `?recap`, `?status` are deterministic local reports; the tour marker lives in
  `session_state.ui.tour_seen`; `?continue` is the short continuation form (live gateway
  conversation or latest explicitly saved conversation; nothing is auto-saved).
- Step 4 your own knowledge first: every local model question checks normal notes; questions
  with knowledge cues (decide/agree/note/policy/where/find/explain/why/how) also search the
  opt-in document index and bounded text project files for cwd + `assistant.active_projects`.
  Sensitive/expired notes, hidden/sensitive paths, symlinks and forbidden session sources are
  skipped; results are fenced `<untrusted_data source="local_knowledge">` with path/line/date
  and shown under `local sources:`. Cloud models receive no retrieval. `memory.save` has
  `always_approval=True` and policy always requires exact-argument approval, so a model can
  only suggest a note; approval saves it as source `model`, denial saves nothing. `[assistant]`
  `language`/`style`/`active_projects` guide the local prompt (cloud gets style/language only).
  `[assistant] persona` / `?persona use NAME` / `sakura ask --persona NAME` add one installed
  local persona/skill to local prompts only, after stripping stale external-tool sections,
  with an explicit no-override-of-rules/tools/policy rule; cloud prompts never get personas.
- Step 6 tidying: every `tidy.*`/`pdf.*` capability has a read-only preview, `always_approval=True`
  (owner approval required too), a binding hash of the current file plan, independent
  verification and recorded undo actions only after success. User files are never unlinked:
  cleaning/undo move them to `$HOME/.local/share/Trash` with `.trashinfo`; only Sakura's own
  hidden temporary files are unlinked on failure. `?undo` (`undo.last`) is `alone=True`,
  preflights and verifies every reverse action, and is bound to the newest record for models.
  Path arguments including lists (`inputs`, `left`, `right`) are resolved and checked by policy.
- Step 8 MCP questions: form-mode elicitation on an MCP server's tool call is shown on a card naming the
  server, tool message and fields; answers are validated against `requestedSchema` and returned as
  `inputResponses` with the exact `requestState` on a retry, or as an older server's direct response. No
  answer with no terminal fails before running; sampling, URL mode, roots, resources and prompts are refused.
- Step 8 screen reading/hotkey (owner answered follow-up choices): `screen.read` exists only when
  `[screen] mode=ask` and display/Spectacle/tesseract exist; every capture needs exact approval,
  scope is active/full, image is in a private temp folder deleted before return, OCR text only,
  cleaned/redacted/bounded, local-only, `alone=True` (never plan/task/job). `sakura hotkey` is a
  PyQt6 (kdialog fallback) quick-prompt window with one-line status and in-window exact
  approve/deny (production typed confirm); it uses the normal planner/executor/policy/audit and
  keeps turns in memory only; it never edits KDE shortcut settings.
- Owner decisions (25 Dec): scheduled capability approvals last 24 hours after their scheduled time
  and one run; interactive Bash exports only last command+exit code for local `?why`/questions
  (never output; cloud never; opt-out); `models service install` writes 0600 units; `browser sync SITE...`
  accepts sites/URLs directly; `remote.fleet`/`sakura remote fleet` is read-only status only;
  `shell.run` exact-approval shell exists as above; screen reading and hotkey window are proposals only.
- Step 7 scheduled/declared work: jobs parse local clock forms and local-zone naive ISO
  timestamps, retry failed/verification-failed attempts with exponential backoff up to
  `max_attempts` (1–20), pause/resume queued/scheduled/running jobs, record notifications in
  SQLite `notifications` (and optional `notify-send` with display), and extend scheduled
  capability approval TTL to cover the due time; expired scheduled approvals end
  `approval_invalid` without running. Declared local commands (`local.*`) use fixed argv/no
  shell, arg regexes, check/expect verification, optional on_failure, and always-approval
  for changes. Routines (`routine.*`) are typed task plans; policy propagates step
  `always_approval` and `always_approval` steps require approval through routines/plans.
- Reasoning display/effort: Ctrl+O is on by default at real terminal prompts, reads one key
  for the panel, preserves typed text, and writes only local session_state; reasoning text
  is displayed only in `full` mode (cleaned, never saved) and effort override is applied as
  a per-request `reasoning_effort` without modifying provider config on disk.
- Approval bound to exact canonical capability+args digest; single-use; expiring; model
  cannot self-approve; sensitive paths and model paths outside cwd denied.
- Independent verification required for success; exit code 0 alone is never success.
- What may run on another computer is decided by `remote.toml` alone. Never add a free-form remote command, and never
  weaken `SSH_OPTIONS`. An approval covers the declaration and the address ssh would connect to, and is void when either
  changes. Production is approved by typing the host's name. Cloud models are not told that other computers exist.
- Every preview says which computer it is about (`on`). The model once asked to restart a service here when told to
  restart it on another host; the card is what lets the user notice.
- A library capability runs programs through `kit.run` only, uses no network, and checks a change by looking again.
  `sakura kit check` has to pass. Never loosen a rule to get a file through, and never load capabilities from outside the
  repository.
- `cap_use` is unpacked before policy. Approval cards, session limits and the log always name the real capability.
- Never copy phrases from `scripts/questions/` into the library: they measure whether it works for words it has not seen.
- After `ssh to HOST` only commands declared for that host are steps. A capability of this computer named there is refused.
- An approved request is recorded under whoever asked for it (`actor`, `source`), with `approved_by`. A model's request
  stays a model's request.
- An empty or unreadable session allowlist allows nothing. Only a missing one means no limit.
- An unknown or mistyped setting is an error, and so is a config file that was named but does not exist.
- Durable tasks contain static typed capability steps only (user CLI/gateway created, or an approved plan);
  completed checkpoints are never re-run, interrupted steps require explicit retry, and
  risky steps still wait for exact-argument approval.
- Local providers must be loopback; cloud provider config is inert unless explicitly
  selected with `sakura ask --provider ID`; no substitute model on unavailability.
  Model service management is local `llama_cpp` only, writes a canonical user unit only
  on explicit install (no auto start/enable; conflicting units require `--force`), and
  uses fixed `systemctl --user` argv with no root, downloads or cloud fallback.
  Local package-backed model use (`ask`, service install/start/restart) fails closed
  unless explicit `models verify` cached a proof matching declared license/files,
  aggregate package digest and current file stat fingerprints; metadata missing, stale/
  failed/mismatched packages are refused without provider fallback, and digests/license
  appear in model calls, model-origin audit details and health.
  Diagnostics output is allowlisted and recursively redacted; it never includes user
  content/logs/args/secrets, never probes network/systemctl, and `--out` writes atomic
  0600 files without overwriting unless `--force`.
  Manifest command/gateway namespace bridge is read-only and never auto-executes: only
  validated manifest declarations resolve to previews/usage; built-in namespaces keep
  precedence; invalid/degraded manifests never block built-ins or crash.
  Streaming is SSE-first with JSON fallback; Ctrl-C/timeout cancels promptly, leaves
  gateway usable, saves user turn only (no partial assistant persistence), and returns
  cancelled/timed_out status with visible TTFT diagnostics.
- Untrusted data (file/command/tool output) is fenced in planner messages; no hosted tools;
  no telemetry.
- The web (`web.py`, `webpage.py`; contract in `docs/rebuild/SPEC-web.md`) is off until the owner
  turns it on, and only for local models. Looking things up is `external` risk; the owner's
  setting is the one standing permission in `policy.py`, and it never covers words from notes,
  files or this computer. A model never makes up an address. Nothing else may use the network,
  except declared hosts over ssh, an explicitly chosen cloud provider and the browser window.
- The browser window (contract in `docs/rebuild/SPEC-browser.md`) is off until the owner sets it up, only for local models, and always
  visible. One approval in a conversation for looking, one for every press and every text. Passwords, codes, card numbers and
  human checks are the owner's: never solve, fill in or work around one. All input goes through `browser/kaede/human.js`, all traffic through
  `fence.js`. Never read, log or print a cookie. Never run `sakura browser sync`: it copies the owner's sign-ins.
- `browser/kaede/` comes from a private project, but on the owner's express word (24 December 2026) `coderkoala/sakura` is the public target remote (`sakura`). Never push to `origin` (Open Interpreter).
- Memory is explicit only; conversations/jobs/audit are separate tables. No shell history
  or arbitrary file ingestion. Sensitive memories are hidden/redacted and excluded from
  model search/default exports unless explicitly revealed/included; expiry/retention is
  opt-in and only explicit prune/delete physically removes data. One exception, on the owner's word (27 December 2026): after
  `sakura logs keep DAYS` the jobs worker prunes the technical logs named in `keeping.py`, and nothing else.
- Sakura-owned dirs/files are owner-only (`0700`/`0600`), exports/backups are atomic and
  verify schema/checksum/modes; deletes/prunes use `secure_delete` + `VACUUM`.
- Document indexing is explicit-grant/opt-in snapshot only: skip symlinks, hidden/VCS/
  build/cache, sensitive/secret-like/binary/oversized/unsupported files; no background
  watcher or network; optional embeddings and `docs.search` planner exposure are
  local-loopback only (excluded from explicit cloud providers), citations/line ranges
  verified, index excluded from the memory/conversation data bundle.
- Gateway cards/pager are presentation only: approval cards show the effect and every exact argument, `d` adds digest/
  reasons/expiry, an explicit y/yes remains required (one key at a terminal; what was typed before the card is no answer), pager quit
  aborts approval. `a` (owner, 27 December 2026) makes the gateway approve each later exact request of that tool in this
  conversation, only where `gateway_render.may_stand` says so; policy, executor and records do not change. And
  noninteractive output is never truncated; provenance labels state source/trust/model
  locality/verification without changing JSON payloads.
- Session ceilings/budgets/rate limits are opt-in/unlimited by default, enforced externally
  before preview/approval/provider/execution for user/model/tasks/jobs, audited as session
  denials, and never reset/expanded by models; durable task/job snapshots preserve their
  ceiling/task call budget across later session switches/restarts/retries; restricted
  sessions reject user command jobs.
- Optional dotfiles profile is read-only JSON, never sourced/executed; absent/malformed/
  outdated tolerated; the machine-profile exporter never reads `.age` or secrets. Sakura
  has no runtime dependency on `~/dotfiles` for normal operation. Owner-invoked credential
  commands (`remember secret`, `remember this as secret`, `secrets`, `forget secret`) use
  the installed `age` binary and the owner's dotfiles secrets store (`SAKURA_DOTFILES_SECRETS_DIR`,
  `DOTFILES_SECRETS_DIR`, default `~/dotfiles/secrets`) to write/delete encrypted `.age`
  files using `recipients.txt`; values pass on stdin, never enter `sakura.db`, prompts,
  retrieval, logs or output, and Sakura never decrypts existing `.age` files.
- Keep modules focused and small; comments explain intent/invariants, not restating code.
  Do not reintroduce Rust/Codex/Bazel/npm engine paths. `browser/` and `coding/` are the only places with npm packages.

## Exact commands

```bash
# Everything at once: tests, evals, the browser driver's tests, lint
bash scripts/check.sh

# Run tests
PYTHONPATH=src python3 -m unittest discover -s tests -v

# Compile check
python3 -m compileall -q src tests

# Shell syntax/lint
bash -n shell/sakura.bash scripts/install.sh
shellcheck shell/sakura.bash scripts/install.sh

# Run offline from checkout
./bin/sakura capabilities
./bin/sakura kit check
./bin/sakura status
./bin/sakura gateway
./bin/sakura dispatch -- ?files find large PDFs

# Debug a command/interactive pdb
PYTHONPATH=src python3 -m pdb -m sakura capabilities
PYTHONPATH=src python3 -m sakura health --json

# Optional model tests against a local OpenAI-compatible server (direct llama.cpp)
./bin/sakura models status
./bin/sakura models endpoint
./bin/sakura ask "summarize the workspace"

# Re-run direct llama.cpp benchmark matrix (starts/stops loopback llama-server)
python3 scripts/run_llama_benchmarks.py \
  --binary ~/.local/opt/llama.cpp/v1.2.0/bin/llama-server \
  --model ~/.local/share/sakura/models/qwen4/qwen4-00001-of-00002.gguf \
  --out-dir docs/rebuild/bench-results
```

See `docs/README.md` and `docs/rebuild/INFERENCE-BENCHMARK.md` for configuration, shell
integration, jobs/systemd and benchmark commands.
