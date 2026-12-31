"""PA self-health checks and silent-failure detection.

Read-only verdict-first checks for the assistant itself: jobs timer installation/state, jobs
worker heartbeat freshness, primary/embedding model endpoints, overdue or stuck jobs,
recent failed jobs, and due reminder delivery (job log + verification + notification).
Nothing is started or repaired here; red checks say what is wrong and the next command.
"""

from __future__ import annotations

import subprocess
from datetime import datetime, timedelta, timezone
from typing import Any, Callable

from .plural import many
from .capabilities import ArgSpec, Capability, CapabilityContext, CapabilityError
from .verify import VerificationResult

TIMER_UNIT = "sakura-jobs.timer"
SERVICE_UNIT = "sakura-jobs.service"
WORKER_MAX_AGE_SECONDS = 180
OVERDUE_GRACE_SECONDS = 120
FAILED_LOOKBACK_DAYS = 7
FAILED_STATES = ("failed", "verification_failed", "approval_invalid")
CHECK_ORDER = (
    "jobs_timer", "jobs_worker", "model_server", "embedding_server",
    "jobs_overdue", "jobs_failed", "reminders_delivered",
)


def _utc(value: datetime | None = None) -> datetime:
    current = value or datetime.now(timezone.utc)
    if current.tzinfo is None:
        current = current.replace(tzinfo=timezone.utc)
    return current.astimezone(timezone.utc)


