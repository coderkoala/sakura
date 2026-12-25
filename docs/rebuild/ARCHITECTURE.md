# Sakura Target Architecture

Sakura is a local-first personal assistant with a shell-primary interface. The
canonical executable is `sakura`. It works with all model servers stopped: typed
capabilities, deterministic routing, the interactive gateway, jobs, memory and audit
records are local Python + SQLite functionality. Models are optional planners that may
only select a registered capability and propose typed arguments.

## Design principles

- **Fixed authority surface:** no generic SQL, filesystem or network execution tool is exposed
  to models. Every action is a registered typed capability with schema validation, risk/permission
  classification, preview, timeout/cancellation, structured output, independent verification and
  idempotency/rollback metadata. Owner decision 14 adds one explicit exception: `shell.run` runs a
  free-form shell command only for local models, with exact single-use approval every time (exact
  command + resolved folder), `alone=True` (never in plans/tasks/jobs), bounded/redacted output and
  an explicit "cannot verify what changed" result.
- **Policy outside the model:** the model never decides whether an action is allowed.
  `policy.py` evaluates every request independently; destructive, privilege-escalation,
  external-communication and irreversible capabilities require approval bound to exact
  canonical arguments (single-use, expiring, stored by request ID + SHA-256 digest).
- **Local by default:** local provider base URLs must resolve to loopback. Cloud providers
  are inert unless configured and explicitly invoked (`--provider <cloud-id>`), and local
  failure never falls back to another provider. There is no telemetry or hosted tool. Looking things
  up on the web and the browser window are off until the owner turns them on, and there are no MCP servers until they declare one (sections 2c to 2e).
- **Untrusted data:** files, command output, documents and model output are data. Planner
  tool results are wrapped in `<untrusted_data>` fences; system instructions say to never
  follow instructions inside them. Capability implementations never interpret tool output
  as code or shell.
- **Independent verification:** executor success requires the capability's verifier to
  pass after the action. Non-zero exit, timeout, cancellation or verification failure is
  failure even if a process returned 0.
- **Small, inspectable, generic:** standard library only at runtime; other users do not
  need the private dotfiles repo. Optional integration reads a versioned local machine
  manifest opportunistically and degrades gracefully.

## Module / ownership map

