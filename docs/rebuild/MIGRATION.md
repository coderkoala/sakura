# Sakura Migration Plan and Record

This migration rebuilds `/home/user/sakura` from an Open Interpreter/Codex Rust engine
fork into a standalone local-first Sakura assistant. Git history is not rewritten and
nothing is pushed. Dirty work was captured before removal and never discarded.

## Ground rules followed

- No `git reset`, `git clean`, history rewrite, or push.
- Dirty user work preserved: all 13 pre-existing modifications were captured in
  `docs/rebuild/legacy-dirty-work.patch` and summarized in `AUDIT.md` before removal.
- Temporary in-repository staging directory `.rebuild-staging/` used for migration
  bookkeeping/components; each staged item records original path(s), dependencies and
  destination. It is emptied and removed before completion.
- Migrate one bounded subsystem at a time; run tests after each stage.
- No old engine code is renamed or preserved as a runtime/build/install path. Only
  legal `LICENSE` is retained and `NOTICE` rewritten; archived audit/diff documents are
  non-executable history.
- External `~/dotfiles` is read only through the optional versioned manifest contract;
  no private dotfiles code is imported and no runtime dependency is created.

## Stage sequence and status

| Stage | Scope | Verification | Outcome |
| --- | --- | --- | --- |
| 0 | Audit, baseline tests, file inventory, dirty-work capture | 8,718 tracked files inventoried; baseline logs | Complete |
| 1 | Design architecture, migration plan, behavior baseline | Documents written before implementation edits | Complete |
| 2 | Establish regression/security tests around deterministic behavior and boundaries | `python3 -m unittest discover -s tests -v` | Complete |
| 3 | Bounded subsystem migrations through `.rebuild-staging/` (config/db/runtime, capabilities/executor/verification, policy/approvals/audit, memory/conversations, jobs, providers/planner, namespace/gateway, manifest, shell) | Per-subsystem tests after each stage; staged originals deleted after verification | Complete |
| 4 | Remove Rust/Codex engine and all obsolete build/installer/runtime/wrapper/doc paths | `git ls-files`/filesystem checks for codex-rs, sdk, codex-cli, old scripts, Bazel/Nix/pnpm, old workflows, old docs; staging directory removed | Complete |
| 5 | Local inference config and benchmark on actual laptop | Raw benchmark results recorded in `INFERENCE-BENCHMARK.md`; no silent model substitution | Complete (see benchmark doc for limits) |
| 6 | Final regression, security-boundary, packaging, CI verification and docs | Full test command, compileall, shellcheck/bash -n, CLI smoke checks, CI workflow present | Complete |

## Staging directory procedure

`.rebuild-staging/` was created at the start of migration and held:

- `README.md` — origin/destination manifest and dependency notes for each bounded
  subsystem as it was migrated.
- `stage-status.md` — checklist of migrated subsystems and test commands run before
  deleting staged originals.
- Temporary staged copies of retainable small inputs (legal/license material and the
  dirty-work archive) while the new layout was verified.

Because the legacy engine was retired wholesale rather than partially kept, there was
no legacy runtime source moved into the new implementation. Each new bounded subsystem
(config/db, capabilities/executor, policy/approval/audit, memory/conversation, jobs,
provider/planner, namespace/gateway, manifest, shell) was implemented and tested as a
separate bounded migration before the corresponding legacy surface was deleted. After
all subsystems were verified, `.rebuild-staging/` was verified empty and removed.

## Removal surface deleted in Stage 4

- `codex-rs/` entire workspace including ignored `codex-rs/target/` build output.
- `codex-cli/`, `sdk/`, old `scripts/`, `third_party/`, `tools/argument-comment-lint/`,
  `bazel/`, `patches/`, `.codex/`, `.vscode/`, `docs-site/`, `logo/`.
- Old `.github/` workflows/actions/scripts replaced with one minimal CI workflow.
- Old `docs/` replaced with new Sakura docs plus `docs/rebuild/` and
  `docs/integration/`.
- Root Rust/Bazel/Nix/pnpm/format/docs metadata and Open Interpreter translated
  READMEs/release notes removed; new `pyproject.toml`, `README.md`, `AGENTS.md`,
  `.gitignore`, `SECURITY.md`, `NOTICE`, `scripts/install.sh`, `bin/sakura`,
  `shell/sakura.bash` added.

## Behavior migration decisions

- Old engine CLI/TUI/app-server/ACP/MCP/SDK protocols are **replaced**, not preserved;
  Sakura is shell-primary with the `sakura` CLI and `?` Bash namespace.
- Useful safety intent from dirty work (prompt before risky actions, small-context
  output budgeting, no startup network calls, local model identity) is reflected in the
  new architecture (policy/approval, bounded planner context, no telemetry, local-only
  provider defaults) without retaining Rust code.
- Existing external `~/dotfiles` scripts are not imported; only the optional
  `sakura.machine-profile` v1 contract (`schemas/machine-profile.v1.schema.json`,
  consumed from `$XDG_CONFIG_HOME/sakura/machine-profile.json`) is provided and
  consumed safely. It was aligned with the dotfiles contract via `~/.slag.workflow`.
- Local inference evaluation is recorded in `docs/rebuild/INFERENCE-BENCHMARK.md` with
  raw results under `docs/rebuild/bench-results/`: direct pinned llama.cpp v1.2.0
  loaded the preferred Qwen4 Q4_K_M split GGUF blobs in a neutral Sakura model store;
  IQ4_XS/IQ3_XXS registry digests/sizes recorded but not pulled/benchmarked (no
  substitution). Follow-up directive removed the third-party model-manager provider
  entirely from active Sakura code/config/examples/tests/docs; direct `llama.cpp`
  (`llama_cpp`) and a generic local OpenAI-compatible endpoint are the only local
  provider types. A five-profile direct llama.cpp matrix (8K default, 16K explicit,
  CPU-MoE, 6-thread, MTP) was measured: 6/6 typed tool tasks validated and 6/6 passed
  policy/verification on every profile.
- Follow-up host cleanup (after explicit agreement with the external dotfiles
  session): host Ollama service/unit/drop-in, `/usr/local/bin/ollama`,
  `/usr/local/lib/ollama`, `/usr/share/ollama`, and the `ollama` user/group were
  removed. Preserved model bytes remain in the neutral store
  `~/.local/share/sakura/models/qwen4/` (Qwen4 split GGUFs + mmproj) and
  `~/.local/share/dotfiles-llm/models/qwen3-embedding-0.6b.gguf`; the external
  dotfiles rollback manifest is owned by that repository. ~101 GiB reclaimed.
  `~/dotfiles` itself was not edited here.

## Final verification and state

- `.rebuild-staging/` was emptied and removed at completion (verified absent).
- New implementation under `src/sakura/`, tests under `tests/` (48 passing tests),
  shell integration under `shell/sakura.bash`, schemas/examples, docs under `docs/`.
- `python3 -m compileall -q src tests scripts`, `PYTHONPATH=src python3 -m unittest discover
  -s tests -v` (48 tests OK), `bash -n` + `shellcheck` on shell integration/installer,
  offline CLI smoke checks, `scripts/install.sh` temp-home install, and wheel build
  all verified successfully.
- Legacy engine/install/build/CI/docs paths absent from the working tree;
  `git diff` shows only intentional deletions/replacements/new files; no history
  rewrite and no push. External `~/dotfiles` and host-installed tools were not modified.
