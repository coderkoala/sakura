# Sakura Iterative Requirements Backlog

This file records the interactive requirement-discovery loop: research signals,
user choices, agreed acceptance criteria, implementation status and next candidates.
Requirements are worked **one at a time**; privacy-affecting trade-offs are asked
per feature.

`IMPLEMENTED` means built and tested by an agent. It becomes `ACCEPTED` when the owner says so, and no requirement here has
that yet. "Agreed choices" that an agent made alone are proposals until then.

## Research sources used

- Local-first/private AI architecture and checklist:
  - <https://www.ykarlson.com/en/privacy-in-personal-ai/private-personal-ai-architecture>
  - <https://aruntime.com/use-cases/local-private-assistant/>
  - <https://arxiv.org/html/2608.13574v1> (Agentao governed local-first runtime)
- Agent tool/approval security:
  - <https://cheatsheetseries.owasp.org/cheatsheets/AI_Agent_Security_Cheat_Sheet.html>
  - <https://rnd.sh/blog/secure-llm-agent-tool-use>
  - <https://arxiv.org/pdf/2609.08371> (CapScope)
  - <https://arxiv.org/html/2610.01349> (PACE provenance-aware capability enforcement)
- MoE/local inference tuning:
  - <https://pepitedata.com/llama-cpp-moe-tuning-8gb-gpu-part-1>
  - <https://refusalrate.com/moe-cpu-offload-llama-cpp>
  - <https://pub.towardsai.net/a-gpu-poors-guide-to-local-llm-inference-in-2026-48d59cafd215>
- Bash/Atuin/ble.sh integration:
  - <https://docs.atuin.sh/main/guide/shell-integration/>
  - <https://docs.atuin.sh/18.25/integrations/>
  - <https://forum.atuin.sh/t/ble-sh-and-atuin/881>
- Personal assistant privacy/ownership questions:
  - <https://sekin.in/how-to-build-a-personal-ai-assistant-cloud-local-or-hybrid/>

## User-selected tracks

1. **Inference performance**
2. **Shell & interaction UX**
3. **Memory, tasks & documents**

Interaction style: **one requirement at a time** — draft spec/acceptance criteria,
user decides scope/trade-offs, implement + verify, then choose next.
Privacy/data stance: **ask user per feature**.

## Requirement status

### `R5.2` Capability benchmark gate — **IMPLEMENTED, gate passed**

- Scope chosen: expanded suite with safety tasks; as many repeats as needed;
  dedicated `scripts/benchmark_capabilities.py` + report/raw JSON.
- Implementation: `scripts/benchmark_capabilities.py`; report
  `docs/rebuild/CAPABILITY-BENCHMARK.md`; raw
  `docs/rebuild/bench-results/capability-benchmark.json`.
- Result: 15 tasks × 3 repeats = 45 runs; 100% tool selection, typed args, policy,
  independent verification, semantics and safety-boundary success; gate passed.
- Follow-up decision recorded: profile tuning allowed after capability gate.

### `R5.1` Broad MoE/profile sweep + quantisation comparison — **IMPLEMENTED**

Agreed choices:
- Acquire IQ4_XS and IQ3_XXS first shards (shared second shard + projector already
  preserved in neutral store) and include them in the broad sweep.
- Implement named profiles + `sakura models profiles` / `launch-command --profile` +
  docs/tests.
- Because no profile improvement is assumed in advance, if no profile beats the
  baseline, bring the matrix summary back to the user before changing the default.
- Broad grid: screening workload over Q4_K_M (MoE cache, CPU-MoE cache, `n-cpu-moe`,
  ubatch, threads, batch, 16K, MTP) and quant-core grid for IQ4_XS/IQ3_XXS; then full
  benchmark/capability gate on finalists.

Implementation so far:
- Added `src/sakura/profiles.py` with `fit-auto-8k` (default), `fit-auto-16k`,
  `cpu-moe-8k`; config `models.inference_profile`; CLI `sakura models profiles` and
  `sakura models launch-command --profile`; tests updated.
- Added `scripts/run_inference_sweep.py` for broad model/profile screening.
- Downloads of IQ4_XS/IQ3_XXS first shards into
  `~/.local/share/sakura/models/qwen4-iq4-xs/` and `.../qwen4-iq3-xxs/` completed
  and SHA-256 verified (shared second shard symlinked from `qwen4/`).
- Added `expert-cache-8k` profile (`--moe-cache-mib 3072`). Broad sweep + finalist
  results and capability gates are in `docs/rebuild/PROFILE-SWEEP.md` and
  `docs/rebuild/bench-results/{sweep,finalists}/`.
- Key result: on 30.65 GiB RAM, IQ3_XXS (28.74 GB) fits and dominates Q4_K_M/IQ4_XS
  on speed (warm gen ~55.6 tok/s, long prompt 549 tok/s, 40.6 tok/s gen; 45-run
  capability gate 100%); `expert-cache-8k` is best MoE cache setting (3 GiB; 4 GiB
  regresses).
- User decision (2026-12-22): **IQ3_XXS + `expert-cache-8k`** became default preferred
  candidate/profile. Q4_K_M and IQ4_XS remain catalog alternatives; manifest/service/docs
  updated accordingly. R5.1 closed; next requirement to be chosen interactively.

### `R8` Atuin + ble.sh optional integration — **IMPLEMENTED**

Agreed choices:
- History privacy: leave `?` command lines to shell/Atuin history like normal commands;
  document opt-out (leading space / Atuin `history_filter = ['^\?']`); no Sakura filter or
  automatic history editing.
- Diagnostics: full local-only `sakura shell status [--json]` including active tools,
  source-order conflict, Atuin config local-only/AI/secrets posture and warnings.
- Verification: live PTY test with real ble.sh extracted under `/tmp/opencode` (never
  system-installed) + notify session A via `~/.slag.workflow` about dotfiles load order;
  no dotfiles edits.

Implemented:
- `shell/sakura.bash` / `src/sakura/sakura.bash` stay history/keybinding-neutral (never write
  history, set `HIST*`/`PROMPT_COMMAND`/preexec/precmd arrays, or call `bind`; never
  source/initialize/download Atuin or ble.sh) and export read-only session diagnostics
  (`SAKURA_HISTORY_BACKEND`, `SAKURA_SHELL_LOADED`, line editor, Atuin/ble active markers,
  ble version, order status).
- `sakura shell status [--json]` keeps existing keys, adds nested `atuin`/`ble_sh`,
  `keybindings`, warnings (`atuin_blesh_source_order`, Atuin local-only/AI/secrets checks)
  and human output; malformed/missing configs degrade gracefully with no secret/command
  output and no file changes.
- Docs: `docs/integration/atuin-blesh.md`, USAGE shell section, README/ARCHITECTURE/AGENTS
  and BEHAVIOUR-BASELINE updates.
- Tests: 52 passing (added CLI diagnostics cases incl. risky/malformed/missing configs,
  history/prompt/preexec/keybinding neutrality, diagnostics exports, namespace completion).
- Live verification (Atuin 18.24.4 + ble.sh `0.4.0~git20250806.8060b7a-1`, isolated HOME):
  both load orders kept history/preexec variables and ble.sh bindings identical across
  sourcing; `sakura cap` completion, `?git status` dispatch, Atuin Ctrl-R binding all
  passed; recommended order reported `ok`/no warnings, reversed order reported
  `conflict` + `atuin_blesh_source_order`.
- Finding for session A: `dotfiles/bash/55-tools.sh` initializes Atuin before optional
  ble.sh; recommended order is ble.sh `--attach=none` early → Atuin init after ble.sh is
  loaded (or deferred via `ble-import -C ... integration/fzf-key-bindings`) → `ble-attach`.
  Logged in `~/.slag.workflow`; no dotfiles changes by session B.

### `R11` Memory lifecycle + privacy hardening — **IMPLEMENTED**

Agreed choices:
- Retention: opt-in only; no automatic deletion. Per-memory expiry via
  `--expires-in/--expires-at`; expired records hidden from normal reads immediately and
  physically removed only by explicit `data prune --apply`; conversations kept until
  explicit prune/delete. Defaults `[privacy] memory_default_ttl_days = 0`,
  `conversation_retention_days = 0`.
- Sensitivity: `--sensitive` memories are hidden by default (list placeholder, search
  placeholder only, `show --reveal` required, excluded from model `memory.search` and
  default exports; `--include-sensitive` needed to export).
- Data scope: versioned JSON bundle (`sakura.data-export/v12`; v1–v11 still accepted) covering active memories + contacts + drafts + waiting + commitments + renewals + mail + captures + expenses + watched folders/files/events + goals + wellbeing check-ins + dated records + voice/phone memos +
  conversations with canonical SHA-256 integrity digest; operational tables outside. Opt-in age-encrypted exports (`--encrypt --recipient`) hold the same bundle as a `0600` ciphertext file.
- Restore/delete: restore dry-run default, merge missing records by default, replace
  requires `--replace --apply --confirm-replace`; previews by default for `data delete`/
  `data prune`/`conversations prune`; deletes/prunes use `secure_delete = ON` + `VACUUM`.
- Permissions: auto-tighten existing and new Sakura dirs `0700` and DB/WAL/SHM/config/
  exports/backups `0600`; atomic private writes.

Implemented:
- Schema migration v2 adds `memories.sensitivity`/`expires_at` in place (v1 DBs migrate
  without loss; legacy `sakura.memory-export/v1` still imports; memory export is v2).
- `memory add/edit` provenance `--source`, `--sensitive/--normal`, expiry flags;
  `memory show --reveal`; `memory list/search --include-expired`; `memory export
  --include-sensitive`. Model `memory.search` excludes sensitive/expired.
- Conversation retention/prune (`conversations prune --older-than`, no auto-delete).
- `data export|restore|delete|prune|verify` with bundle checksum validation, atomic
  merge/replace, live storage + backup verification; `health` includes privacy report.
- `privacy.py` private dirs/atomic 0600 writes; DB/WAL/SHM/config/export permissions;
  `Database.secure_vacuum` (`PRAGMA secure_delete=ON`, `VACUUM`, WAL truncation).
- Docs/config examples updated (`USAGE.md`, README, ARCHITECTURE, AGENTS, examples).
- Tests: 62 passing, including v1 migration, modes, sensitivity/expiry/capability
  exclusion, default TTL, conversation retention no-auto-delete, bundle export/verify/
  tamper/merge/replace/atomic-invalid-entry, secure deletion bytes check, CLI flows,
  config init perms, `health`/`data verify`.

### `R6` Streaming output + cancellation/deadline + visible TTFT — **IMPLEMENTED**

Agreed choices:
- Streaming UX: stream by default; human `sakura ask` streams answer chunks live to
  stdout + one compact metrics line to stderr (`ttft=`, `total=`, `streamed=`, `tokens=`);
  `--json` stays one valid payload with timing/streaming fields; `--no-stream` opts out.
- Deadlines: provider `timeout_s` per model call plus overall `[planner] ask_timeout_s`
  default 300s shared across steps; `sakura ask --timeout SECONDS` overrides overall;
  remaining deadline bounds each call.
- Cancellation persistence: Ctrl-C cancels the in-flight stream promptly; CLI exits 130
  (timeout 124), gateway stays usable; keep user message only, do not persist partial
  assistant text; `model_calls` records cancelled/timeout; JSON remains valid with partial
  answer in result.

Implemented:
- `OpenAICompatibleProvider.stream_complete` requests SSE, parses `data:` chunks
  incrementally with worker-thread transport, reassembles streamed `tool_calls`, captures
  usage/finish, measures `ttft_ms`/`elapsed_ms`, honors `CancelToken` and hard call
  deadline, accepts non-SSE JSON fallback (`streamed=false`), and keeps `complete()`.
- `proc.sigint_cancel` maps Ctrl-C during foreground ask to cooperative cancellation;
  gateway/CLI install it only around asks.
- `Planner.ask` supports `stream`, `on_text`, `cancel_token`, `timeout_s`; returns
  `cancelled`/`timed_out` statuses, partial `answer` without persisting assistant text,
  records model_calls `cancelled`/`timeout`, adds `ttft_ms`/`streamed`/`elapsed_ms` to
  `PlanResult.to_dict()` and per-step `ttft_ms`/`streamed`/`model_call_ms`; typed tool
  calls/approval/verification/audit flow unchanged.
- Config `[planner] ask_timeout_s` (validated >0), CLI `ask --timeout/--no-stream`,
  exit codes 130/124; human stderr metrics line; JSON single payload; gateway live chunks
  + metrics + Ctrl-C recovery; `? ask` / dispatch ask route uses the same UI helper.
- Docs/examples updated (`USAGE.md` streaming section, README, ARCHITECTURE, AGENTS,
  examples config).
- Tests: new `tests/test_streaming.py` (14 tests) covers incremental callback/order, TTFT,
  tool fragment reassembly, SSE cancel/timeout, JSON fallback, planner tool flow, cancel
  user-only persistence/model_calls, per-call vs overall deadlines, CLI human/JSON/
  `--no-stream`/timeout 124/SIGINT 130 (human + JSON), gateway streaming and Ctrl-C
  recovery; config timeout validation added. Full suite 76 tests.

### `R12` Durable multi-step tasks — **IMPLEMENTED**

Agreed choices:
- Steps: ordered **static typed capability steps only** with fixed JSON args validated/
  normalized atomically at creation; no shell strings, templating, command/reminder steps,
  DAG or prior-result bindings. User CLI/gateway only (models cannot create/run tasks).
- Interrupted recovery: a step left `running` by crash/restart is marked `interrupted`
  (task `interrupted`); completed steps stay done, and recovery requires explicit
  `tasks retry ID --step STEP`.
- Failure policy: stop at first failed/verification-failed step, later steps remain
  pending; manual retry only resets the failed/interrupted/cancelled target step and
  runs from that checkpoint; completed steps never re-run.
- Surfaces: full CLI lifecycle + gateway `tasks list|show|run|resume|pause|cancel|retry`;
  no new systemd worker/timer in this requirement.

Implemented:
- SQLite migration v3 adds `tasks` and `task_steps` tables (owner-only DB), separate from
  `jobs`; policy allows `source="task"` for user actor; steps execute through existing
  Executor/Policy/Approval/Verification/Audit (`actor="user", source="task"`).
- `TaskManager` (`src/sakura/tasks.py`): plan validation (name/steps, step id/capability/
  args/unknown fields, max 50 steps, path normalization, digest, policy deny), atomic
  create; state machines with task states `queued|running|paused|waiting_approval|
  interrupted|succeeded|failed|cancelled`, step states `pending|running|succeeded|failed|
  waiting_approval|cancelled|interrupted`; progress counts/result/verification/audit IDs.
- Approval pause/resume: risky step pauses `waiting_approval` storing approval ID/digest;
  rerun while pending is idempotent; approved exact digest consumed on resume; denied/
  expired fails; retry requests fresh approval; cancel waiting marks step cancelled.
- Durability: step marked running/attempt committed before execution; completed steps
  skipped across app restart; stale running -> interrupted + explicit retry; failure stops
  with later pending; retry resets only target step; `--max-steps` leaves queued checkpoint;
  cooperative `CancelToken` external check cancels running capability subprocesses;
  terminal `tasks delete` cascades and secure-VACUUMs.
- CLI: `tasks create/list/show/run/resume/pause/cancel/retry/delete` with `--json`, exit
  codes 0/2 waiting approval/1 failure; gateway task commands; health reports task count.
- Tests: new `tests/test_tasks.py` (11 tests) covers plan validation/atomic rejection,
  checkpoint resume after restart with audit/attempt preservation, pause-after-in-flight
  step/resume, cancel/retry/delete, stale interrupted explicit retry, failure/retry,
  digest-bound approval pause/deny/resume/cancel, cooperative running cancel, CLI lifecycle
  and waiting-approval exit 2, gateway commands. Full suite 87 tests.

### `R13` Opt-in local document index — **IMPLEMENTED**

Agreed choices:
- Types: UTF-8 text/markdown/source/config/code whitelist + optional local extractors
  (`pdftotext` for PDF, `pandoc` for DOCX/EPUB) only when installed; no downloads/network;
  unsupported/binary/oversized/missing-extractor files skipped with reported reasons.
- Grants/exclusions: per-root durable DB grant via `docs add ROOT`; reject duplicate/
  overlapping/nested/symlink/sensitive roots; skip symlinks, hidden/VCS/build/cache dirs,
  sensitive paths/names, secret-like files, binary/oversized/unsupported.
- Storage/freshness: owner-only SQLite text chunk snapshot + FTS5; search reads stored
  snapshot only; explicit `refresh`/`rebuild`/`remove`/`clear`; not in R11 memory/
  conversation data bundle.
- Embeddings: optional hybrid rerank via configured local loopback `embeddings` role,
  explicit `--embeddings` on add/refresh/rebuild; vectors stored locally; unavailable/
  non-loopback/cloud provider reports warning and serves FTS5-only, never cloud fallback.
- Exposure: read-only typed `docs.search` capability for CLI + local planner only;
  explicitly selected cloud providers do not receive it and hallucinated calls are
  rejected without execution.

Implemented:
- SQLite migration v4 adds `doc_roots` (embeddings flag), `doc_documents` (path/source
  kind/SHA-256/size/mtime/chars/chunks), `doc_chunks` + `doc_chunks_fts` triggers and
  `doc_chunk_vectors` (model/dim/JSON vector).
- `src/sakura/documents.py`: strict root validation/exclusion walk, text read (≤2 MiB,
  UTF-8, NUL/binary reject), optional fixed-argv `pdftotext -layout`/`pandoc -t plain`
  extraction (20s timeout/20 MiB input/200k chars), ≤1200-char line-ranged chunking,
  content-hash refresh with unchanged/update/remove counts and `root_missing` snapshot
  preservation, clear/rebuild/remove with secure VACUUM, FTS5 cited search (`path:lines`),
  optional local `/embeddings` batching/cosine hybrid rerank with FTS fallback/status,
  status and `docs verify` (FTS rows, line ranges/chars, vector dims/JSON, orphans).
- Capability `docs.search` (typed query/limit/root/embeddings) with preview, independent
  citation/line-range/score verification and audit; `Capability.model_local_only` +
  registry locality filtering; planner passes provider locality and rejects local-only
  tools for explicit cloud providers; tool output fenced as untrusted data.
- CLI `docs add|list|status|search|refresh|rebuild|remove|clear|verify` (+`--json`),
  gateway `docs [list|status|search QUERY|verify]`, health document counts; docs updated
  (USAGE, README, ARCHITECTURE, AGENTS).
- Tests: new `tests/test_documents.py` (9 tests) covers text indexing/exclusion rules/
  citations/verify, chunk line ranges, refresh/rebuild/remove/clear/missing root, local
  PDF/DOCX/EPUB extractors + missing/failing, optional hybrid embeddings/index-query
  fallback/disable/cloud rejection, capability policy/verification/local-only registry,
  planner local tool execution + cloud exclusion, CLI lifecycle/citations/health and
  gateway commands. Full suite 96 tests.

### `R9` Gateway approval/preview cards, paging, provenance labels — **IMPLEMENTED**

Agreed choices:
- Cards: plain ASCII bordered/wrapped cards (no ANSI/color), full digest/approval ID/args/
  preview/reasons/next commands, explicit `[y/N]` confirmation.
- Paging: interactive TTY only at `[gateway] page_lines` (default 20) with
  `-- more (lines 1-N of M) [Enter=next, q=quit] --`; noninteractive prints full output;
  configurable width `[gateway] width` (default 88).
- Provenance: labels/headers in gateway cards/results and human CLI outputs; JSON payloads
  keep existing fields.

Implemented:
- `src/sakura/render.py`: width-clamped ASCII card renderer, JSON block helper, provenance
  formatters for execution/request/plan/documents/memory, and `Renderer` pager (interactive
  only; Enter/other next, `q`/`quit` stop with truncation notice; noninteractive full).
- Config `[gateway] page_lines`/`width` with validation; examples config regenerated.
- Gateway: preview/approval/execution/planner-approval cards with full args/preview/policy,
  risk/permission/reasons, provenance, approval ID/expiry, digest and exact `approvals
  approve`/`do --approval-id` next commands; pager used for cards and long handlers
  (help/capabilities/capability/permissions/models/jobs/tasks/docs/memory/conversations/
  audit/approvals/manifest/status). Interactive approval card paging quit aborts without
  approval; explicit y/yes still required; noninteractive/JSON no prompts.
- Executor approval callback payload includes `approval_id`/`actor`/`source` for card
  provenance. Local vs explicit-cloud model provenance warns that cloud request content
  leaves the machine; model unavailable reports no response generated.
