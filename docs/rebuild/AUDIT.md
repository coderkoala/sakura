# Sakura Rebuild Audit

Date: 2026-12-21 (Phase 0, before implementation edits)
Repository: `/home/user/sakura`
Branch: `main` at `d4ede77b15f664dc9fa71cc2b122add793f40523` (`Prepare Open Interpreter 0.0.60 release (#1976)`)
Remote: `origin = https://github.com/OpenInterpreter/open-interpreter` (not pushed during this rebuild)

This audit accounts for every one of the **8,718 tracked files** before edits. The
machine-generated file-by-file accounting is in
[`FILE-INVENTORY.tsv`](FILE-INVENTORY.tsv) (`path`, `subsystem`, `classification`,
`rationale`). Every row is classified `KEEP`, `ADAPT`, `REWRITE`, or `RETIRE`; no file
is left unclassified.

## 1. Repository state at audit time

### Git state

- Branch `main`, tracking `origin/main`; single worktree at `/home/user/sakura`.
- History: 10,777 commits; no Git submodules (`.gitmodules` absent).
- No commits, tags, resets, cleans, fetches, or pushes were performed by the rebuild.
- **Dirty user work (preserved):** 13 modified files in `codex-rs/` were present before
  the rebuild. They were captured verbatim in `docs/rebuild/legacy-dirty-work.patch`
  before any removal. Nothing was reset or discarded.
  - `codex-rs/core/src/config/mod.rs` — default approval policy changed to
    `UnlessTrusted`.
  - `codex-rs/core/src/context_manager/history.rs`,
    `codex-rs/core/src/session/context_window.rs`,
    `codex-rs/core/src/session/mod.rs` — conservative tool-output budgeting for small
    contexts; suppress upstream OpenAI cyber-safety reroute banner.
  - `codex-rs/core/src/harness/qwen_code.rs`, `qwen_code_prompt.md` — Qwen chat harness
    tool filtering, `reasoning_effort: none`, lookup/hook-prompt normalization, trimmed
    prompt, tests.
  - `codex-rs/core/src/tools/handlers/mod.rs`, `registry.rs` — tolerate stray
    `justification`, clearer unsupported-tool message.
  - `codex-rs/core/src/unified_exec/process_manager.rs` — long yield for
    `sakura-worker`.
  - `codex-rs/exec/src/main.rs` — recursion limit.
  - `codex-rs/product-info/src/lib.rs` — product display/command renamed to Sakura,
    argv0 detection for `sakura`/`?`, forced Sakura product.
  - `codex-rs/tui/src/lib.rs` — disable startup announcement network prewarm.
  - `codex-rs/utils/home-dir/src/lib.rs` — default home `.sakura`.
- Untracked/ignored: `codex-rs/target/` (26 GiB build output), empty `.buildtmp/`.
  Both are engine build artifacts and were removed with the engine. `.buildtmp/` was
  empty; `codex-rs/target/` is ignored by Git and not part of source history.

### Tree and dependency inventory

| Path | Tracked files | Role | Classification |
| --- | ---: | --- | --- |
| `codex-rs/` | 8,052 | Rust/Codex workspace (execution engine, CLI/TUI, app-server, providers, state, sandbox, tools) | RETIRE |
| `sdk/` | 123 | OpenAI Codex Python/TypeScript SDK + bundled runtime | RETIRE |
| `codex-cli/` | 7 | npm wrapper spawning the Rust binary | RETIRE |
| `scripts/` | 73 | Codex/Open Interpreter packaging, installers, release, conformance, dev tooling | RETIRE (replace with new Sakura scripts) |
| `.github/` | 141 | Rust/Codex CI, release/signing workflows, release scripts | ADAPT (replace with minimal new CI) |
| `docs/` | 108 | Upstream Codex / Open Interpreter user and API docs (English + Chinese) | RETIRE (replace with Sakura docs + `docs/rebuild`) |
| `docs-site/`, `logo/` | 6 | Open Interpreter docs site and logos | RETIRE |
| `third_party/` | 60 | Voice/Opus/V8/Wine/PowerShell build and runtime assets | RETIRE |
| `tools/` | 31 | Bazel argument-comment lint | RETIRE |
| `bazel/`, `patches/` | 54 | Bazel rules/toolchains and upstream patches for V8/Rust/Windows | RETIRE |
| `.codex/` | 11 | Codex contributor skills | RETIRE |
| Root metadata/build files | 39 | Cargo/Bazel/Nix/pnpm/format/CI metadata and Open Interpreter README/translations | RETIRE, except `LICENSE` KEEP, `NOTICE`/`.gitignore` ADAPT, README/AGENTS/SECURITY/CHANGELOG/RELEASE_NOTES REWRITE |
| `.vscode/` | 3 | Codex editor launch/debug config | RETIRE |

