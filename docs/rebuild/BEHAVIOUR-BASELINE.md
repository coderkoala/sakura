# Sakura Behaviour Baseline

Captured before implementation edits on 2026-12-21. This records what the repository
actually did before the rebuild, the test baseline, and the replacement/regression
contract for the new Sakura implementation.

## Pre-rebuild behavior (Open Interpreter/Codex engine fork)

- Product identity was a brandable fork of OpenAI Codex/Open Interpreter; dirty work
  renamed user-facing identity to `Sakura` (`product-info`: display name `Sakura`,
  command `sakura`, argv0 `sakura*`/`?`, home `~/.sakura`) but the Rust engine remained.
- Canonical binaries were `codex` (alias `interpreter`/`i`, dirty alias `sakura`),
  `codex-exec`, `codex-tui`, `codex-app-server`, `codex-mcp-server`,
  `codex-code-mode-host`, etc. npm wrapper spawned platform Rust binary.
- `codex-rs` was a >140-crate Rust workspace with Cargo, Bazel, Nix and per-crate
  `BUILD.bazel`; CI included Rust/Bazel release/signing workflows, Python SDK/npm
  releases and docs translations.
- Model execution used provider catalogs and harnesses (native, qwen-code, kimi-code,
  claude-code, etc.); config was TOML with provider/model/harness/approval/sandbox/MCP
  sections. Dirty work targeted local Ollama OpenAI-compatible chat with Qwen3.5 and
  had Sakura-specific hooks/prompts outside this repo.
- Tools included arbitrary shell execution (`exec_command`/unified exec), apply_patch,
  MCP tools, multi-agent delegation, code-mode, web search/connectors, etc. Safety was
  in-process sandbox/approval/execpolicy; dirty default approval policy was
  `UnlessTrusted` (prompt for approvals). There was no typed capability schema,
  separate policy engine, exact-args digest approval, or independent verification.
- State used Rust/SQLite migrations for threads/logs/goals/memories/rollouts, with a
  model-driven memory write/consolidation pipeline; no user-facing, portable,
  inspectable/exportable memory UX owned in this repo.
- No local persistent user job/reminder runner with systemd integration in this repo;
  `app-server-daemon` managed a background server/update loop, cloud-tasks used cloud.
- No `?` shell namespace/shell integration in this repo; shell aliases/functions lived
  in the private dotfiles repo and pointed at the Rust engine. No Bash completion
  shipped for `?`; no Atuin/ble.sh integration owned by the repo.
- Hooks were engine hooks (`codex-rs/hooks`) not shell command-not-found hooks.
- Installers were shell/PowerShell scripts downloading GitHub release archives plus
  npm/winget/Nix; all installed/removed the Rust engine.

## Baseline test results (pre-edit)

See `AUDIT.md` §1 for the full table and `/tmp/opencode/baseline-tests/` logs. Summary:

- Passed: `scripts/install` 6/6; `scripts/codex_package` 24/24 with `CODEX_REPO_ROOT`;
  `scripts` root 37/37 with env; `.github/scripts` 68/68; `tools/argument-comment-lint`
  6/6; Node streaming/docs/locales checks; shell syntax and shellcheck on installers.
- Blocked by missing environment/deps: Rust/Cargo/just/Bazel (cargo/just/bazel/rustc
  absent), Python tests needing pytest (mcp_conformance, SDK, skill watcher), voice tests
  needing `patchelf` (91 run, 3 errors, 19 skipped), workflow YAML check needing `ruby`,
  README ascii check failed on upstream non-ASCII content.
- These baseline tests belonged to the removed engine and are replaced by the new
  suite; the old results are recorded for comparison, not kept as code paths.

## Replacement contract and regression tests for rebuilt Sakura

The new implementation must satisfy these observable behaviors (all covered by
`tests/` using only Python stdlib):

### Shell/CLI and offline behavior

- `sakura` and `?sakura` open a discoverable line-oriented gateway showing capabilities,
  permissions, active model, jobs, memory and help, with all models stopped.
