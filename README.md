# Sakura

Sakura is a local-first personal assistant with a shell-primary interface. It is not a
full-screen TUI, terminal emulator, or coding-agent engine. It works with every LLM
server stopped: deterministic typed capabilities, discovery, the interactive gateway,
memory, persistent jobs and audit records are local Python + SQLite functionality. `?sakura` sessions are held in memory only; only `remember` notes (and explicitly saved/imported records) persist.

The canonical command is **`sakura`**. The single assistant namespace in Bash is **`?`**:

```bash
?sysadmin restart nginx            # typed service.restart (approval required)
?music convert podcast.mp3 to opus # typed media.convert (fixed argv, verified)
?files find large PDFs             # read-only typed files.search
?git status                        # read-only typed git.status
? ssh to staging, then deploy abc1234   # commands you declared for other computers, approved once
make 2>&1 | ? why did this fail    # the local model reads what a command said; no line of it is ever run
?sakura                            # discoverable interactive gateway
sakura                             # same gateway
```

Models are optional planners. They can select a registered capability and propose typed
arguments; they never receive arbitrary shell, SQL, filesystem or network authority.
Risky actions require approval bound to the exact canonical arguments (SHA-256 digest,
single-use, expiring), and success requires independent verification, not exit code 0.
Optional model asks stream answer tokens live with visible TTFT, inclusive per-call/overall
deadlines and prompt Ctrl-C cancellation (CLI and gateway). Durable multi-step tasks
orchestrate static typed capability steps with SQLite checkpoints, resume/interrupted
retry, pause/cancel and exact-argument approval pauses (`sakura tasks ...`). The gateway holds a
conversation, keeps the notes you ask it to, shows what the model is doing while it works, and puts
anything that would change something behind `approve`. Other computers are reached over `ssh`, only with
commands you declared in `remote.toml`; "ssh to X, then Y, then deploy" is one plan with one approval, and
each step counts only when its own check passes. It can look things up on the web through your own search service, and use a
visible browser window next to you, where every press and every text needs your approval; both are off until you turn them on. It can use the tools of
MCP servers that you declared in `mcp.toml` and whose tools you have looked at. Everyday questions about this computer, files,
notes, dates, times, units and arithmetic can be answered instantly without a model through read-only capabilities; one
unexplained word hands the question to the model, and `sakura ask` always asks the model. The local model can also use
``calc.run` for exact arithmetic, dates and statistics in a child behind a kernel wall (no files, programs or network; 3 s,
400 MB, 4 KB output); cloud models never get it. A model that is off is named at once with examples that work without it,
and an installed local llama.cpp service is started once; with web search off, a question that needs current facts gets
`Search words:` instead of a guess, while `?why`, `?recap` and one-line `?status` explain what happened locally. Before a local answer,
Sakura also searches normal notes, indexed documents and project files (path, line, date) and shows the local sources; a
model-suggested note is saved only after approval, `remember this` saves the previous answer as a search-only note,
`?continue` resumes the last conversation, `remember secret` stores credentials age-encrypted in the dotfiles secrets
store (never in `sakura.db` or model context), and `[assistant]` sets style, English/Nepali language, active projects and a default persona. Installed local personas/skills (`~/.agents/skills`, `~/.config/sakura/personas`) are listed and selected with `?persona` or used for one ask with `sakura ask --persona NAME`; only the local model prompt receives the selected persona (cloud never does), legacy external-tool sections are stripped, and persona text never overrides Sakura's rules or approvals.
Read-only check-ups (`?checkup`, `?disk`, `?backup`, `?project`, `?log`, `?compare`) give a verdict first, at most five findings and a next step, check whether a backup can be read, and compare documents or spreadsheets without changing anything. An explicit local contacts store (`sakura contacts`, schema migration 10) keeps people, aliases, emails, phones, timezone/language, reply latency, private notes, birthdays and reach-out cadences; `who is Priya`, `what is Priya's email` and `who should I reach out to` answer through verified local-only read capabilities. Drafts wait in a local outbox (`sakura drafts`, migration 11) with pre-send checks for missing attachments/links, unresolved placeholders, relative-date slips, recipient typos/reply-all and exact-body-hash approval; `sakura data export` v3 includes contacts and drafts. A private local ICS calendar (`sakura calendar`) finds free slots inside working hours around events and buffers (`when am I free for 90 minutes next week`), and adds/edits/deletes events with previews, model exact approval bound to the calendar file hash, no invitations, and undo. A reply-debt tracker (`sakura waiting`) shows unanswered questions with age/overdue and makes nudge drafts in the outbox, while commitment extraction (`sakura commitments extract|accept`) suggests tasks/deadlines from explicit text and saves only on explicit accept; a renewals/document-expiry radar (`sakura renewals`) tracks explicit metadata with per-kind lead times and document pointers without ever reading document contents; a local mail index/triage queue (`sakura mail`) imports explicit `.eml`/manual messages and groups unread mail into needs-you/waiting/FYI/junk with reasons and no network/account access; a unified capture inbox (`sakura capture`, `sakura hotkey --capture`) saves quick text and triages it into commitments, reminders, notes, ICS events or expenses; `sakura self-health` checks the assistant itself (jobs timer/worker heartbeat, model/embedding endpoints, overdue/failed jobs, reminder delivery/silent failures) with a verified read-only `pa.health` capability; a local Nepal layer (`sakura nepal`) converts/formats Bikram Sambat dates in English and Nepali, lists Nepal festivals/holidays with lead-up windows from a curated local BS 2083–2084 calendar, and schedules lead-up reminders into jobs; explicit folder watchers (`sakura watchers`) scan declared local folders with metadata only and keep a verified inbox of new/changed/missing files; local goals with progress updates (`sakura goals`) and a deterministic weekly review (`sakura review weekly`) pull together goals, commitments, waiting replies, renewals, captures, watched folders and calendar; a read-only action ledger (`sakura ledger`) shows what Sakura did from audit/approval/undo/jobs records and `sakura trust` shows observe/confirm/owner-only capability trust levels with usage history; explicit local wellbeing check-ins (`sakura wellbeing`) record mood/energy/sleep/stress and give deterministic trend summaries with previous-window deltas; explicit local voice/phone transcripts (`sakura voice`) import text/SRT/VTT or stdin, optionally transcribe an audio file through a configured loopback speech server without storing audio, record a confirmed bounded microphone memo via pw-record/parecord/arecord (WAV kept only with `--out`), clean captions, and offer deterministic action suggestions accepted one at a time into commitments, reminders, notes, events or expenses; a read-only deterministic daily brief (`sakura brief`, `brief.daily`) aggregates calendar, reminders, commitments, goals, waiting, renewals, mail, captures, watchers, wellbeing and pending approvals; a read-only spending summary (`sakura spending`, `spending.summary`) groups local expenses by currency with today/previous-period comparisons, largest expense and recent entries; a local Discord worker scaffold (`sakura discord`, outward identity `mewa`, configurable disappointed persona) polls allowlisted channels through the official bot REST API and either drafts replies into the local outbox or auto-sends them through the bot API, with loop prevention, rate limits, dedupe, audit and systemd unit rendering; `sakura data export` v11 includes all of them. A read-only `sakura privacy` view (`privacy.status`) reports storage modes, sensitive-data counts, age secret-store status, egress modes/providers, approval/audit guardrails and plain-language boundaries; `sakura data export --out F --encrypt --recipient age1...` writes the bundle as an owner-only age ciphertext, and `data verify`/`restore --identity PATH` decrypt it only in memory.
Tidying (`?tidy sort|clean|convert`, `?pdf merge|split`) always previews, requires exact approval bound to the current plan, verifies afterwards, deletes only to the Trash, and records undo; `?undo` (or `sakura undo`) takes back the last undoable change.
At a terminal prompt **Ctrl+O** opens the reasoning panel (on by default): cycle reasoning display `summary/full/off` or request effort (`default/none/minimal/low/medium/high`), also configurable with `[gateway] reasoning`, `[gateway] control_o`, `[assistant] reasoning_effort` and `?reasoning`.
Work can run by itself: jobs support local clock times/timezones, automatic retries with backoff, pause/resume and local notifications; commands on this computer can be declared in `local.toml` with checks/on_failure and exact approval; named routines (`morning`, `full-disk`, `share`, plus `routines.toml`) run durable task plans and can be scheduled as jobs. MCP servers keep their typed tools and may ask their own form-mode questions on a Sakura card; the browser tools are tuned to follow exact control names and quoted text. Interactive Bash shares only the last command and exit code for `?why`/local questions (never output); a free-form `shell.run` exists for local models with exact approval every single time and cannot be scheduled; `sakura remote fleet` gives a read-only verdict-first report across declared computers; `sakura browser sync reddit.com` pulls one site's sign-ins. `sakura ask --conversation ID|last` continues a saved conversation from the CLI, and instant answers convert clock times between time zones. Optional `screen.read` OCR captures the active window or whole screen with exact approval every time (no image kept, off by default); `sakura hotkey` opens a quick-prompt/status/approval window (Ctrl+Alt+Space instructions built in). In pipes and scripts it prints plain text with
ASCII cards and provenance labels (deterministic capability, local/explicit-cloud model,
tool/verification/doc/memory source). Persistent named sessions add opt-in
capability ceilings, per-ask/per-task call budgets and sliding-window rate limits that
cannot be expanded or reset by models (`sakura session ...`). Local inference stays local;
there is no silent cloud fallback. Local data storage is
owner-only (`0700` dirs / `0600` config, DB and exports), memories support provenance,
opt-in expiry and sensitive hiding, and explicit prune/delete uses secure deletion. An
explicitly granted local document index provides cited search (FTS5 plus optional
loopback-only embeddings, local planner only). See `docs/USAGE.md`, `sakura data verify`
and `sakura docs verify`.