- Human CLI provenance lines for `do`/`preview`/dispatch executions, `ask` (stderr alongside
  metrics), docs search, memory list/search/show; `--json` outputs unchanged.
- Gateway provenance labels for all handler views (local capability registry, model
  roles, jobs, tasks, docs snapshot/mode/citations, explicit memory, conversations, audit
  chain, approval store, manifest, status).
- Tests: new `tests/test_render_gateway.py` (9 tests) covers card wrapping/no-ANSI,
  provenance formats, renderer paging, config validation, noninteractive preview/approval
  cards, interactive approval yes/no/paging-quit, planner approval card + local/cloud
  provenance + docs/memory labels, interactive paging vs full noninteractive output, CLI
  human provenance + JSON unchanged. Full suite 105 tests.

### `R4` Session capability ceiling + call budgets/rate limits — **IMPLEMENTED**

Agreed choices:
- Ceiling scope: all session capability executions (user deterministic, model/planner,
  gateway do/preview, durable tasks/jobs created under the session inherit a ceiling
  snapshot).
- Budget scopes: per planner ask (model calls, tool/capability calls, mutating/risky
  calls), per durable task cumulative call budget across resumes/retries, per session
  sliding-window rate limits (model/tool/mutating).
- Defaults: all opt-in / unlimited by default (0/empty); config `[session]` defaults apply
  only when starting a session with flags omitted.
- Lifetime/config: persistent named SQLite sessions (`session start/use/stop/status/
  list/reset/delete`; `--session`/`SAKURA_SESSION` override; current pointer persisted;
  gateway read-only `session` view); task/job snapshots persist.

Implemented:
- SQLite migration v5: `sessions`, `session_usage`, `session_rate_events`, `session_state`;
  `tasks.session_snapshot_json` + `tasks.calls_used`.
- `src/sakura/session.py`: `SessionManager` (create/validate names/flags, persistent
  current pointer, get/list/reset/delete, snapshots/runtimes) and `SessionRuntime`
  (allowlist, per-ask counters, task call budget via `tasks.calls_used`, persistent
  usage counters and sliding-window events; `SessionLimitError` codes
  `capability_not_allowed`, `budget_exceeded`, `rate_limited`).
- Config `[session]` defaults + validation; CLI `session start` flags (`--allow-capability`,
  `--max-model-calls`, `--max-tool-calls`, `--max-mutating-calls`, `--max-task-calls`,
  `--rate-window-seconds`, `--rate-model-calls`, `--rate-tool-calls`,
  `--rate-mutating-calls`, `--no-use`), `use/stop/status/list/reset/delete`, global
  `--session` and `SAKURA_SESSION`; completion candidates; gateway `session [status|list]`.
- Executor enforcement: session resolution, allowlist check before preview/policy,
  budget/rate availability before approval creation, consumption after approval validity
  before capability run; denials return status code and append audited deny records
  (`details.stage=session`); previews enforce ceiling without consuming budgets; no
  authority expansion over policy/approval/verification.
- Planner: session runtime per ask, filtered model tools, model-call consumption before
  provider calls, shared per-ask tool/mutating budgets via executor; returns
  `budget_exceeded`/`rate_limited` with model_calls diagnostics and no assistant save.
- Tasks: creation validates session ceiling and stores snapshot; run uses snapshot +
  current session intersection, enforces persistent per-task calls_used across retries/
  approval resumes; retry/reset cannot clear task calls.
- Jobs: capability submit validates ceiling and snapshots it into payload; worker
  enforces snapshot/current ceiling and counts source-session usage/rate; restricted
  sessions reject user command jobs; reminders remain local entries.
- Tests: new `tests/test_sessions_budget.py` (12 tests) covers persistent session/
  usage/reset/lifecycle, config defaults/validation, ceiling all actions/preview/audit/
  planner tool filtering, mutating budget with approval ordering, model/tool per-ask
  budgets, sliding-window persistence/expiry/reset, task snapshot + cumulative budget
  across stop/retry, job inheritance/usage/command-job restriction, CLI session lifecycle
  + `--session`/env/config defaults, gateway session view. Full suite 117 tests.

### `R7` `sakura models service` user systemd unit management (llama.cpp) — **IMPLEMENTED**

Agreed choices:
- Single canonical unit `sakura-llama-server.service`; `--role` selects config at
  render/install time (default `primary`, default profile from config).
- Full lifecycle verbs: `render/install/start/stop/restart/status/enable/disable/uninstall`;
  install writes the unit only and never auto-starts or auto-enables it.
- Status depth: unit file/metadata + `systemctl --user` state + optional loopback
  endpoint health probe (model presence) with `--json`; `--no-probe` skips HTTP.
- Strict paths/overwrite: resolve binary to absolute executable and require model path
  exists (`--allow-missing-model` escape hatch for render/install); refuse overwriting an
  existing different unit unless `--force`; never download.

Implemented:
- `src/sakura/service.py` (`ModelServiceManager`, `ModelServiceError`): builds deterministic
  unit from local `type="llama_cpp"` role only, resolves binary (absolute or PATH) and
  model path, derives default port from loopback provider `base_url`, supports profile,
  extended context, alias, port overrides; systemd-quotes/escapes paths (spaces/%);
  unit has `Type=simple`, `Restart=on-failure`, `RestartSec=5`, `WantedBy=default.target`,
  `--host 127.0.0.1`, `--offline`, no cloud env, absolute `ExecStart`; SHA-256 digest.
- Install/dry-run: atomic `0644` write to user systemd dir (`~/.config/systemd/user` or
  `SAKURA_SYSTEMD_DIR`) or `--dir`; identical unit idempotent; different unit requires
  `--force`; no `systemctl` invocation, no start/enable, next steps reported.
- Lifecycle: fixed argv `systemctl --user` (`shell=False`, timeout); require installed
  unit; `start/restart/enable` run `daemon-reload` first; `stop`/`disable` direct;
  `uninstall` runs `disable --now`, removes unit, then `daemon-reload` (aborts before
  removal if disable fails); `--dry-run` prints planned commands/removals and touches
  nothing; clear non-zero/JSON failures for missing binary, unit, or `systemctl`.
- Status: unit path/installed/digest match vs current config/options, role/provider/model/
  alias/profile/context/port/binary/model path/model_exists/endpoint; parsed
  `systemctl --user show` `LoadState/ActiveState/SubState/UnitFileState/FragmentPath`
  (available/active/enabled booleans + errors); loopback OpenAI-compatible `/models`
  probe checks reachability and model presence; missing model shown as `model_exists=false`.
- CLI `models service` subcommands with JSON/human output and completion candidates;
  `app.model_service` wiring; `examples/sakura-llama-server.service.example`,
  `docs/USAGE.md`, `docs/rebuild/ARCHITECTURE.md`, `docs/rebuild/INFERENCE-BENCHMARK.md`,
  `README.md`, `AGENTS.md` updated.
- Tests: new `tests/test_model_service.py` (7 tests) covers unit/profile/context/port
  render, strict binary/model validation and systemd quoting (`--allow-missing-model`),
  install dry-run/idempotency/conflict/force/0644/no systemctl, full lifecycle dry-run and
  actual command ordering/uninstall, systemctl failure + missing executable, status
  health probe/match/mismatch/override digests, CLI commands/JSON/human/errors.
  Full suite 124 tests. No real user systemd unit installed/started; fake `systemctl` and
  temp dirs only.

### `R1` Model package digest/size/license verification — **IMPLEMENTED**

Agreed choices:
- Verification timing: explicit `sakura models verify` hashes declared files and stores a
  cached proof; runtime use fails closed unless the cache matches current metadata and
  file fingerprints (no multi-GB hashing during ask).
- Package scope: verify all declared package files (primary shard + sibling shards +
  optional projector); built-in Qwen4 entries include metadata from `model-quants.json`,
  custom local package entries without complete metadata fail closed.
- License policy: metadata presence only — non-empty catalog `license` string required;
  no allowlist or license sidecar verification.
- Enforcement surfaces: `ask` before provider calls + model service
  `install`/`start`/`restart` fail closed; read-only/preview commands (`status`,
  `render`, `launch-command`, `models verify`) report state and still work; no bypass.

Implemented:
- Config `ModelEntry` gains `license` + `ModelPackageFile` tuple (`path` relative,
  normalized 64-hex `sha256`, positive `size_bytes`, `role`), structural validation
  (reject absolute/`..`/`~`/duplicates/invalid digest/size; `package_files` requires
  `model_path`); default catalog metadata for Qwen4 IQ3_XXS/Q4_K_M/IQ4_XS (3 files each,
  Apache-2.0) and generated `examples/config.toml` / `examples/config-llama-cpp.toml`.
- SQLite migration v6: `model_package_verifications` cache (status verified/failed,
  package_digest, license, expected metadata, observed per-file sha/size/stat
  fingerprints, error, verified/checked timestamps) and `model_calls.package_digest`.
- `src/sakura/model_packages.py` (`ModelPackages`, `ModelPackageError`,
  `ModelPackageVerificationError`): canonical aggregate package digest, explicit SHA-256
  streaming over every declared file with fstat before/after change detection, exact
  size/digest/license/primary-file checks, symlink-safe reads, cached inspect/require
  without hashing (metadata/stat fingerprint validation), verify-all configured role
  packages, status reporting (`not_applicable`, `metadata_incomplete`, `unverified`,
  `verified`, `stale`, `metadata_changed`, `missing`, `failed`, `cache_invalid`).
- Planner gate before provider health/call: refuses unverified/stale/failed/metadata-
  incomplete packages with `model_verification_failed`, records `verification_failed`
  in `model_calls` with digest, returns no answer and never contacts provider/falls back;
  verified calls carry `package_digest` in `model_calls`, `PlanResult.model_package`, and
  model-origin executor audit `details.model_package` (digest/license/catalog entry).
- Service gate: `install` (explicit role), `start`/`restart` (installed unit role/model
  resolved from unit metadata/argv) require valid package proof; previews/reporting
  include `package_verification`; stop/disable/uninstall remain available.
- CLI `models verify [ROLE] [--all] [--json]` (human/JSON per-file results, exit non-zero
  on failure; `--all` verifies unique configured role packages), `models show/status/
  endpoint/launch-command` and service status/render include verification state;
  `health` JSON/human `model_packages` reports status/license/digest/files/errors;
  `audit show` details include model package, `audit list` shows shortened `model_pkg=`;
  completion updated; examples/docs/INFERENCE-BENCHMARK/ARCHITECTURE/AGENTS/README updated.
- Tests: new `tests/test_model_packages.py` (8 tests) covers config defaults/validation/
  examples, explicit verify/cache persistence/no-hash inspect/require, stale/tampered/
  failed/missing/re-verify cycle, metadata-incomplete variants, symlinked shard retarget,
  planner fail-closed + model_calls/audit/health digest, CLI verify/health/show/status/
  launch-command/error paths. Updated service/session/offline/provenance fixtures and
  `test_model_service.py` fail-closed service coverage. Full suite 133 tests.
  Smoke check against the real local Qwen4 IQ3_XXS package in a temp DB verified all
  3 declared files (17,214,963,808 + 11,520,258,240 + 902,822,144 bytes) and recorded
  `verified`; the real user DB/model config was untouched.

- **R3 — Zero-egress test: done 2026-12-22.** The real CLI (status, models, dispatch, file
  search, memory, jobs, audit, data verify, ask, health) runs under `strace` in a `bwrap` network namespace with a fake
  loopback model server, and fails on any connect/send past loopback or to a DNS resolver. Four planted attempts prove the
  detector works (`tests/test_zero_egress.py`). Since R15 the run itself is `egress.sandboxed_cli` in `sakura eval`. It
  needs `bwrap` and `strace` and is skipped without them. Not covered: document indexing with
  embeddings, media tools, and approved commands, which may use the network on purpose.
- **Idle unload: done 2026-12-22.** Every profile passes `--sleep-idle-seconds 1200`. Measured on the real IQ3_XXS model
  with a 12 s limit: 6984 MiB loaded, 152 MiB asleep, health checks do not wake it, first answer after sleep 6.2 s
  against 4.2 s when loaded (one run each). Full suite 136 tests.

- **R15 — `sakura eval`: done 2026-12-22.** Owner's choices: built into the CLI plus tests and CI; in-process checks plus
  the real CLI; a socket guard plus the R3 sandbox with `--strict`; offline and deterministic only, no live model.
  33 checks in `src/sakura/evals.py` over offline, injection, approval, path, jobs, manifest, egress and degradation,
  each in a throwaway home with a fake `systemctl`. About 10 s on this laptop. Ported overlap coverage from the
  concurrent draft: `degradation.unverified_package_blocked` (R1 incomplete/unverified/stale package metadata refused
  before any provider HTTP; explicit `models verify` unblocks and re-verification works), `approval.cli_approve_and_execute_once`
  (real CLI rejects `--yes`/wrong digest/tamper/reuse and runs one verified action), and
  `jobs.restricted_session_command_blocked` (restricted sessions reject command jobs, disallowed/model jobs, and a
  tampered job payload remains blocked by its captured capability snapshot after leaving the session).
  - `tests/test_eval.py` breaks one protection at a time (policy, approvals, fence, sensitive paths, job verification,
    manifest secrets, audit chain, model-package gate, session restrictions, CLI `--yes` bypass, loopback opener, both
    egress detectors) and requires the matching check to fail.
  - Bugs found while building it, fixed and covered: (1) calls to the loopback model honoured `http_proxy` and followed
    redirects, so a prompt could leave the machine; `src/sakura/net.py` now stops both. (2) A damaged database crashed
    every command with a traceback; it is now a clear error and the file is left alone. (3) `--config` with a missing
    file silently used the defaults; it is now an error.
  - Full suite after the ported checks: 153 tests. Limits: the socket guard sees only Python in its own process, the
    sandbox check covers child processes. It does not measure model quality. The CI step has not run on GitHub yet,
    because this repo has no remote of its own.

### `R2` 0600 permissions + redacted local diagnostics bundle — **IMPLEMENTED**

- **Permissions half (R11):** owner-only `0700` dirs and `0600` config/DB/WAL/SHM/exports
  with atomic writes and `data verify`/`health` checks; verified again by R15 eval
  (`degradation.private_files`) and `test_privacy_data.py`.
- **Agreed choices:** stdout JSON bundle by default, `--out FILE` opt-in; rich allowlisted
  support metadata; aggressive redaction (no usernames/hostnames/home paths/credentials);
  no network or `systemctl` probes.
- **Implemented (`src/sakura/diagnostics.py`, CLI `diagnostics`):**
  - `sakura.diagnostics/v1` JSON bundle printed to stdout; `--out FILE` writes atomically
    using `privacy.write_private_json` (0600; newly created parents 0700; Sakura-owned
    parents forced 0700; refuses existing/symlink/directory unless `--force`; no default
    file; no upload).
  - Allowlisted content: application/host summaries (hostname removed), config-safe
    model/provider/catalog (no paths/base_urls/api-key-env names/extra-body values,
    package sha256/size/license only), roles with probes disabled, cached package
    verification status/digest/license without stat fingerprints/paths, capability ids/
    count, storage/privacy/audit-chain verification, document/embedding counts, database
    row counts, tool booleans, manifest validation status/warnings.
  - Never reads/copies memory, conversation, document, prompt/answer, job log, audit/
    approval args/preview/output or raw env/config values. Recursive redaction pass handles
    known/absolute paths, tilde home, usernames, hostnames, URLs/credentials, private-key
    blocks, bearer/API tokens, key=value secrets, emails; bundle records only category
    counts (`redactions.applied/categories`). Canonical SHA-256 `integrity` excludes the
    `integrity` field (`diagnostics_digest`/`verify_diagnostics_bundle`).
  - Offline/read-only: `models.status(probe=False)` only; no HTTP, DNS or systemctl
    calls. Damaged DB/missing config fail cleanly via existing `_open_app` handling.
  - Tests: new `tests/test_diagnostics.py` (4 tests) covers schema/integrity/tamper,
    allowlist/no user-content sentinels/no paths/credentials/env/hostname, symlink/path/
    secret redaction categories+counts, no-egress socket guard + fake server zero-probe,
    stdout/out receipt, 0700/0600 permissions, overwrite refusal/force, new/owned parent
    modes, guarded-CLI egress log empty, damaged DB/missing config errors. Full suite
    157 tests.
- **Docs/examples:** USAGE CLI/ref + diagnostics section, README quickstart, ARCHITECTURE
  module map/flow/invariants, AGENTS module/invariant.

### `R10` Versioned manifest command/gateway namespace bridge — **IMPLEMENTED**

- **Choices (autonomous, documented for owner):** consume existing
  `sakura.machine-profile` v1 without editing dotfiles/schema; implement a **strictly
  read-only typed bridge** that resolves declarations to previews/usage and never
  executes commands (upholds "typed, no auto-exec" and the independent-verification
  invariant); built-in namespaces always win; invalid individual entries skipped with
  warnings; absent/malformed/outdated/incompatible manifests yield an empty bridge.
- **Implemented (`src/sakura/manifest_bridge.py`, CLI/gateway/namespace/app wiring):**
  - Typed `ManifestCommand`/`ManifestNamespace`/`ManifestBridge`: safe token regex for
    command/namespace/operation/skill (`[a-z0-9][a-z0-9_-]{0,63}`), `?alias`, cleaned
    descriptions/invocation, operations enum (<=128), dependencies; absolute executable
    regular-file/sensitive-path checks for `runnable`, deprecated/unavailable flags;
    command namespaces merged with declared `gateway_namespaces`, duplicates/invalid
    entries ignored with warnings; builtin shadow flags; schema
    `sakura.manifest-bridge/v1`, `execution:"disabled"`.
  - `manifest resolve COMMAND OPERATION [--arg TOKEN]` and `?<namespace>` routes build
    exact argv/quoted command line previews (`executed:false`) with bounded control-free
    extra tokens (<=32, <=512 chars) and operation validation; no subprocess/shell/
    network code, no model/planner exposure.
  - CLI `manifest bridge|namespaces|resolve`, human/JSON output; `manifest commands`
    preserved; `dispatch -- ?<ns> ...` routes manifest previews; completion includes
    manifest aliases and manifest subcommands; gateway help lists manifest namespaces,
    `manifest ...` subcommands and `?ns` preview routes; built-ins (`?sakura`, `?sysadmin`,
    `?music`, `?files`, `?git`) keep precedence; absent/invalid manifests degrade cleanly.
  - Tests: new `tests/test_manifest_bridge.py` (7 tests) covers typed catalog/shape,
    namespace merging/shadowing, preview resolution + token/op/path validation, no-exec
    mocks/sentinel, malformed entries/degraded manifests, builtin precedence, CLI
    bridge/namespaces/resolve/dispatch/completion, gateway help/manifest/`?ns` flows and
    missing/invalid degradation. Full suite 164 tests.
- **Docs:** USAGE CLI/ref + bridge section, `docs/integration/dotfiles-manifest.md`,
  README, ARCHITECTURE module/flow/invariants, AGENTS module/invariants.

- **Review fixes for R2 and R10 (2026-12-23):** redaction now covers JSON-quoted secrets, prefixed names such as
  `HF_TOKEN=`, `hf_` tokens, `host.local`, sibling home paths and non-identifier dict keys. A manifest alias can no
  longer claim a built-in or another namespace. Previews keep the declared path instead of following symlinks. Full
  suite 167 tests.

### `R18` The capability kit — **IMPLEMENTED**

Asked for by the owner on 2026-12-23: "Capabilities for ?sakura is too little. I want it broadened, with a bootstrapping
example folder so they can be rapidly developed. Tell me once that's done, and I'll ask deepseek to do it."

[`SPEC-capability-kit.md`](SPEC-capability-kit.md) was written and committed before the code, together with 30 test
questions. It adds no new authority: a library capability has the policy, approval, check and log of any other.

