# Spec: step 7 — work that runs by itself

## Contract

1. **Schedules with retries, pause and notification.**
   - `parse_when` accepts ISO-8601, relative forms (`+10m`, `in 2 hours`), and local clock forms (`at 22:00`,
     `22:00`, `today 18:15`, `tomorrow 9:30`, `10pm`). Naive ISO and clock forms use the computer's local time
     zone; all stored `due_at` timestamps are UTC.
   - Jobs gain migration-v8 columns `max_attempts` (1–20, default 1), `retry_base_seconds` (0–86400, default 60)
     and `pause_requested`. Failed or verification-failed attempts below `max_attempts` are rescheduled with
     exponential backoff `base * 2^(attempts-1)` capped at 3600 s, logging the attempt and preserving the error;
     success or final failure follows the normal terminal/recurring logic.
   - `jobs pause` pauses queued/scheduled jobs; on a running job it sets `pause_requested`, so after the current
     attempt finishes a would-be retry or next recurrence becomes `paused` instead of scheduled. `jobs resume`
     makes a paused job scheduled (future due) or queued (due now); cancel accepts paused.
   - Notifications are stored in the SQLite `notifications` table (`jobs notifications` lists them), not mixed
     into command output logs. They are created for terminal job outcomes and each successful recurring run,
     redacted, and suppressed by `notify=False`/`--no-notify`. When `DISPLAY`/`WAYLAND_DISPLAY` is set and
     `notify-send` is available, a desktop notification is also attempted (fixed argv, 2 s timeout, ignored on failure).
   - Scheduled capability approvals: a new pending approval gets TTL `due + 24 hours` (plus a small rounding
     slack), one run (owner decision 8). An already-approved approval expiring before the scheduled time, or less
     than 24 hours after it, is refused; an approval that expires before execution ends the job
     `approval_invalid` without running and notifies. Plans/routines with changing steps require approval and
     their plan approval becomes per-step approvals at execution.
2. **Commands on this computer, declared like remote ones.** `local.toml` (`SAKURA_LOCAL`) declares
   `[commands.NAME]` with fixed `run` argv, `changes` (default true), `check` (required for changes), optional
   `expect`, `args` regexes, `timeout_s`, `check_wait_s`, and optional `on_failure` argv. There is no shell;
   placeholders `{arg}` are validated, shell metacharacters/interpreter code flags/program placeholders are
   refused, values starting with `-`, `..` path segments or control chars are normalized out. Each becomes
   read-only `local.NAME` (changes=false) or `always_approval=True` `modify` `local.NAME` with a declaration-bound
   approval digest. Run nonzero/timeout/start error is failure; optional `on_failure` executes inside the same
   approval and its result is reported with the failure. A zero exit without check passing (and expect matching)
   raises `verification_failed`; `verify` runs the check again independently. A broken/world-writable file disables
   the whole file and is named by `sakura local`, `health`, and `error` lines.
3. **Named routines.** Built-ins `morning` (system.checkup, backup.check, project.overview), `full-disk`
   (system.checkup, disk.space path default ~) and `share` (project.overview, disk.space, tidy.sort path=...) exist
   always. `routines.toml` (`SAKURA_ROUTINES`) declares typed step templates with defaults/placeholders; invalid
   files are ignored with a problem while built-ins remain. Each routine is capability `routine.NAME` with a
   preview, one plan approval when steps need it, durable task creation/checkpoints, and audit-based verification.
   CLI `sakura routines [list|show|run|template]`, gateway `routines ...`, shell `?routine NAME key=value ...`,
   `?local NAME key=value ...`, and scheduling via `sakura jobs submit --capability routine.morning ...` all use the
   same capability/executor path. Policy treats a capability with any `always_approval` step as requiring
   approval (so plans/routines cannot bypass step approval).