Totals from the inventory: **8,574 RETIRE, 143 ADAPT, 1 KEEP** (pre-rewrite; new files
are added by the migration). Tracked extensions before removal were dominated by 4,816
`.rs` source files and 1,343 `.snap` Rust TUI snapshots; 209 `.py` files belonged to
the engine SDK, packaging, tests and conformance harness.

### Build, release, and CI configuration (all engine-oriented)

- **Cargo workspace:** `codex-rs/Cargo.toml` lists >140 workspace members (`cli`, `tui`,
  `exec`, `core`, `app-server*`, `exec-server*`, `mcp-server`, `codex-mcp`,
  `model-provider*`, `ollama`, `lmstudio`, `sandboxing`, `linux-sandbox`,
  `windows-sandbox-*`, `bwrap`, `mxc-sandbox`, `execpolicy*`, `memories*`, `state`,
  `thread-store`, `rollout*`, `protocol`, `code-mode*`, `voice-host`, `cloud-tasks*`,
  etc.). Rust toolchain pinned in `codex-rs/rust-toolchain.toml`.
- **Bazel:** root `BUILD.bazel`, `MODULE.bazel` + lock, `defs.bzl`, `rbe.bzl`,
  `bazel/` rules, `patches/` and `third_party/` vendored build inputs; `codex-rs` has
  per-crate `BUILD.bazel` files.
- **Nix:** `flake.nix`, `flake.lock`, `codex-rs/default.nix`.
- **npm/pnpm:** root `package.json` (`codex-monorepo`), `pnpm-workspace.yaml`,
  `codex-cli/package.json` (`@openai/codex`), `sdk/typescript`.
- **Python SDK/runtime:** `sdk/python` (`openai-codex`, depends on `pydantic`,
  `packaging`, `openai-codex-cli-bin`), `sdk/python-runtime`.
- **Installers/releases (external paths, not to be relied on by rebuilt Sakura):**
  `scripts/install/install.sh`, `install-open-interpreter.sh`, `install.ps1`,
  `install-open-interpreter.ps1`, download from `openinterpreter.com`; release scripts
  `scripts/build-interpreter-release.sh`, `scripts/build_codex_package.py`,
  `scripts/build_winget_package.py`, `scripts/codex_package/*`; GitHub workflows for
  Rust release/signing/publish, PyPI/Python runtime/SDK releases, npm/zsh artifacts.
- **Test tooling:** `justfile` (`just test` via `cargo nextest`), Bazel tests, Python
  `unittest`/`pytest`, Node `.mjs` tests, Rust snapshot tests (`insta`).
- **Host tool availability:** `cargo`, `rustc`, `just`, `bazel` are not installed on this
  host; Python 3.14.4 with SQLite 3.46.1 and FTS5 is available, as are Node 24, pnpm,
  `uv`, `git`, `gh`, `shellcheck`, `ollama` 0.40.13, and an RTX 4060 Laptop GPU.

### Existing tests run (baseline)

Logs were captured under `/tmp/opencode/baseline-tests/`. Results:

| Command | Result |
| --- | --- |
| `python3 -m unittest discover -s scripts/codex_package -p 'test_*.py'` (without `CODEX_REPO_ROOT`) | 6 errors: `CODEX_REPO_ROOT must point to the repository root` |
| same with `CODEX_REPO_ROOT=/home/user/sakura` | 24 tests, **OK** |
| `python3 -m unittest discover -s scripts/install -p 'test_*.py'` | 6 tests, **OK** |
| `python3 -m unittest discover -s scripts -p 'test_*.py'` (without env) | 19 tests, 6 errors (same env error) |
| same with `CODEX_REPO_ROOT=/home/user/sakura` | 37 tests, **OK** |
| `python3 -m unittest discover -s scripts/mcp_conformance -p 'test_*.py'` | 4 errors: `pytest` missing |
| `python3 -m unittest discover -s .github/scripts -p 'test_*.py'` | 68 tests, **OK** (some PyPI fixture warnings) |
| `python3 -m unittest discover -s third_party/voice -p 'test_*.py'` | 91 tests, 3 errors (`patchelf` missing), 19 skipped |
| `python3 -m unittest discover -s tools/argument-comment-lint -p 'test_*.py'` | 6 tests, **OK** |
| `python3 -m unittest discover -s .codex/skills/babysit-pr/scripts -p 'test_*.py'` | 1 error: `pytest` missing |
| `python3 -m unittest discover -s sdk/python/tests -p 'test_*.py'` | 16 errors: `pytest` missing |
| `node scripts/test-streaming-web-chat.mjs` | **PASS** |
| `node scripts/test-docs-navigation.mjs` | **PASS** (1/1) |
| `node scripts/check-doc-locales.mjs` | **PASS** (54 EN / 54 ZH docs) |
| `python3 scripts/asciicheck.py README.md` | failed (upstream README contains non-ASCII bullets/CJK) |
| `python3 scripts/readme_toc.py README.md` | OK (no ToC markers) |
| `bash -n scripts/install/install.sh` and `install-open-interpreter.sh`; `shellcheck -s sh` | **OK** |
| GitHub workflow YAML validation | not runnable (`ruby` absent) |
| Rust/Cargo/Bazel/nextest suites | not runnable (`cargo`, `just`, `bazel` absent; no Rust toolchain; engine removed by this task) |

## 2. Execution paths, entry points, providers, state, jobs, shell, trust (traced)

### CLI / binary entry points (all removed)

- `codex-rs/cli` (`codex` binary; dirty branding mapped to `sakura` display name and
  argv0 aliases `sakura*`/`?`). Subcommands included interactive TUI, `exec`, `mcp`,
  `app-server`, `acp`, `login`, `resume`, `apply`, `sandbox`, `debug`, completions,
  update, etc.
- `codex-rs/exec` (`codex-exec` non-interactive runner), `codex-rs/tui` (`codex-tui`),
  `codex-rs/app-server` (`codex-app-server`, `exec-server`), `codex-rs/mcp-server`,
  `codex-rs/code-mode-host`, `codex-rs/app-server-daemon`,
  `codex-rs/responses-api-proxy`, `codex-rs/voice-host`, `codex-rs/linux-sandbox`,
  `codex-rs/windows-sandbox-service`, `codex-rs/stdio-to-uds`, `codex-rs/v8-poc`.
- npm wrapper `codex-cli/bin/codex.js` chooses platform package and spawns the Rust
  executable.

### Execution and tool paths

- Core agent loop and tools under `codex-rs/core/src/tools/` (shell/exec_command,
  `apply_patch`, `unified_exec`, harness aliases, MCP resource tools, multi-agent,
  code-mode, plugins, goal tools). `codex-rs/unified_exec`/`exec-server` manage spawned
  processes; `codex-rs/shell-command` and `codex-rs/shell-escalation` handle command
  execution/escalation; `codex-rs/execpolicy` and `execpolicy-legacy` parse command
  policy rules; `codex-rs/core/src/tools/approvals.rs` and config
  (`AskForApproval`, `SandboxPolicy`) gate execution.
- Sandboxing/network boundaries: `codex-rs/sandboxing`, `linux-sandbox`, `bwrap`,
  `mxc-sandbox`, `windows-sandbox-rs`, `process-hardening`, `network-proxy`,
  `shell-escalation`, `file-system`, `file-search`, `file-watcher`, `worktree`.
- **Trust boundary weakness relative to target:** the model can request arbitrary shell
  commands/tool payloads; safety relies on sandbox modes, approval prompts and policy
  heuristics in the same Rust process. The dirty change made approvals prompt by default
  (`UnlessTrusted`), but there is no typed capability registry, no immutable
  model-external policy engine, and no independent post-execution verification.