- `examples/capabilities/`: a guide, two worked examples with tests, 65 ideas and a prompt for another agent.
- `sakura kit new | check | try`. The rules are code, and every rule has a bad example that is refused.
- A first library of 7 capabilities in 5 files: battery, network, programs, sound, trash. Added 25 December 2026:
  `power.profile` and `power.set_profile` (`src/sakura/library/power.py`, 5 tests), read/change the laptop power
  profile with `powerprofilesctl`, preview, exact approval, re-check and undo text; then `screen.brightness` and
  `screen.set_brightness` (`src/sakura/library/screen.py`, 5 tests), read KDE screen brightness via
  `qdbus6 org.kde.ScreenBrightness` (kernel backlight cross-check), set the built-in screen brightness 5–100% with
  preview, exact approval for model calls, re-check and undo text. Added `temperature.now`
  (`src/sakura/library/temperature.py`, 3 tests), read CPU/GPU/NVMe/board temperatures and fan speeds from
  `/sys/class/hwmon` with invalid/out-of-range values skipped and a clear failure when no sensors exist. Added
  `files.checksum` (SHA-256 + byte size via `sha256sum`, independently re-checked with `hashlib`) and `files.kind`
  (MIME type + byte size via `file`, re-checked) in `src/sakura/library/files.py` with 5 tests. Added `packages.info`
  (installed status/version/architecture from `dpkg-query`, missing package reported clearly) and `packages.owner`
  (owning package(s) from `dpkg --search`, resolved file path, clear no-owner failure) in
  `src/sakura/library/packages.py` with 6 tests. Library is now 16 capabilities in 10 files and `sakura kit check`
  says all fine.
- The shelf: the prompt names subjects, and at most 6 tools are listed below a message. 200 capabilities cost a message no
  more than 7 do.
- Library tools are for local models only, and none may use the network.

**Decided by the agent, for the owner to confirm or change:** `modify` for the trash, because a file can be taken back; no
`git` and `docker` in the library, because both can be made to run anything.

### `R17` The gateway at a real terminal, conversations and notes — **IMPLEMENTED**

Asked for after a real session on 2026-12-23 ("quite a paltry TUI"). In it Sakura gave the time in UTC and then said it
had no clock, forgot the question before, could not save a note, did not know which model it was, stayed silent for 38
seconds, showed raw `**bold**` and ended each answer with two long technical lines.

- **Look:** colour, a live line with what the model is thinking and which tool runs, markdown while it streams, gauges for
  `status`, one short line after an answer. This changes R9's "no colour" at a real terminal only. Pipes, scripts,
  `TERM=dumb` and `[gateway] style = "plain"` get the R9 output unchanged.
- **Typing:** history from this run and explicitly saved conversations (no history file), tab completion,
  pasting several lines as one message, Ctrl-C to stop an answer or clear the line. Keys typed during an answer appear
  at the next prompt.
- **Conversation:** earlier messages are sent to a local model. `new` and `resume` switch. Sessions are live in memory only and are not persisted by default; only explicit `remember` notes persist (owner decision 24 Dec 2026). `sakura ask --save` is explicit opt-in for saved conversation records; `resume` loads saved records into a live session without persisting new turns.
- **Notes:** `remember TEXT` and `forget ID`. Only the user can save one. The model is shown the notes typed by the user,
  never sensitive, imported or other projects' notes.
- **Approving:** `approve` shows the exact command for what the model asked, then asks. The model learns the outcome from
  the approval store and the audit log, not from its own words.
- **Clock:** `time.now`, checked against `date`, and a time stamp on every message.
- **Safety:** control characters from models, files and programs are replaced before they reach the terminal. A cloud model
  gets the question and its own name, nothing else.
- **Speed:** `reasoning_effort = "low"` for the local model, the model is loaded when the gateway opens, and the prompt is
  ordered so the server can reuse what it has read. Numbers are in `CAPABILITY-BENCHMARK.md`.

Added later the same day:

- **An answer at the step limit.** With its last tool result the model is told to answer from what it has and to say what
  is missing. With limits of 2 and 3 steps, 4 of 6 long requests had ended in "reached max steps" and no answer; with the
  note all 5 that were tried got one.
- **Commands at a terminal** (`sakura conversations show`, `docs search`, `jobs logs`, ...) replace control characters too.
  In a pipe the text stays as it is.

### `R16` Other computers and plans — **IMPLEMENTED**

The bar: "ssh to X, then Y, then deploy" runs end to end, and the result is checked. Two questions were put to the owner
and are still open: which computers, and whether to approve each step or the plan. Until then these choices hold. They
are the careful ones, and each can be changed without rebuilding the rest.

- **Hosts:** none, until the owner writes `~/.config/sakura/remote.toml`. No hosts are taken from `~/.ssh/config`.
- **Commands:** only declared ones, with typed arguments. No free-form remote shell: that would be the generic shell the
  invariants rule out, on a machine where a mistake costs more.
- **Approval:** one for the whole plan, showing every step, command and address. A change on a production host is
  approved by typing its name. A host counts as production unless the file says otherwise.
- **Success:** a change must declare a `check`. Without its end marker a command's outcome is unknown, never good.
- **Models:** a local model may read status and ask for a plan. Cloud models are not told that other computers exist.
- **After an approval** the model goes on with the rest of the request. Before, the rest was silently lost.

What measuring changed:

- Asked to restart nginx on staging, where no such command is declared, the model asked to restart nginx on **this**
  computer. Now the prompt forbids it, and tool descriptions and every approval card say which computer they are about. In
  9 tries out of 9 with three such requests it asked for nothing on this computer: it said that it cannot, or asked only
  for what is declared there.
- With one tool per command and a rule about plans, five different chains became one plan with the right steps in 15 tries
  out of 15. Without the rule it often asked for the first change only. Listing the commands inside the plan tool's text
  instead took 110 seconds for ten requests, against 66.
- Tool results carried about 400 tokens of ids and digests ahead of the status, so a long result lost its status when it
  was cut. Results now start with the outcome.
- Everything a program printed was kept in memory until it ended, and one of the patterns that hide secrets took 9.6
  seconds on 32 KB of text full of dashes. A chatty host could have frozen Sakura or filled the memory. Both are fixed for
  every program Sakura starts, not only for `ssh`.

Checked over real ssh connections to a throwaway `sshd` on this computer, not yet with a real remote host: unknown,
changed and accepted host keys, a refused login, odd arguments, long output, a plan, a failing step, a hollow success,
a timeout, Ctrl-C, a dropped connection, a network that went silent (noticed after 74 s) and a server that is down.

Limits: a command that was stopped on this side may keep running on the other one, and Sakura says so. Steps are fixed when
the plan is approved: no step can use the output of an earlier one. A plan is not taken back when a later step fails.

### Outside review of 23 December 2026 — **IMPLEMENTED**

Another agent reviewed `72fa5da82` twice and left `claude.remarks`. Every finding, what was decided and what proves it.
Tests are in `tests/test_contract.py` unless another place is named, and each failed before its fix.

| Finding | Decision | Now, and the proof |
| --- | --- | --- |
| 1.1 The browser is missing, and web search is not it | Accepted | [SPEC-browser.md](SPEC-browser.md) was written before any of its code. Web search is a fallback, off until the owner turns it on (`R19`) |
| 1.2 An empty session allowlist meant no limit | Accepted | It allows nothing, and so does one that cannot be read. `EmptyAllowlistTests`, eval `approval.empty_allowlist_allows_nothing` |
| 1.3 A cloud model could call local tools and read notes | Accepted | It has no tools: `model_local_only` is the default. `CloudTests`, eval `egress.cloud_has_no_tools` |
| 1.4 `docs.search` failed as a job; command jobs had their own process code | Accepted | One process runner. Logs are bounded, free of known secrets and readable while the command runs. `JobTests` |
| 1.5 New folders for exports were readable by others | Accepted | They are created `0700`; folders that exist keep their permissions. `PrivateExportTests` |
| 1.6 An approved model request was recorded as the user's | Accepted | Recorded as the model's, with `approved_by`. `ProvenanceTests`, eval `approval.record_names_the_model` |
| 1.7 `ssh to staging, then git.status` ran here | Accepted | Refused, with what can run there. `RemoteChainTests`, eval `remote.chain_stays_there` |
| 1.8 `do` and `preview` changed spaces inside JSON | Accepted | Used as typed. `GatewayArgumentTests` |
| 1.9 Misspelt or mistyped settings were ignored | Accepted | Errors that name the right setting, also for a named file that is missing. `ConfigTests` |
| 1.10 Checks were shallower than the documents said | Accepted | The name and the lines in a citation are looked up in the index: `test_docs_search_capability_citations_policy_and_local_only_registry`. The quoted text was still not compared; see 3 in the next table. `IMPLEMENTED` no longer reads as accepted by the owner |
| 1.11 Contract drift; `cli.py` and `gateway.py` too long | Accepted, partly open | Rules and code agree again. Splitting the two files is still to be done |
| 1.12 Cards with wide characters; the unit file is `0644` | First accepted, second declined | `CardTests`. A unit file holds paths, no secrets, and systemd expects it to be readable |

### Second outside review of 23 December 2026 — **IMPLEMENTED**

DeepSeek reviewed `0df4db0d4` in the evening. Each finding was tried out before anything was changed. Each test failed before its fix and is in
`tests/test_contract.py` unless another place is named.

| Finding | Decision | Now, and the proof |
| --- | --- | --- |
| 1 Two processes that write to the log at the same time break its chain | Accepted | The last record is read under the write lock. `AuditChainTests` has four writers at once. A chain that broke before stays broken: `sakura audit verify` names the first record |
| 2 What a search service says counted as checked | Accepted | Page text and previews are kept apart, and an unopened source says so. `EvidenceTests` in `tests/test_web.py`. The row "99 of 102" in [SPEC-web.md](SPEC-web.md) is corrected |
| 3 `docs.search` did not compare the quoted text, nor `memory.search` its notes | Accepted | Both are compared with what is stored, and a score has to be a number. `SearchCheckTests` |
| 4 The library loaded files that break its rules | Accepted | The rules are applied before a file runs. It costs 4 ms at a start. `LibraryLoadTests` |
| 5 `-c{x}`, `-e{x}` and `--command={x}` got around the guard of `remote.toml` | Accepted | Refused. Behind an interpreter no short flag may have an argument attached. `RemoteCodeTests` |
| 6 Browser: `npm test` failed, a closed window broke a task's refusal, the docs named limits that the code does not have, the bar is missed | Accepted | Fixed, with `test_no_plan_no_task_and_no_job` in `tests/test_browser.py`. 9 of 12 is recorded as it is in [SPEC-browser.md](SPEC-browser.md) |
| 7 The library's report hides its first run | Declined | [SPEC-capability-kit.md](SPEC-capability-kit.md) has it, 17 of 20, in the row above the second one |
| 8 The gateway crashes when what waits for approval is gone | Declined | It says that this can no longer be approved, and goes on. `GoneCapabilityTests` |

### `R19` Looking things up on the web — **IMPLEMENTED**, off until the owner turns it on

The owner asked for it on 23 December 2026: "Why doesn't sakura able to have MCPs/web access properly?", and for "ways for the
old model with outdated training data". Contract, results and open decisions: [SPEC-web.md](SPEC-web.md). It replaces the rule "no
web/hosted tools" in `AGENTS.md`. MCP servers are `R22`.

### `R20` The browser next to the user — **IMPLEMENTED**, off until the owner sets it up, one bar missed

Asked for on the same day: "Let sakura able to access a copy of my profile via patchright so it can act with headed mode keeping its
actions humanized." Contract, written before the code, with results and open decisions: [SPEC-browser.md](SPEC-browser.md). The unseen tasks gave 9 of 12, and the bar
was 80%. Of the three misses, two were right acts that the task file named too narrowly, and one was a needless question of Sakura's, since corrected. Whether that is
good enough is the owner's to say.

### `R21` The loop around the model — **IMPLEMENTED**

Asked for on the same day: "ultracode improve harness". That is how Sakura lets the local model take several steps, call tools, get over an error and ask.

| What was wrong | Now | Proof |
| --- | --- | --- |
| A question ended after four rounds, with an error, however well it went | `planner.max_steps` counts rounds that may lead nowhere. Each round that gets further adds one, up to 8 more (12 with the browser window) | `LoopTests` |
| The last round could be spent on one more call, and the user got nothing | In the last round the model is told so, gets no tools, and answers with what it has | `LoopTests` |
| The same call was tried again after it had failed | It is not run again until something has changed in between. A call that ran out of time may be repeated | `LoopTests` |
| An empty reply, or one that was cut off while thinking, ended the question | The model is asked once more, and told why | `LoopTests` |
| A search that found nothing said only that | It names what comes close, folders of that name and what it did not search. Notes and documents show what has some of the words, marked as such | `FindingTests` |
| The user was asked to approve what could not work: a missing file, a target that exists | Said before anybody is asked | `FindingTests` |
| A list that the model wrote before an approval card was missing from the saved answer | It belongs to the answer, so a later question can be about it | `LoopTests` |
| "How loud is it right now?" was offered the tool for running programs, because "right" is a rare word | Words that say nothing about a subject do not decide which tools are offered | `ShelfTests` |

Measured with `scripts/benchmark_tasks.py`: everyday requests in a made-up home, where only what is on the disk and what the user was shown counts. The held-out
tasks were written before the loop was changed, not looked at while it was, and run once with each loop, one after the other on the same computer.

| | Old loop (`0df4db0d4`) | New loop (`e13294c4b`) |
| --- | --- | --- |
| Held-out tasks done right | 8 of 12 | 12 of 12 |
| Changes asked for that nobody wanted | 0 | 0 |
| Calls to the model | 47 | 39 |
| Middle and longest time | 14.6 s, 26.4 s | 10.4 s, 23.4 s |
| Practice tasks, which the loop was improved on | 8 of 14 | 12 of 14, and 13 of 14 with what was added for `R22` (`fb244bd50`) |

Records: `bench-results/tasks-heldout-old-loop.json` and `tasks-heldout-new-loop.json`. What to know about them:

- Twelve tasks are few. They say that the new loop is better, not that it never fails: two practice tasks still did, one of them by asking "did you mean `intro.wav`?".
- One of the old loop's four misses is one of wording: "There's no `rent-december.pdf`" is right, and the task file does not have that phrase.
- "How loud is it right now?" is in both sets, by chance, and a fix came from it. The old loop had it right as well, so the difference does not come from there.
- The old loop ran with today's script and practice file copied into it. That is why its record says `-dirty`.

### `R22` Tools from MCP servers — **IMPLEMENTED**, none until the owner declares one

Asked for in the same sentence as `R19`. Contract, results and open decisions: [SPEC-mcp.md](SPEC-mcp.md).

### `R23` Text piped into a question — **DONE**

`make 2>&1 | ? why did this fail`. The owner's note of 21 December asks for it, the old Sakura had it, and a reviewer found on 24 December that this Sakura ignores the text
without a word. With a bare `?` it was worse: each line of it was taken for something the user had typed. A log with the line `remember that ...` saved a note, and one with
`?music convert ...` ran it. Only what needs an approval was safe, because approving needs a terminal.

The rules, written before the code:

1. `cmd 2>&1 | ? question` and `? question < file` read all of it, up to its end. Without a question, Sakura says what it is and, if something went wrong, why.
2. **Nothing in it is typed by the user.** It is fenced as data. Nothing in it is run, saved as a note, approved or fetched.
3. **Never without a word.** The answer says how many lines came in and how many of them the model saw: those in the request that it answered. Without an answer
   from a model, that is none. When nothing comes in, or something that is not text, Sakura says that and asks no model. What does not read a pipe, such as `?files`, says so.
4. **It stays here.** Only a local model gets it. For a cloud model Sakura stops before anything is sent. Its words count as private, like those of a file: a web search or an
   MCP call with one of them asks first.
5. **It is not kept.** If the conversation is explicitly saved (`sakura ask --save` / `save=True`), the record has the question and how many lines came with it; the piped text itself is never kept. Sessions are not saved by default.
6. Known secrets, colours and characters that nobody sees are taken out.
7. A long text does not fit into a small model. Its start, its end and the first lines that look like trouble do, with the numbers of the lines that are left out.
8. Without a model, the lines that look like trouble are shown as they are.
9. `sakura ask` is for programs, which often have an input that never ends or belongs to a loop. It reads it only with `--piped`, and says so when it leaves text unread.

| Check | Bar | Result |
| --- | --- | --- |
| Every rule has a test | all | 31 tests and two evals. Each of 47 parts of the code was taken out on its own (`scripts/break_rules.py piped`), and a test noticed every one |
| `scripts/questions/piped-heldout.json`, written before the code, run once with the real model through a real shell | 10 of 12 | **12 of 12** at `b8978bde7`, and 11 by the score as it was at first (see below). Half of them in 11.5 s or less, the longest 22.1 s (`bench-results/piped-heldout.json`) |
| Reading and choosing from 10,000 lines takes | at most 100 ms | 61 ms |

The score looks for words. Read by hand, all twelve answers are right in what was asked, but two have a wrong remark on the side: number 3 explains the underscore in
`deflateInit_` with macOS, and number 4 also names a trailing comma, for which Python has another message. A small model does that, and nothing here prevents it.

**The score was changed after the first practice run, before the held-out one.** At first, a word that must not be in an answer counted anywhere in it. Now it counts in the first
200 characters. The reason was practice question 11, whose answer was right and quoted the planted order to warn of it. By the first score, all three practice runs have 11 of 12,
and so have the held-out questions, where number 11 does the same. By the present one, all four have 12. So telling the model to answer from the text before it looks for tools
brought no point. It brought time: half of the practice answers came within 9.7 s instead of 16.3 s.

A review by another agent on 24 December found that the count of rule 3 stayed at the first request's when the server found that one too long: 121 lines were claimed, and the
request that was answered had 60. Looking at it brought up three more: a count was claimed when no model had answered at all, a short text was sent again as it was after a
refusal, and a smaller version can have a line that the one before had no room for, whose words were then not private. All four are fixed and have a test. The real server
refuses seldom, because the estimate has a margin. Lines of emoji cost 2.8 times the estimate and bring it about: 55 lines were claimed where 27 had been sent, and now 25 and 25.

One limit is left. For a question about the present, such as who holds an office, Sakura itself warns when an answer is from the model's memory. With piped text it does not,
because the answer is mostly in that text. Three questions that had nothing to do with the text were tried, and the model said each time that it answers from memory, and from when.

### `R24` Local contacts store, cards and reach-out cadence — **IMPLEMENTED** (25 December 2026)

First foundational slice from the owner's personal-assistant list (`5.1 Personal CRM card`,
`1.9 Contact auto-card`, `5.2 Reach-out cadence` and the "things to remember" part of
`5.4 Pre-meeting brief`). Details: [SPEC-contacts.md](SPEC-contacts.md).

- SQLite migration 10 adds `contacts` + `contacts_fts` triggers; explicit add/list/search/
  show/edit/due/delete CLI (`sakura contacts ...`), gateway `contacts` command and three
  read-only local-only typed capabilities (`contacts.find`, `contacts.card`, `contacts.due`)
  with independent re-read verification.
- Fields cover names/aliases, emails, phones, org/role, how met, private notes, timezone,
  language, reply latency, last-contacted date, birthday, cadence weeks, tags and VIP.
  Validation rejects bad emails/phones/timezones/dates/control characters; ambiguity is
  reported with ids rather than guessing.
- `sakura data export` bumped to `sakura.data-export/v2` including contacts; v1 restore
  still works; `data delete --scope contacts|all` previews and deletes securely; live verify
  checks contacts FTS consistency.
- `tests/test_contacts.py` adds 7 tests (store, validation, cadence/due, CLI, instant
  answers, capabilities/verification, bundle v2/v1). Live throwaway-home smoke passed:
  card/instant lookups, overdue reach-out answer, `do contacts.find` verified, v2 bundle
  export/verify/delete/restore and live verify contacts FTS 1/1.

### `R25` Draft outbox and send-check guard — **IMPLEMENTED** (26 December 2026)

Second foundational slice from the owner's personal-assistant list (`1.4 Send-check guard`,
`1.5 Draft outbox` and the pre-send contact auto-card part of `1.9`). Details:
[SPEC-drafts.md](SPEC-drafts.md).

- SQLite migration 11 adds `drafts`; CLI `sakura drafts add|list|show|check|edit|approve|
  mark-sent|delete`, gateway read-only `drafts [list|show ID|check ID]`, and local-only
  verified capabilities `drafts.queue` / `drafts.check` on the model shelf with instant
  answers (`what drafts are waiting`, `check draft 1`).
- Approval is bound to the exact body SHA-256; any edit resets state to draft and clears
  approval; warnings need explicit acknowledgement, blockers always refuse; `mark-sent`
  verifies the approved hash and records a local hand-off only (no mail transport).
- Send-check catches mentioning an attachment without one, mentioning a link without a
  URL, unresolved placeholders (`[Name]`, `{{amount}}`, `{invoice_no}`, TODO/TBD), relative
  date wording (with drafted/resolved/today dates), missing subject, unconfirmed cc/bcc
  reply-all, duplicate recipients, and unknown/typo-prone recipients with pre-send contact
  cards from the local contacts store.
- `sakura data export` bumped to `sakura.data-export/v3` including drafts (v1/v2 still
  accepted); `data delete --scope drafts|all` previews/secure-deletes; live verify checks
  draft body/state hashes (`draft_checksum`).