- Deterministic forms work with no model server:
  - `?sysadmin restart nginx` routes to `service.restart` (privileged; requires exact
    args approval; preview shows fixed command; never executes shell string).
  - `?music convert podcast.mp3 to opus` routes to `media.convert` with typed input and
    target format; preview/execute uses fixed argv; refuses overwrite unless explicit
    force + approval.
  - `?files find large PDFs` routes to read-only `files.search` with typed
    extension/min-size/depth filters.
  - `sakura do <capability> ...`, `sakura capabilities`, `sakura status`,
    `sakura preview ...`, `sakura models status`, `sakura memory`, `sakura jobs`,
    `sakura audit`, `sakura manifest`, `sakura shell init bash` all work offline where
    applicable.
- Unknown asks with model unavailable return clear non-zero/helpful model-unavailable
  message plus capability discovery; ordinary shell command-not-found behavior is
  preserved for non-`?` commands.
- Bash integration defines `?` namespace safely using `command_not_found_handle` for
  `?ns ...` tokens and completion (no `eval` of user input; passes args quoted), does
  not duplicate history storage, never writes history/prompt/preexec state or keybindings,
  detects optional Atuin/ble.sh read-only and reports diagnostics via `sakura shell status`
  (R8; see `docs/integration/atuin-blesh.md`).

### Capability, policy, approval, verification invariants

- Capability registry exposes stable IDs `service.restart`, `media.convert`,
  `files.search`, `system.status`, `git.status` (plus helpers) with typed schema
  validation, risk classification, preview/dry-run, timeout/cancellation, structured
  output, verification and idempotency/rollback metadata.
- Unknown capability, unknown args, wrong types, shell metacharacters in constrained
  fields, path traversal and secret paths are rejected.
- Model requests cannot execute arbitrary shell; only typed capability + args.
- Destructive/privilege/external/irreversible actions require approval bound to exact
  canonical args digest; mismatched/tampered/reused/expired approvals fail; model cannot
  self-approve; user non-interactive approval requires matching digest.
- Independent verification failure (e.g. fake `systemctl restart` exits 0 but
  `is-active` shows inactive; conversion output missing/wrong format) yields failure,
  never success; audit record records failure.

### Providers / local-only / no cloud fallback

- Single authoritative config defines roles `primary`, `coding`, `fast`, `heavy`,
  `embeddings`, `vision`, `speech`; preferred candidate tag
  `huihui_ai/Qwen4-abliterated:35b-a3b-UD-Q4_K_M` is configured, not silently
  substituted. Missing model reports unavailable.
- Provider interface supports direct llama.cpp and local OpenAI-compatible
  servers; local base URLs must be loopback. Configured cloud provider is never used by
  default or on local failure; only explicit invocation uses it (with explicit flag).
- OpenAI-compatible tool-call request/response parsing works against a loopback test
  server; untrusted tool results are fenced; prompt-injection content in tool results
  is treated as data; planner max-step/bounds enforced.

### Memory, conversations, jobs, audit, manifest

- SQLite + FTS5; separate `memories` (user/project scopes), `conversations`, `jobs`
  + `job_logs`, `execution_records`, `approvals`.
- Memory add/list/search/edit/delete/export/import; deletion removes from FTS; no
  automatic ingestion of shell history/files; project scope distinct from user scope.
- Jobs persist across new DB connections/processes; worker executes due jobs; logs
  captured; cancellation stops running job and records cancelled; failures/detection
  reported; status/list/logs/cancel commands work; systemd user service+timer render
  works with versioned content and install dry-run option.
- Audit records record capability/actor/policy/approval/verification/timings; hash chain
  verifies intact chain and detects tampering.
- Optional machine manifest v1 read: valid manifest consumed; absent/malformed/
  outdated tolerated without breaking startup; no secret/age reads; schema shipped.

### Packaging/CI

- `pyproject.toml` defines Python package `sakura` and console entry `sakura`;
  `bin/sakura` works from checkout without install; `scripts/install.sh` is a new,
  small user-local installer; `python3 -m compileall` and `python3 -m unittest discover
  -s tests -v` pass; `bash -n`/`shellcheck` pass on shell integration; CI workflow runs
  these checks.
- Old engine paths are absent; `docs/rebuild/` documents audit/architecture/migration/
  baseline/benchmark; staging directory is absent at completion.