- `codex-rs/hooks` provides session/tool hooks (PreToolUse/Stop etc.) and hook prompt
  injection; `codex-rs/skills` and `codex-rs/prompts` shape model context.
- Code-mode / app-server / protocol surfaces expose rich JSON-RPC/ACP/MCP APIs and
  generated protocol schemas (1,157 files under `app-server-protocol`), all engine-specific.

### Model providers and configuration

- `codex-rs/model-provider` and `model-provider-info` contain a bundled provider catalog
  (OpenAI/Codex, Anthropic, Google, Z.AI, Bedrock, gateways, etc.), auth refresh and
  routing; `codex-rs/models-manager` manages model metadata/catalog; `codex-rs/ollama`
  implements Ollama API client/pull/parser; `codex-rs/lmstudio`; `codex-rs/chatgpt`,
  `backend-client`, `cloud-tasks*`, `aws-auth`, `workload-identity`, `login`,
  `responses-api-proxy`, `chat-wire-compat`, `http-client`.
- Config is Rust TOML (`config.toml`/`config.schema.json`) with provider definitions,
  harness selection, approval/sandbox, MCP servers, features, memories, analytics/OTel.
  The external dotfiles config previously directed it at
  `http://127.0.0.1:11434/v1` (`local-ollama`) and a model catalog JSON; those are
  private dotfiles files, not in this repository. Target design gives Sakura a single
  authoritative model-role configuration to avoid the existing split across Sakura,
  dotfiles and server environment files.
- Dirty `qwen_code.rs` harness changes confirmed the engine was used with local
  OpenAI-compatible Chat Completions and needed tool filtering/reasoning suppression.

### Memory and state stores

- `codex-rs/state` SQLite migrations (threads, logs, goals, memories,
  consolidation progress); `codex-rs/thread-store`; `codex-rs/rollout` and
  `rollout-trace`; `codex-rs/memories/read` and `memories/write` (model-driven memory
  pipeline with guard/prune/consolidation); `codex-rs/history`, `message-history`,
  `attachment-store`, `agent-graph-store`, `external-agent-migration`,
  `external-agent-sessions`, `keyring-store`, `secrets`.
- There was no clean separation of explicit user memory vs project memory vs
  conversations vs jobs vs audit records, and no inspectable/editable/exportable
  memory UX owned by the same small tool (external dotfiles scripts handled some of
  this outside the engine).

### Jobs/reminders

- `codex-rs/app-server-daemon` manages a background app-server process, managed
  installs, updates, PID files and thread recovery. `codex-rs/cloud-tasks` is a cloud
  task UI. Neither is a durable local reminder/job runner with status, cancellation,
  logs, verification and systemd user integration. The external dotfiles repo had
  `pa`/systemd timer services, but that code is not imported; Sakura must own generic
  persistent jobs/reminders itself.

### Shell integration / hooks / installers

- This repository had **no** `?` shell integration, no Bash `?` namespace, no completion
  script for `?`, and no shell history integration owned by Sakura. The private dotfiles
  repo externally aliased `?` to the Rust engine and supplied shell functions; target
  Sakura owns its generic shell integration.
- Hooks: `codex-rs/hooks` (engine hooks), not shell hooks. `codex-cli` packaged a
  `codex-zsh` artifact; `scripts/install` downloaded shell scripts/binaries.
- Installers: generic `scripts/install/install.sh`/`install.ps1` fetch GitHub release
  archive, verify checksum, install into `~/.local/bin` and runtime home; `build_codex_package`,
  npm, winget, Nix flake, Bazel release tooling. All engine-specific and replaced.
- Completion generation was embedded in the Rust CLI; no tracked Bash completion file
  existed.

### Docs and tests

- 108 docs (English + Chinese) for Codex/Open Interpreter harness, providers, MCP/ACP,
  app-server, sandbox/permissions, hooks, memories, models, etc.; `docs-site` 4 files.