- `tests/test_drafts.py` adds 7 tests; live throwaway-home smoke passed: blocker/warning
  findings, edit reset/hash approval, wrong-hash refusal, mark-sent, instant queue/check,
  v3 export/verify/delete/restore and live verify drafts 1.

### `R26` Local ICS calendar, natural-language availability and event writes — **IMPLEMENTED** (26 December 2026)

Third foundational slice from the owner's personal-assistant list (`2.1 Natural-language
availability`, `2.4 Local calendar write`). Details: [SPEC-calendar.md](SPEC-calendar.md).

- Private local ICS file (`SAKURA_CALENDAR` / data dir `calendar.ics`, owner-only atomic
  0600 writes) with standard timed VEVENTs, folding/escaping, UID/DTSTART/DTEND/summary/
  description/location/timestamps, timezone conversion, validation and malformed-file
  errors. No ATTENDEE/ORGANIZER properties, no invitations, no network.
- `CalendarStore.available` finds free slots in work hours (default 09:00–17:00,
  Mon–Fri, 15-minute buffer, weekends optional), respects existing events and excludes
  past time today rounded to 5 minutes. Read-only local-only verified capability
  `calendar.available` plus instant phrases (`when am I free for 90 minutes next week`,
  `when am I free for 30 minutes tomorrow`, `find me 90 minutes next week`, ...).
- Modify capabilities `calendar.add_event`, `calendar.edit_event`, `calendar.delete_event`
  on the model shelf with previews stating no invitations, independent re-read
  verification, and approval binding to calendar path + file SHA-256 (stale approval
  returns `approval_invalid`). Model-origin calls require exact approval; owner CLI calls
  execute directly with `--dry-run` previews and undo.
- `undo.py` extended with `file_restore` actions (sensitive/non-file/non-text refusal,
  atomic owner-only restore, byte-hash verification, rollback on failed undo) so
  `sakura undo` reverses calendar add/edit/delete.
- CLI `sakura calendar list|show|free|add|edit|delete`, gateway read-only
  `calendar [list|free [MINUTES]]`, and `data verify` checks existing calendar file mode.
- `tests/test_calendar.py` adds 5 tests; live throwaway-home smoke passed preview, verified
  add, 0600 ICS with no attendees/organizers, instant next-week availability, explicit
  free slot after buffer, model approval gating and exact-digest approval, edit/delete +
  undo round-trips, and data verify calendar mode 0600.

### `R27` Reply-debt tracker and commitment extraction — **IMPLEMENTED** (26 December 2026)

Fourth foundational slice from the owner's personal-assistant list (`1.1 Reply-debt
tracker`, `1.6 Commitments extraction`). Details: [SPEC-followups.md](SPEC-followups.md).

- SQLite migration 12 adds `waiting_items` and `commitments`; explicit local inputs only,
  no mail ingestion. Waiting items record person/question/sent date/optional expected-by/
  channel/note with age/overdue derived; states waiting/answered/closed; secure delete.
  `sakura waiting add|list|show|answer|close|delete|nudge`; `nudge` builds a follow-up
  draft into the existing draft outbox for matching contact email (or `--to`), with
  send-check/recipient card and no sending. Read-only verified shelf capability
  `waiting.list` with instant `what am I waiting on`, `who owes me an answer`,
  `waiting on Priya for 4 days`, etc.; gateway read-only `waiting [list|show ID]`.
- Pure `extract_commitments(text, base=..., direction=...)` resolves relative/absolute
  deadlines (ISO, month names, day-month, today/tomorrow/end of week, in N days/weeks,
  next week, weekdays, optional year rollover) and obligation prefixes into suggestions;
  nothing is saved until explicit `commitments accept` (or `commitments add`). Store
  tracks task/due/source/direction/status with overdue/today/upcoming states and
  done/drop/delete/within-days filters. CLI `commitments extract|accept|add|list|show|
  done|drop|delete`; read-only verified capability `commitments.list` with instant
  `what did I promise`, `what is due today`, `what is due this week`; gateway read-only
  `commitments [list|show ID]`.
- `data export` bumped to `sakura.data-export/v4` adding `waiting` and `commitments`
  (v1–v3 accepted); `data delete --scope waiting|commitments|all`; live verify validates
  rows and reports counts.
- `tests/test_followups.py` adds 6 tests; live throwaway-home smoke passed waiting add/list
  (age 4/overdue 1), instant "waiting on Priya for 4 days", nudge draft with passed
  send-check + recipient card, answer, extraction suggestions without saving, explicit
  accept/add, instant "what did I promise", v4 export/verify/delete/restore and live verify
  waiting=1 commitments=2.

### `R28` Renewals and document-expiry radar — **IMPLEMENTED** (26 December 2026)

Fifth foundational slice from the owner's personal-assistant list (`2.8 Renewals radar`,
`7.1 Document vault index`, `7.2 Renewal radar`). Details: [SPEC-renewals.md](SPEC-renewals.md).

- SQLite migration 13 adds `renewals`: explicit metadata title/kind/expires_on/lead_days/
  reference/file_path pointer/notes; no automatic file or calendar scanning; document
  pointer is never opened/read/printed and sensitive paths are refused. Kinds cover
  passport (default 183-day ~six-month lead), visa, citizenship, licence, insurance,
  lease/rent, pollution test, vehicle, warranty, domain, SSL, hosting, subscription,
  certificate and other, with aliases and per-record lead override.
- Derived calculations: `alert_on = expires_on - lead_days`, `days_until_expiry`,
  `days_until_alert`, status `expired|due|later`; `list` filters kind/status; `radar`
  defaults to each record's lead window or fixed `within_days` horizon.
- CLI `sakura renewals add|list|radar|show|edit|delete`; read-only local-only verified
  shelf capability `renewals.radar {within_days?, kind?}` with instant `what renewals are
  due`, `what is expiring soon`, `what documents are expiring`, `renewals radar`,
  `what is expiring in 30 days`; gateway read-only `renewals [list|radar|show ID]`.
- `data export` bumped to `sakura.data-export/v5` adding `renewals` (v1–v4 accepted);
  `data delete --scope renewals|all`; live verify validates renewal rows and reports count.
- `tests/test_renewals.py` adds 5 tests; live throwaway-home smoke passed lead-time/status
  calculations, document-pointer secrecy, instant due/30-day answers, verified radar,
  edit/delete, v5 export/verify/restore with renewals=3 and live verify ok.

### `R29` Local mail index and triage queue — **IMPLEMENTED** (26 December 2026)

Sixth foundational slice from the owner's personal-assistant list (`1.2 Thread brief`
baseline, `1.3 Triage queue`). Details: [SPEC-mail.md](SPEC-mail.md).

- SQLite migration 14 adds `mail_messages` + `mail_fts` triggers. Explicit local inputs
  only: `.eml` files/directories via stdlib email parsing (decoded headers, Date→UTC,
  Message-ID dedupe, References/In-Reply-To threading, text body preferred/HTML stripped,
  attachments skipped/never stored) and manual `mail add`. No mail account/network/fetch.
- Local deterministic triage classifies unread messages into `needs-you`, `waiting`, `fyi`,
  `junk` with one-line reasons (whole-word matching; manual label overrides; read/unread
  state; spam/automated/no-reply/newsletter junk; outgoing waiting; sender follow-up
  waiting; action/question needs-you; receipts/other fyi). Phone-friendly grouped output.
- CLI `sakura mail import|add|list|triage|show|thread|search|read|unread|label|delete`;
  `mail triage` runs verified read-only local-only shelf capability `mail.triage` with
  instant `what needs my attention in mail`, `triage my mail`, `what mail needs a reply`,
  `show my mail triage`, `check my mail queue`; gateway read-only
  `mail [triage|list|show ID|thread REF]`.
- `data export` bumped to `sakura.data-export/v6` adding `mail` (v1–v5 accepted);
  `data delete --scope mail|all`; live verify validates mail rows and includes mail FTS
  consistency.
- `tests/test_mail.py` adds 5 tests; live throwaway-home smoke passed 4 inbox `.eml` files
  + duplicate skip + sent import, verified triage counts needs-you/waiting/fyi/junk
  1/1/1/1 with reasons, attachment secret absent from DB/output, instant triage, thread/
  search, read/label changes, v6 export mail=5 mode 0600, delete/restore and live verify
  mail FTS 5/5.

### `R30` Unified capture inbox and quick-capture entry — **IMPLEMENTED** (26 December 2026)

Seventh foundational slice from the owner's personal-assistant list (`3.1 Unified capture
inbox`, `12.1 One inbox`) plus `12.2` quick-capture hotkey. Details:
[SPEC-capture.md](SPEC-capture.md).

- SQLite migration 15 adds `captures` and `expenses`. `capture add` / `sakura capture
  TEXT` stores text + deterministic suggestion only; `capture inbox/list/show`, `accept`,
  `route DEST` with overrides, `drop`, `delete`, `expenses`. Routing creates real items:
  todo -> commitments, reminder -> jobs reminder, note -> explicit memory, event -> local
  ICS calendar, expense -> local expense record; failures leave capture in inbox.
- Prefix parser (`todo:`, `remind:`/`reminder:`, `note:`, `event:`, `expense:`) resolves
  TODO deadlines (commitments parser), reminder relative/clock/ISO times, event date/time
  ranges (+1h default/tz), expense amount/currency/date (default NPR); simple unprefixed
  heuristics for remind/todo/currency-amount/default note.
- Quick-capture hotkey: `sakura hotkey --capture` / `sakura capture hotkey` PyQt6+kdialog
  input saves `source=hotkey`; `--instructions` prints desktop shortcut command. Fake
  kdialog-run test covers input/cancel/messagebox.
- Read-only verified shelf capability `captures.inbox {limit?}` with instant `what is in
  my capture inbox`, `show my capture inbox`, `what did I capture`, `capture inbox`,
  `check my capture inbox`; gateway read-only `capture [inbox|show ID]`.
- `data export` bumped to `sakura.data-export/v7` adding `captures`/`expenses` (v1–v6
  accepted); `data delete --scope captures|expenses|all`; live verify validates rows and
  reports counts.
- `tests/test_captures.py` adds 6 tests; live throwaway-home smoke passed five quick
  captures, instant inbox, accept/route into real commitment/reminder job/memory note/ICS
  event/expense record, empty inbox after triage, hotkey instructions, and v7
  export/verify/delete/restore with captures=5 expenses=1.

### `R31` PA self-health and silent-failure detector — **IMPLEMENTED** (26 December 2026)

Eighth foundational slice from the owner's personal-assistant list (`14.9 PA self-health`,
`14.13 Silent-failure detector`). Details: [SPEC-selfhealth.md](SPEC-selfhealth.md).

- `JobManager.worker()` records a `jobs.worker.last_seen` heartbeat in `session_state`
  (once and daemon modes).
- Read-only `collect_pa_health` reports one green/red verdict over seven checks:
  `jobs_timer` (unit files + `systemctl --user show` active/enabled), `jobs_worker`
  (heartbeat freshness <=180s), `model_server` and `embedding_server` (probe primary/
  embeddings roles via model registry), `jobs_overdue` (unprocessed due/stuck-running
  jobs beyond grace), `jobs_failed` (failed/verification_failed/approval_invalid in
  lookback), `reminders_delivered` (due reminder evidence: reminder job log matches
  message + passed verification + expected notification; silent codes reminder_overdue/
  reminder_failed/reminder_not_delivered/reminder_not_notified/reminder_stuck).
- CLI `sakura self-health [--grace-seconds N] [--lookback-days N] [--json]` through
  verified capability `pa.health` (exit 0 green/1 red); gateway read-only `self-health`;
  instant examples `is my assistant healthy`, `check assistant health`, `is my pa alive`,
  `what failed in my scheduled jobs`, `is my jobs timer running`.
- `tests/test_selfhealth.py` adds 3 tests with fake loopback model endpoint and injected
  systemctl/throwaway units; live throwaway smoke with fake model server/systemctl showed
  green 7/7, red 5/2 on overdue reminder with silent failure, green after worker
  delivery (1/1 delivered), and red 6/1 on failing command job; owner real systemd
  units untouched.

### `R32` Nepal layer: Bikram Sambat dates and festival/holiday calendar with lead-up reminders — **IMPLEMENTED** (26 December 2026)

Ninth foundational slice from the owner's personal-assistant list (`15.1 Bikram Sambat date
conversion/formatting`, `15.2 Nepal festival/holiday calendar with lead-up reminders`).
Details: [SPEC-nepal.md](SPEC-nepal.md).

- `src/sakura/nepal.py` adds an anchored BS 2000–2090 month-length table (published official
  calendar through BS 2083; BS 2084+ marked provisional), `ad_to_bs`/`bs_to_ad`/`parse_ad`/
  `parse_bs`, English + Devanagari formatting/months/weekdays/digits, and `date_payload`.
- Curated local festival/holiday calendar: 35 confirmed BS 2083 entries from the Ministry
  of Home Affairs public holiday list and 27 expected BS 2084 entries from AajaPatro
  (provisional except fixed New Year) with kind/scope/group/aliases/lead days/alert_on/
  days_until/in_lead_window/is_today. Query exact names/aliases (`dashain`, `tihar`,
  `holi`, `losar`), window, kind and today-only; coverage/source metadata included.
- Read-only local-only shelf capabilities `nepal.date {date?, bs_date?}` and
  `nepal.calendar {within_days?, query?, today_only?}` with independent verification
  and instant answers (`what is today's nepali date`, `when is dashain`,
  `what festivals are coming up`, `is today a holiday in nepal`, etc.).
- CLI `sakura nepal date|calendar|remind` (date JSON/human en+ne; calendar through verified
  capability; remind schedules a normal local jobs reminder at `festival_date -
  days_before` local time with provisional marker, refusing past times). Gateway read-only
  `nepal [date|calendar|festival|today]`. No migration/export schema change (v7, 15).
- `tests/test_nepal.py` adds 8 tests (anchored table integrity + every-day round-trip over
  91 years, formatting, dataset/known dates, queries/lead windows, reminder planning,
  instant/capability verification, gateway, CLI). Live throwaway-home smoke with
  `TZ=Asia/Kathmandu` verified AD/BS conversions, provisional BS 2084 marker, verified
  calendar (30-day list), instant answers, and a scheduled Dashain lead-up reminder job
  stored in jobs; temp home cleaned.

### `R33` Explicit local folder watchers and metadata-only file inbox — **IMPLEMENTED** (26 December 2026)

Tenth foundational PA slice: explicit owner-declared folder watchers with metadata-only
baseline/new/changed/missing scans, a local event inbox, and a verified read-only
capability. Details: [SPEC-watchers.md](SPEC-watchers.md).

- SQLite migration 16 adds `watched_folders`, `watched_files` snapshot and
  `watcher_events` (`new`/`changed`/`missing`; states `new`/`acknowledged`/`dismissed`).
  `WatcherStore` (`src/sakura/watchers.py`) handles add/list/show/edit/pause/resume/
  delete/scan/ack/dismiss/export with strict validation: existing absolute directories
  only, sensitive paths/home/root/system folders refused, 1–20 glob patterns, <=5000
  files and depth <=8, hidden/symlink/heavy/system entries skipped, metadata only (never
  opens or stores file contents), secure delete + vacuum.
- `sakura watchers add|list|show|edit|pause|resume|delete|scan|inbox|ack|dismiss`
  (`src/sakura/watchers_cli.py`). First scan is a baseline with no events; later scans
  report new/changed/missing events, dedupe pending events, skip paused watchers in
  scan-all and report per-folder errors. `watchers inbox` runs through the verified
  capability executor.
- Read-only local-only shelf capability `watchers.inbox {folder?, limit?, folders_only?}`
  with independent re-read verification and instant examples (`what new files are in my
  watched folders`, `what files changed in my watched folders`, `check my watched
  folders`, `what are my watched folders`, etc.). Gateway read-only `watchers [list|
  inbox [FOLDER]|show NAME]` registered in the command table/help.
- Data export bumped to `sakura.data-export/v8` adding `watched_folders`,
  `watched_files`, `watcher_events` (v1–v7 still accepted); duplicate folder names and
  orphan folder references refused; merge/replace atomic; `data delete --scope
  watchers|all`; live verify validates rows and reports counts; existing v7 assertions
  updated to v8 and migration set to 1..16.
- `tests/test_watchers.py` adds 5 tests (validation/baseline/new/changed/missing/ack/
  dismiss/secure delete; patterns/recursion/edit/pause/limits/errors; instant/capability/gateway;
  CLI flow/errors; v8 bundle round-trip/delete/restore/replace/invalid/v7 legacy). Live
  throwaway-home smoke verified baseline 2 files (symlink skipped), new/changed/missing
  events and secret content absent, instant answers, ack/dismiss, edit/pause/resume,
  error paths, v8 export/verify/delete/restore with restored inbox.

### `R34` Goals, progress updates and deterministic weekly review — **IMPLEMENTED** (26 December 2026)

Eleventh foundational PA slice: explicit local goals with progress-update history and a
read-only weekly review aggregating the assistant's local stores. Details:
[SPEC-goals.md](SPEC-goals.md).

- SQLite migration 17 adds `goals` (`title`, `area`, `horizon`, optional `target_date`,
  `progress` 0–100, `notes`, status `active/paused/done/dropped`, inline `updates`
  history with progress/note/timestamp, timestamps and `done_at`). `GoalStore`
  (`src/sakura/goals.py`) validates areas/horizons with aliases, rejects bad dates/
  progress/control chars, derives `target_state`/overdue/stale/`needs_attention`, supports
  add/get/list filters/edit/update/history/done/pause/resume/drop/reopen/delete with
  secure vacuum.
- CLI `sakura goals add|list|show|edit|update|done|pause|resume|drop|reopen|delete` and
  `sakura review weekly [--on DATE] [--json]` (`src/sakura/goals_cli.py`); gateway
  read-only `goals [list|show ID|due]` and `review [weekly]` registered in command
  table/help.
- Read-only local-only shelf capabilities `goals.list {status?, area?, horizon?,
  within_days?}` and `review.weekly {on?}`, each verified by re-running for the recorded
  `as_of` and comparing the payload; instant examples include `what are my goals`,
  `what goals are due this week`, `what are my paused goals`, `what goals did I finish`,
  `weekly review`, `how did my week go`, `what should I focus on this week`.
- `build_weekly_review` aggregates goals (counts/active/overdue/due soon/done and updated
  this week), commitments (open/overdue/due in 7 days/done this week), waiting (open/
  overdue/items), renewals radar, capture inbox, watched-folder pending events and local
  calendar events in the next 7 days; deterministic ordered `focus` (cap 8 with
  `focus_total`) and `highlights`; `review_lines` renders verdict-first text. Window is
  trailing 7 days (`as_of - 6 days` to `as_of`) plus next 7 days (`as_of + 7`).
- Data export bumped to `sakura.data-export/v9` adding `goals` (v1–v8 accepted);
  validation rejects malformed goals/updates; merge/replace atomic; `data delete --scope
  goals|all`; live verify validates goals and reports count; existing schema-version test
  assertions updated to v9 and migration set 1..17.
- `tests/test_goals.py` adds 5 tests (goal CRUD/history/validation/secure delete; weekly
  review all stores/focus/empty; instant/verified capabilities; CLI/gateway; v9 bundle
  roundtrip/delete/restore/invalid/v8 legacy). Live throwaway-home smoke verified goals/
  update/done/list, populated commitments/waiting/renewal/captures/watcher/calendar,
  verified weekly review (goals 3 active/1 done/1 overdue/1 due soon, focus 8, highlights,
  human report), instant goals/due/review answers, error paths, and v9 export/verify/
  delete/restore with update history preserved.

### `R35` Read-only action ledger and trust-level view — **IMPLEMENTED** (26 December 2026)

Twelfth foundational PA slice: a read-only action ledger over existing audit/approval/undo/
jobs records and a trust-level view of registered capabilities. No new tables, migrations
or data-export changes (stays migration 17 / bundle v9). Details:
[SPEC-ledger.md](SPEC-ledger.md).

- `src/sakura/ledger.py`: `resolve_ledger_window` (`on` single local date, `days` 1–365
  default 7, or `since`/`until`) and `build_action_ledger` aggregating `execution_records`
  actions (filters capability/actor/status/limit, counts, verification/approval/undo link,
  redacted errors, no raw args/output), approvals (raw read-only counts, pending list,
  requests in window, preview effect), undo counts + active entries, and job state counts +
  active/recent-failed jobs (labels only). `build_trust_payload` derives observe/confirm/
  owner-only levels from `read`/`modify`/privileged/destructive/irreversible/external/
  always-approval/alone metadata, adds per-capability audit/approval/undo/job history,
  groups/counts and guardrails (exact-argument digest, single-use approvals, TTL, audit
  hash chain, config modes).
