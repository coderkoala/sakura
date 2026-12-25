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
     `approval_invalid` without running and notifies. A consumed approval is bound to the scheduled job that used it
     (`approvals.used_by_job`): that same job's retry attempts may reuse the exact approval, exact capability and
     exact arguments while unexpired, while a direct call or another job still sees it as used and gets
     `approval_invalid`. Plans/routines with changing steps require approval and their plan approval becomes
     per-step approvals at execution.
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

## Job-scoped approval retry fix and live smoke (25 December 2026, KDE Plasma Wayland)

A live local-model smoke in a fresh throwaway home (model verified in that home, KDE Wayland session, custom local
command, custom routine, project file and indexed document) exercised the daily "work that runs by itself" paths. It
found one gap: an approved changing capability job with `--attempts 2` failed attempt 1, rescheduled, and then attempt 2
died `approval_invalid: approval ... is not approved (status=used)` because the single-use approval had been consumed
on attempt 1.

Fix: migration 9 adds `approvals.used_by_job`; `ApprovalStore.consume(..., job_id=..., reuse_job=...)` allows reusing
an already-used approval only when `used_by_job` is this job id, the capability and args digest still match exactly,
and the approval has not expired. `Executor.execute(..., job_id=...)` is passed only by the jobs worker. Normal calls
and other job ids still get `approval_invalid`, and the approval remains single-use for everything else.
`tests/test_step7.py::JobScheduleTests.test_approved_job_retry_is_scoped_to_its_own_job_and_approval` covers same-job
retry, another job id refused, wrong digest refused, and direct reuse refused; `break_rules.py step7` now catches
24/24 rules (including the two approval-retry rules).

Live results after the fix:

1. **Project-file and document retrieval:** `sakura docs add` indexed `runbook.md` (`docs verify ok: True`); asking
   the gateway through the local `llama-cpp-local` model about `ZEPHYR-42` (project `plan.md`) and `QUASAR-9`
   (indexed `runbook.md`) returned both facts with `local sources:` showing `plan.md:3` and `runbook.md:1-4`.
2. **Named routine:** custom `release-brief` (`project.overview` + `docs.search`) ran as a durable task
   `task_c2255917542d491d`, status `succeeded`, verification `2 of 2 steps done and checked`; both `task_steps`
   had audit ids and passed verification records.
3. **Scheduled command job with retry:** `--at +2s --attempts 2 --retry-base 1s`; attempt 1 failed `command exited 1`,
   logs showed `attempt 1/2 failed; retry in 1s`, rescheduled, attempt 2 succeeded with verification passed, and the
   notification was recorded and sent to the stub `notify-send`.
4. **Scheduled approval job:** changing `local.mark` scheduled at a future due time returned `approval_required` with
   exact digest; its approval TTL was `24.0025` hours after due, source `job`; after exact CLI approval and resubmit
   with `--approval-id`, it ran at due, succeeded and verified (`marker=scheduled-approval`), approval status `used`,
   `used_by_job=job_a02f3e633a774885`.
5. **Approved job with retry (fixed):** changing `local.flaky` failed attempt 1 after consuming its approval
   (`used_by_job=job_14cdf0985ce74f86`), a direct CLI reuse attempt with the same approval was refused
   `approval_invalid`, then attempt 2 succeeded on the same job (attempts 2, verification passed, marker written);
   execution records were `failed`, `approval_invalid` (direct), `succeeded` all tied to the job/approval as expected,
   and notifications were recorded.

### Systemd units and worker live check (25 December 2026, KDE Plasma Wayland)

A fresh throwaway home used `SAKURA_SYSTEMD_DIR` pointing at a temporary unit directory (the owner's real
`~/.config/systemd/user/sakura-jobs.*` files were snapshotted by size/SHA-256 before and after and were unchanged):

- `sakura jobs systemd render --json` produced `sakura-jobs.service` (`Type=oneshot`,
  `ExecStart=/home/user/sakura/bin/sakura jobs worker --once`, `Environment=SAKURA_SYSTEMD_RUN=1`) and
  `sakura-jobs.timer` (`OnCalendar=*:*:00`, `Persistent=true`, `AccuracySec=5s`, `Unit=sakura-jobs.service`,
  `WantedBy=timers.target`).
- `sakura jobs systemd install --dry-run --json` reported both destination files and did not create the directory.
  `sakura jobs systemd install --json` created both files (mode 0644) with contents byte-identical to `render`, and
  returned the three `systemctl --user ...` next steps without running them.
- `systemd-analyze verify --man=no` on the installed temporary units exited 0 (stderr only had unrelated warnings from
  other system units on the machine).
- The worker command was taken verbatim from the installed service's `ExecStart` (`/home/user/sakura/bin/sakura jobs
  worker --once`), run with the throwaway `SAKURA_HOME`/`SAKURA_CONFIG` and `SAKURA_SYSTEMD_RUN=1` after submitting a
  due reminder `systemd worker smoke 9911`. It exited 0 with `Processed 1 job(s).`; the job reached `succeeded`,
  verification `reminder recorded in job log` passed, and the log held the reminder text.
