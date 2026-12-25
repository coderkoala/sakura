# Action ledger and trust-level view

Implemented 26 December 2026 as the next personal-assistant slice: a read-only **action
ledger** and **trust-level view** over Sakura's existing local records. No new tables or
schema changes were needed (at the time migration 17 / data bundle v9; later slices moved
the current versions to v10 / 18), and no approval, audit, undo or job record is changed
by these views. The only audit record written is the normal executor audit entry for the
view capability invocation itself.

## Action ledger

`build_action_ledger` aggregates existing records without mutating them:

- **Actions** come from the hash-chained `execution_records` audit table and are filtered
  by a local-date window plus optional `capability`, `actor` (`user`/`model`) and `status`
  filters. Each action summary has `id`, `started_at`, `finished_at`, `capability_id`,
  `actor`, `source`, `policy_decision`, `status`, `approval_id`, `verification`
  (`passed`/`message`), redacted/truncated `error`, `risk`, `mutating`,
  `approval_required`, and linked `undo` (`id`/`state`) when an undo record references
  that audit id. Raw arguments and output summaries are never included; errors and undo
  summaries pass through `redact_secrets` and control-character stripping.
- **Counts** cover total matching actions, returned count, succeeded, failed
  (`failed`/`verification_failed`), denied, approval_required
  (`approval_required`/`approval_invalid`), other, mutating and by-actor
  (`user`/`model`/`other`). Results are newest audit id first, capped by `limit` (1–200).
- **Approvals** are read directly from `approvals` (without calling `expire_stale`, so the
  view stays read-only): all-time status counts, pending requests (id, capability, actor,
  source, created_at, expires_at, args_digest, preview effect/mutates), requests created
  in the window (cap 20) and their count. Pending issues are listed first for quick
  action.
- **Undo** summarises `undo_records` counts (active/undone/failed) and active records
  (id, capability, redacted summary, created_at, action count).
- **Jobs** summarize `jobs` by state (known states plus any others) with active jobs
  (queued/scheduled/running/approval_required/paused) and recent failed jobs finished in
  the window (redacted error), plus `active_count`/`failed_count`. Job labels expose only
  capability id / `reminder` / `command: basename`, never reminder text or command args.

Window resolution (`resolve_ledger_window`):

- `on DATE` → exactly that local date (cannot combine with `days`/`since`/`until`).
- `days N` (1–365, default 7) → N local calendar days ending today (1 = today); cannot
  combine with `since`/`until`.
- `since DATE` / `until DATE` → inclusive local-date range; `until` defaults today,
  `since` defaults `until - 6 days`; start after end is refused.
- Local dates are computed by converting stored UTC timestamps to the computer's local
  timezone (`astimezone()`), matching `city_today()`.

Read-only local-only shelf capability **`ledger.actions`** with args `on?`, `days?`,
`since?`, `until?`, `capability?`, `actor?`, `status?`, `limit?` (default 50),
`approvals_only?`. Output includes `as_of`, `from_date`, `to_date`, `filters`,
`approvals_only`, `counts`, `actions`, `approvals`, `undo`, `jobs`. Verification re-runs
with the recorded `from_date`/`to_date`/`as_of` and the same filters and compares the full
payload. Preview is read-only. `approvals_only` affects the human/instant answer (and is
recorded); the structured payload carries all sections for verification.

Instant examples: `what did sakura do today` (days 1), `what did sakura do recently`,
`what did sakura do`, `action ledger`, `show action ledger`,
`what actions did sakura take`, `what is waiting for my approval` (approvals_only),
`pending approvals`, `show pending approvals`.

Human `ledger_lines` renders: title (`Action ledger — DATE (as of DATE)` or range),
action counts, one line per action with flags (`succeeded`, `verified`, approval id,
`changes data`, `undoable`/undo state, redacted error), approvals counts + pending list,
undo counts + active entries, job summary + active/recent-failed entries. `max_actions`
caps instant answers to 8 lines; CLI shows the requested limit. `approval_lines` renders
the approvals section alone.

## Trust-level view

`build_trust_payload` derives a trust level for every registered capability from its
metadata and adds history from existing records:

- **`observe`** — local read-only (`risk == {"read"}`) and not `always_approval`/`alone`:
  runs without approval for the user and local model.
- **`confirm`** — local mutating actions that require exact approval before changing data
  (for example calendar add/edit/delete, media conversion, power/brightness/sound/trash
  setters).
- **`owner_only`** — special rights, external/off-computer, destructive/irreversible or
  always-approval/`alone` capabilities (for example `shell.run`, `memory.save`,
  `service.restart`, `tidy.*`, `pdf.*`, `undo.last`, MCP/web/browser tools when present):
  exact approval every time; `alone` capabilities never run as job/task steps.

Each capability entry includes `id`, `description`, `trust_level`, sorted `risk`,
`model_local_only`, `on_shelf`, `always_approval`, `alone`, `runs_without_asking`,
`requires_approval`, audit history (`uses`, `succeeded`, `failed`, `denied`,
`approval_required`, `last_used_at`), `pending_approvals`, `approvals_used`,
`active_undo` and `active_jobs`. Entries are sorted by level order (observe, confirm,
owner_only) then id.