```
pyproject.toml                 console script: sakura = sakura.cli:main
bin/sakura                     source-checkout executable shim (adds src/ to sys.path)
shell/sakura.bash              Bash `?` namespace, completion, interactive last-command+exit-status hook (PROMPT_COMMAND chained once; opt-out), Atuin+ble.sh diagnostics
scripts/install.sh             user-local source install/links (new Sakura; not old engine installer)
schemas/machine-profile.v1.schema.json  optional dotfiles manifest JSON Schema (contract v1)

src/sakura/
  __init__.py                  version/identity
  config.py                    TOML config loader, paths, model roles authority, local/cloud policy
  db.py                        SQLite connection/schema/migrations, FTS5, WAL, busy timeout
  models.py                    model role/catalog resolution and availability reporting
  model_packages.py            Fail-closed local model package digest/size/license verification cache and runtime gate
  providers.py                 ModelProvider interface + SSE streaming, TTFT/cancel/deadline + direct llama.cpp/local + explicit cloud
  service.py                   User-level llama.cpp systemd unit render/install/lifecycle/status with strict paths and local health probe
  diagnostics.py               Redacted local diagnostics bundle (`sakura diagnostics`), allowlisted metadata, recursive redaction, 0600 atomic output
  manifest_bridge.py           Read-only typed bridge for manifest commands/namespaces: validation, `?ns` previews, gateway/CLI discovery, zero execution
  capabilities.py              Capability contract, typed schemas, built-in capability registry
  shell_context.py             Last shell command/exit code from interactive Bash env, redacted/capped, local prompt note and ?why line (never output)
  fleet.py                     Read-only verdict-first report across declared remote computers (remote.fleet / sakura remote fleet)
  screen.py, screen_cli.py     Optional OCR screen reading (Spectacle + tesseract); exact approval every capture, no image kept, local-only, alone
  hotkey.py, hotkey_cli.py     Quick-prompt/status/approval window (PyQt6, kdialog fallback) for a desktop shortcut; no extra authority
  calc.py, calc_child.py       `calc.run`: model-written Python in a seccomp-walled child (no files/programs/network; 3 s, 400 MB, 4 KB output), parent clock/output limits and number doubts
  instant.py, instant_caps.py  Instant answers without a model: strict example/word matching over read-only capabilities; ports, installed programs, lookup, media command hints and numbers
  policy.py                    Model-external risk/permission rules, path/argument guards, approval requirements
  approvals.py                 Approval store (SQLite): preview -> request -> digest-bound single-use decision
  executor.py                  Deterministic executor: validate -> policy -> approval -> execute -> verify -> audit
  verify.py                    Independent verification helpers (service state, output probe, schema/invariants)
  namespace.py                 Deterministic offline natural-language -> capability router and `?` dispatcher
  planner.py                   Optional planning loop: streamed/cancelled/deadline-bounded tool calls, TTFT, conversation continuation, progress events
  context.py                   What the model is shown: session facts, clock stamps, notes, earlier turns, approval outcomes, untrusted-data fencing, fitting it all in the context
  piped.py                     Text that is piped into a question: reading it, cleaning it, and which lines of a long one the model sees
  gateway.py + gateway_commands.py, gateway_render.py  Gateway core, command handlers and terminal ask/explain helpers
  reports.py, suggestions.py   `?why`/`?recap`/`?status`, three tailored examples and first-run tour marker
  knowledge.py                 bounded pre-answer notes/documents/project-file retrieval with path/line/date sources and fenced prompt block
  terminal.py                  The gateway at a real terminal: colour, live status, streaming markdown, gauges, line editing; neutralises control characters
  memory.py                    Explicit user/project memory CRUD, FTS5, sensitivity/expiry/provenance; no implicit ingestion
  conversations.py             Local conversation store (separate from memory), optional/in-memory; inspect/delete/export/prune
  contacts.py, contacts_cli.py Explicit local contacts: CRUD, cards/lookup, reach-out cadence, FTS search, read-only typed capabilities; included in data bundle v2/v3
  drafts.py, drafts_cli.py     Local draft outbox, send-check guard, exact-body-hash approval/local mark-sent, read-only queue/check capabilities; data bundle v3
  calendar.py, calendar_cli.py Local ICS calendar store, free-slot availability, add/edit/delete capabilities with preview/exact approval/undo; no invitations
  waiting.py, commitments.py, followups_cli.py  Reply-debt tracker with nudge drafts; commitment extraction + explicit accept-only store; read-only verified capabilities; data bundle v4/v5
  renewals.py, renewals_cli.py Renewals/document-expiry metadata, kind lead times, radar alerts, document pointer never read; verified capability; data bundle v5/v6
  mail.py, mail_cli.py         Local mail index from explicit .eml/manual inputs, FTS search/threading, needs-you/waiting/fyi/junk triage with reasons; verified capability; data bundle v6/v7
  captures.py, capture_cli.py  Unified capture inbox + deterministic suggestions, quick-capture CLI/hotkey, triage/route to todo/reminder/note/event/expense; verified inbox capability; data bundle v7
  selfhealth.py, selfhealth_cli.py PA self-health red/green checks: jobs timer/worker heartbeat, model/embedding endpoints, overdue/failed/stuck jobs, reminder delivery/silent-failure detector; verified pa.health capability
  nepal.py, nepal_cli.py      Bikram Sambat (BS 2000–2090) conversion/formatting en+ne, curated local BS 2083–2084 festival/holiday calendar, lead-up windows and jobs reminder scheduling; verified nepal.date/nepal.calendar capabilities
  watchers.py, watchers_cli.py Explicit local folder watchers: declared folders, metadata-only baseline/new/changed/missing scans, event inbox/ack/dismiss, verified watchers.inbox capability; data bundle v8 / migration 16
  goals.py, goals_cli.py      Local goals with progress-update history/statuses/targets, verified goals.list capability, deterministic weekly review across PA stores (review.weekly); data bundle v9 / migration 17
  ledger.py, ledger_cli.py    Read-only action ledger over audit/approval/undo/jobs (verified ledger.actions), trust-level view observe/confirm/owner-only with usage history/guardrails (trust.levels); no schema/export change
  wellbeing.py, wellbeing_cli.py Explicit local daily wellbeing check-ins (mood/energy/sleep/stress/note), deterministic trend summaries with previous-window deltas and streak, verified wellbeing.trends capability; data bundle v10 / migration 18
  voice.py, voice_cli.py       Explicit local voice/phone memo transcripts (text/SRT/VTT/stdin + caption cleanup, optional local speech transcription, confirmed bounded microphone recording), deterministic action suggestions, explicit accept into commitments/captures/calendar; verified voice.memos/voice.actions capabilities; data bundle v11 / migration 19
  speech.py                    Optional local audio transcription via configured loopback speech role (/audio/transcriptions multipart); audio kept in memory only, cloud/non-loopback refused
  recorder.py                  Explicit bounded local microphone recording via fixed-argv pw-record/parecord/arecord; temp private dir removed, no shell/model capability
  brief.py, brief_cli.py       Read-only deterministic daily brief across calendar, reminders, commitments, goals, waiting, renewals, mail, captures, watchers, wellbeing and pending approvals; verified brief.daily capability + CLI
  spending.py, spending_cli.py Read-only deterministic spending summary by currency with previous-period comparison/today/largest/recent; verified spending.summary capability + CLI
  discord_worker.py, discord_cli.py Local Discord draft/auto-send worker (official bot REST API only; mockable loopback API); mewa identity/persona, allowlists, loop prevention, rate limits, dedupe, audit, draft outbox or bot send, systemd unit scaffold, verified discord.status capability + CLI
  data.py                      Private data bundle export/restore/verify/delete/prune; SHA-256 integrity; secure VACUUM
  documents.py                 Opt-in document root grants, extraction/chunking/citations, FTS5 + optional local hybrid embeddings
  privacy.py                   Owner-only 0700/0600 directory/file helpers and atomic private writes
  encryption.py                Age-encrypted local exports: recipient validation, stdin-only encrypt, explicit-identity decrypt, age header detection
  privacy_status.py, privacy_cli.py Read-only privacy/encryption boundaries (storage modes, data counts, secrets, egress, guardrails); verified privacy.status capability + CLI
  render.py                    ASCII cards, width wrapping, interactive/noninteractive paging, provenance labels
  session.py                   Persistent named session ceilings, per-ask/task budgets, sliding-window rate limits and snapshots
  jobs.py                      Persistent single-shot jobs/reminders schema, worker, logs, cancellation, systemd unit rendering
  tasks.py                     Durable multi-step typed-capability task state machine, SQLite checkpoints, approval pause, explicit retry
  plans.py                     `plan.run`: several steps under one approval; reads a typed "ssh to HOST, then ..." without a model
  remote.py                    Other computers: remote.toml, ssh with fixed options, one typed capability per declared command
  mcp.py                       MCP servers: mcp.toml, the protocol, what the owner has seen of each tool, one capability per tool
  mcp_cli.py                   `sakura mcp`: list, check, trust, forget
  fake_mcp.py                  A made-up MCP server for `sakura eval` and the tests
  declared.py                  Reads remote.toml and mcp.toml: only the owner's own file counts, and a mistake leaves all of it out
  schema.py                    A small JSON Schema checker for the arguments of somebody else's tool
  audit.py                     Execution records + hash-chain audit verification
  manifest.py                  Optional dotfiles machine-profile reader/validator (sakura.machine-profile v1)
  system.py                    Read-only host facts (CPU/RAM/disk/GPU/OS) for system.status/gateway/bench
  cli.py + cli_common.py, cli_data.py, cli_models.py, cli_shell.py, cli_system.py, cli_tasks.py
                               Argparse CLI/main facade and focused command-handler modules, exit codes, JSON output
  builtins.py                  Built-in capabilities (service.restart/status, media.convert, files.search, system.status, git.status, memory.search)
  kit.py                       What a library capability is written with: arguments, running a program, looking again
  library/                     One file per subject, found by itself; a broken file is left out and named
  shelf.py                     How a model finds one tool of the library or of an MCP server among many: listed below a message, looked up, run by `cap_use`
  words.py                     Which words say what a text is about, and a search that is content with most of them (shelf, documents, notes)
  kit_rules.py                 What the code of a library file may do: applied before a file runs, and reported by `sakura kit check`
  kit_check.py, kit_try.py, kit_cli.py  Everything else the library asks of a file, its phrases said to the local model, `sakura kit`
  webpage.py                   One web page: a checked address, one honest GET, the text a visitor sees, and proof of where it came from
  web.py                       `web.search` and `web.read`: what one question may look up, its limits, and the check of every line
  web_cli.py                   `sakura web`: the switch, the search service's state and what was looked up last
  fake_web.py                  Made-up search service and sites for `sakura eval` and the tests
  browser.py                   `browser.open/read/click/type`: the way to the driver, what the user agrees to, the check afterwards
  browser_page.py              A page as text for the model: numbered controls, parts of a long page, what is the user's to fill in
  browser_cli.py               `sakura browser`: set up, copy sign-ins, open, pause, close, clear
  firefox.py                   Reads the cookies of the owner's Firefox from a copy, for `sakura browser sync` only
  fake_browser.py              A made-up window for `sakura eval` and the tests
  proc.py                      Fixed-argv subprocess runner with timeout + cancellation token; SIGINT ask-cancel handler
  app.py                       Composition root wiring config, DB, registry, executor, models, jobs
  runtime.py                   RuntimePaths / env overrides (SAKURA_HOME / XDG)

browser/                       The driver of the browser window (Node, Patchright pinned); optional, nothing else needs Node
  main.js, driver.js, page.js  The socket, what may be done and when, reading a page and pressing something on it
  fence.js                     The proxy that all of the browser's traffic goes through: public addresses only
  kaede/                       Human movement, typing and the word lists, taken from ~/mis (ORIGIN.md). Private code
  tests/                       Its own tests, on made-up sites
tests/                         stdlib unittest suites (behavior, security boundary, persistence, providers)
docs/USAGE.md                  user commands, shell integration, jobs/memory/model configuration
docs/rebuild/*                 audit, architecture, migration, baseline, inference benchmark
docs/integration/dotfiles-manifest.md  optional manifest contract
```