def _parse_iso(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip()
    if text.endswith(("Z", "z")):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _systemctl_show(argv: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        argv, capture_output=True, text=True, check=False, timeout=3,
    )


def _timer_check(app: Any, runner: Callable[[list[str]], Any] | None) -> dict[str, Any]:
    directory = app.paths.systemd_user_dir
    timer_file = directory / TIMER_UNIT
    service_file = directory / SERVICE_UNIT
    installed = timer_file.is_file() and service_file.is_file()
    base = {
        "installed": installed,
        "directory": str(directory),
        "timer_file": str(timer_file),
        "service_file": str(service_file),
    }
    if not installed:
        missing = [name for name, path in ((TIMER_UNIT, timer_file), (SERVICE_UNIT, service_file)) if not path.is_file()]
        return {
            **base,
            "status": "red",
            "active": False,
            "enabled": False,
            "detail": f"jobs timer not installed (missing {', '.join(missing)}); run: sakura jobs on",
        }
    runner = runner or _systemctl_show
    argv = [
        "systemctl", "--user", "show", TIMER_UNIT,
        "--property=LoadState,ActiveState,SubState,UnitFileState",
    ]
    try:
        result = runner(argv)
    except Exception as exc:
        return {
            **base,
            "status": "red",
            "active": False,
            "enabled": False,
            "detail": f"could not ask systemctl about {TIMER_UNIT}: {exc}",
        }
    if getattr(result, "returncode", 1) != 0:
        error = (getattr(result, "stderr", "") or "").strip().splitlines()
        return {
            **base,
            "status": "red",
            "active": False,
            "enabled": False,
            "detail": f"systemctl --user show {TIMER_UNIT} failed: {error[0] if error else 'exit ' + str(getattr(result, 'returncode', '?'))}",
        }
    values = dict(
        line.strip().split("=", 1) for line in (getattr(result, "stdout", "") or "").splitlines() if "=" in line
    )
    active = values.get("ActiveState") == "active"
    enabled = values.get("UnitFileState") in ("enabled", "enabled-runtime")
    load_state = values.get("LoadState", "")
    sub_state = values.get("SubState", "")
    ok = active and enabled and load_state in ("loaded", "")
    if ok:
        detail = f"{TIMER_UNIT} is active ({sub_state or 'waiting'}) and enabled"
    else:
        detail = (
            f"{TIMER_UNIT} is not ready: LoadState={load_state or '?'} "
            f"ActiveState={values.get('ActiveState', '?')} SubState={sub_state or '?'} "
            f"UnitFileState={values.get('UnitFileState', '?')}; run: sakura jobs on"
        )
    return {
        **base,
        "status": "green" if ok else "red",
        "active": active,
        "enabled": enabled,
        "load_state": load_state,
        "active_state": values.get("ActiveState", ""),
        "sub_state": sub_state,
        "unit_file_state": values.get("UnitFileState", ""),
        "detail": detail,
    }


def _worker_check(app: Any, now: datetime, max_age_seconds: int) -> dict[str, Any]:
    last_text = app.jobs.worker_last_seen()
    last = _parse_iso(last_text)
    if last is None:
        return {
            "status": "red",
            "last_seen": last_text,
            "age_seconds": None,
            "detail": "no jobs worker run recorded; run: sakura jobs worker --once (or enable the timer)",
        }
    age = int((now - last).total_seconds())
    ok = age <= max_age_seconds
    if ok:
        detail = f"worker last ran {max(age, 0)}s ago (limit {max_age_seconds}s)"
    else:
        detail = (
            f"worker last ran {age}s ago (limit {max_age_seconds}s); timer/worker may be stopped: "
            "systemctl --user status sakura-jobs.timer"
        )
    return {
        "status": "green" if ok else "red",
        "last_seen": last_text,
        "age_seconds": age,
        "max_age_seconds": max_age_seconds,
        "detail": detail,
    }


def timer_is_off(app: Any, runner: Callable[[list[str]], Any] | None = None) -> str | None:
    """Why nothing would come at its time, and what to type. None when the timer is on, or something else runs the worker."""
    if _worker_check(app, _utc(), WORKER_MAX_AGE_SECONDS)["status"] == "green":
        return None
    timer = _timer_check(app, runner)
    if timer["active"]:
        return None
    return "the timer that looks once a minute is off. To switch it on: sakura jobs on"


def switch_timer_on(app: Any, run: Callable[..., Any] = subprocess.run) -> str | None:
    """What makes reminders come: a timer of the owner's own systemd. What went wrong, or None."""
    try:
        app.jobs.install_systemd()
        for argv in (["daemon-reload"], ["enable", "--now", TIMER_UNIT]):
            done = run(["systemctl", "--user", *argv], capture_output=True, text=True, timeout=20, check=False)
            if done.returncode:
                return done.stderr.strip()[:300] or f"systemctl --user {' '.join(argv)} failed"
    except (OSError, subprocess.SubprocessError) as exc:
        return str(exc)[:300]
    return None


def _role_check(app: Any, role: str, statuses: dict[str, Any], error: str = "") -> dict[str, Any]:
    configured = bool(app.config.roles.get(role))
    if not configured:
        return {
            "status": "green",
            "configured": False,
            "role": role,
            "available": False,
            "detail": f"{role} role is not configured (optional)",
        }
    status = statuses.get(role)
    if status is None:
        return {
            "status": "red",
            "configured": True,
            "role": role,
            "available": False,
            "detail": f"{role} role could not be checked: {error or 'no status'}",
        }
    available = bool(status.available)
    detail = (
        f"{status.model} reachable at {status.base_url} ({status.provider_id})"
        if available
        else f"{status.model} unavailable at {status.base_url}: {status.detail}"
    )
    return {
        "status": "green" if available else "red",
        "configured": True,
        "role": role,
        "available": available,
        "model": status.model,
        "provider_id": status.provider_id,
        "provider_type": status.provider_type,
        "base_url": status.base_url,
        "locality": status.locality,
        "detail": detail,
    }


def _model_checks(app: Any, timeout_s: float) -> tuple[dict[str, Any], dict[str, Any]]:
    try:
        statuses = {item.role: item for item in app.models.status(probe=True, timeout_s=timeout_s)}
        error = ""
    except Exception as exc:
        statuses = {}
        error = str(exc)
    return (
        _role_check(app, "primary", statuses, error),
        _role_check(app, "embeddings", statuses, error),
    )


def _job_label(job: dict[str, Any]) -> str:
    payload = job.get("payload") or {}
    kind = job.get("kind", "job")
    if kind == "reminder":
        return "reminder: " + str(payload.get("message") or "")[:120]
    if kind == "capability":
        return "capability: " + str(payload.get("capability_id") or "")
    if kind == "command":
        argv = payload.get("argv") or []
        return "command: " + " ".join(str(part) for part in argv[:3])
    return str(kind)


def _overdue_check(app: Any, jobs: list[dict[str, Any]], now: datetime, grace_seconds: int) -> dict[str, Any]:
    items: list[dict[str, Any]] = []
    timeout_s = float(getattr(app.jobs, "default_timeout_s", 300.0) or 300.0)
    for job in jobs:
        state = job.get("state")
        if state in ("queued", "scheduled", "approval_required"):
            due = _parse_iso(job.get("due_at"))
            if due is None or due > now:
                continue
            overdue = int((now - due).total_seconds())
            if overdue > grace_seconds:
                items.append({
                    "id": job["id"],
                    "kind": job.get("kind", ""),
                    "state": state,
                    "reason": "due_not_processed",
                    "due_at": job.get("due_at"),
                    "overdue_seconds": overdue,
                    "label": _job_label(job),
                })
        elif state == "running":
            started = _parse_iso(job.get("started_at"))
            if started is None:
                continue
            age = (now - started).total_seconds()
            if age > timeout_s + grace_seconds:
                items.append({
                    "id": job["id"],
                    "kind": job.get("kind", ""),
                    "state": state,
                    "reason": "running_too_long",
                    "started_at": job.get("started_at"),
                    "overdue_seconds": int(age - timeout_s),
                    "label": _job_label(job),
                })
    items.sort(key=lambda item: (item.get("due_at") or item.get("started_at") or "", item["id"]))
    return {
        "status": "red" if items else "green",
        "count": len(items),
        "items": items,
        "detail": f"{len(items)} overdue or stuck jobs" if items else "no overdue or stuck jobs",
    }


def _failed_check(jobs: list[dict[str, Any]], now: datetime, lookback_days: int) -> dict[str, Any]:
    cutoff = now - timedelta(days=max(0, lookback_days))
    items: list[dict[str, Any]] = []
    for job in jobs:
        if job.get("state") not in FAILED_STATES:
            continue
        when = _parse_iso(job.get("finished_at") or job.get("updated_at"))
        if when is None or when < cutoff:
            continue
        items.append({
            "id": job["id"],
            "kind": job.get("kind", ""),
            "state": job.get("state"),
            "finished_at": job.get("finished_at") or job.get("updated_at"),
            "error": job.get("error") or "",
            "label": _job_label(job),
        })
    items.sort(key=lambda item: (item.get("finished_at") or "", item["id"]), reverse=True)
    return {
        "status": "red" if items else "green",
        "count": len(items),
        "items": items,
        "lookback_days": lookback_days,
        "detail": f"{many(len(items), 'failed job')} in last {many(lookback_days, 'day')}" if items else f"no failed jobs in last {many(lookback_days, 'day')}",
    }


def _reminder_check(
    app: Any, jobs: list[dict[str, Any]], now: datetime, grace_seconds: int
) -> dict[str, Any]:
    due_count = 0
    ok_count = 0
    pending = 0
    failures: list[dict[str, Any]] = []
    timeout_s = float(getattr(app.jobs, "default_timeout_s", 300.0) or 300.0)
    for job in jobs:
        if job.get("kind") != "reminder":
            continue
        due = _parse_iso(job.get("due_at"))
        if due is None or due > now:
            continue
        state = job.get("state")
        if state in ("paused", "cancelled"):
            continue
        due_count += 1
        overdue = int((now - due).total_seconds())
        if state in ("queued", "scheduled", "approval_required"):
            if overdue > grace_seconds:
                failures.append({
                    "id": job["id"], "code": "reminder_overdue", "state": state,
                    "due_at": job.get("due_at"), "overdue_seconds": overdue,
                    "message": f"reminder due {job.get('due_at')} has not run ({overdue}s overdue)",
                })
            else:
                pending += 1
        elif state in ("failed", "verification_failed", "approval_invalid"):
            failures.append({
                "id": job["id"], "code": "reminder_failed", "state": state,
                "due_at": job.get("due_at"),
                "message": f"reminder failed ({job.get('error') or state})",
            })
        elif state == "succeeded":
            payload = job.get("payload") or {}
            message = str(payload.get("message") or "")
            logs = app.jobs.logs(job["id"])
            logged = any(row.get("stream") == "reminder" and row.get("line") == message for row in logs)
            verification = job.get("verification") or {}
            verified = verification.get("passed") is True
            if not (message and logged and verified):
                failures.append({
                    "id": job["id"], "code": "reminder_not_delivered", "state": state,
                    "due_at": job.get("due_at"),
                    "message": "reminder marked succeeded but its reminder log/verification is missing",
                })
                continue
            notify_expected = payload.get("notify", True) is not False
            if notify_expected:
                count = int(app.db.conn.execute(
                    "SELECT COUNT(*) FROM notifications WHERE job_id = ?", (job["id"],)
                ).fetchone()[0])
                if count == 0:
                    failures.append({
                        "id": job["id"], "code": "reminder_not_notified", "state": state,
                        "due_at": job.get("due_at"),
                        "message": "reminder ran but no local notification record exists",
                    })
                    continue
            ok_count += 1
        elif state == "running":
            started = _parse_iso(job.get("started_at"))
            if started is not None and (now - started).total_seconds() > timeout_s + grace_seconds:
                failures.append({
                    "id": job["id"], "code": "reminder_stuck", "state": state,
                    "due_at": job.get("due_at"),
                    "message": "reminder is still marked running past its timeout",
                })
            else:
                pending += 1
        elif overdue > grace_seconds:
            failures.append({
                "id": job["id"], "code": "reminder_not_delivered", "state": state,
                "due_at": job.get("due_at"),
                "message": f"due reminder is in state {state}",
            })
    detail = f"{ok_count} of {many(due_count, 'due reminder')} delivered"
    if pending:
        detail += f", {pending} pending within grace"
    if failures:
        detail += f", {many(len(failures), 'silent failure')}"
    return {
        "status": "red" if failures else "green",
        "due_count": due_count,
        "ok_count": ok_count,
        "pending_count": pending,
        "silent_failure_count": len(failures),
        "silent_failures": failures,
        "detail": detail,
    }


def collect_pa_health(
    app: Any,
    *,
    now: datetime | None = None,
    runner: Callable[[list[str]], Any] | None = None,
    model_timeout_s: float = 0.8,
    grace_seconds: int = OVERDUE_GRACE_SECONDS,
    lookback_days: int = FAILED_LOOKBACK_DAYS,
    worker_max_age_seconds: int = WORKER_MAX_AGE_SECONDS,
) -> dict[str, Any]:
    current = _utc(now)
    grace_seconds = max(0, int(grace_seconds))
    lookback_days = max(0, int(lookback_days))
    worker_max_age_seconds = max(1, int(worker_max_age_seconds))
    timer = _timer_check(app, runner)
    worker = _worker_check(app, current, worker_max_age_seconds)
    model_server, embedding_server = _model_checks(app, model_timeout_s)
    jobs = app.jobs.list(limit=100000)
    overdue = _overdue_check(app, jobs, current, grace_seconds)
    failed = _failed_check(jobs, current, lookback_days)
    reminders = _reminder_check(app, jobs, current, grace_seconds)
    checks = {
        "jobs_timer": timer,
        "jobs_worker": worker,
        "model_server": model_server,
        "embedding_server": embedding_server,
        "jobs_overdue": overdue,
        "jobs_failed": failed,
        "reminders_delivered": reminders,
    }
    green = sum(1 for item in checks.values() if item["status"] == "green")
    red = len(checks) - green
    counts: dict[str, int] = {}
    for job in jobs:
        state = str(job.get("state") or "")
        counts[state] = counts.get(state, 0) + 1
    return {
        "as_of": current.isoformat(timespec="seconds"),
        "status": "green" if red == 0 else "red",
        "ok": red == 0,
        "summary": {"green": green, "red": red},
        "active_jobs": {
            key: counts.get(key, 0)
            for key in ("queued", "scheduled", "running", "approval_required", "paused")
        },
        "checks": checks,
    }


def health_lines(output: dict[str, Any]) -> list[str]:
    status = str(output.get("status", "red")).upper()
    summary = output.get("summary") or {}
    lines = [
        f"PA self-health: {status} ({summary.get('green', 0)} green, {summary.get('red', 0)} red) at {output.get('as_of', '-')}"
    ]
    checks = output.get("checks") or {}
    for name in CHECK_ORDER:
        check = checks.get(name) or {"status": "red", "detail": "missing check"}
        lines.append(f"{str(check.get('status', 'red')).upper()} {name} — {check.get('detail', '')}")
        if name == "jobs_overdue":
            for item in check.get("items") or []:
                lines.append(
                    f"  - {item['id']} [{item.get('state')}] {item.get('label')} — "
                    f"{item.get('reason')} ({item.get('overdue_seconds')}s)"
                )
        elif name == "jobs_failed":
            for item in check.get("items") or []:
                lines.append(
                    f"  - {item['id']} [{item.get('state')}] {item.get('label')} — {item.get('error') or 'failed'}"
                )
        elif name == "reminders_delivered":
            for item in check.get("silent_failures") or []:
                lines.append(f"  - {item['id']} [{item.get('code')}] — {item.get('message')}")
    return lines


def _app(ctx: CapabilityContext) -> Any:
    app = getattr(ctx, "app", None)
    if app is None:
        raise CapabilityError("self-health needs the running Sakura app context")
    return app


def _health_preview(args: dict[str, Any], ctx: CapabilityContext) -> dict[str, Any]:
    return {
        "mutates": False,
        "grace_seconds": args["grace_seconds"],
        "lookback_days": args["lookback_days"],
        "effect": "read-only PA self-health: timer, worker heartbeat, model/embedding endpoints, overdue/failed jobs and reminder delivery",
    }


def _health_run(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
    app = _app(ctx)
    now = datetime.now(timezone.utc).replace(microsecond=0)
    return collect_pa_health(
        app, now=now, grace_seconds=args["grace_seconds"], lookback_days=args["lookback_days"]
    )


def _health_verify(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> VerificationResult:
    app = _app(ctx)
    when = _parse_iso(output.get("as_of"))
    if when is None:
        return VerificationResult(False, "self-health output has no valid as_of", {})
    fresh = collect_pa_health(
        app, now=when, grace_seconds=args["grace_seconds"], lookback_days=args["lookback_days"]
    )
    if fresh != output:
        return VerificationResult(False, "self-health state changed during the check", {})
    if fresh["status"] == "green":
        return VerificationResult(True, "PA self-health checks are green", {"status": "green"})
    return VerificationResult(
        True,
        f"PA self-health has {many(fresh['summary']['red'], 'red check')}",
        {"status": "red", "red": fresh["summary"]["red"]},
    )


def _health_answer(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> list[str]:
    return health_lines(output)


def health_capabilities() -> list[Capability]:
    return [
        Capability(
            id="pa.health",
            description="Check the assistant's own health: jobs timer/worker, model/embedding endpoints, overdue/failed jobs and reminder delivery.",
            args={
                "grace_seconds": ArgSpec("int", "minutes/seconds grace before a due job counts as overdue", default=OVERDUE_GRACE_SECONDS, min_value=0, max_value=86400),
                "lookback_days": ArgSpec("int", "how many days of failed jobs to report", default=FAILED_LOOKBACK_DAYS, min_value=0, max_value=365),
            },
            risk=frozenset({"read"}),
            permission="read-only PA self-health and job/reminder checks",
            idempotency="read-only; safe to retry",
            rollback="none needed (read-only)",
            preview_fn=_health_preview,
            run_fn=_health_run,
            verify_fn=_health_verify,
            timeout_s=20.0,
            examples=(
                ("is my assistant healthy", {}),
                ("check assistant health", {}),
                ("is my pa alive", {}),
                ("what failed in my scheduled jobs", {}),
                ("is my jobs timer running", {}),
            ),
            on_shelf=True,
            phrases=("self-health", "assistant health", "pa health", "silent failure", "reminders"),
            answer_fn=_health_answer,
        )
    ]