- Tests: Rust unit/integration/snapshot tests across all crates (4,816 `.rs` files incl.
  tests), Python packaging/install/mcp-conformance/SDK tests, Node docs/streaming tests,
  third-party voice tests, GitHub script tests.

## 3. Complete Rust/Codex removal surface

Removed from the repository (and removed from runtime/build/install/docs):

- Entire `codex-rs/` directory: all crates, sources, tests, snapshots, `Cargo.toml`,
  `Cargo.lock`, `BUILD.bazel`, `vendor/`, `rust-toolchain.toml`, `default.nix`,
  `.cargo`, `.config`, `target/` build output.
- Entire `codex-cli/` npm wrapper, root `package.json`, `pnpm-lock.yaml`,
  `pnpm-workspace.yaml`, `.npmrc`.
- Entire `sdk/` (Python and TypeScript SDKs and Python runtime).
- Entire `scripts/` engine/installer/release/conformance/dev scripts (replaced by new
  Sakura scripts only, not renamed engine scripts).
- Root Bazel/Nix/build files (`BUILD.bazel`, `MODULE.bazel`, `MODULE.bazel.lock`,
  `defs.bzl`, `rbe.bzl`, `.bazel*`, `flake.*`, `justfile`, `workspace_root_test_launcher*`),
  `bazel/`, `patches/`, `third_party/`, `tools/argument-comment-lint`, `.codex/`,
  `.vscode/`.
- All `.github/` Codex/Open Interpreter CI/release/signing workflows, actions and
  scripts (replaced by one minimal Python CI workflow).
- All old `docs/` (English/Chinese), `docs-site/`, `logo/`, README translations,
  `FORK_BRANDING.md`, `announcement_tip.toml`, `style.css`, `docs.json`, `docs.zh.json`,
  release notes/changelog for Open Interpreter, old `AGENTS.md`.
- Old `NOTICE` attribution for removed code rewritten; `LICENSE` retained.
- Host tools outside this repository are untouched; the external `~/dotfiles` repo is
  not modified or made a runtime dependency.

## 4. Subsystem classification summary

| Subsystem | Classification | Dependencies / inputs | Rationale | Destination |
| --- | --- | --- | --- | --- |
| Rust/Codex engine (`codex-rs/**`) | RETIRE | Rust toolchain, Cargo/Bazel, vendor sources, V8, OS sandboxes | Prohibited execution engine; model has shell authority; architecture mismatch | Deleted; replaced by typed Python capability executor + policy |
| CLI/TUI/app-server protocols, SDKs, code-mode, MCP/ACP servers | RETIRE | `codex-rs/*`, npm, Python SDK | Bound to removed Rust engine/protocols; not needed for shell-primary assistant | Deleted; new `sakura` CLI + line gateway |
| Model provider stack (OpenAI/Codex/cloud/Bedrock/gateways/Ollama/LM Studio) | REWRITE | HTTP clients, config catalog, auth/secrets | Cloud-first complexity, conflicting authorities, no local-only guarantee | New small provider interface in `src/sakura/providers.py` (direct llama.cpp, local OpenAI-compatible; explicit cloud only) |
| Tool execution, shell/unified exec, sandboxing, execpolicy, approvals | REWRITE | OS processes, privilege, filesystem | Must move to typed capabilities, model-external policy, exact-args approval, independent verification | `src/sakura/capabilities.py`, `policy.py`, `executor.py`, `verify.py`, `audit.py` |
| Prompt/harness/hooks/skills/context | RETIRE (concepts adapted) | `codex-rs/core`, prompts, hooks | Coupled to engine; new planner solely selects typed capabilities | New `src/sakura/planner.py` with bounded context and untrusted-data fencing |
| Memory/state/thread/rollout/attachment/agent-graph stores | REWRITE | SQLite/serde/sqlx in Rust, cloud sync hooks | Single shared engine storage; no clean user/project separation or export/edit UX | New SQLite + FTS5 store in `src/sakura/db.py`, `memory.py`, `conversations.py`; separate jobs/audit tables |
| App-server daemon / cloud tasks / update loop | RETIRE | Rust binaries, remote services | Not local durable jobs; different purpose | New persistent local jobs/reminders in `jobs.py` + optional systemd user units |
| Installers/release automation (shell/PowerShell/Rust release/npm/winget/Nix) | RETIRE | GitHub releases, signing keys, platform runners | Engine-only install of removed binary; replaced by source/pyproject install and shell integration | New small `scripts/install.sh`, `pyproject.toml`, `shell/sakura.bash` |
| Docs (all old docs, site, translations) | RETIRE | Open Interpreter/Codex product docs | Describe removed engine; rebuild docs required | New `README.md`, `docs/USAGE.md`, `docs/ARCHITECTURE.md` (or rebuild docs), `docs/rebuild/*`, integration contract doc |
| CI (`.github/**`) | ADAPT | GitHub Actions | Engine-heavy Rust/Bazel/signing CI must not remain | New `.github/workflows/ci.yml` running Python tests, compileall, shellcheck/bash syntax |
| Tests (all old) | RETIRE / REPLACE | Rust/Python SDK/Node/third-party deps | Tested removed engine; capture baseline only | New stdlib `unittest` suite under `tests/` with security/behavior coverage |
| Legal (`LICENSE`, `NOTICE`) | KEEP / ADAPT | Apache-2.0 | License retained; notice rewritten for rebuilt project | Root `LICENSE`, `NOTICE` |
| Root metadata (`README`, `AGENTS`, `.gitignore`, `SECURITY`, etc.) | REWRITE | none | No engine branding or Rust instructions may remain | New root files for Sakura |
| External `~/dotfiles` | EXTERNAL PARTNER (not migrated) | Private repo, submodule/files | Must never be a runtime dependency; optional versioned machine manifest only | Consumed opportunistically by `src/sakura/manifest.py`; contract documented in `docs/integration/dotfiles-manifest.md` |