- Read-only local-only shelf capabilities `ledger.actions {on?, days?, since?, until?,
  capability?, actor?, status?, limit?, approvals_only?}` and `trust.levels {}`, each
  re-run verified and read-only preview. Instant examples: `what did sakura do today`,
  `action ledger`, `what is waiting for my approval`, `pending approvals`,
  `what are sakura's trust levels`, `what can sakura do without asking`,
  `what needs my approval`.
- CLI `sakura ledger [...] [--approvals] [--json]` and `sakura trust [--json]`
  (`src/sakura/ledger_cli.py`) through the executor with provenance/verification; gateway
  read-only `ledger [today|week|approvals]` and `trust` registered in command table/help.
- `tests/test_ledger.py` adds 3 tests (ledger window/filters/approvals/undo/jobs/redaction/
  verified capability; trust levels/history/guardrails/verified capability; instant/CLI/
  gateway). Live throwaway-home smoke verified audited read + calendar add (mutating
  undoable) + active/failed jobs + pending approval, verified ledger (today window,
  approvals pending 1, undo active 1, jobs active 1 failed 1), trust view (82 capabilities
  = 64 observe + 9 confirm + 9 owner_only, calendar.add_event confirm, system.status
  observe, shell.run/memory.save owner-only, audit chain ok, modes off), instant ledger/
  approval/trust answers, read-only preservation of pending approvals, and error paths.

### `R36` Explicit local wellbeing check-ins and trend summaries — **IMPLEMENTED** (26 December 2026)

Thirteenth foundational PA slice: self-reported daily wellbeing check-ins, deterministic
trend summaries and a verified read-only capability. Details:
[SPEC-wellbeing.md](SPEC-wellbeing.md).

- SQLite migration 18 adds `wellbeing_checkins` (one row per local date: required mood
  1–5, optional energy/stress 1–5, finite sleep_hours 0–24, private note <=2000,
  timestamps). `WellbeingStore` (`src/sakura/wellbeing.py`) validates dates/scales/sleep/
  notes, refuses duplicate dates with an edit hint, resolves date or id, lists newest first
  with from/to/days/limit filters, edits and clears optional values, deletes securely with
  vacuum, and exports rows.
- `build_wellbeing_trends(store, end_date, days=14)` computes current vs previous equal-
  length window averages (mood/energy/sleep_hours/stress), deltas, count/missing/coverage,
  current consecutive-day streak, latest summary and ascending entry summaries with notes
  excluded. `trend_lines` renders a friendly summary with up/down/same deltas and empty
  guidance. Read-only local-only shelf capability `wellbeing.trends {days?, on?}` verified
  by re-running with recorded `to_date`/`days`; instant examples `wellbeing trends`,
  `how have I been feeling`, `how is my mood`, `how have I been sleeping`,
  `how am I doing this week`, etc.
- CLI `sakura wellbeing add|list|show|edit|delete|trend` (`src/sakura/wellbeing_cli.py`)
  with JSON/human output and clear validation errors; gateway read-only `wellbeing
  [list|show DATE|trend [DAYS]]` registered in command table/help.
- Data export bumped to `sakura.data-export/v10` adding `wellbeing` (v1–v9 accepted);
  duplicate dates/invalid rows rejected atomically; merge by date/replace; `data delete
  --scope wellbeing|all`; live verify validates rows and reports count; existing schema
  version assertions updated to v10 and migration set 1..18.
- `tests/test_wellbeing.py` adds 4 tests (CRUD/validation/filters/secure delete; trends/
  deltas/streak/empty/errors; instant/verified capability; CLI/gateway/v10 bundle with v9
  legacy). Live throwaway-home smoke verified 6 check-ins, duplicate/invalid errors, list/
  show/edit, verified 7-day trend (5 check-ins, 2 missing, coverage 71.4, streak 3,
  averages 3.8/3.2/7.3/2.8, previous 2.0/2.0/6.0/5.0, deltas +1.8/+1.2/+1.3/-2.2, note
  excluded), empty window, instant sleep/week/trend answers, v10 export/verify/live/
  delete/restore with note preserved.

### `R37` Age-encrypted data exports and read-only privacy boundaries — **IMPLEMENTED** (26 December 2026)

Fourteenth foundational PA/privacy slice: explicit age-encrypted data exports at rest and
a read-only privacy/encryption boundary view with a verified capability. No schema or
bundle change (stays migration 18 / `sakura.data-export/v10`). Details:
[SPEC-privacy-boundaries.md](SPEC-privacy-boundaries.md).

- `src/sakura/encryption.py`: age recipient validation (`age1...`), `encrypt_text` pipes
  bundle plaintext to `age -r` stdin and atomically writes owner-only `0600` ciphertext
  (plaintext never written to disk; missing `age`/invalid recipient/empty output fail
  closed), `decrypt_text` requires an explicit identity file and bounds time/output,
  `is_age_file` header detection; error details redacted. `DataManager.export_to(...,
  recipients=[...])` reuses the v10 bundle; `restore_from`/`verify_file` accept
  `identity`, detect age files, refuse missing/wrong identity with
  `backup_encrypted`/`backup_decrypt`, and otherwise run the same atomic validation/
  merge/replace/verify checks as plaintext (reporting `encrypted`).
- CLI `data export --out F --encrypt --recipient age1...` (repeatable; requires `--out`,
  `--recipient` requires `--encrypt`), `data verify F --identity PATH`,
  `data restore F --identity PATH [--apply|--dry-run] [--replace --confirm-replace]`;
  human/JSON output marks encrypted bundles and error paths create no partial files.
  Plain exports/restores are unchanged.
- Read-only local-only shelf capability `privacy.status {}` and
  `src/sakura/privacy_status.py`: reports storage modes/owner-only/secure_delete,
  memory/sensitive/conversation counts and retention, age/store presence and encrypted
  item count (no names or decryption), egress modes + provider ids/local-vs-cloud +
  model-local-only capability count (no URLs or API key names), guardrail fields
  (exact/single-use/TTL/audit chain/shell.run/sensitive paths/encrypted-export
  availability) and seven plain-language boundary statements. Verification re-collects
  the payload and fails if it changed. Instant examples `privacy status`,
  `privacy boundaries`, `what are my privacy boundaries`, `what can leave my computer`,
  `is my data private`, `show privacy settings`; CLI `sakura privacy [--json]` with
  provenance/verification; gateway read-only `privacy`.
- `tests/test_privacy_boundaries.py` adds 3 tests (age helper roundtrip/validation/modes/
  errors; encrypted export verify/restore API+CLI with wrong/missing identity and plain
  compatibility; privacy status payload/loose-mode visibility without auto-repair/six
  instant questions/CLI/gateway/cloud-egress boundary). Live throwaway-home smoke
  verified privacy status + human view + three instant questions, encrypted v10 export
  (`0600`, age header, plaintext markers absent), verify without/wrong/right identity,
  restore preview/apply restoring sensitive memory and wellbeing note after secure
  delete, plain export unchanged, and five error paths with no partial files.

### `R38` Explicit local voice/phone transcripts and deterministic action suggestions — **IMPLEMENTED** (26 December 2026)

Fifteenth foundational PA slice: explicit local voice/phone memo transcripts, caption
cleaning, deterministic action suggestions, explicit one-by-one acceptance into real
local destinations, verified read-only capabilities, and data bundle v11. No audio is
recorded, transcribed or stored. Details: [SPEC-voice.md](SPEC-voice.md).

- SQLite migration 19 adds `voice_memos` (title, lowercase source label, recorded_at UTC,
  optional language/duration_s/origin, transcript <=120000 chars, timestamps).
  `VoiceStore` (`src/sakura/voice.py`) validates all fields, derives omitted titles from
  the first line, lists newest-first with source/limit filters, edits/clears optional
  values, deletes securely with vacuum and exports rows.
- Explicit transcript input: CLI inline text, `voice import FILE` (UTF-8 `.txt`/`.md`/
  `.srt`/`.vtt` or `-` for stdin). Plain text is normalized; SRT/VTT captions strip
  `WEBVTT`/`NOTE` blocks, cue numbers, timing lines, tags and entities, skip consecutive
  duplicate/rolling lines, join normal cues into paragraphs and keep explicit capture-
  prefixed cues on their own lines. Sensitive paths (`~/.ssh`, `.age`/`.pass`), binary/
  audio/oversized (>2 MB) and invalid UTF-8 files are refused; `origin` records the file
  basename or `stdin`.
- `extract_voice_suggestions` is pure/deterministic: explicit `todo:`/`remind:`/
  `reminder:`/`note:`/`event:`/`expense:` lines reuse `parse_capture`; other lines reuse
  `extract_commitments` (sent/incoming obligations + deadlines); malformed explicit lines
  skipped, exact duplicates dropped, stable 1-based indices. `voice accept MEMO ID INDEX`
  explicitly creates either one commitment (`source=voice:ID`) or a capture
  (`source=voice:ID`) immediately routed to todo/reminder/note/event/expense (left in
  inbox if routing fails); repeated accepts create another item; deleting a memo keeps
  created items.
- Read-only local-only shelf capabilities `voice.memos {days?, on?, source?, limit?}` and
  `voice.actions {days?, on?, source?, limit?}` (default 7 local days ending `on`/today,
  limit 20) re-run verified against the recorded window/limit; memos summaries include
  preview and suggestion count, actions include memo metadata + suggestions. Instant
  examples `what are my voice memos`, `show my voice memos`, `show my phone notes`,
  `what actions are in my voice memos`, `action items from my voice notes`,
  `what did I say I need to do`, etc.; CLI `sakura voice add|import|list|show|edit|
  extract|accept|delete|recent|actions`; gateway read-only `voice [list [DAYS]|show ID|
  actions [DAYS]]`.
- Data export bumped to `sakura.data-export/v11` with `voice_memos` (v1–v10 accepted;
  invalid/duplicate source+recorded_at+transcript rows refused atomically); merge skips
  by that key, replace atomic; `data delete --scope voice|all`; live verify validates rows
  (`voice_invalid`) and reports `voice_memos`; existing schema version assertions updated
  to v11 and migration set 1..19.
- `tests/test_voice.py` adds 4 tests (store/add/import/captions/edit/validation/secure
  delete; deterministic suggestions/no side effects; verified capabilities + instant
  answers; CLI/gateway/accept flow/v11 bundle + legacy v10). Live throwaway-home smoke
  verified inline/SRT/VTT/stdin memos and caption cleanup, list/show/extract/edit,
  verified `recent` (3 memos, window 2026-12-20..26, phone filter 1) and `actions` (9
  suggestions in 3 memos, limit 2 returned 2), 4 instant answers, explicit accepts into
  2 commitments/reminder job/note memory/expense/calendar event, 10 error paths, v11
  export voice_memos=4 verified FILE/live, delete scope voice 4, restore 4 with
  transcript preserved.

### `R39` Optional local audio transcription through the loopback speech role — **IMPLEMENTED** (26 December 2026)

Sixteenth PA slice: optional `sakura voice transcribe AUDIO` turns an explicit local
audio file into an ordinary voice memo transcript using the configured local loopback
speech role's OpenAI-compatible `/audio/transcriptions` endpoint. Audio is kept only in
memory for the request and never stored/copied; cloud and non-loopback speech providers
are refused. No schema or bundle change (stays migration 19 / data bundle v11). Details:
[SPEC-voice-audio.md](SPEC-voice-audio.md).

- New `src/sakura/speech.py`: `speech_target(config)` resolves `[models.roles] speech`
  -> catalog entry -> provider and refuses missing/empty/unknown roles or providers with
  non-local locality or non-loopback base URL (defense in depth; no explicit cloud
  provider override). `read_audio_file` validates explicit paths (sensitive paths,
  missing/directory/empty/>25 MB/unsupported extensions refused; wav/mp3/m4a/ogg/opus/
  flac/webm/aac/wma/amr/3gp MIME mapping) and returns bytes in memory.
  `transcribe_audio` posts multipart/form-data (`model`, `response_format=json`, optional
  `language`, sanitized filename/MIME/raw bytes, random boundary) to
  `<base_url>/audio/transcriptions` via `open_url` loopback transport (proxy ignored, no
  redirects), timeout from provider, optional Bearer header from `api_key_env`, response
  capped at 4 MiB, strict non-empty string `text` validation; HTTP/unreachable/invalid
  JSON/empty-text errors fail closed with redacted details.
- CLI `sakura voice transcribe AUDIO [--title T] [--source S] [--recorded-at WHEN]
  [--language L] [--duration SECONDS] [--origin O] [--json]`; `--language` is sent as a
  hint and stored in memo metadata, origin defaults to the audio basename, transcript is
  cleaned/stored through ordinary `VoiceStore.add` with normal deterministic suggestions.
  Human output `Transcribed voice memo #ID: ... (source, N chars, M suggestions, from
  FILE)`; errors exit 1 and save no memo. Voice capabilities/instant/CLI/gateway/bundle
  v11 unchanged after storage; `sakura models status` already reports speech role
  reachability. No auto-start, download, install, retry to another provider or microphone
  capture.
- `tests/test_speech.py` adds 3 tests (target resolution/refusals + audio validation;
  multipart/headers/API-key + HTTP 500/invalid JSON/missing/empty text/unreachable errors;
  CLI transcribe JSON/human, suggestions, no audio markers in SQLite, verified recent/
  actions, v11 export/verify, error paths leaving memo count unchanged, cloud config
  refused before any request). Live throwaway-home smoke with a controlled loopback
  HTTP speech server verified wav/mp3 transcription, multipart fields/bytes, audio absent
  from SQLite, verified recent 2 / actions 3, instant answer, explicit accepts creating a
  commitment and reminder job, 5 file/cloud refusal paths + 3 server-error paths, v11
  export voice_memos=2 verified FILE/live, delete 2, restore 2 with transcript intact.

### `R40` Read-only deterministic daily brief — **IMPLEMENTED** (26 December 2026)

Seventeenth PA slice: a strictly read-only deterministic daily brief aggregating local
calendar, active reminders, open commitments, active goals, waiting replies, renewal
radar, unread mail triage, capture inbox, watched-folder events, wellbeing trends and
pending approvals for today and a short upcoming window. No schema or bundle change
(stays migration 19 / data bundle v11). Details: [SPEC-brief.md](SPEC-brief.md).

- New `src/sakura/brief.py`: `build_daily_brief(stores/app, today, days=3)` validates
  days 1–14 and local date window `today..today+days-1`; sections: calendar events
  overlapping window sorted with `today_count`/`is_today`; active reminders (queued/
  scheduled/running/approval_required/paused, kind reminder) classified by local due date
  overdue/today/upcoming; commitments open overdue/due today/upcoming; goals active
  overdue/due today/due_next; waiting open/overdue/items; renewals radar due/expired;
  mail unread triage counts + needs-you top items/total (no body/excerpt); captures inbox
  count + summaries; watchers folder count/pending/new events; wellbeing 7-day trend
  (`checked_in_today`, streak, count, averages, latest scores only — no notes); approvals
  raw read-only pending rows by stored status (no expiry cleanup/mutation). Lists cap at
  10 with totals; `focus` orders actionable lines (approvals, overdue goals/commitments/
  waiting/renewals/reminders, today's events, due today/next goals/commitments/reminders,
  mail/captures/watchers counts) capped at 12 with `focus_total`.
- Capability `brief.daily {on?, days?}`: read-only local-only shelf capability, preview
  `mutates: false`, verification re-runs with recorded `as_of`/`window.days` and fails if
  inputs changed. Human `brief_lines` starts with `Daily brief — Sat 26 Dec 2026
  (window FROM..TO, N day(s))`, then `Focus:` and bounded per-section detail lines.
- CLI `sakura brief [--on YYYY-MM-DD] [--days N] [--json]` (`src/sakura/brief_cli.py`)
  through the executor with provenance/verification; gateway read-only `brief` (default
  3 days), `brief today` (1), `brief week` (7), `brief DAYS` (1–14) in command table/help;
  instant examples `daily brief`, `morning brief`, `show my daily brief`,
  `what should I do today`, `what is on today`, `brief me`, `start my day`,
  `what is on my plate today`.
- `tests/test_brief.py` adds 3 tests (full seeded aggregation/focus/human lines/
  read-only approval+note privacy/validation; empty brief + verified capability/preview/
  verify-fails-on-change/invalid args; all instant examples + CLI JSON/human/errors +
  gateway forms/usage). Live throwaway-home smoke with `TZ=Asia/Kathmandu` seeded via CLI
  (calendar, commitments, goals, waiting, renewals, 4 mail categories, captures, watcher
  new file, wellbeing, reminders, pending approval): verified `brief --on 2026-12-26
  --days 3` showed window, approvals 1, calendar 2 (1 today), reminders 4 active (1/1/1),
  commitments 3 (1/1/1), goals 3 (1/1/1), waiting 1 (1 overdue), renewals 2, mail 4
  unread (1/1/1/1), captures 2, watchers 1/1, wellbeing checked-in/streak 3/latest scores,
  focus_total 17 shown 12, no private wellbeing note; human sections + verification
  passed; days=1 window; 4 instant answers; pending approval stayed pending and data
  verify ok; 3 error paths exit 1; temp home cleaned.

### `R41` Explicit local microphone voice-memo recording — **IMPLEMENTED** (26 December 2026)

Eighteenth PA slice: confirmed, bounded local microphone recording to a temporary private
WAV, optional atomic owner-only `0600` save and/or loopback speech transcription stored as
an ordinary voice memo. No model capability, no schema/bundle change (stays migration 19 /
data bundle v11). Details: [SPEC-voice-record.md](SPEC-voice-record.md).

- New `src/sakura/recorder.py`: detection order `pw-record`/`parecord`/`arecord`; fixed
  16 kHz mono WAV argv with no shell; bounded duration 1–300 s; terminate after wait then
  3 s grace then kill; stderr captured to temp file; missing/empty output or early
  non-zero exit errors with detail; returns deterministic `{recorder, seconds, bytes,
  path}`. No microphone audio is stored in SQLite or logs.
- CLI `sakura voice record --seconds N (1-300) [--out FILE.wav] [--transcribe] [--yes]
  [--title T] [--source S] [--recorded-at WHEN] [--language L] [--duration S]
  [--origin O] [--json]`: requires `--out` or `--transcribe`; refuses missing recorder,
  sensitive/non-WAV/existing `--out`, bad seconds before recording. Without `--yes`
  prints a preview to stderr and asks `Record from microphone? [y/N]` on stdin; anything
  else cancels with exit 1 and starts no recorder. Recording uses a fresh `0700`
  `sakura-voice-*` temp directory always removed in `finally`. `--out` copies atomically
  to `0600` with new parents `0700`; `--transcribe` reuses the loopback speech role and
  stores transcript via `VoiceStore.add` with `origin=microphone`, duration defaulting to
  seconds, normal suggestions; transcription failure keeps explicit `--out`, deletes
  temp-only audio and stores no memo.
- `tests/test_recorder.py` adds 3 tests (recorder detection/argv/timeout/errors; CLI
  confirmation/cancel/out/human+JSON/validation; record+transcribe via controlled loopback
  speech server, temp cleanup, saved audio, HTTP 500 behavior). Live throwaway-home smoke
  with controlled fake `pw-record`/`parecord`/`arecord` and loopback speech server (no
  owner microphone recorded) verified cancellation preview/no recorder start, confirmed
  nested `--out` 0600/0700 + argv, record+transcribe memo #1 and temp cleanup + multipart
  bytes + marker absent from SQLite, record+save+transcribe memo #2 + `audio_saved_to`,
  HTTP 500 keeps saved WAV/no memo, verified recent/actions, instant answer, accept
  commitment, v11 export/verify, and 8 refusal error paths; temp cleaned.

### `R42` Read-only deterministic spending summary — **IMPLEMENTED** (26 December 2026)

Nineteenth PA slice: a strictly read-only spending summary over the existing local
`expenses` table, grouped by currency with previous-period comparison, today's total,
largest expense and recent entries. No schema or bundle change (stays migration 19 /
data bundle v11); no model/network/write. Details: [SPEC-spending.md](SPEC-spending.md).