## Quickstart

Requirements: Linux/macOS with Python >= 3.11 (stdlib only; SQLite with FTS5).

```bash
./scripts/install.sh               # link ~/.local/bin/sakura and install bash integration
source ~/.config/sakura/sakura.bash
sakura health                      # installation, storage, roles, tools, optional manifest
sakura diagnostics                 # redacted local diagnostics bundle (stdout; --out FILE = 0600)
sakura manifest bridge             # read-only typed bridge for manifest commands/namespaces
sakura eval                        # offline safety and reliability checks
sakura                             # interactive gateway (offline-capable)
```

Or run straight from the checkout without installing:

```bash
./bin/sakura capabilities
./bin/sakura status
./bin/sakura dispatch -- ?files find large PDFs
```

Optional LLM planning uses direct pinned llama.cpp (`127.0.0.1:8080/v1`) as the local
model backend, with a generic local OpenAI-compatible endpoint (`127.0.0.1:8081/v1`)
for auxiliary roles such as embeddings/speech. The default preferred candidate is
`huihui_ai/Qwen4-abliterated:35b-a3b-UD-IQ3_XXS` with the `expert-cache-8k` profile
(measured fastest on this 30.65 GiB RAM / 8 GiB VRAM laptop; Q4_K_M/IQ4_XS remain
selectable catalog alternatives; never silently substituted). Optional user-level
systemd management is available through `sakura models service render|install|status|
start|stop|...` (strict local paths, loopback-only unit, explicit lifecycle, no
downloads). Local model packages are verified fail-closed via `sakura models verify`
(exact shard/projector SHA-256 + byte sizes + license metadata cached in SQLite,
fingerprint-checked before `ask` and service install/start/restart; digest in
`health`, model calls and audit details). See [docs/USAGE.md](docs/USAGE.md) for
configuration, model roles, redacted `sakura diagnostics` bundles, Aider compatibility and
exact commands.