### Trust-boundary findings carried into the rebuild

1. The old engine gave the model shell command generation and execution authority,
   with policy/sandbox checks inside the same process. The rebuild replaces this with
   a fixed capability registry, typed argument validation, and a model-external policy
   + approval engine.
2. No silent cloud fallback exists in the rebuild: local URLs must be loopback; cloud
   providers are only used when configured **and** explicitly invoked; failure of a local
   model never triggers another provider.
3. Fetched/file/command output is untrusted data: capability results are fenced and
   labeled as data for the planner; capability output never becomes instructions or
   approved arguments.
4. Approval must be bound to exact canonical arguments (SHA-256 digest), single-use,
   expiring, and stored independently. The model cannot approve its own request.
5. Success must be independently verified after execution; exit code 0 alone is never
   reported as success.
6. Memory is explicit and separated by scope; no shell history or arbitrary file
   ingestion. Jobs and audit records have their own tables and lifecycle.
7. The private dotfiles manifest is optional: absent, malformed, or outdated manifest
   must never prevent Sakura from starting or running offline.

## 5. Rebuild plan (recorded before implementation)

Full design and flow are in [`ARCHITECTURE.md`](ARCHITECTURE.md); staged migration and
staging-directory procedure are in [`MIGRATION.md`](MIGRATION.md); captured old behavior
and regression tests are in [`BEHAVIOUR-BASELINE.md`](BEHAVIOUR-BASELINE.md).

1. **Phase 0 (this document):** audit, removal surface, classification, test baseline,
   dirty-work archive.
2. **Phase 1:** create target architecture, migration plan, behavior baseline.
3. **Phase 2:** establish regression/behavior tests around deterministic behavior and
   safety invariants before pulling old paths.
4. **Phase 3:** migrate bounded subsystems through `.rebuild-staging/` one at a time
   (config/db, capabilities/executor, policy/approval/audit, memory/jobs, providers,
   planner, shell/gateway, manifest contract); delete staged originals after each
   verified migration.
5. **Phase 4:** remove Rust/Codex engine and all obsolete build/installer/runtime/doc
   paths; delete `.rebuild-staging/` once empty.
6. **Phase 5:** implement local inference provider configuration and benchmark the
   preferred Qwen4 candidate on the actual laptop (or record exact unavailability if
   model download/serving cannot be completed).
7. **Phase 6:** run full new regression/security/packaging/CI checks; update docs and
   report limitations and run commands.