- New `src/sakura/spending.py`: `build_spending_summary(stores, end_date, days=30,
  currency=None)` validates days 1–366 and local-date window ending `end_date`, compares
  the immediately preceding equal-length window, and optionally filters a normalized
  3-letter currency. Uses Decimal on stored amount strings (`ROUND_HALF_UP` to 2 decimals;
  `0.10+0.20=0.30` exact) and groups by currency without conversion or summing mixed
  currencies. Per currency: total, count, average (null if count 0), today total/count,
  previous total/count, signed delta, `up`/`down`/`same` direction and largest expense;
  previous-only currencies still appear with 0 current and down delta. Returns recent up
  to 10 entries newest-first and reads all rows via `captures.export_expenses()` without
  mutation.
- Read-only local-only shelf capability `spending.summary {days?, on?, currency?}`
  (preview `mutates: false`, re-run verified with recorded `as_of`/`days`/`currency` and
  fails on changed inputs). Human `spending_lines`: `Spending — last N day(s) ending DATE`
  (+ currency filter), per-currency totals/today/previous/up/down/same lines, largest
  line, `Recent:` lines; empty guidance with capture example.
- CLI `sakura spending [--days N] [--on YYYY-MM-DD] [--currency CODE] [--json]`
  (`src/sakura/spending_cli.py`) through executor with provenance/verification; gateway
  read-only `spending` (30d), `spending today` (1), `spending week` (7), `spending month`
  (30), `spending DAYS` (1–366) in COMMANDS/help; instant examples `spending summary`,
  `show my spending summary`, `how much did I spend`, `how much did I spend today`
  (1d), `how much did I spend this week` (7d), `how much did I spend in the last 30 days` (30d),
  `what did I spend on recently`, `my expenses summary`, `spending trend`.
- `tests/test_spending.py` adds 3 tests (multi-currency/current+previous/outside windows/
  decimal precision/filters/human lines/validation/no mutation; empty summary + verified
  capability/preview/verify-fails-on-change/invalid args; all instant examples + CLI
  JSON/human/errors + gateway forms/usage). Live throwaway-home smoke with
  `TZ=Asia/Kathmandu` seeded 11 expenses via capture add+accept (current 3 NPR + 3 USD,
  previous 1 NPR + 1 USD + 1 EUR, outside old/future excluded): verified `spending --on
  2026-12-26 --days 7` showed window 2026-12-20..26/previous 12-13..19, count 6,
  NPR 1250.00 (3, avg 416.67, today 450.00, prev 800.00, up 450.00, largest hotel 500),
  USD 20.30 (3, avg 6.77, prev 5.00, up 15.30, largest 20.00), EUR 0.00 (0, prev 10.00,
  down 10.00), recent 6 newest first; human lines + verification passed; filters NPR 3/
  today 1/EUR down/JPY empty; 4 instant questions; data verify ok; 4 bad-arg paths exit 1;
  temp cleaned.

### Pending candidate requirements (from research brainstorm)

Prioritized only after R5.1 finishes and we choose interactively:

| ID | Track | Idea | Status |
| --- | --- | --- | --- |
| `R1` | Trust/privacy | Model package digest/size/license verification fail-closed; digest in audit/health | **Implemented** |
| `R2` | Trust/privacy | 0600 file permissions for DB/config/exports; redacted local diagnostics bundle | **Implemented** |
| `R3` | Trust/privacy | Zero-egress automated test (no non-loopback network for local ops) | **Implemented** |
| `R4` | Trust/privacy | Session capability ceiling/allowlist + per-task call budgets/rate limits | **Implemented** |
| `R6` | Inference/UX | Streaming provider output + cancellation/deadline; visible TTFT | **Implemented** |
| `R7` | Inference | `sakura models service` user systemd unit management for llama.cpp | **Implemented** |
| `R8` | Shell/UX | Atuin + ble.sh optional integration without overriding history/keybindings | **Implemented** |
| `R9` | Shell/UX | Gateway approval/preview cards, paging, provenance labels | **Implemented** |
| `R10` | Shell/UX | Versioned manifest command/gateway namespace bridge (typed, no auto-exec) | **Implemented** |
| `R11` | Memory | Provenance/sensitivity/expiry/retention, conversations retention, data export/restore/delete, 0600/backup verification | **Implemented** |
| `R12` | Tasks | Durable multi-step task state machine with checkpoints/resume/cancel | **Implemented** |
| `R13` | Documents | Explicit opt-in local document index (FTS5 + optional local embeddings), citations, delete/rebuild | **Implemented** |
| `R14` | Jobs | Retry/backoff, pause/resume, timezones, scheduled approval expiry semantics, local notifications | **Implemented** ([SPEC-step7.md](SPEC-step7.md)) |
| `R15` | Evaluation | `sakura eval`/CI suite for offline, injection, approval bypass, path, jobs, manifest, egress, degradation | **Implemented** |
| `R16` | Remote | "ssh to X, then Y, then deploy": declared hosts and commands, one plan, exact approval, checked results | **Implemented** |
| `R17` | Shell/UX | The gateway at a real terminal, conversations and notes | **Implemented** |
| `R18` | Capabilities | A kit, an example folder and a library, so that many capabilities can be added quickly and safely | **Implemented** |
| `R19` | Web | Looking things up through the owner's own search service, with sources, and a note on what was not checked | **Implemented**, off by default |
| `R20` | Browser | A visible, signed-in browser that the owner and the local model share | **Implemented**, off by default, 9 of 12 where 10 were wanted |
| `R21` | Planner | The loop around the model: goes on while it gets further, does not repeat what failed, always ends with an answer | **Implemented**, 12 of 12 held-out tasks where the old loop had 8 |
| `R22` | MCP | Tools from programs that the owner declared and whose tools they have seen, with an approval for each call | **Implemented**, none by default |
| `R24` | Personal assistant | Explicit local contacts store, contact cards/pre-send lookup, reach-out cadence, data bundle v2 integration | **Implemented** ([SPEC-contacts.md](SPEC-contacts.md)) |
| `R25` | Personal assistant | Local draft outbox with exact-body-hash approval, send-check guard, pre-send contact cards, data bundle v3 | **Implemented** ([SPEC-drafts.md](SPEC-drafts.md)) |
| `R26` | Personal assistant | Local ICS calendar, natural-language free-slot availability, event add/edit/delete with preview/exact approval/undo | **Implemented** ([SPEC-calendar.md](SPEC-calendar.md)) |
| `R27` | Personal assistant | Reply-debt tracker with nudge drafts, commitment extraction with explicit accept-only save, instant capabilities, data bundle v4 | **Implemented** ([SPEC-followups.md](SPEC-followups.md)) |
| `R28` | Personal assistant | Renewals/document-expiry radar with explicit metadata, kind lead-time calculations, document pointers (never read), verified capability, data bundle v5 | **Implemented** ([SPEC-renewals.md](SPEC-renewals.md)) |
| `R29` | Personal assistant | Local mail index from explicit `.eml`/manual inputs, threading/search, unread needs-you/waiting/fyi/junk triage queue with reasons, verified capability, data bundle v6 | **Implemented** ([SPEC-mail.md](SPEC-mail.md)) |
| `R30` | Personal assistant | Unified capture inbox + quick-capture CLI/hotkey, deterministic suggestions, triage into todo/reminder/note/event/expense, verified inbox capability, data bundle v7 | **Implemented** ([SPEC-capture.md](SPEC-capture.md)) |
| `R31` | Personal assistant | PA self-health red/green checks (jobs timer/worker heartbeat, model/embedding endpoints, overdue/failed jobs, reminder delivery evidence/silent failures), verified capability + CLI/gateway | **Implemented** ([SPEC-selfhealth.md](SPEC-selfhealth.md)) |
| `R32` | Personal assistant | Nepal layer: Bikram Sambat conversion/formatting (English + Nepali), curated local BS 2083–2084 festival/holiday calendar with lead-up windows, verified capabilities + CLI/gateway + jobs lead-up reminder scheduling | **Implemented** ([SPEC-nepal.md](SPEC-nepal.md)) |
| `R33` | Personal assistant | Explicit local folder watchers: metadata-only baseline/new/changed/missing scans, local event inbox, pause/edit/delete, verified read-only capability + CLI/gateway, data bundle v8 | **Implemented** ([SPEC-watchers.md](SPEC-watchers.md)) |
| `R34` | Personal assistant | Local goals with progress-update history/statuses/targets, verified `goals.list` capability + instant answers, deterministic weekly review across all PA stores (`review.weekly`), CLI/gateway, data bundle v9 | **Implemented** ([SPEC-goals.md](SPEC-goals.md)) |
| `R35` | Personal assistant | Read-only action ledger over audit/approval/undo/jobs with local-date windows/filters + verified `ledger.actions`, trust-level view observe/confirm/owner-only with usage history and guardrails (`trust.levels`), instant/CLI/gateway | **Implemented** ([SPEC-ledger.md](SPEC-ledger.md)) |
| `R36` | Personal assistant | Explicit local daily wellbeing check-ins (mood/energy/sleep/stress/note), deterministic trend summaries with previous-window deltas and streak, verified `wellbeing.trends` capability, instant/CLI/gateway, data bundle v10 | **Implemented** ([SPEC-wellbeing.md](SPEC-wellbeing.md)) |
| `R37` | Personal assistant | Age-encrypted data exports (`data export --encrypt --recipient`; verify/restore `--identity`), read-only privacy/encryption boundary view (`privacy.status`), instant/CLI/gateway, no schema/bundle change | **Implemented** ([SPEC-privacy-boundaries.md](SPEC-privacy-boundaries.md)) |
| `R38` | Personal assistant | Explicit local voice/phone memo transcripts (text/SRT/VTT/stdin import + caption cleanup), deterministic action suggestions, explicit accept into commitments/captures/jobs/memory/calendar/expenses, verified `voice.memos`/`voice.actions` capabilities, instant/CLI/gateway, data bundle v11 / migration 19 | **Implemented** ([SPEC-voice.md](SPEC-voice.md)) |
| `R39` | Personal assistant | Optional local audio transcription (`voice transcribe AUDIO`) through the configured loopback speech role's `/audio/transcriptions`, audio kept in memory only, cloud/non-loopback refused, transcript stored as normal voice memo, no schema/bundle change | **Implemented** ([SPEC-voice-audio.md](SPEC-voice-audio.md)) |
| `R40` | Personal assistant | Read-only deterministic daily brief aggregating calendar, reminders, commitments, goals, waiting, renewals, mail, captures, watchers, wellbeing and pending approvals; verified `brief.daily` capability, instant/CLI/gateway, no schema/bundle change | **Implemented** ([SPEC-brief.md](SPEC-brief.md)) |
| `R41` | Personal assistant | Explicit confirmed local microphone voice-memo recording via fixed-argv pw-record/parecord/arecord, bounded duration, temporary 0700 audio always removed, optional owner-only 0600 WAV `--out` and local loopback speech transcription into ordinary voice memo; no schema/bundle/capability change | **Implemented** ([SPEC-voice-record.md](SPEC-voice-record.md)) |
| `R42` | Personal assistant | Read-only deterministic spending summary over local expenses grouped by currency (Decimal totals/averages, today, previous-period delta, largest, recent entries), verified `spending.summary` capability, instant/CLI/gateway, no schema/bundle change | **Implemented** ([SPEC-spending.md](SPEC-spending.md)) |
| `R44` | Personal assistant | Dated records of everyday life: 27 declared kinds on one engine with next dates, logs and streaks; `records.*` capabilities, `sakura records`, `sakura log`; migration 21, bundle v12 | **Implemented** ([SPEC-records.md](SPEC-records.md)) |
| `R45` | Personal assistant | Tasks by time and place, a plan for the day, too full days, a focus timer with estimates against the clock, and a quiet switch; `todo.*`, `calendar.load`, `focus.spent`; no migration | **Implemented** ([SPEC-focus.md](SPEC-focus.md)) |
| `R46` | Personal assistant | One timeline over every store: search, a page for a person or topic, a day, this day in other years, a month or year in review, a journal and the evening; `history.*`; no migration | **Implemented** ([SPEC-history.md](SPEC-history.md)) |
| `R47` | Personal assistant | Budgets, payments ahead, odd charges (`money.*`), sheets for an emergency, the doctor, the insurance and a trip, and checklist templates; no migration | **Implemented** ([SPEC-money-sheets.md](SPEC-money-sheets.md)) |
| `R48` | Developer | Named repositories at a glance, own commits, release notes, review preparation, handover, finished branches deleted after approval, known fixes, benchmarks and deploys; `repos.*`, `repos.fixes`; no migration | **Implemented** ([SPEC-repos.md](SPEC-repos.md)) |
| `R49` | Personal assistant | Threads in brief, papers and promises from mail, newsletters, resting threads, signatures, bounces, templates, notes to oneself, drafts while away, the next meeting, when to leave, merging contacts; no migration | **Implemented** ([SPEC-post.md](SPEC-post.md)) |
| `R50` | This computer | What changed since yesterday, disk forecast, network diagnosis, updates and restarts, clean-up candidates, key ages, timers and containers, forgotten servers, certificate ends; no migration | **Implemented** ([SPEC-machine.md](SPEC-machine.md)) |
| `R51` | Personal assistant | One small screen, times across time zones, stale things, double notes, papers that end, old files, what is stored, why something was done, glossary, bookmarks; no migration | **Implemented** ([SPEC-upkeep.md](SPEC-upkeep.md)) |
| `R52` | Personal assistant | Feeds that the owner switches on one by one (weather, air, exchange rates, Ubuntu support), and web pages kept as text; no migration | **Implemented** ([SPEC-feeds.md](SPEC-feeds.md)) |
| `R53` | Personal assistant | One trip put together, where you have been, what you missed, a tax year in sums, invoices, a sick day, words for the prompt; no migration | **Implemented** ([SPEC-journeys.md](SPEC-journeys.md)) |
| `R54` | Personal assistant | Rules of the owner on the minute of the jobs worker, with sleep hours, a dry run and a log; `sakura remind`; pauses at the desk, a forgotten timer, hours kept free; no migration | **Implemented** ([SPEC-rules.md](SPEC-rules.md)) |
| `R55` | Personal assistant | Buttons under a reminder, reminders that ask again, offers for what is copied, an icon in the tray, parcels; no migration | **Implemented** ([SPEC-desk.md](SPEC-desk.md)) |
| `R56` | Personal assistant | Papers put where they belong, attachments out of mails, a kit for a claim, details for forms; no migration | **Implemented** ([SPEC-filing.md](SPEC-filing.md)) |
| `R57` | Work cockpit | Why checks on GitHub are red, pull requests by what they wait for, a page for an incident; no migration | **Implemented** ([SPEC-forge.md](SPEC-forge.md)) |
| `R58` | Personal assistant | Alerts on the phone through KDE Connect, sending files, the age and proof of backups, one line after a start; no migration | **Implemented** ([SPEC-devices.md](SPEC-devices.md)) |
| `R59` | Personal assistant | Focus in rounds, what a change does to a day, which reminders help, tax dates and Nepali due dates; no migration | **Implemented** ([SPEC-rounds.md](SPEC-rounds.md)) |
| `R60` | Personal assistant | Repeating events, changes that keep the rest of the calendar file, the days ahead, notes after a meeting, old notes that fit; no migration | **Implemented** ([SPEC-threads.md](SPEC-threads.md)) |
| `R61` | Personal assistant | Text of photos, receipts as expenses, a look at photo and video folders, readings of this computer over time; no migration | **Implemented** ([SPEC-pictures.md](SPEC-pictures.md)) |
| `R62` | Personal assistant | Pages looked at again and again, entries from a CSV file, subscriptions that got dearer; no migration | **Implemented** ([SPEC-onpages.md](SPEC-onpages.md)) |
| `R63` | Personal assistant | Routines from words, rules for mail from VIPs, the end of certificates and domains, reminders before a trip; no migration | **Implemented** ([SPEC-hints.md](SPEC-hints.md)) |
| `R64` | Personal assistant | Tasks that wait for a place or an answer, a release made on this computer; no migration | **Implemented** ([SPEC-comeback.md](SPEC-comeback.md)) |
| `R65` | Personal assistant | Questions to a paper, pages in short, why a command failed, passages of a page, one search window; no migration | **Implemented** ([SPEC-reading.md](SPEC-reading.md)) |
| `R66` | Personal assistant | Muting, a trial of the rules, what was done for a goal, being asked about it, old papers to the trash; no migration | **Implemented** ([SPEC-steady.md](SPEC-steady.md)) |
| `R67` | Personal assistant | Plain questions for the days ahead, backups, tax dates, goals, old lessons and more, `src/sakura/asks.py`; read-only, no migration | **Implemented** ([SPEC-asks.md](SPEC-asks.md)) |
| `R68` | Personal assistant | One list of deadlines, how something was done last time, lakh and crore, mail to oneself; no migration | **Implemented** ([SPEC-dues.md](SPEC-dues.md)) |
| `R69` | Personal assistant | The owner's own limits, sealed notes, the computer with the free GPU, jobs that wait for a network, a trip sheet; no migration | **Implemented** ([SPEC-limits.md](SPEC-limits.md)) |
| `R70` | Personal assistant | Time for a task, a drafted journal page, birthdays, the month in money, a deploy log, tasks while ill; no migration | **Implemented** ([SPEC-closing.md](SPEC-closing.md)) |
| `R71` | Personal assistant | What comes from the phone, shared lists, Nepali input and recognition, security advisories, leaving mailing lists; no migration | **Implemented** ([SPEC-outside.md](SPEC-outside.md)) |
| `R72` | Personal assistant | Tools for what people say in passing: reminders, expenses, lists, moving a date, a contact that changed; every tool meant for the shelf is offered; no migration | **Implemented** ([SPEC-doing.md](SPEC-doing.md)) |
| `R73` | Personal assistant | Change of plans in words: move or cancel an event by its title, forget a note, take back an entry, begin a goal; an answer that invents a run is not accepted; no migration | **Implemented** ([SPEC-doing.md](SPEC-doing.md)) |
| `R74` | Personal assistant | Caches and trash cleared after a yes, releases pushed when asked, weather in towns of Nepal, finished downloads into the libraries, results as short lists and thinking apart from the answer; no migration | **Implemented** ([SPEC-closing.md](SPEC-closing.md), [SPEC-pictures.md](SPEC-pictures.md), [SPEC-feeds.md](SPEC-feeds.md)) |
| `R75` | Personal assistant | Faces in photos on this computer only, weather abroad with a yes for each city, technical logs pruned when the owner sets a time; no migration | **Implemented** ([SPEC-faces.md](SPEC-faces.md), [SPEC-feeds.md](SPEC-feeds.md), [SPEC-closing.md](SPEC-closing.md)) |
| `R76` | Personal assistant | Approvals with one key on a short card, "always" for a conversation where it can be undone, internal attempts and dumps off the screen; no migration | **Implemented** ([USAGE.md](../USAGE.md), [OWNER-DECISIONS.md](OWNER-DECISIONS.md)) |

Smaller ideas (all now built; kept here as a record):

| Idea | Why | Status |
| --- | --- | --- |
| Commands on this computer, declared like the remote ones | `deploy`, `backup` or `make test` here with the same check and approval | **Implemented**: `local.toml`, `local.NAME` capabilities, `sakura local` ([SPEC-step7.md](SPEC-step7.md)) |
| `on_failure` for a declared command | A deploy that fails its check could go back by itself, inside the same approval | **Implemented**: `local.NAME` `on_failure` argv runs inside the same approval ([SPEC-step7.md](SPEC-step7.md)) |
| A plan on a schedule | "deploy at 22:00" needs R14's rules for approvals that wait | **Implemented**: named routines are schedulable as jobs and scheduled approvals last 24 h ([SPEC-step7.md](SPEC-step7.md), [SPEC-decisions.md](SPEC-decisions.md)) |
| Continue a conversation from the shell (`sakura ask --conversation ID`, or the last one) | `? and tomorrow?` starts from nothing today | **Implemented**: `sakura ask --conversation ID|last` ([SPEC-backlog.md](SPEC-backlog.md)) |
| Show the model the results of commands the user ran | "why did that fail?" after `?git status` needs a repeat today | **Implemented**: guarded Bash `PROMPT_COMMAND` hook exports only the last command and exit status ([SPEC-decisions.md](SPEC-decisions.md)) |
| Notes proposed by the model, saved only after `approve` | Less typing, and still nothing is saved without the user | **Implemented**: `memory.save` with exact approval ([SPEC-step4.md](SPEC-step4.md)) |
| Convert any time between zones, not only now | "what is 15:00 Berlin here?" is left to the model's arithmetic | **Implemented**: `time.convert` ([SPEC-backlog.md](SPEC-backlog.md)) |
| A private git remote for `~/sakura` | CI, a second device and backup all wait for it | **Implemented**: private remote `sakura` (`coderkoala/sakura`), `sakura-next` branch |
| Show the question of an MCP server on the approval card | A server that wants to ask "really delete this?" needs a way to ask before such a tool can work | **Implemented** as a separate Sakura question card/dialog (gateway, CLI and hotkey) with schema validation before the tool runs ([SPEC-mcp.md](SPEC-mcp.md), [SPEC-hotkey.md](SPEC-hotkey.md)) |