Large single-purpose modules are split only where ownership differs. The tmp staging
directory used during migration (`.rebuild-staging/`) is not part of the architecture
and is deleted at completion.

## Execution-flow map

### 1. Shell/CLI request (deterministic, no model required)

```
bash: `?files find large PDFs` / `sakura files find large PDFs` / `sakura do id --args ...`
  -> cli.main / shell `command_not_found_handle`
  -> namespace.route(request)
       known deterministic forms -> capability_id + typed args
       `?sakura` / bare `sakura` -> gateway.run()
       unknown question -> route_remote, then instant answers (read-only capability examples)
             fit exactly one capability -> execute it and print its short answer
             one unexplained word / more than one fit / nothing found -> planner or model status
             `sakura ask` always goes straight to the planner
  -> executor.execute(capability_id, args, actor="user", source="deterministic")
       capabilities.get(id) -> validate typed args (unknown keys/types rejected)
       policy.evaluate(request) -> allow | approval_required(reasons) | deny(reason)
       approvals.ensure(...) for required risks: interactive preview/confirm or stored
             exact-digest approval; never auto-approved for model actor
       capability.preview(args) for --dry-run
       capability.run(ctx, args) with timeout/cancellation token
       capability.verify(args, result) independently
       audit.record(...) -> hash-chained execution record
  -> structured output / exit code
```

### 2. Model-assisted planning (optional; model failure never blocks deterministic paths)

```
cli `sakura ask "..."` or `/ask` in gateway
  -> models.resolve_role(role) using single config authority (never cloud unless explicit)
  -> providers.get(provider_id).health() — if unavailable: clear "model unavailable" message,
     deterministic help/discovery; NO provider substitution/fallback
  -> planner.loop(max_steps=4 rounds that may lead nowhere, one more for each that gets further, at most 8 more or 12 with
                  the browser; overall ask deadline planner.ask_timeout_s / --timeout;
                  per-call cap min(provider.timeout_s, remaining), CancelToken/SIGINT):
       messages + capability tool schemas (OpenAI-compatible tools)
       -> provider.stream_complete(...) (SSE deltas -> incremental callback + TTFT;
          tool_calls fragments reassembled; non-SSE JSON accepted as streamed=false)
          -> text | tool_call(capability_id, arguments_json)
       -> strict parse; unknown capability/args rejected; no shell strings accepted
       -> executor.execute(..., actor="model", source="model")
            policy always external; risky actions create pending approval request (digest-bound)
            model cannot approve; tool results fenced as <untrusted_data>
            the very call that failed before is not run again unless something changed in between (`Tried`)
       -> append bounded structured result; loop
     the last round: the model is told so, gets no tools, and answers with what it has
     an empty reply: asked once more
     cancelled/timed_out: status + partial answer (not persisted; user turn retained),
     model_calls status cancelled/timeout; CLI 130/124, gateway resumes prompt
     approval_required: the prompt stays in memory (`Paused`); once the user approved in the gateway and the
     request ran, `Planner.carry_on` adds its result to that same prompt and the loop goes on. What the model wrote before the
     card, such as a list, belongs to the answer
```

A tool result starts with status, error and verification, then the output, because a long result is cut at its end.
Ids, digests and the preview stay in the records; they cost about 400 tokens per call and tell the model nothing.

Live `?sakura`/gateway conversation turns are held in memory only by default. Explicitly
saved conversations (`sakura ask --save`, imports) live in `conversations` (separate from
explicit memory) and can be inspected/deleted/exported; they are never automatically
promoted to memory. No shell history or arbitrary files are ingested into memory.

### 2c. Looking things up on the web (off by default)

The rules, limits and decisions are in `SPEC-web.md`. How they are kept:

```
sakura web on|ask|off  -> config.toml [web] mode; the two capabilities are registered only when it is not "off"
planner  -> Lookups: made for every question from the live/saved conversation. Holds what the user typed, which words are from
            notes, files and this computer, the numbered pages, the budget. Shared with no other question
policy   -> `external` needs approval, unless the owner's setting covers it. A search with words from here is never covered
web.search -> the owner's SearXNG on loopback -> the best pages are fetched by Sakura itself
web.read   -> a page by its number, an address that the user typed, or the front page of a site that they named
fetch    -> every hop is resolved and checked; the connection goes to the checked address; a refusal is final
verify   -> every line that is shown has to stand on the page as it arrived (`Original`, made without the parser)
audit    -> address, time, size and SHA-256 of each page, before the text
```

An answer names its pages, saved with the message, so `[2]` stays the same page for the whole conversation. When something
that may have changed was answered without looking, Sakura itself says so below the answer.

### 2d. The browser window (off by default)

The rules, limits and decisions are in `SPEC-browser.md`. How they are kept:

```
sakura browser setup|ask|off -> config.toml [browser] mode; the four capabilities exist only when it is not "off" and the window can open
browser.py -> one JSON line over `browser/driver.sock` (0600, in Sakura's data folder) -> driver.js -> Patchright -> a visible Chromium
describe   -> before policy looks at a request, the driver says what the control is: plain link, button, field, the user's own.
              Its print (page, role, name, surroundings) is part of the approval, and the driver compares it again before it presses
looking    -> `external`: one approval, kept for the conversation. Pressing and typing -> an approval each, never kept
numbers    -> given by Patchright and good for the page that was read last. The driver turns them into a control only when they were shown, the
              same document is still there, and role and name are the same
a press    -> remembered with page, control and text. The next card for the same one says AGAIN. Afterwards the driver waits for what the press
              asked the site for, compares the page with before, and says when nothing changed
the user   -> moving or typing in the window stops Sakura's hand; a question of the page, a password or a human check is theirs
fence.js   -> resolves every name itself, refuses private addresses, connects to the address that it checked
audit      -> site and path, the control's name, a hash of the view. Never the page's text, a typed text or a query
```

### 2e. MCP servers (none until the owner declares one)

The rules, limits and decisions are in `SPEC-mcp.md`. How they are kept:

```
mcp.toml   -> `declared.py`: a program with its whole path and its words. Read at a start; no capability can write it
trust      -> `sakura mcp trust NAME` starts it, shows all tools and asks. What was shown is kept in mcp-tools.json (0600), with command and variables
registry   -> one capability `mcp.NAME.TOOL` for each trusted tool, on the shelf. `external` and `modify`, or `external` alone when `looks` names it
arguments  -> checked with the tool's own JSON Schema, for paths to keys, and for size, before anybody is asked. A `path` is not made ours
policy     -> asks for every call. `looks` waives that, except for words that `Lookups` knows from somewhere else than this server
approval   -> bound to arguments, command, variables and the tool as it was shown
first use  -> the program starts, with a small environment and a process group of its own. A tool that is not as it was trusted is not run
protocol   -> version 2026-07-28, or one with a greeting (2024-11-05 to 2025-11-25). Whatever a server asks for is refused
result     -> text only, without characters that nobody sees and known secrets, fenced. The check says "reported no error" and no more
nothing    -> after an empty search here, and after a tool that found nothing, Sakura names what else could look. That stands outside the fence
the end    -> its input is closed, then SIGTERM, then SIGKILL, for the whole group
```

### 2a. Model package verification (fail-closed)

```
config catalog entry (local package): license + package_files (relative path, sha256, size)
cli `sakura models verify [ROLE] [--all]`
  -> hash every declared GGUF/shard/projector file (SHA-256), check exact byte sizes and
     non-empty license metadata; no network/download/model mutation
  -> canonical package_digest = sha256(canonical JSON{model, license, files metadata})
  -> SQLite migration v6 `model_package_verifications` stores verified/failed result +
     per-file stat fingerprints (dev/ino/size/mtime_ns/ctime_ns) + package_digest
runtime gate (no re-hashing):
  planner ask before provider health/call -> require cached verified proof matching
     current metadata digest + file fingerprints; else `model_verification_failed`
     (no provider request, no fallback/substitution)
  model service install/start/restart -> require verified package for role/installed unit
  previews/status/health -> report status/digest/license (no hash); edited/touched files
     show `stale`; failed/missing/metadata-incomplete packages stay blocked until verify
  digest recorded in `model_calls.package_digest`, PlanResult.model_package and
     model-origin execution audit details.model_package; `health` reports model_packages
```

### 2b. Local llama.cpp user service

```
cli `sakura models service render|install [ROLE] [--profile P] [--port N] ...`
  -> resolve local type='llama_cpp' role (never cloud/OpenAI-compatible)
  -> resolve absolute executable binary + existing model file (--allow-missing-model
     for render/install only); profile/context/port/alias from config + explicit flags
  -> deterministic `sakura-llama-server.service` with loopback-only/offline ExecStart,
     Restart=on-failure (systemd-quoted argv; no cloud env)
  -> render read-only; install atomic 0644 file in user systemd dir (or --dir), dry-run
     writes nothing, different existing unit requires --force, no auto start/enable
cli `sakura models service start|stop|restart|enable|disable|uninstall [--dry-run]`
  -> require installed unit; fixed argv `systemctl --user` (shell=False, timeout)
     start/restart/enable reload daemon first; uninstall disables/stops, removes unit,
     reloads daemon; failures clear/non-zero; --dry-run executes/writes nothing
cli `sakura models service status [ROLE] ... [--no-probe]`
  -> config/unit metadata + installed/digest match + `systemctl --user show` state;
     optional loopback-only health probe for endpoint reachability/model presence
```

### 3. Persistent jobs/reminders

```
cli `sakura jobs submit ...` -> jobs table (queued/scheduled, due_at, interval)
systemd user timer (optional) or `sakura jobs worker` -> claim due job transactionally
  -> run via executor (capability jobs) or user-provided argv (CLI user only, shell=False)
  -> capture stdout/stderr into job_logs; cancellation sets cancel_requested and signals
     running process group; final state requires independent verification
  -> succeeded | verification_failed | failed | cancelled
```