## Architecture and rebuild record

- [docs/rebuild/AUDIT.md](docs/rebuild/AUDIT.md) — pre-edit audit, subsystem classification
  and complete Rust/Codex removal surface; [FILE-INVENTORY.tsv](docs/rebuild/FILE-INVENTORY.tsv)
  accounts for every tracked file from the old repository.
- [docs/rebuild/ARCHITECTURE.md](docs/rebuild/ARCHITECTURE.md) — module map, execution-flow
  maps, capability/policy/approval/verification contract, SQLite schema and trust boundaries.
- [docs/rebuild/MIGRATION.md](docs/rebuild/MIGRATION.md) — staged migration and staging log.
- [docs/rebuild/BEHAVIOUR-BASELINE.md](docs/rebuild/BEHAVIOUR-BASELINE.md) — pre-edit test/behavior
  baseline and replacement regression contract.
- [docs/rebuild/INFERENCE-BENCHMARK.md](docs/rebuild/INFERENCE-BENCHMARK.md) — local hardware
  discovery, Qwen4 candidate/quantisation facts and direct llama.cpp backend benchmark results.
- [docs/rebuild/CAPABILITY-BENCHMARK.md](docs/rebuild/CAPABILITY-BENCHMARK.md) — live typed
  capability, policy, verification and safety-boundary gate through the real planner/executor.
- [docs/rebuild/PROFILE-SWEEP.md](docs/rebuild/PROFILE-SWEEP.md) — broad MoE/quantisation/profile
  sweep and the IQ3_XXS + expert-cache-8k default decision.
- [docs/rebuild/REQUIREMENTS.md](docs/rebuild/REQUIREMENTS.md) — interactive requirement backlog,
  research sources and per-requirement decisions.
- [docs/USAGE.md](docs/USAGE.md) — CLI/config/jobs/memory/shell reference and exact test/lint/run/debug/benchmark commands.
- [docs/integration/dotfiles-manifest.md](docs/integration/dotfiles-manifest.md) — optional,
  versioned machine-profile contract (`sakura.machine-profile` v1); Sakura works without it.
- [docs/integration/atuin-blesh.md](docs/integration/atuin-blesh.md) — optional Atuin/ble.sh
  integration, load order, history/keybinding ownership and `sakura shell status` diagnostics.

## Tests

```bash
PYTHONPATH=src python3 -m unittest discover -s tests -v
python3 -m compileall -q src tests
bash -n shell/sakura.bash scripts/install.sh
shellcheck shell/sakura.bash scripts/install.sh
```

License: Apache-2.0 (see [LICENSE](LICENSE)).