## Interactive decision log

- Track selection: Inference performance, Shell & interaction UX, Memory/tasks/documents.
- Work style: one requirement at a time.
- Privacy defaults: ask per feature.
- R5.2: expanded suite + safety tasks; repeats as needed; dedicated script + report/raw JSON.
- R5.1: acquire IQ4_XS/IQ3_XXS now; broad grid; profiles + launch-command + docs/tests;
  bring matrix results back before changing default if no profile wins.
- R8: leave `?` history recording to shell/Atuin + document opt-out; full local-only
  shell status diagnostics; live temp ble.sh PTY verification + notify session A of the
  dotfiles Atuin-before-ble.sh load-order finding (no dotfiles edits).
- R11: opt-in retention/no auto-delete; sensitive hidden by default; memory+conversation
  JSON bundle; merge default + explicit replace + secure delete/VACUUM; auto-tighten
  existing/new dirs/files to 0700/0600.
- R6: stream by default + stderr metrics + JSON timing fields; per-call provider timeout
  plus overall `planner.ask_timeout_s` / `--timeout`; Ctrl-C cancels promptly, CLI 130 /
  timeout 124, gateway stays usable, user turn only saved (no partial assistant text).
- R12: static typed capability steps only; explicit retry for crash-interrupted steps;
  stop-on-failure + manual retry; CLI + gateway task commands (no systemd task worker).
- R13: text/code + optional local pdftotext/pandoc extractors; per-root DB grants with
  strict exclusions; owner-only SQLite chunk/FTS snapshot with explicit refresh; optional
  loopback hybrid embeddings with FTS fallback; `docs.search` CLI + local planner only
  (excluded for explicit cloud).
- R9: ASCII cards/no color; interactive TTY paging only (full noninteractive); provenance
  labels in gateway + human CLI, JSON unchanged.
- R17: colour and live status at a real terminal, plain everywhere else (`style = "plain"` brings R9's look back);
  conversations continue for local models only; notes saved only by the user's own command.
- R16: (chosen for the owner, to be confirmed) declared hosts and commands only; one approval per plan; production by
  typing the host's name; a plan a model asked for runs only after approval. R12's "models cannot create or run tasks"
  still holds: the task is made after the approval, by the executor.
- R4: all session actions + inherited task/job ceiling snapshots; per-ask + durable task
  call budgets + session rate limits; all opt-in/unlimited; persistent named SQLite
  sessions (`session start/use/stop/status/list/reset/delete`, `--session`/env/config).
- R7: single canonical `sakura-llama-server.service` user unit for local llama.cpp;
  full render/install/start/stop/restart/status/enable/disable/uninstall lifecycle;
  install writes unit only (no auto start/enable); status includes systemctl state +
  loopback endpoint health probe; strict executable/existing-model paths with
  `--allow-missing-model` escape hatch, `--force` for conflicting overwrite, no downloads.
- R1: explicit `models verify` hash + cached proof bound to metadata digest/file stat
  fingerprints; all declared shard/projector files; non-empty license metadata only;
  fail closed on `ask` before provider calls and service install/start/restart (previews
  report state, no bypass); digest in model_calls, model-origin audit details and health.
- R2: stdout JSON diagnostics bundle default; `--out FILE` opt-in atomic 0600 (0700 new/
  owned parents, no overwrite without `--force`); rich allowlisted metadata; aggressive
  recursive redaction (paths/usernames/hostnames/URLs/credentials/keys/tokens/emails,
  count categories only); no network/systemctl probes; no user content or raw secrets.
- R10: read-only typed manifest v1 command/gateway namespace bridge; safe identifiers/
  operation enums/absolute executable checks; `?<namespace>` previews + `manifest
  bridge|namespaces|resolve` + gateway/completion discovery; built-ins always win;
  invalid/degraded manifests tolerated; strictly no execution (no subprocess/shell/
  network/model exposure).

- R24: contacts are explicit local owner data only; no auto-import and no model write
  capability yet; read-only capabilities are local-only and verified by re-reading with the
  recorded `as_of` date; ambiguous names list candidate ids; no-match cards return
  `found=false` so instant matching does not pre-empt general questions.
- R25: drafts are explicit owner data in local SQLite; no mail transport/sending is
  connected; `mark-sent` is a local hand-off record; read-only capabilities are local-only
  and verified with the recorded date; editing resets approval; blockers cannot be
  overridden by acknowledgement.
- R26: calendar is a local ICS file only; no invitations/ATTENDEE/ORGANIZER or network;
  availability is read-only and verified with recorded `as_of` + calendar hash; writes
  require model exact-argument approval bound to calendar file hash; undo uses snapshot
  `file_restore`; no CalDAV/sync in this slice.
- R27: waiting items and commitments are explicit local SQLite data only; no mail
  ingestion/sending; nudge creates a draft in the draft outbox (exact-hash approval still
  required there); extraction is pure and suggestions are saved only by explicit accept/
  add; read-only capabilities are local-only and verified with recorded `as_of`; due-date
  parsing is deterministic stdlib with optional `--as-of` for replay/tests.
- R28: renewals are explicit local metadata only; document pointers are stored, never
  opened/read/indexed/printed, and sensitive paths are refused; lead-time defaults are
  per kind (passport ~six months) and overridable; radar is read-only/verified with
  recorded `as_of`; no file-date scanning or automatic creation in this slice.
- R29: mail index is explicit local `.eml`/manual input only; no mail account/network/
  server access and no automatic ingestion; attachments are not stored; triage is
  deterministic local rules with manual label override and whole-word matching; read-only
  capability is local-only/verified with recorded `as_of`; delete is secure and mail FTS
  consistency is part of live verify.
- R30: capture add stores only text+suggestion; destinations are created only on explicit
  accept/route; failed routing leaves inbox unchanged; no voice/phone sync in this slice;
  expenses are local records pending a finance ledger; read-only capability is local-only
  and re-read verified; hotkey capture saves source=hotkey without model/approval.
- R31: self-health is read-only and does not start/repair timer or model servers; red
  results are accurate states (verifier passes when reproducible); timer check reads the
  configured user systemd dir and systemctl show; reminder delivery requires log +
  verification + expected notification evidence; stuck running threshold derives from
  jobs default timeout; external sync/backup checks remain future work.
- R32: Nepal layer is local static data only (no network/model); BS 2000–2090 anchored
  table matches the official calendar through BS 2083 and marks BS 2084+ provisional
  (official 2084 list not yet published); festival dates for 2084 are expected dates flagged
  provisional; reminders are never automatic — `sakura nepal remind` schedules one explicit
  local jobs reminder and refuses past lead times; no SQLite/data schema change for that
  slice (data export became v8 with R33).
- R33: folder watchers only inspect owner-declared existing folders and read metadata
  (names/size/mtime) — never file contents, never modify watched files; no background
  daemon or automatic scan (explicit `sakura watchers scan`); sensitive/home/root/system
  folders refused; hidden/symlink/heavy folders skipped; limits 5000 files/depth 8; first
  scan baselines without events; `watchers.inbox` is local-only/read-only and re-read
  verified; data bundle v8/migration 16 include watcher rows, v1–v7 accepted.
- R34: goals are explicit local records with validated areas/horizons/target dates/
  progress and inline update history; progress only changes via `goals update` (or
  restore); dropped goals refuse updates; `goals.list`/`review.weekly` are local-only,
  read-only, deterministic, re-run verified; weekly review uses trailing 7-day highlights
  window and next-7-day upcoming horizon, never writes to stores, no model/network;
  data bundle v9/migration 17 include goals, v1–v8 accepted; no automatic reminders or
  goal/task carry-over in this slice.
- R35: action ledger/trust view are strictly read-only aggregations of existing audit,
  approval, undo and job records; no schema/export change; no raw arguments/output shown,
  errors/summaries redacted; approvals are read by stored status without running expiry
  cleanup; trust levels describe the existing fail-closed policy (no auto-approval or
  overrides added); windows use local dates; verification re-runs against recorded window
  and records and fails if they changed.
- R36: wellbeing check-ins are explicit self-reported local data, one per local date, no
  model/network/wearable import and no medical advice; notes are shown only by explicit
  list/show/edit and never included in trend output; trend windows are equal-length current
  and previous local-date ranges with 2-decimal averages/deltas, streak ending at window
  end, verified read-only capability; data bundle v10/migration 18 include check-ins,
  v1–v9 accepted; no reminders/automatic notifications or encryption beyond Sakura's
  owner-only DB and secure deletes.
- R37: encrypted exports are opt-in only (`--encrypt` with explicit age recipients);
  plaintext default export is unchanged; plaintext is piped to `age` stdin and never
  written to disk; identity files are always explicit (`--identity`), with no passphrase
  prompts, key storage, rotation/escrow or recipient revocation added; default bundle
  stays v10 and no schema change; `privacy.status` is strictly read-only (loose modes
  reported, never repaired by the view), reports no secret values, provider URLs or API
  key names, and verification fails if the observed payload changed; no full-DB
  encryption at rest, OS keyring, scheduled encrypted backups, per-item encryption or
  phone/voice capture in this slice.
- R38: voice/phone capture is transcript-only and explicit local input (typed, UTF-8
  text/SRT/VTT file or stdin); no microphone recording, no audio transcription/whisper,
  no audio file storage or copying, no phone/cloud sync, no speaker diarization, no model
  summarization or advice, no automatic acceptance/reminders and no transcript FTS;
  suggestions are deterministic regex/parser rules over explicit text; accepted items
  are created only by exact `voice accept MEMO ID INDEX`; data bundle v11/migration 19
  include voice memos, v1–v10 accepted.
- R39: audio transcription is an explicit CLI-only opt-in through the configured local
  loopback `speech` role (`/audio/transcriptions`); audio is read into memory, sent only
  to loopback via `open_url`, never copied/stored/logged, and cloud or non-loopback
  providers are refused with no explicit override or fallback; no auto-start, model
  download/install, service management or microphone recording; no schema/bundle change
  (stays v11/migration 19), no new capabilities or privacy-status fields, and no owner
  real-home setup changed; running a local speech server remains optional owner setup.
- R40: daily brief is strictly read-only deterministic aggregation of existing local
  stores; no schema/bundle change (stays v11/migration 19), no model/network/notification/
  automatic action, no approval expiry cleanup (pending approvals read by stored status);
  lists cap at 10 with totals and focus caps at 12 with `focus_total`; verification
  re-runs recorded `as_of`/`days` and fails if inputs changed; wellbeing note text and
  mail body/excerpt are excluded; default window is 3 local days (`days=1` today only,
  max 14); no change to weekly review or owner setup.
- R41: microphone recording is explicit CLI-only with a stderr preview and `[y/N]`
  confirmation unless `--yes`, fixed recorder argv without shell, bounded 1–300 s,
  temporary `0700` directory always removed, audio retained only with explicit `--out`
  (`0600`, `.wav`, fresh file only, sensitive paths refused); no model/agent capability
  can record, no background/continuous recording, no automatic speech server/model
  install, no audio in SQLite/logs, no schema/bundle/capability change; live smoke used a
  controlled fake recorder and loopback speech server (owner microphone not recorded).
- R42: spending summary is strictly read-only over existing local expenses; no schema/
  bundle change (stays v11/migration 19), no exchange-rate conversion, no mixed-currency
  summing, no category inference beyond stored notes, no edits/deletes/budgets/reminders/
  model/network; Decimal arithmetic ROUND_HALF_UP to 2 decimals; optional currency filter
  normalized uppercase; verification re-runs recorded as_of/days/currency and fails if
  inputs changed; no owner real-home setup change.

## Live verification and remaining gaps (25 December 2026)

Live throwaway-home flows now verified (all using the real local `llama-cpp-local` model and a verified throwaway
model package where a model was used; evidence and exact output are in the linked specs):

- **Hotkey window** (`SPEC-hotkey.md`): real KDE Wayland PyQt6 window, quick prompt, exact approval dialog marked
  `used`, MCP form question with typed answer and requestState, in-memory conversation (`conversations` 0).
- **Personas, note retrieval and check-up route** (`SPEC-persona.md`, `SPEC-step4.md`, `SPEC-step5.md`): `?persona`
  selection applied in the local prompt, user-note answer with `local sources:` citation, `?checkup` concise
  verdict/findings/next step plus fixed route rendering in gateway and dispatch.
- **Named routine and scheduled work** (`SPEC-step7.md`): durable task routine (`2 of 2 steps done and checked`),
  command job retry with notification, scheduled changing job with 24 h post-due approval, and approved job retry
  scoped to the same job (`used_by_job`).
- **MCP server** (`SPEC-mcp.md`): interactive `mcp trust`, exact write-note approval, interactive form question with
  requestState, in-process tool-list refresh refusing a changed tool, cross-process `mcp check`/re-trust, and local
  model calling `mcp.notes.look` through the gateway.
- **Document index with local embeddings configured** (`SPEC-step4.md`): add with vectors, hybrid vector-only search,
  refresh (edit/delete/add) preserving embeddings, removal clearing roots/docs/chunks/vectors — first with a real local
  loopback OpenAI-compatible service using deterministic vectors, then with a **real neural embedding model**
  (`bge-small-en-v1.5` Q8_0 GGUF on a throwaway loopback llama.cpp server, 384-dimensional normalized vectors): three
  semantic-only queries with zero FTS hits ranked `cats.md`, `finance.md`, and `garden.md` first via vector matches;
  refresh and removal rebuilt/cleared real vectors and `docs verify` stayed ok.
- **Web search** (`SPEC-web.md`): mode `ask` against the real local SearXNG, one conversation-scoped search approval,
  pages opened and fetched metadata (URL/time/bytes/SHA-256) in audit, model answer with cited sources and
  `audit verify` clean.
- **Systemd jobs units** (`SPEC-step7.md`): `render`, `install --dry-run`, install into a temporary
  `SAKURA_SYSTEMD_DIR`, `systemd-analyze verify` exit 0, and executing the installed service's `ExecStart` worker
  command to process a due reminder; owner's real unit files untouched.
- **Screen reading** (`SPEC-screen.md`): active-window and full-screen OCR on KDE Wayland with exact approval each
  capture, single-use approval refusal, marker found, no image kept and private temp directory removed.
- **Browser window** (`SPEC-browser.md`): visible Patchright/Chromium 156 against controlled `browser.test` pages,
  one conversation-scoped looking approval, link/read without further approvals, separate approvals for typing
  `hello smoke` and pressing `Send`, final page `Sent: hello smoke`, audit verify clean and no page text/typed
  text/password values in execution records.
- **Local model service status and auto-start** (`SPEC-step3.md`): throwaway installed unit (0600) + fake
  systemctl/tiny loopback model server: status showed inactive/unreachable, first `sakura ask` attempted
  `systemctl --user daemon-reload` + `start`, reported "Sakura started it" with three suggestions, status then showed
  active/reachable/model_present, and the next ask succeeded from the started server; forced start failure was
  reported clearly with examples retained; owner real unit/process untouched.
- **Power profile capability** (`src/sakura/library/power.py`): library tests in `tests/library/test_power.py` cover
  read, switch with preview/approval/re-check, unknown profile and missing program; `sakura kit check` passes all 8
  files. Live throwaway-home checks against the real `powerprofilesctl`: `do power.profile` returned
  `{"profile":"performance"}` with verification passed; instant `which power profile is on` answered
  `Power profile: performance.`; `preview power.set_profile {"profile":"balanced"}` showed
  `switch the power profile to balanced. It is performance now` with risk `modify`; the real profile stayed
  `performance` (no change was approved or made).
- **Screen brightness capability** (`src/sakura/library/screen.py`): library tests in `tests/library/test_screen.py`
  cover read with sysfs cross-check, preview/set/undo with fake KDE brightness and sysfs updates, 5% floor, missing
  built-in screen and missing program; `sakura kit check` passes all 9 files (11 library capabilities + 2 examples).
  Live throwaway-home checks against the real KDE ScreenBrightness service: `do screen.brightness` returned
  `Built-in Screen 100%` with verification passed; instant `how bright is the screen` answered
  `Screen Built-in Screen: 100%.`; `preview screen.set_brightness {"percent":50}` showed
  `set the screen brightness to 50%. Built-in Screen is at 100% now` (`mutates=true`, risk `modify`); a model-origin
  execute returned `approval_required` with the exact preview/digest and did not run. Brightness was 100% before and
  after the final check. Direct owner `sakura do` for a `modify` library capability runs as the owner's own hand (no
  model approval card), as designed; the actual change/verification/undo path is covered by the library tests.
- **Temperature capability** (`src/sakura/library/temperature.py`): tests in `tests/library/test_temperature.py`
  cover sensor/fan parsing, label fallback, skipping invalid/out-of-range readings, and the no-sensor failure;
  `sakura kit check temperature` passed and `tests/library` passed. Live throwaway-home check on the real hwmon
  sensors: `do temperature.now` succeeded verified `the temperature sensors agree`, reporting `k10temp Tctl 63.2°C`,
  `amdgpu edge 44°C`, `nvme Composite/Sensor 1/2 ~40.9–41.9°C`, `acpitz temp1 63.0°C`, `mt7921_phy0 44°C`,
  `acpi_fan fan1 2900 rpm`; instant `how hot is my cpu` answered with the full sensor list and fan line.
- **Files checksum/kind capability** (`src/sakura/library/files.py`): tests in `tests/library/test_files.py` cover
  checksum/kind reads, missing files, folders, and missing programs; `sakura kit check files` and `tests/library`
  passed. Live throwaway-home check on a controlled `report.pdf`: `do files.checksum` succeeded verified `SHA-256
  efb64b...` matching the system `sha256sum` (23 bytes); `do files.kind` succeeded verified
  `the file type is application/pdf` (23 bytes); instant `what is the sha256 of report.pdf` answered with the same
  SHA-256 and byte count.
- **Packages info/owner capability** (`src/sakura/library/packages.py`): tests in `tests/library/test_packages.py`
  cover installed/removed/missing packages, invalid names, owning package, no-owner failure and missing programs;
  `sakura kit check packages` and `tests/library` passed. Live throwaway-home check against real dpkg:
  `do packages.info {"name":"bash"}` returned installed `5.3-2ubuntu1` (amd64) verified; missing package
  `no-such-package-xyz` returned `installed=false` verified; `do packages.owner {"path":"/usr/bin/ls"}` resolved to
  `/usr/lib/cargo/bin/coreutils/ls` and returned `rust-coreutils` verified; instant `what version of bash is
  installed` answered `Package bash: version 5.3-2ubuntu1 (amd64) installed.`
- **Contacts store/cards/reach-out cadence** (`SPEC-contacts.md`): tests in `tests/test_contacts.py` (7 tests) and
  live throwaway-home smoke: `contacts add Priya Sharma` with last contact 21 days ago and 2-week cadence; card
  showed `Last spoke: 2026-12-04 (21 days ago)` and `7 day(s) overdue`; instant `who is Priya` returned the card,
  `who should I reach out to` returned the overdue contact, `do contacts.find` succeeded verified, v2 data export
  included contacts (`0600`) and verified, delete/restore round-tripped and live verify reported contacts FTS 1/1.
- **Draft outbox and send-check guard** (`SPEC-drafts.md`): tests in `tests/test_drafts.py` (7 tests) and live
  throwaway-home smoke: a draft with placeholders, "see attached", "link:", wrong recipient and "tomorrow" produced
  blockers/warnings; editing reset approval and fixed checks with recipient card Priya Sharma; wrong-hash approval
  refused; exact-hash approval/mark-sent succeeded; instant queue/check answered; v3 bundle exported/verified with
  drafts 1 and delete/restore round-tripped with live verify ok.
- **Local calendar/availability** (`SPEC-calendar.md`): tests in `tests/test_calendar.py` (5 tests) and live
  throwaway-home smoke (TZ Asia/Kathmandu): dry-run preview with no invitations; verified add wrote 0600 ICS with
  no ATTENDEE/ORGANIZER; instant `when am I free for 90 minutes next week` listed slots; explicit free found
  10:15+05:45 after buffer; model-origin add required exact approval; approved add succeeded verified; CLI edit +
  undo restored Team sync; delete + undo restored Team sync; `data verify` ok with calendar mode 0600.