Jobs, logs and state live in SQLite, so they survive terminal closure, worker restart
and reboots. `sakura jobs systemd render|install` emits `sakura-jobs.service` +
`sakura-jobs.timer` under the user systemd directory when available and never requires
root. Destructive/privileged scheduled capability actions require an approval recorded
at submit time for the exact args digest; model-created jobs cannot self-approve.

### 4. Durable multi-step tasks

```
cli `sakura tasks create --plan FILE` (user only)
  -> validate all static typed capability steps/args + policy deny + normalize paths/digests
  -> tasks + task_steps rows (queued/pending) atomically; no shell/templating strings
cli `sakura tasks run ID [--max-steps N]` / gateway `tasks run ID`
  -> claim next non-succeeded step checkpoint; mark running (+attempt) + commit before run
  -> executor.execute(capability_id, stored args, actor="user", source="task", ctx)
       policy/approval/verification/audit identical to direct user capabilities
  -> approval_required: step/task waiting_approval + approval id/digest; stop
       approve exact digest -> run/resume consumes stored approval and continues
  -> succeeded: persist result/verification/audit checkpoint; pause_requested -> paused;
       else continue; completed steps never re-run after restart
  -> crash leaves step running -> next run marks step/task interrupted; explicit
       `tasks retry ID [--step]` resets only that step and runs from the checkpoint
  -> failed/verification_failed: stop task failed, later steps pending; manual retry
  -> cancel_requested: cooperative CancelToken cancels running step, or queued/paused/
       waiting_approval cancelled immediately
```

Tasks are persisted in SQLite and separate from single-shot `jobs`; no systemd timer is
required (manual/on-demand execution). Model planner/gateway free-form routes cannot
create or auto-run tasks. `tasks delete` is terminal-only and uses secure VACUUM. The one exception is
a plan (next section): it becomes a task, after the user approved it.

### 4a. Other computers and plans

```
remote.toml -> load_remote: hosts and commands, or nothing at all and the reason (`sakura remote`, `health`, gateway)
  -> remote.HOST.status and remote.HOST.COMMAND in the registry, like any other capability, for local models only
"ssh to HOST, then X, then Y" typed -> route_remote: every part declared -> one capability or plan.run; no model
anything else -> local model -> calls remote.* or plan.run
  -> plan.run steps are validated and written in one canonical form
  -> policy judges the plan by its steps: their risks, path rules and the session ceiling
  -> one approval; digest = steps + each step's own digest
       (a remote step's digest covers its declaration and what `ssh -G` says it would connect to)
  -> production step: the approval needs the host's name typed (`confirm` in the preview)
  -> task created, one single-use approval per step, steps run in order, first failure stops it,
     approvals that were not used are withdrawn
run_remote: ssh OPTIONS -- HOST sh -c '<print marker; command; print marker and $?>'
  -> both markers: the command's own output and exit code
  -> no end marker: the outcome is unknown; for a change the declared check runs and says how it stands
  -> success only when the declared check passes
```

### 4b. Persistent sessions, ceilings, budgets and rate limits

```
SQLite migration v5: sessions, session_usage, session_rate_events, session_state;
tasks.session_snapshot_json + tasks.calls_used
cli `session start/use/stop/status/list/reset/delete` (persistent current pointer;
  `--session`/SAKURA_SESSION override; config `[session]` defaults)
  -> opt-in/unlimited by default; allowlist, per-ask model/tool/mutating caps,
     per-durable-task call cap, sliding-window model/tool/mutating rate limits
executor/planner/job/task enforcement (external to model; narrows policy, never expands):
  -> check capability allowlist before preview/approval/run; audit `capability_not_allowed`
  -> planner consumes model-call budget/rate before provider call; tool calls share the
     ask runtime; pending approvals do not consume; execution consumes once after approval
  -> durable task snapshots ceiling + max_task_calls at creation; calls_used persists
     across resumes/retries/approval; retry/reset cannot evade; current session also applies
  -> capability jobs snapshot ceiling; restricted sessions reject user command jobs
  -> persistent usage/rate events; denials audited (`budget_exceeded`/`rate_limited`/
     `capability_not_allowed`, policy_decision deny, stage session)
```

### 5. Opt-in local document index

```
cli `sakura docs add ROOT [--embeddings]` (explicit grant; user only)
  -> resolve root; reject sensitive/symlink/duplicate/overlapping/nonexistent roots
  -> bounded walk: skip hidden/VCS/build/cache dirs, symlinks, sensitive/secret-like,
     binary/unsupported/oversized files with reported skip reasons
  -> extract UTF-8 text or local pdftotext/pandoc (optional installed tools, fixed argv,
     timeout, no download/network); chunk <=1200 chars with line ranges
  -> snapshot doc/chunks/FTS (and optional local embedding vectors) in owner-only SQLite
  -> explicit refresh/rebuild updates changed/removed; remove/clear + secure VACUUM
cli/gateway `docs search QUERY` or local planner `docs.search` capability
  -> FTS5 snapshot query (+ optional configured loopback embeddings hybrid rerank;
     unavailable -> FTS5-only warning, never cloud)
  -> bounded citations path:line-range + snippet + score, independent verify + audit
     (docs.search excluded from explicitly selected cloud planner provider)
```

No background daemon/watcher; search never reads source files; index data is separate
from the R11 memory/conversation bundle. `docs verify` checks FTS/chunk/vector integrity.

### 7. Interactive gateway

`sakura gateway` / `?sakura` opens a line-oriented REPL (no full-screen TUI/terminal
emulator). A line that fits a command is a command; anything else is a question. Commands are
discoverable via `help` and `help all`. Every view works offline; model availability is shown explicitly.

At a real terminal (`terminal.is_screen`: a UTF-8 TTY, not `TERM=dumb`, `[gateway] style = "auto"`) output goes
through `terminal.py`. Everywhere else the plain output below is unchanged.

```
question -> planner.ask(conversation_id, on_text, on_event)
  events: model {asleep} -> thinking {text} -> tool {id, args} -> tool_done {status, duration}
  AskView: live status line -> streamed markdown -> one summary line
every string from a model, file or program -> terminal.clean -> screen
```

What the model is shown (`context.py`), in the order the server caches it:

```
tools -> system prompt (rules, model name, computer, folder, time zone, typed notes)
      -> earlier turns, byte for byte as they were sent, each with its own clock stamp
      -> the new message with the time now
```

- The clock is in the messages and not in the system prompt: changing the start of the prompt makes the server read all
  of it again (measured: 4.7 s against 0.5 s).
- An approval request in an earlier turn is replaced by its outcome from the approval store and the audit log.
- Token counts are estimates. When the server still refuses a prompt as too long, `Prompt.shrink` drops the earlier
  turns, then halves the longest tool result, and the call is repeated.
- An explicit cloud model gets a prompt of its own, its name and the question. No tools, facts, notes or earlier turns.

`render.py` provides ASCII-only bordered/wrapped cards, provenance labels (user/deterministic
capability, local vs explicit-cloud model, tool steps, verification, docs snapshot,
explicit memory, local stores) and a pager used by gateway output/cards. Paging is active
only in interactive TTY mode (`[gateway] page_lines`, default 20; `[gateway] width`,
default 88) with `-- more ... [Enter=next, q=quit] --`; noninteractive output is complete.
Approval cards show exact args/digest/approval ID/preview/next commands; interactive
confirmation still requires explicit y/yes, and pager `q` aborts confirmation. Cards do
not alter executor authority, approval binding, verification or audit.

### 4c. Redacted diagnostics bundle

```
cli `sakura diagnostics [--out FILE [--force]] [--json]`
  -> allowlisted metadata only (never memory/conversation/document content, prompts,
     answers, logs, args/previews, raw config/env or secrets)
  -> read-only/offline: cached model/package state with probes disabled, host resource
     summary, counts, storage/privacy/audit verification, tools, manifest status
  -> recursive redaction pass over every string: home/Sakura/CWD paths -> logical labels,
     username/hostname, URLs/credentials, private keys/tokens/secrets/emails, remaining
     absolute paths; only category counts recorded
  -> canonical SHA-256 `integrity` digest (excluding integrity) + schema `sakura.diagnostics/v1`
  -> stdout JSON by default; `--out` atomic 0600 (new parents 0700; Sakura-owned parents
     0700), refuses existing unless --force; no network/systemctl probes
```

### 4d. Manifest command/gateway namespace bridge

```
manifest v1 (untrusted JSON) -> load_manifest (usable only when status=ok)
  -> manifest_bridge.build_manifest_bridge: typed ManifestCommand / ManifestNamespace
       identifiers/operations/aliases validated; absolute executable + sensitive-path
       check for runnable; invalid/duplicate entries skipped with warnings
  -> CLI `manifest bridge|namespaces|resolve COMMAND OP [--arg TOKEN]` + completion
  -> gateway help/banner/list + `manifest ...` + `?<namespace> [command] <operation>`
       declared gateway_namespaces + command namespaces merged; built-ins always win;
       ?ns routes only print typed namespace/preview argv (`executed:false`), never run
  -> absent/malformed/outdated/incompatible manifest -> empty bridge, built-ins unaffected
```

## Capability contract

Each `Capability` declares:

- `id`: stable dotted ID (`service.restart`, `media.convert`, `files.search`,
  `system.status`, `git.status`, plus read-only helpers such as `service.status`,
  `memory.search`).
- `description`: human/model-readable summary.
- `schema`: typed argument schema (`ArgSpec` fields with types, required, choices,
  defaults, min/max, path/relative/format validation); unknown fields rejected.
- `risk`: `read`, `modify`, `destructive`, `privileged`, `external`, `irreversible`
  classification flags driving policy.
- `preview(args)`: structured dry-run (fixed argv / planned effect), never mutates.
- `run(ctx, args)`: executes using fixed argv arrays (`shell=False`) or Python APIs
  only; no user/model-provided command strings; receives timeout/cancellation token.
- `verify(args, result)`: independent post-condition check; returns detailed evidence
  (e.g., service active state queried separately; output file probed with `ffprobe`
  or binary format check, non-zero size; read-only result schema/invariant checks).
- `idempotency`: retry semantics; `rollback`: strategy/description where applicable
  (e.g., media conversion uses a temp output + atomic rename/refusal to overwrite by
  default; read-only capabilities are naturally idempotent; restart converges but has
  no rollback).

Built-ins:

| Capability | Risk | Preview / execution | Independent verification |
| --- | --- | --- | --- |
| `service.restart` | privileged, modify | fixed `systemctl restart <validated-unit>` (or `systemctl --user` option); approval required | separately query `systemctl is-active <unit>` (and show state) |
| `media.convert` | modify (destructive if overwriting) | fixed `ffmpeg -y/-n -i <in> ... <out>` with validated format whitelist; refuses overwrite unless explicit force which requires approval | output exists, non-zero, `ffprobe` confirms target format/codec (fallback magic check only if ffprobe unavailable) |
| `files.search` | read | Python `os.walk` bounded root/depth, extension/min-size/name filters; no shell | structured result invariants (root exists, paths/sizes/types validated, bounded count) |
| `system.status` | read | local `/proc`, `os`, `shutil.disk_usage`, optional `nvidia-smi` query | structured facts sanity/invariants |
| `calc.run` | read | `python3 -I -S -B` child behind a seccomp wall (`calc_child.py`): no files, programs, network, signals or threads; 3 s CPU/wall, 400 MB, 4 KB output; local models only | result text within the output limit; what ran is in the audit log |
| `git.status` | read | fixed `git -C <validated-dir> status --porcelain=v1` | result parses as status entries / invariant check |
| `service.status` | read | fixed `systemctl is-active`/`show` query | parsed state invariant |
| `memory.search` | read | SQLite FTS5 over explicit memory scopes | result schema invariant |
| `remote.HOST.COMMAND` | external, modify (or read) | declared argv over `ssh`, arguments quoted for the remote shell | declared `check` command and what it must print |
| `plan.run` | its steps' | the steps, in order, as a task | each step's own verification, from the audit log |

