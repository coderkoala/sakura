# PA self-health checks and silent-failure detector

Implemented 26 December 2026 from the owner's personal-assistant list (`14.9 PA self-health`,
`14.13 Silent-failure detector`). `sakura self-health` / the verified read-only `pa.health`
capability answer one question: is the assistant actually alive and doing its scheduled
work? It is read-only — nothing is started, repaired or changed.

## Checks (all red/green)

1. **`jobs_timer`**: `sakura-jobs.timer` and `sakura-jobs.service` exist in the owner's
   systemd user dir and `systemctl --user show sakura-jobs.timer
   --property=LoadState,ActiveState,SubState,UnitFileState` reports loaded/active and
   enabled (enabled/enabled-runtime). Missing files or inactive/disabled timer: red with
   the exact next commands (`sakura jobs systemd install`, `systemctl --user daemon-reload
   && systemctl --user enable --now sakura-jobs.timer`).
2. **`jobs_worker`**: the jobs worker now records a heartbeat timestamp after each run
   (`jobs.worker.last_seen` in `session_state`; `JobManager.worker()` updates it for both
   `--once` and daemon modes). Green when the last heartbeat is within 180 seconds
   (`worker_max_age_seconds`); missing/stale: red, including age and hint.
3. **`model_server`**: probes the configured `primary` model role via
   `app.models.status(probe=True)`; green if available, detail gives model/provider/local
   base URL or unavailability detail; unconfigured primary is red.
4. **`embedding_server`**: same probe for the configured `embeddings` role; optional role
   unconfigured is green "not configured"; configured but unavailable is red.
5. **`jobs_overdue`**: active jobs (`queued`, `scheduled`, `approval_required`) whose
   `due_at` is more than `grace_seconds` (default 120s) in the past are overdue
   (`reason=due_not_processed`); running jobs older than their timeout + grace are
   (`reason=running_too_long`). Paused/cancelled/succeeded jobs are excluded.
6. **`jobs_failed`**: recent `failed`, `verification_failed` or `approval_invalid` jobs
   whose `finished_at`/`updated_at` is within `lookback_days` (default 7 days) are
   listed with id, kind, state, error and label. Older failures age out of the window.
7. **`reminders_delivered` silent-failure detector**: for every reminder whose due time
   has passed (excluding paused/cancelled):
   - pending in `queued`/`scheduled`/`approval_required` within grace is counted pending;
     past grace → `reminder_overdue` silent failure;
   - `failed`/`verification_failed`/`approval_invalid` → `reminder_failed`;
   - `succeeded` requires a `job_logs` row with `stream='reminder'` matching the message
     AND `verification_json.passed == true`; missing evidence → `reminder_not_delivered`;
     if notifications are expected (`notify` not false) a `notifications` row must exist,
     otherwise → `reminder_not_notified`;
   - stuck running past timeout+grace → `reminder_stuck`;
   - any other due state past grace → `reminder_not_delivered`.
   Green only when no due reminder has a silent failure; detail reports delivered/due,
   pending-within-grace and silent-failure counts.

Output includes `as_of`, overall `status` (`green`/`red`) + `ok`, `summary` green/red
counts, `active_jobs` counts by state, and `checks` with per-check `status`, `detail` and
structured items/failures. `health_lines` renders a verdict-first phone-friendly report
with `GREEN`/`RED check — detail` and indented job/failure lines.

## CLI, gateway and capability

```text
sakura self-health [--grace-seconds N] [--lookback-days N] [--json]
```

The CLI runs the `pa.health` capability through the executor (audit + independent
verification); exit 0 only when overall status is green, exit 1 when red. Gateway command
`self-health` prints the same report.

Capability `pa.health {grace_seconds?, lookback_days?}` is read-only, local-only and on the
model shelf; instant examples: `is my assistant healthy`, `check assistant health`,
`is my pa alive`, `what failed in my scheduled jobs`, `is my jobs timer running`.
Verification re-runs the checks for the recorded `as_of` with the same arguments and
compares output; red output still verifies because the check result is accurate.

## Tests and live check

`tests/test_selfhealth.py` adds 3 tests:

- fake loopback model endpoint + installed throwaway systemd units + injected systemctl
  show runner: missing worker heartbeat red; after `jobs.worker(once=True)` all 7 checks
  green; missing unit files red; inactive/disabled timer red; stale heartbeat red;
  unreachable primary/embedding endpoints red both.
- overdue queued reminder red (`jobs_overdue` + `reminder_overdue`); after worker delivery
  green (log+verification+notification); deleting notification → `reminder_not_notified`;
  deleting reminder log → `reminder_not_delivered`; failing `/bin/false` command job red in
  `jobs_failed` and aged out beyond lookback; stale running job flagged `running_too_long`
  + `reminder_stuck`.
- CLI subprocess with fake systemctl in PATH and throwaway config: green JSON/human;
  overdue reminder → exit 1 with RED report and silent failure; worker runs it → green;
  in-process capability/instant with mocked systemctl green, verified read-only.

Live throwaway smoke (temp `SAKURA_HOME`/`SAKURA_SYSTEMD_DIR`, fake local model HTTP
server on loopback and fake `systemctl` script, removed afterward) on 26 December 2026:
installed throwaway jobs units; `jobs worker --once` recorded heartbeat; `self-health
--json` green 7/7 verified; queued reminder due 2020-01-01 -> `self-health --json` exit 1,
red 5/2 with `jobs_overdue` item `due_not_processed` and
`reminders_delivered.silent_failures[0].code=reminder_overdue`; instant `is my assistant
healthy` printed RED; `jobs worker --once` delivered reminder -> green with
`1 of 1 due reminder(s) delivered`; failing `/bin/false` command job -> red 6/1 with
`jobs_failed` item `command exited 1`; temp dir and fake server cleaned up. Owner real
systemd units were not touched.