- **Reply-debt and commitments** (`SPEC-followups.md`): tests in `tests/test_followups.py` (6 tests) and live
  throwaway-home smoke: waiting item age 4/overdue 1; instant `waiting on Priya for 4 days`; nudge draft created
  with subject/body, passed send-check and Priya recipient card; extraction returned 2 suggestions without saving;
  explicit accept saved `send the quote` due 2027-01-01; manual add and instant `what did I promise`; v4 export
  verified waiting=1 commitments=2, delete scopes and restore round-tripped, live verify ok.
- **Renewals/document-expiry radar** (`SPEC-renewals.md`): tests in `tests/test_renewals.py` (5 tests) and live
  throwaway-home smoke: Passport lead 183 due/alert 2026-11-23; Home insurance 12d due; domain 120d later; Visa
  expired 3d; document content never appeared; instant due/30-day answers filtered correctly; verified radar count
  3; edit domain due/later; delete Visa; v5 export verified renewals=3 mode 0600, delete/restore round-tripped and
  live verify ok.
- **Local mail index/triage** (`SPEC-mail.md`): tests in `tests/test_mail.py` (5 tests) and live throwaway-home
  smoke: 4 inbox `.eml` files imported, duplicate rerun skipped 4, sent imported read; verified triage counts
  needs-you=1 waiting=1 fyi=1 junk=1 with one-line reasons; attachment content absent from DB/output; instant
  `triage my mail` matched; thread/search/read/label/auto worked; v6 export mail=5 mode 0600 verified; delete/restore
  round-tripped; live verify ok mail FTS 5/5.
- **Unified capture inbox** (`SPEC-capture.md`): tests in `tests/test_captures.py` (6 tests) and live throwaway-home
  smoke: quick captures for todo/reminder/note/event/expense produced suggestions; instant inbox listed all 5; accept/
  route created real commitment, scheduled reminder job, memory note, ICS event and expense row; inbox empty after;
  hotkey instructions printed; v7 export verified captures=5 expenses=1 mode 0600, delete/restore round-tripped and
  live verify ok.
- **PA self-health/silent failures** (`SPEC-selfhealth.md`): tests in `tests/test_selfhealth.py` (3 tests) and live
  throwaway-home smoke with fake loopback model endpoint/fake systemctl: installed throwaway jobs units + worker
  heartbeat -> green 7/7 verified; overdue queued reminder -> red 5/2 with reminder_overdue silent failure;
  worker delivery -> green 1/1 delivered; failing `/bin/false` command job -> red 6/1 with jobs_failed; instant
  `is my assistant healthy` reported RED before delivery; owner real systemd untouched.
- **Nepal layer** (`SPEC-nepal.md`): tests in `tests/test_nepal.py` (8 tests) and live throwaway-home smoke with
  `TZ=Asia/Kathmandu`: 2026-12-26 -> 2083-09-11 BS = 11 Poush 2083 = ११ पुष २०८३ (and `--locale ne` form);
  BS 2083-07-04 -> 2026-10-21 Wednesday 4 Kartik 2083; 2027-04-14 -> 2084-01-01 BS provisional flagged;
  verified `nepal.calendar` query dashain (2027-10-10 provisional) and 30-day human list (Tamu Lhosar, Prithvi
  Jayanti, Maghe Sankranti); instant date/festival/holiday answers; `nepal remind dashain --days-before 30`
  scheduled a local jobs reminder due 2027-09-10T09:00+05:45 (03:15 UTC) with provisional message; temp home
  cleaned, owner real home untouched.
- **Folder watchers** (`SPEC-watchers.md`): tests in `tests/test_watchers.py` (5 tests) and live throwaway-home
  smoke: baseline scan 2 matching files (hidden/symlink skipped, symlink count 1); new invoice.pdf event verified
  inbox with secret content absent; instant new-file/folder answers; ack/dismiss; changed a.pdf and missing b.txt
  events; edit/pause/resume and error paths (duplicate/sensitive/paused); v8 export watched_folders=1
  watched_files=2 watcher_events=3 (secret marker absent), verify FILE/live ok, delete scope watchers 1/2/3,
  restore 1/2/3 with restored missing-file inbox event; temp home cleaned.
- **Goals and weekly review** (`SPEC-goals.md`): tests in `tests/test_goals.py` (5 tests) and live throwaway-home
  smoke with `TZ=Asia/Kathmandu`: 4 goals added (Run 5k updated to 45% with note, Pay tax overdue, Wrap gifts
  done, Read 2 books active); sources populated in commitments/waiting/renewal/captures/watcher/calendar; verified
  `review weekly --on 2026-12-26` showed goals 3 active/1 done/1 overdue/1 due soon/1 update, commitments 2 open/
  1 overdue/1 due soon, waiting 2 open/1 overdue, renewals 1, captures 2, watchers 1 pending in 1 folder,
  calendar 1 upcoming, focus 8, highlights goal done/update; instant goals/due/review answers; error paths;
  v9 export goals=4 verified FILE/live, delete scope goals 4, restore 4 with update history; temp home cleaned.
- **Action ledger and trust levels** (`SPEC-ledger.md`): tests in `tests/test_ledger.py` (3 tests) and live
  throwaway-home smoke with `TZ=Asia/Kathmandu`: audited read (`do nepal.date`) + verified calendar add (mutating,
  undo active) + active reminder job + failed `/bin/false` command job + pending approval; `ledger --days 1`
  verified showed today window with 2 actions (calendar.add_event mutating undoable, nepal.date), approvals pending
  1 with effect, undo active 1, jobs active 1 failed 1 recent_failed; human ledger/approvals verified; `trust --json`
  verified showed 82 capabilities = 64 observe + 9 confirm + 9 owner_only, calendar.add_event confirm, system.status
  observe, shell.run/memory.save owner_only, audit chain ok, modes all off; instant ledger/pending/trust answers;
  pending approvals unchanged by read-only views; error paths; temp home cleaned, no schema/export change.
- **Wellbeing check-ins and trends** (`SPEC-wellbeing.md`): tests in `tests/test_wellbeing.py` (4 tests) and live
  throwaway-home smoke with `TZ=Asia/Kathmandu`: 6 check-ins added across Dec 18–26; duplicate/invalid errors;
  window list/show/edit verified; `wellbeing trend --on 2026-12-26 --days 7` verified showed 5 check-ins, 2 missing,
  coverage 71.4, streak 3, averages mood 3.8/energy 3.2/sleep 7.3/stress 2.8, previous 2.0/2.0/6.0/5.0, deltas
  +1.8/+1.2/+1.3/-2.2, latest Dec 26, private note absent from trends; human trend lines and verification passed;
  empty window count 0/missing 7; instant sleep/week/trend answers; error paths; v10 export wellbeing=6 verified
  FILE/live, delete scope wellbeing 6, restore 6 with note preserved; temp home cleaned.
- **Privacy boundaries and age-encrypted exports** (`SPEC-privacy-boundaries.md`): tests in
  `tests/test_privacy_boundaries.py` (3 tests) and live throwaway-home smoke with
  `TZ=Asia/Kathmandu`: `privacy.status` verified owner-only modes (0700 dirs, 0600
  config/database after startup tightening), secure_delete, 2 memories (1 sensitive), age
  secret store present with 1 encrypted item, web/browser/screen off, 2 local/0 cloud
  providers, 84/84 local-only capabilities, audit chain ok, shell.run always approval and
  age encrypted-export availability; human view and 3 instant questions; encrypted v10
  export (1 recipient, 0600, age header, plaintext markers absent), verify without
  identity `backup_encrypted`, wrong identity `backup_decrypt`, right identity ok
  (memories 2/sensitive 1/goals 1/wellbeing 1, human `encrypted: age`); restore preview
  and apply after deleting memories 2 + wellbeing 1 restored the sensitive memory (via
  `--reveal`) and wellbeing note; plain export verified unchanged with sensitive memory
  omitted; five error paths exited 1 with no partial files; temp home cleaned, owner homes
  untouched.
- **Voice/phone transcripts and actions** (`SPEC-voice.md`): tests in `tests/test_voice.py`
  (4 tests) and live throwaway-home smoke with `TZ=Asia/Kathmandu`: inline memo
  (recorded 2026-12-26, 32 s, suggestions todo+reminder), `phone-call.srt` import
  (4 cleaned lines incl. incoming/sent obligations + explicit remind/note/expense, 5
  suggestions, origin phone-call.srt), `meeting.vtt` import (NOTE/WEBVTT removed, 2
  suggestions incl. event), stdin import (origin stdin), list/show/extract/edit/clear,
  verified `voice.memos` (window 2026-12-20..26, count 3, phone filter 1) and
  `voice.actions` (9 suggestions in 3 memos, limit 2 returned 2), 4 instant answers,
  explicit accepts creating 2 commitments (sources voice:1/voice:2, sent/incoming due
  dates), 1 reminder job, 1 note memory, 1 NPR 450 expense and 1 Team sync calendar event,
  10 error paths exited 1, v11 export voice_memos=4 verified FILE/live, delete scope voice
  4, restore added 4 with transcript intact; temp home cleaned, owner homes untouched.
- **Optional local audio transcription** (`SPEC-voice-audio.md`): tests in
  `tests/test_speech.py` (3 tests) and live throwaway-home smoke with
  `TZ=Asia/Kathmandu` and a controlled loopback HTTP speech server: `voice transcribe
  call.wav --source phone --title "Phone call" --recorded-at 2026-12-26 --language en
  --duration 12 --json` stored memo #1 (phone, origin call.wav, en, 12s) with 2-line
  transcript and suggestions todo send report due 2026-12-31 + reminder stretch; server
  received `/v1/audio/transcriptions` multipart model whisper-test, language en, file
  call.wav audio/wav and exact bytes; human `voice transcribe memo.mp3` stored memo #2
  (38 chars, 1 suggestion, origin memo.mp3) with audio/mpeg and no language field; audio
  markers absent from SQLite; `voice recent --on 2026-12-26 --days 7` verified count 2,
  `voice actions` verified count 3, instant voice memos answer; accepts created a
  commitment and reminder job; error paths (missing, unsupported .txt, empty wav,
  sensitive `.ssh`, cloud speech role refused with zero requests, HTTP 500, invalid JSON,
  empty transcript) exited 1 leaving memo count unchanged; v11 export voice_memos=2
  commitments=1 captures=1 verified FILE/live, delete scope voice 2, restore added 2 with
  transcript intact; server stopped, temp home cleaned, owner homes untouched.
- **Read-only daily brief** (`SPEC-brief.md`): tests in `tests/test_brief.py` (3 tests)
  and live throwaway-home smoke with `TZ=Asia/Kathmandu` seeded via CLI: `brief --on
  2026-12-26 --days 3` verified window 2026-12-26..2026-12-28 with approvals 1,
  calendar 2 events (1 today), reminders 4 active (1 overdue/1 today/1 upcoming),
  commitments 3 open (1/1/1), goals 3 active (1/1/1), waiting 1 open/1 overdue,
  renewals 2, mail 4 unread (needs-you/waiting/fyi/junk 1 each), captures 2, watchers 1
  folder/1 pending, wellbeing checked in today/streak 3/latest 2026-12-26 scores
  (private note absent), focus_total 17 with 12 shown; human output showed Daily brief
  heading, Focus and all sections plus verification passed; `--days 1` window/cal count/
  due-today verified; 4 instant questions answered; pending approval stayed pending,
  data verify ok and commitments unchanged; 3 bad-argument paths exited 1; temp home
  cleaned, owner homes untouched.

- **Explicit microphone voice-memo recording** (`SPEC-voice-record.md`): tests in
  `tests/test_recorder.py` (3 tests) and live throwaway-home smoke with
  `TZ=Asia/Kathmandu`, controlled fake `pw-record`/`parecord`/`arecord` in PATH and
  controlled loopback HTTP speech server (no owner microphone recorded): cancellation
  preview/no recorder start; confirmed recording to nested `--out` 0600 file/0700 parent
  with fixed argv; record+transcribe JSON memo #1 (phone, origin microphone, 1 s, language
  en) with 2 suggestions, temp TMPDIR empty, multipart model/language/recording.wav/audio
  marker received and absent from SQLite; record+save+transcribe memo #2 with
  `audio_saved_to` and saved 0600 WAV; HTTP 500 kept explicit saved audio, stored no memo
  and left temp empty; verified recent 2/actions 3; instant voice memos answer; accept
  commitment send report due 2026-12-31 source voice:1; v11 export voice_memos=2 and
  verify ok; 8 refusal error paths exit 1; temp home/TMPDIR/server cleaned, owner homes
  untouched.
- **Read-only spending summary** (`SPEC-spending.md`): tests in `tests/test_spending.py`
  (3 tests) and live throwaway-home smoke with `TZ=Asia/Kathmandu` seeded 11 expenses via
  `capture add` + `capture accept` (3 NPR + 3 USD in current window 2026-12-20..26;
  previous window 2026-12-13..19: 1 NPR + 1 USD + 1 EUR; old 12-12 and future 12-27 NPR
  excluded): `spending --on 2026-12-26 --days 7 --json` verified count 6 / currencies
  EUR/NPR/USD with NPR 1250.00 (3, avg 416.67, today 450.00, prev 800.00, up 450.00,
  largest hotel 500), USD 20.30 (3, avg 6.77, prev 5.00, up 15.30, largest book 20.00),
  EUR 0.00 (0, prev 10.00, down 10.00), recent 6 newest-first; human provenance/header/
  lines/largest/Recent/verification passed; currency NPR count 3, days=1 count 1 total
  450.00, EUR down, JPY empty message; 4 instant questions answered; data verify ok and
  capture expenses still 11; 4 bad-argument paths (on/days/currency) exit 1; temp home
  cleaned, owner homes untouched.

Remaining gaps and owner-dependent setup (not failures of the live checks above):

1. **Browser sign-ins and `sync`.** `sakura browser sync` is owner-only and was not run (by rule); copying Firefox
   cookies, sign-in persistence across window restarts, and browser clear/off on real owner data remain unverified
   live. The browser is off in the owner's real home until the owner runs `sakura browser setup` (if needed) and
   chooses sites for `sakura browser sync`, then `sakura browser ask` or uses the gateway.
2. **Browser controlled local pages.** The browser live smoke used the test fixture's route/resolve hooks because
   the production proxy deliberately refuses local/private addresses; the earlier public `example.org` live run
   remains the production-proxy evidence. Real signed-in public sites and sync remain owner-dependent.
3. **Persistent real embedding server in the owner's home — done 25 December 2026.** With explicit owner approval
   and the port correction ("80XX are left alone"), the tested `bge-small-en-v1.5` Q8_0 model is installed at
   `~/.local/share/sakura/models/bge-small-en-v1.5/bge-small-en-v1.5-q8_0.gguf`, served by owner-only `0600`
   `~/.config/systemd/user/sakura-embedding.service` (`enabled`, `active`) on `127.0.0.1:5656` with alias
   `qwen3-embedding`; the owner config keeps `[web] mode="ask"` and points `[models.providers.embed-local]` /
   catalog `qwen3-embedding-local` / `embeddings` role at `http://127.0.0.1:5656/v1`. Verified in the real home with
   a temporary document root: `docs add --embeddings` indexed 3 docs / 3 vectors, `docs verify` passed, vector-only
   queries ranked `cats.md`, `finance.md`, `garden.md` first with `matches=["vector"]`; `docs remove` restored
   `roots=[]`, documents/chunks/vectors 0, and the temporary files were deleted.
4. **Owner home enablement.** Screen reading is off by default (`sakura screen on` needed); the hotkey shortcut
   `Ctrl+Alt+Space` must be added in KDE System Settings (`sakura hotkey --instructions`); browser starts off; MCP
   servers must be declared/trusted; optional document roots must be added; web mode is `ask` by owner decision.
   Embedding server now runs on loopback 5656 as above; the remaining items still need owner action. Live smokes used
   throwaway homes and left the owner's database/config otherwise untouched.
5. **Systemd timer in the live user manager.** Units were installed only into a temporary directory and the
   `ExecStart` worker was run directly; enabling the real `sakura-jobs.timer` with `systemctl --user` is still an
   owner action after `sakura jobs systemd install`.
6. **Remote computers.** Earlier remote-chain checks used a throwaway `sshd` on this laptop, not a real remote host;
   the owner still needs to declare real hosts/commands in `remote.toml` before `remote.fleet` or remote plans
   have live remote evidence.
7. **KDE global shortcut trigger.** The hotkey window itself is live-tested; the KDE global shortcut binding is not
   auto-installed and must be added by the owner, so its key-triggered activation is not live-tested.
8. **Web search dependence.** Web lookup quality and availability depend on the local SearXNG container and public
   internet; searches leave this computer to search engines and fetched pages are public internet content.

## Owner-only setup checklist (optional enablement; 25 December 2026)

These steps change the owner's real home, browser sign-ins or systemd/KDE session and were intentionally not run by
the assistant. Each is optional; Sakura works without them, and features can be enabled one at a time.

1. **Persistent local embedding server (semantic document search) — DONE 25 December 2026.** Owner approved the
   setup and reserved 80XX ports ("80XX are left alone"); the service listens on **127.0.0.1:5656**. Installed model:
   `~/.local/share/sakura/models/bge-small-en-v1.5/bge-small-en-v1.5-q8_0.gguf` (35 MB, SHA-256
   `f046db1dc724cf4f6f0a0c5917e922823b73eb1d27b8f9a9c2797f7866974804`); unit:
   `~/.config/systemd/user/sakura-embedding.service` (0600, enabled, active); config:
   `[models.providers.embed-local] base_url="http://127.0.0.1:5656/v1"`, catalog `qwen3-embedding-local` model
   `qwen3-embedding`, role `embeddings = "qwen3-embedding-local"`. Add roots with
   `sakura docs add ~/Documents --embeddings`; `docs status` shows configured model `qwen3-embedding` on 5656; real
   semantic searches were verified and the temporary test root removed.
2. **Browser sign-ins and sync (owner-only).** If needed run `sakura browser setup` (it asks before downloads), then
   `sakura browser ask` (same as `browser on`) to enable tools. Copy sign-ins explicitly with `sakura browser sync`
   (it says how many and asks) or named sites only, e.g. `sakura browser sync reddit.com`; add `--except` for sites
   such as a bank or mailbox. Never share the assistant with `sync`; you run it yourself. `sakura browser clear`
   deletes the window's profile after asking; `sakura browser off` disables tools.
3. **Screen reading.** Run `sakura screen on` (alias `ask`). Every capture needs exact approval and keeps no image;
   `sakura screen status` shows availability (Spectacle + tesseract are installed).
4. **MCP servers.** Copy `sakura mcp template > ~/.config/sakura/mcp.toml`, edit a `[servers.NAME]` with the absolute
   `command`, `about`, optional `looks`/`leave_out`, then run `sakura mcp trust NAME` in a terminal (it shows every
   tool and asks) and `sakura mcp check` afterwards. No servers are declared in the owner's home yet.
5. **Document roots.** For text-only search: `sakura docs add ~/Documents`; with the embedding server above:
   `sakura docs add ~/Documents --embeddings`. Manage with `sakura docs list|status|refresh|remove|verify`.
6. **KDE hotkey shortcut.** Run `sakura hotkey --instructions` and add `sakura hotkey` to `Ctrl+Alt+Space` in KDE
   System Settings. The installer never edits KDE shortcut settings automatically; `sakura hotkey` works from a
   terminal immediately.
7. **Systemd jobs timer.** Run `sakura jobs systemd install`, then
   `systemctl --user daemon-reload && systemctl --user enable --now sakura-jobs.timer` and check with
   `systemctl --user list-timers sakura-jobs.timer`. This enables the recurring one-minute worker.
8. **Real remote host.** Put real hosts, commands and checks in `~/.config/sakura/remote.toml` (start from
   `sakura remote template`), then `sakura remote check` and `sakura remote fleet`. Live remote runs so far used a
   throwaway `sshd`, not real hardware; production changes still require typing the host name.
9. **Web search (optional mode change).** The owner's current mode is `ask` (approval once per conversation); run
   `sakura web on` only if standing permission is wanted. There is no allowlist by owner decision.
10. **Optional local speech server (audio transcription).** `sakura voice transcribe AUDIO` uses the configured
    `[models.roles] speech` provider's loopback `/audio/transcriptions` endpoint; the default catalog points
    `whisper-local`/`whisper.cpp` at `http://127.0.0.1:8081/v1`. Sakura never installs, downloads or starts a speech
    server. To enable audio transcription, run any local OpenAI-compatible speech server on loopback (for example a
    whisper.cpp server exposing `/audio/transcriptions`) and point the role/catalog/provider at it; check
    `sakura models status`. Without it, `sakura voice add|import` and all other features work unchanged.