Library capabilities (`library/`) are written with `kit.py` and become ordinary `Capability` objects. They are not in the
model's tool list. The prompt names their subjects, `shelf.py` lists the few that may fit below the newest message (at most
6 tools and 350 tokens, local models only), and the model runs one with the fixed tool `cap_use`. The planner unpacks that
call before the executor sees it, so policy, approval, session limits and the log work on the real capability. See
[`SPEC-capability-kit.md`](SPEC-capability-kit.md).

A capability may also declare `binding_fn` (what else an approval must cover, such as an address), `normalize_fn` (checks
and rewrites arguments) and `steps_fn` (the capabilities it runs, by which policy judges it). Every preview says which
computer it is about, in `on`.

## Policy and approval model

`policy.py` is independent of model providers/planner and is the only authority for
allow/deny/approval:

- Any capability flagged `destructive`, `privileged`, `external` or `irreversible`
  requires approval bound to `SHA-256(canonical_json(capability_id, args))` (and request
  ID/created/expiry). Two exceptions, for `external` and for nothing else: `[web] mode`, which only the owner can set, allows
  `web.search` and `web.read` beforehand; and one approval for looking at pages in the browser window holds for that conversation.
- Model-origin requests can never approve themselves; they receive a pending approval
  request with digest and exact preview. Unapproved risky model requests stop.
- User-origin risky requests prompt interactively (exact preview + digest) or require a
  previously created matching approval; non-interactive invocation without approval is
  refused (no `--yes` bypass of digest binding).
- Approvals are single-use and expire; mismatch, reuse, expiry, or tampered args fail.
- Path validation denies traversal, symlink escapes, secret locations (`~/.ssh`,
  `~/.aws`, `~/.gnupg`, age-password material, etc.) for model-origin access; search
  and conversion roots are validated and bounded.
- Capability argument validation rejects shell metacharacters/control characters where
  the domain is a service name/format; no argument is ever concatenated into a shell.

## SQLite schema (single local DB, default `~/.local/share/sakura/sakura.db`)

Separate tables per concern (FTS5 where searchable):

- `conversations` + `conversations_fts`: explicitly saved (`ask --save`) or imported
  model/assistant turns; inspectable, exportable, deletable, never auto-promoted to
  memory. Live gateway turns stay in memory and are not written here by default.
- `memories` + `memories_fts`: explicit `scope` (`user` or `project`), optional
  `project_path`, content, timestamps, `source` provenance, `sensitivity`
  (`normal|sensitive`, migration v2) and optional `expires_at`; sensitive/expired records
  are hidden/excluded by default, editable/deletable/exportable explicitly.
- Local privacy: Sakura dirs are `0700`; config, DB/WAL/SHM, exports and backups are
  `0600` with atomic writes. Explicit delete/prune uses SQLite `secure_delete = ON` +
  `VACUUM`/WAL truncation. `data verify`/`health` check modes, integrity, FTS counts,
  audit chain and bundle checksums. Data bundles cover memories, conversations and the
  explicit PA stores (contacts, drafts, waiting/commitments, renewals, mail, captures,
  expenses, watchers, goals, wellbeing, voice memos); `--encrypt` writes the same bundle
  as an age ciphertext and `--identity` is required to verify/restore it, decrypting in
  memory only. `privacy.status` / `sakura privacy` report the read-only storage/egress/
  guardrail view.
- `voice_memos` (migration 19): explicit local voice/phone transcript memos (title,
  source, recorded_at, optional language/duration/origin, transcript, timestamps);
  imported text/SRT/VTT/stdin is cleaned locally; optional `voice transcribe` sends an
  explicit audio file only over loopback to the configured speech role and stores only
  the returned transcript; no audio is recorded from the microphone, copied or stored;
  deterministically suggested actions are only written by `voice accept`; data bundle
  v11; secure delete.
- `discord_seen` (migration 20): local Discord worker decision audit log (unique message
  id, channel/author, redacted content preview, processed_at, action draft/sent/skip,
  reason/detail, draft_id/external_id) and `discord_worker_state` (last poll/error/summary).
  Operational tables only — excluded from the data bundle; drafts created in Discord draft
  mode are ordinary drafts in bundle v11. No personal user-token/self-bot support.
- `jobs`, `job_logs`: persistent single-shot jobs/reminders, schedule, state, attempts,
  PID, result/error, cancellation, logs.
- `tasks`, `task_steps` (migration v3): durable ordered typed-capability plans,
  state/pause/cancel flags, per-step normalized args/digest, checkpoint status/attempts,
  approval/audit IDs, result/verification/error, timestamps; user-only, separate from
  jobs and excluded from the memory/conversation data bundle.
- `sessions`, `session_usage`, `session_rate_events`, `session_state` (migration v5):
  named persistent capability ceilings/budgets/rate limits, cumulative usage and current
  pointer; `tasks` also gains `session_snapshot_json` and `calls_used` for inherited
  ceiling/per-durable-task call budgets. Owner-only DB; excluded from memory/conversation
  data bundle.
- `doc_roots`, `doc_documents`, `doc_chunks`, `doc_chunks_fts`, `doc_chunk_vectors`
  (migration v4): explicit document root grants (with per-root embeddings flag),
  snapshot document metadata/SHA-256/mtime/extracted chars, line-ranged chunks + FTS5
  triggers, optional local embedding vectors keyed by model/chunk; owner-only DB and
  excluded from the memory/conversation data bundle.
- `execution_records`: independent audit records with hash chain (`prev_hash`,
  `record_hash`), capability, canonical args digest, redacted args summary, actor,
  source, policy decision, approval ID, timings, exit/status, verification evidence,
  output summary.
- `approvals`: request ID, capability, args JSON + digest, actor, preview, status
  (`pending|approved|denied|used|expired`), created/expires/decided, one-time use.
- `model_package_verifications` (migration v6): per-catalog-entry package verification
  status (`verified|failed`), canonical package digest, license, expected metadata JSON,
  per-file observed digest/size/stat-fingerprint JSON, error, verified/checked timestamps.
- `model_calls` (optional metadata usage/timings local only; migration v6 adds nullable
  `package_digest` for the verified package active during each provider call) and
  `schema_migrations`.

WAL mode, foreign keys, busy timeout; schema versioned via `schema_migrations`.

## Configuration authority

Single config file: `~/.config/sakura/config.toml` (or `SAKURA_CONFIG`).