Payload also includes `levels` (name/description/count), `counts` (capability/level
counts plus audit/action status counts, approval counts, undo counts, jobs active/failed),
`groups` (ids per level) and `guardrails`:

- `exact_argument_digest: true`, `single_use_approvals: true`,
  `approval_ttl_seconds` from config;
- `audit_chain_ok` / `audit_records` from `AuditLog.verify_chain()`;
- current `modes` from config (`web`, `browser`, `screen`).

Read-only local-only shelf capability **`trust.levels {}`**; verified by re-running
`build_trust_payload` and comparing; preview read-only. Instant examples: `what are
sakura's trust levels`, `trust levels`, `show trust levels`,
`what can sakura do without asking`, `what can sakura do on its own`,
`what needs my approval`. `trust_lines(output, max_ids=30)` (instant uses 20) renders
level headings with capability ids, a History line and a Guardrails line.

## CLI and gateway

```text
sakura ledger [--on DATE] [--days N] [--since DATE] [--until DATE]
  [--capability ID] [--actor user|model] [--status STATUS] [--limit N]
  [--approvals] [--json]
sakura trust [--json]
```

Both run through the executor (`ledger.actions` / `trust.levels`) with provenance,
audit and verification; exit 0 on succeeded/preview, 1 otherwise. Gateway read-only:
`ledger`, `ledger today`, `ledger week`, `ledger approvals`, and `trust`; all registered
in the gateway command table and help.

## Tests and live smoke

`tests/test_ledger.py` adds **3 tests**:

- `test_action_ledger_window_filters_approvals_undo_and_jobs`: fixed audit records with
  success/denial/approval-required statuses and redacted token error; direct approval rows
  (pending/used/denied), active/undone undo records, scheduled/failed jobs; checks window
  boundaries, filters (capability/actor/status/limit), counts, redaction, approvals
  counts/pending/requests, undo/jobs summaries, human lines, window validation and
  verified capability execution with filters.
- `test_trust_payload_levels_history_guards_and_verification`: verifies level derivation
  for observe/confirm/owner-only samples, per-capability usage/approval/undo history,
  overall counts, guardrails (exact digest, single-use, TTL, audit chain, modes), human
  lines, read-only preview and verified `trust.levels`.
- `test_instant_cli_and_gateway_ledger_and_trust`: real audited action + pending approval;
  instant `what did sakura do today`, `what is waiting for my approval`,
  `pending approvals`, trust-level questions; CLI `ledger --days 1` JSON/human,
  `ledger --approvals`, filtered `--on` action, error paths, `trust` JSON/human; gateway
  `ledger`, `ledger approvals`, `trust`.

Live throwaway-home smoke (`/tmp/opencode/run_ledger_smoke.py`; temp `HOME`/`SAKURA_HOME`,
`TZ=Asia/Kathmandu`, no model; removed afterward) on 26 December 2026:

```text
do nepal.date (read action) -> succeeded verified BS date 2083-09-11
calendar add Team sync -> succeeded verified, undo active
jobs submit reminder (active scheduled) + failing /bin/false command job -> worker
  processed 1, failed job recorded
pending approval created via ApprovalStore -> apr_... calendar.edit_event
ledger --days 1 --json -> succeeded verified; window equals Kathmandu local today;
  actions [calendar.add_event succeeded mutating undoable, nepal.date succeeded];
  counts total 2 succeeded 2 mutating 1; approvals pending 1; pending list shows
  apr_... with "edit calendar event Team sync"; undo active 1;
  jobs active 1 failed 1 recent_failed job_... (false)
human ledger: Action ledger — 2026-12-26 (as of 2026-12-26), Actions..., Pending
  approvals (1), Undo active 1, Jobs active 1 failed 1, verification passed
ledger --approvals -> pending approval shown
trust --json -> succeeded verified: 82 capabilities = 64 observe + 9 confirm + 9 owner_only;
  calendar.add_event confirm, system.status observe, shell.run owner_only, memory.save
  owner_only; calendar.add_event uses 1 active_undo 1; approvals_pending 1;
  guardrails exact_argument_digest true, single_use_approvals true, TTL 600s,
  audit_chain_ok true (records), modes web/browser/screen off
trust human -> Trust levels..., Owner-only..., History..., Guardrails..., verification passed
instant "what did sakura do today" -> Action ledger with recent actions;
instant "what is waiting for my approval" -> pending approval id/effect;
instant "what are sakura's trust levels" / "what can sakura do without asking" -> trust view
read-only check: pending approvals unchanged after ledger/trust views
error paths: bad date, on+days conflict, since>until, days 0 all exit 1 with clear errors
temp home and fixtures removed; smoke_cleanup=ok
```

## Not in this slice

No user-editable trust-level overrides or auto-approval policy (the view reports the
existing fail-closed risk/approval policy; it does not loosen it), no arguments/output
viewer per audit record (details stay in `audit show`/CLI records), no per-argument
dynamic risk breakdown in the trust list, and no external/cloud reporting. Approvals are
shown by stored status (the read-only view deliberately does not run expiry cleanup);
use `approvals`/`approvals list` to reap expired requests.