- `[models.roles]` is the **only** model authority for Sakura:
  `primary`, `coding`, `fast`, `heavy`, `embeddings`, `vision`, `speech`. Each points
  to a named entry in `[models.catalog.<name>]`.
- Catalog entries declare `provider`, exact model tag/path, optional `revision`/digest,
  `context_length` (default 8192; explicit 16384 mode), sampling defaults, and for
  local package-backed entries (`model_path`) non-empty `license` + `package_files`
  (relative path, exact SHA-256/byte size, role). Built-in defaults carry Qwen4 shard/
  projector metadata; missing custom metadata fails closed at use/verify time.
- `[models.providers.<id>]` declares `type` (`llama_cpp`, `openai_compatible`,
  `cloud_openai_compatible`), `base_url`, `locality` (`local` default; cloud requires
  explicit config), optional `binary`, `model_path`, `timeout_s`.
- Local provider `base_url` host must be loopback (`127.0.0.1`, `localhost`, `::1`);
  non-loopback local URLs are rejected. Cloud provider resolution is never automatic:
  default role resolution only considers local providers; using a cloud provider
  requires both configuration (`locality = "cloud"`) and explicit invocation
  (`--provider <id>`), and no fallback occurs when a local provider fails.
- Preferred model candidate configured but not silently substituted:
  `huihui_ai/Qwen4-abliterated:35b-a3b-UD-IQ3_XXS` (primary/coding/fast/heavy/vision
  roles; after the R5.1 sweep, with Q4_K_M and IQ4_XS retained as selectable catalog
  alternatives), with exact model tag, revision/digest and neutral-store model path.
  Default inference profile is `expert-cache-8k`. If unavailable, Sakura reports it
  clearly and deterministic features still work.
- The private dotfiles repo and server environment files do not configure Sakura
  models. The optional machine manifest reports hardware/runtime availability only.

## Optional dotfiles integration contract

Versioned manifest `sakura.machine-profile` v1, default path
`$XDG_CONFIG_HOME/sakura/machine-profile.json` (`~/.config/sakura/machine-profile.json`; override `SAKURA_MACHINE_PROFILE`),
owned/generated by dotfiles. Fields follow the coordinated dotfiles contract: `schema` (`"sakura.machine-profile"`),
`schema_version` (`1`), `producer`, `machine`, `hardware`, `runtimes`, `tooling`, `commands`,
`gateway_namespaces`, `inference`, `policy`. No secrets,
keys, age files or credentials. Sakura reads it opportunistically; absent/malformed/
outdated manifests produce a warning/status only and never block CLI, gateway, jobs or
capabilities. A JSON Schema is shipped at `schemas/machine-profile.v1.schema.json`.

## Security invariants tested

- Free-form shell exists only as the local-only `shell.run` with exact approval every time
  (single-use digest over exact command and resolved folder, `alone=True`, preview, timeout,
  redacted/bounded output); every other runner uses fixed argv with `shell=False` and typed
  validation (`tests/test_decisions.py`, `scripts/break_rules.py decisions`).
- Exact-args approval binding, one-time, expiry, model self-approval rejection, argument
  tampering rejection, path traversal/secret path rejection.
- Exit code 0 with failed independent verification is reported as failure.
- Local provider loopback enforcement; cloud configured-but-not-invoked never used;
  local failure does not fall back.
- Untrusted tool result fencing and planner prompt-injection handling.
- Web: off by default and absent for cloud models; no made-up address, no words from notes without approval, no private
  address through any redirect, no line that is not on its page, limits for each question (`tests/test_web.py`,
  `sakura eval --category web`).
- Browser: absent by default, for cloud models and without its driver; an approval for every press and text, for that control on that
  page; no password, code or card number; no controls on a page with a human check; public addresses only, also for scripts and
  sockets (`tests/test_browser.py`, `browser/tests/`, `sakura eval --category browser`). `scripts/break_rules.py` takes the rules out one by one
  and checks that a test notices.
- MCP servers: nothing starts or exists before it was declared and seen; a changed tool, command or variable counts as unseen; an approval for every call,
  or the owner's word that a tool only looks, and even then none for words from elsewhere; no paths to keys; whatever a server or its schema sends, Sakura
  does not hang, crash or obey (`tests/test_mcp.py`, `sakura eval --category mcp`, `scripts/break_rules.py mcp`).
- Memory separation/no implicit ingestion; jobs persist across new processes; logs and
  cancellation recorded; audit hash-chain detects tampering.
- Manifest absent/malformed/outdated tolerance.
- Other computers: undeclared hosts and commands do not exist; shell syntax in an argument stays text; an approval is
  void when the declaration or the address changes; production needs the host's name; a lost connection or a hollow exit
  code 0 is not success; one approval runs exactly the listed steps and leaves nothing usable behind (`sakura eval
  --category remote`).
- Model service management only renders/operates a fixed-name user unit for local
  loopback llama.cpp: strict absolute binary/existing model paths (explicit
  `--allow-missing-model` escape hatch for render/install), conflicting overwrite needs
  `--force`, install never starts/enables, lifecycle uses fixed `systemctl --user` argv
  with `--dry-run` no-op, and nothing downloads models or uses root/cloud.
- Local package-backed model use fails closed without a cached verification proof matching
  declared license/files, package digest and current file stat fingerprints; file hash/
  size mismatches, missing files, symlink retargets, stale caches and incomplete metadata
  block provider/service use until explicit `models verify`; package digest/license are
  carried into model calls, model-origin execution audit details and health output.
- Diagnostics bundles are curated/allowlisted and redacted (paths, usernames, hostnames,
  URLs/credentials, keys/tokens/emails) with only redaction category counts; no user
  content, logs, args/previews, raw config/env or secrets; output file is atomic 0600
  (new/owned parents 0700) and generation performs no network or systemctl probes.
- Manifest bridge is strictly read-only: no subprocess/shell/network execution of
  manifest command paths or invocation strings; only declared safe operation enums and
  bounded control-free extra tokens resolve to exact quoted argv previews for explicit
  user action; built-in `?` namespaces cannot be shadowed; invalid entries/degraded
  manifests never crash or block deterministic features.
