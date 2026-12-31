"""CLI job, task, document, and session commands."""

import json
import os
import sys
from pathlib import Path
from typing import Any

from .plural import many
from .app import SakuraApp
from .documents import DocumentError
from .jobs import JobApprovalRequired, JobError, parse_duration_seconds
from .render import (
    provenance_documents,
)
from .selfhealth import switch_timer_on
from .session import SessionError
from .tasks import TaskError
from .render import print_proof  # noqa: I001
from .cli_common import _emit_json, _parse_kv_args


def _task_exit_code(task: dict[str, Any]) -> int:
    state = task.get("state")
    if state in ("succeeded", "queued", "paused", "running"):
        return 0
    if state == "waiting_approval":
        return 2
    return 1


def _print_task(task: dict[str, Any], json_output: bool) -> None:
    if json_output:
        _emit_json(task)
        return
    progress = task["progress"]
    print(f"task: {task['id']}")
    print(f"name: {task['name']}")
    print(f"state: {task['state']}")
    print(f"progress: {progress['completed']}/{progress['total']} completed")
    if task.get("error"):
        print(f"error: {task['error']}")
    for step in task["steps"]:
        print(
            f"  {step['step_index'] + 1}. {step['step_id']} [{step['status']}] "
            f"{step['capability_id']} attempts={step['attempts']}"
        )
        if step.get("approval_id"):
            print(f"     approval: {step['approval_id']} digest={step.get('args_digest')}")
        if step.get("audit_id") is not None:
            print(f"     audit: {step['audit_id']}")
        if step.get("error"):
            print(f"     error: {step['error']}")


def _cmd_tasks(app: SakuraApp, args) -> int:
    try:
        sub = args.tasks_command
        if sub == "create":
            if args.plan == "-":
                raw = sys.stdin.read()
            else:
                raw = Path(args.plan).expanduser().read_text(encoding="utf-8")
            try:
                payload = json.loads(raw)
            except json.JSONDecodeError as exc:
                raise TaskError(f"invalid task plan JSON: {exc}") from exc
            task = app.tasks.create_plan(payload, cwd=os.getcwd())
            _print_task(task, bool(args.json))
            return 0
        if sub == "list":
            tasks = app.tasks.list(state=args.state, limit=args.limit)
            if args.json:
                _emit_json(tasks)
            else:
                for task in tasks:
                    progress = task["progress"]
                    print(
                        f"{task['id']}  {task['state']:16} "
                        f"{progress['completed']}/{progress['total']}  {task['name']}"
                    )
                if not tasks:
                    print("No tasks.")
            return 0
        if sub == "show":
            _print_task(app.tasks.get(args.id), bool(args.json))
            return 0
        if sub == "run":
            task = app.tasks.run(args.id, max_steps=args.max_steps)
            _print_task(task, bool(args.json))
            return _task_exit_code(task)
        if sub == "resume":
            task = app.tasks.resume(args.id, max_steps=args.max_steps)
            _print_task(task, bool(args.json))
            return _task_exit_code(task)
        if sub == "pause":
            task = app.tasks.pause(args.id)
            _print_task(task, bool(args.json))
            return 0
        if sub == "cancel":
            task = app.tasks.cancel(args.id)
            _print_task(task, bool(args.json))
            return 0
        if sub == "retry":
            task = app.tasks.retry(
                args.id, step=args.step, max_steps=args.max_steps
            )
            _print_task(task, bool(args.json))
            return _task_exit_code(task)
        if sub == "delete":
            removed = app.tasks.delete(args.id)
            if args.json:
                _emit_json({"deleted": removed, "id": args.id})
            else:
                print("Deleted." if removed else "Task not found.")
            return 0 if removed else 1
        return 2
    except (TaskError, OSError, json.JSONDecodeError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


def _print_index_reports(report: dict[str, Any], json_output: bool) -> None:
    if json_output:
        _emit_json(report)
        return
    reports = report.get("roots") if isinstance(report.get("roots"), list) else [report]
    for item in reports:
        if item.get("error"):
            print(f"root: {item.get('root')} error={item['error']}")
        else:
            print(
                f"root: {item['root']} indexed={item['indexed']} updated={item['updated']} "
                f"unchanged={item['unchanged']} removed={item['removed']} "
                f"documents={item['documents']} chunks={item['chunks']} vectors={item['vectors']} "
                f"embeddings={'on' if item.get('embeddings_enabled') else 'off'}"
            )
            skipped = item.get("skipped_counts") or {}
            if skipped:
                print(
                    "  skipped: "
                    + ", ".join(f"{key}={value}" for key, value in sorted(skipped.items()))
                )
        for warning in item.get("warnings", []):
            print(f"  warning: {warning}")
    totals = report.get("totals")
    if isinstance(totals, dict):
        print(
            f"totals: roots={totals['roots']} indexed={totals['indexed']} "
            f"updated={totals['updated']} unchanged={totals['unchanged']} "
            f"removed={totals['removed']} documents={totals['documents']} "
            f"chunks={totals['chunks']} vectors={totals['vectors']}"
        )


def _cmd_docs(app: SakuraApp, args) -> int:
    try:
        sub = args.docs_command
        if sub == "add":
            report = app.documents.add(
                args.root, embeddings=bool(args.embeddings), cwd=os.getcwd()
            )
            _print_index_reports(report, bool(args.json))
            return 0
        if sub == "list":
            roots = app.documents.list_roots()
            if args.json:
                _emit_json(roots)
            else:
                for root in roots:
                    print(
                        f"{root['root_path']}  documents={root['documents']} chunks={root['chunks']} "
                        f"vectors={root['vectors']} embeddings={'on' if root['embeddings_enabled'] else 'off'} "
                        f"last={root.get('last_indexed_at') or '-'}"
                    )
                if not roots:
                    print("No document roots granted. To begin: sakura docs add ~/Documents")
            return 0
        if sub == "status":
            status = app.documents.status()
            if args.json:
                _emit_json(status)
            else:
                print(
                    f"roots: {status['roots']}  documents: {status['documents']}  "
                    f"chunks: {status['chunks']}  vectors: {status['vectors']}  fts_rows: {status['fts_rows']}"
                )
                embeddings = status["embeddings"]
                if embeddings.get("configured"):
                    print(
                        f"embeddings: configured model={embeddings['model']} "
                        f"provider={embeddings['provider_id']} base_url={embeddings['base_url']}"
                    )
                else:
                    print(f"embeddings: unavailable ({embeddings.get('detail')})")
                models = embeddings.get("vector_models") or {}
                if models:
                    print(
                        "vector models: "
                        + ", ".join(f"{name}={count}" for name, count in sorted(models.items()))
                    )
            return 0
        if sub == "search":
            result = app.documents.search(
                " ".join(args.query),
                limit=args.limit,
                root=args.root,
                use_embeddings=not args.no_embeddings,
                cwd=os.getcwd(),
            )
            if args.json:
                _emit_json(result)
            else:
                print_proof(provenance_documents(result))
                embeddings = result.get("embeddings", {})
                if str(embeddings.get("status", "")).startswith("unavailable:"):
                    print(f"warning: embeddings {embeddings['status']}", file=sys.stderr)
                if not result["results"]:
                    print("No matching documents.")
                for item in result["results"]:
                    print(f"{item['citation']}  score={item['score']}  {item['snippet']}")
            return 0
        if sub == "refresh":
            report = app.documents.refresh(
                args.root,
                embeddings=args.embeddings,
                cwd=os.getcwd(),
            )
            _print_index_reports(report, bool(args.json))
            return 0
        if sub == "rebuild":
            report = app.documents.rebuild(
                args.root,
                embeddings=args.embeddings,
                cwd=os.getcwd(),
            )
            _print_index_reports(report, bool(args.json))
            return 0
        if sub == "remove":
            report = app.documents.remove(args.root, cwd=os.getcwd())
            if args.json:
                _emit_json(report)
            else:
                print(
                    f"Removed root {report['removed_root']} "
                    f"(documents={report['documents_removed']} chunks={report['chunks_removed']} "
                    f"vectors={report['vectors_removed']})"
                )
            return 0
        if sub == "clear":
            report = app.documents.clear()
            if args.json:
                _emit_json(report)
            else:
                cleared = report["cleared"]
                print(
                    f"Cleared document index: roots={cleared['roots']} documents={cleared['documents']} "
                    f"chunks={cleared['chunks']} vectors={cleared['vectors']}"
                )
            return 0
        if sub == "verify":
            report = app.documents.verify()
            if args.json:
                _emit_json(report)
            else:
                print(f"ok: {report['ok']}")
                summary = report["summary"]
                print(
                    f"roots: {summary['roots']}  documents: {summary['documents']}  "
                    f"chunks: {summary['chunks']}  fts_rows: {summary['fts_rows']}  "
                    f"vectors: {summary['vectors']}"
                )
                for error in report.get("errors", []):
                    print(f"  error [{error['code']}]: {error['message']}")
            return 0 if report["ok"] else 1
        return 2
    except (DocumentError, OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


def _session_human_lines(session: dict[str, Any]) -> list[str]:
    allowed = session.get("allowed_capabilities")
    allowed_text = "unrestricted" if allowed is None else ", ".join(allowed) or "none"
    usage = session.get("usage", {})
    window_usage = session.get("rate_window_usage", {})

    def limit(value: Any) -> str:
        value = int(value or 0)
        return "unlimited" if value == 0 else str(value)

    lines = [
        f"session: {session['name']}",
        f"allowed capabilities: {allowed_text}",
        "per-ask budgets: "
        f"model={limit(session['max_model_calls_per_ask'])} "
        f"tool={limit(session['max_tool_calls_per_ask'])} "
        f"mutating={limit(session['max_mutating_calls_per_ask'])}",
        f"task call budget: {limit(session['max_task_calls'])}",
        f"rate limits ({session['rate_window_seconds']}s window): "
        f"model={limit(session['max_model_calls_per_window'])} "
        f"tool={limit(session['max_tool_calls_per_window'])} "
        f"mutating={limit(session['max_mutating_calls_per_window'])}",
        f"usage: model_calls={usage.get('model_calls', 0)} "
        f"tool_calls={usage.get('tool_calls', 0)} "
        f"mutating_calls={usage.get('mutating_calls', 0)}",
        f"rate window usage: model={window_usage.get('model', 0)} "
        f"tool={window_usage.get('tool', 0)} "
        f"mutating={window_usage.get('mutating', 0)}",
    ]
    return lines


def _cmd_session(app: SakuraApp, args) -> int:
    try:
        sub = args.session_command
        if sub == "start":
            defaults = app.config.session_defaults
            if args.allow_capability is not None:
                raw_allowed = list(args.allow_capability)
            else:
                raw_allowed = list(defaults.get("allow_capabilities", []))
            allowed: list[str] = []
            for capability_id in raw_allowed:
                try:
                    app.registry.get(capability_id)
                except Exception as exc:
                    raise SessionError(f"unknown capability in session allowlist: {capability_id}") from exc
                if capability_id not in allowed:
                    allowed.append(capability_id)
            values = {
                "max_model_calls_per_ask": (
                    args.max_model_calls_per_ask
                    if args.max_model_calls_per_ask is not None
                    else defaults["max_model_calls_per_ask"]
                ),
                "max_tool_calls_per_ask": (
                    args.max_tool_calls_per_ask
                    if args.max_tool_calls_per_ask is not None
                    else defaults["max_tool_calls_per_ask"]
                ),
                "max_mutating_calls_per_ask": (
                    args.max_mutating_calls_per_ask
                    if args.max_mutating_calls_per_ask is not None
                    else defaults["max_mutating_calls_per_ask"]
                ),
                "max_task_calls": (
                    args.max_task_calls
                    if args.max_task_calls is not None
                    else defaults["max_task_calls"]
                ),
                "rate_window_seconds": (
                    args.rate_window_seconds
                    if args.rate_window_seconds is not None
                    else defaults["rate_window_seconds"]
                ),
                "max_model_calls_per_window": (
                    args.max_model_calls_per_window
                    if args.max_model_calls_per_window is not None
                    else defaults["max_model_calls_per_window"]
                ),
                "max_tool_calls_per_window": (
                    args.max_tool_calls_per_window
                    if args.max_tool_calls_per_window is not None
                    else defaults["max_tool_calls_per_window"]
                ),
                "max_mutating_calls_per_window": (
                    args.max_mutating_calls_per_window
                    if args.max_mutating_calls_per_window is not None
                    else defaults["max_mutating_calls_per_window"]
                ),
            }
            session = app.sessions.create(
                args.name,
                allowed_capabilities=[] if args.allow_none else allowed or None,
                use=not args.no_use,
                **values,
            )
            if args.json:
                _emit_json(session)
            else:
                for line in _session_human_lines(session):
                    print(line)
                if args.no_use:
                    print("current: not changed (--no-use)")
            return 0
        if sub == "use":
            session = app.sessions.set_current(args.name)
            if args.json:
                _emit_json(session)
            else:
                print(f"current session: {session['name']}")
                for line in _session_human_lines(session):
                    print(line)
            return 0
        if sub == "stop":
            app.sessions.set_current(None)
            if args.json:
                _emit_json({"current": None})
            else:
                print("No session active (unlimited defaults).")
            return 0
        if sub == "status":
            name = args.name
            current_name = app.sessions.current_name()
            if name:
                record = app.sessions.get(name)
            elif current_name:
                record = app.sessions.current()
            else:
                record = None
            payload = {"current": current_name, "session": record}
            if args.json:
                _emit_json(payload)
            elif record is None:
                print("No session active (unlimited defaults).")
            else:
                for line in _session_human_lines(record):
                    print(line)
                print(f"current: {current_name or '-'}")
            return 0
        if sub == "list":
            records = app.sessions.list()
            if args.json:
                _emit_json(records)
            else:
                for record in records:
                    marker = "*" if record.get("current") else " "
                    allowed = record.get("allowed_capabilities")
                    allowed_text = "unrestricted" if allowed is None else ",".join(allowed) or "none"
                    usage = record.get("usage", {})
                    print(
                        f"{marker} {record['name']:24} allowed={allowed_text} "
                        f"usage=model:{usage.get('model_calls', 0)},tool:{usage.get('tool_calls', 0)},"
                        f"mutating:{usage.get('mutating_calls', 0)}"
                    )
                if not records:
                    print("No sessions.")
            return 0
        if sub == "reset":
            session = app.sessions.reset(args.name)
            if args.json:
                _emit_json(session)
            else:
                print(f"Reset usage for session: {session['name']}")
                for line in _session_human_lines(session):
                    print(line)
            return 0
        if sub == "delete":
            app.sessions.delete(args.name)
            if args.json:
                _emit_json({"deleted": True, "name": args.name})
            else:
                print(f"Deleted session: {args.name}")
            return 0
        return 2
    except SessionError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


def _reading_when_due(app: SakuraApp) -> None:
    """How full and warm this computer is, every six hours. It must never keep a reminder from being sent."""
    from datetime import datetime, timedelta, timezone

    from .machine import readings, take_reading

    now = datetime.now(timezone.utc)
    try:
        kept = readings(app.db)
        if not kept or now - datetime.fromisoformat(kept[-1]["at"]) >= timedelta(hours=6):
            take_reading(app.executor.context(), now)
    except Exception as exc:  # any fault here is less important than the jobs
        print(f"no reading of this computer: {type(exc).__name__}", file=sys.stderr)


def _come_back(app: SakuraApp) -> None:
    """Tasks that waited for a place or an answer. A fault here must not make the worker fail."""
    from .comeback import come_back

    try:
        come_back(app)
    except Exception as exc:
        print(f"no look at waiting tasks: {type(exc).__name__}", file=sys.stderr)


def _forwarded(app: SakuraApp) -> None:
    """Mail that the owner sent to himself. A fault here must not make the worker fail."""
    from .dues import forwarded

    try:
        forwarded(app)
    except Exception as exc:
        print(f"no look at forwarded mail: {type(exc).__name__}", file=sys.stderr)


def _from_outside(app: SakuraApp) -> None:
    """The phone's folder and the weekly look at packages, when the owner switched them on. A fault here must not make the worker fail."""
    from .advice import look_when_due
    from .devices import tell_missed
    from .phonebox import arrivals

    for what, work in (("what the phone missed", lambda app: tell_missed(app.db)), ("the phone's folder", arrivals), ("the packages", look_when_due)):
        try:
            work(app)
        except Exception as exc:
            print(f"no look at {what}: {type(exc).__name__}", file=sys.stderr)


def _old_logs(app: SakuraApp) -> None:
    """Technical logs, when the owner set a time for them. A fault here must not make the worker fail."""
    from .keeping import when_due

    try:
        when_due(app)
    except Exception as exc:
        print(f"no look at old logs: {type(exc).__name__}", file=sys.stderr)


def _pages_when_due(app: SakuraApp) -> None:
    """The pages that the owner has watched. A fault here must not make the worker fail."""
    from .onpages import look_when_due

    try:
        look_when_due(app)
    except Exception as exc:
        print(f"no look at the pages: {type(exc).__name__}", file=sys.stderr)


def _cmd_jobs(app: SakuraApp, args) -> int:
    sub = args.jobs_command
    try:
        if sub == "submit":
            due_at = args.at
            interval = parse_duration_seconds(args.every) if args.every else None
            max_attempts = int(getattr(args, "attempts", 1) or 1)
            retry_base = parse_duration_seconds(getattr(args, "retry_base", "60"))
            notify = not bool(getattr(args, "no_notify", False))
            if args.capability:
                capability_args = _parse_kv_args(args.args, args.arg)
                job = app.jobs.submit_capability(
                    args.capability,
                    capability_args,
                    due_at=due_at,
                    interval_seconds=interval,
                    approval_id=args.approval_id,
                    max_attempts=max_attempts,
                    retry_base_seconds=retry_base,
                    notify=notify,
                    when_online=args.online,
                )
            elif args.reminder:
                job = app.jobs.submit_reminder(
                    args.reminder, due_at=due_at, interval_seconds=interval,
                    max_attempts=max_attempts, retry_base_seconds=retry_base, notify=notify,
                )
            elif args.exec:
                rest = list(args.rest)
                if rest and rest[0] == "--":
                    rest = rest[1:]
                if not rest:
                    raise JobError("--exec requires a command after `--`")
                if not args.verify_argv:
                    raise JobError(
                        "command jobs require --verify-argv '<json argv list>' for independent verification"
                    )
                verify_argv = json.loads(args.verify_argv)
                if not isinstance(verify_argv, list) or not all(isinstance(x, str) for x in verify_argv):
                    raise JobError("--verify-argv must be a JSON list of strings")
                job = app.jobs.submit_command(
                    rest,
                    verify_argv,
                    cwd=args.cwd,
                    due_at=due_at,
                    interval_seconds=interval,
                    max_attempts=max_attempts,
                    retry_base_seconds=retry_base,
                    notify=notify,
                    when_online=args.online,
                )
            else:
                return 2
            if args.json:
                _emit_json(job)
            else:
                print(f"Submitted job {job['id']} ({job['state']}) due={job.get('due_at')}")
            return 0
        if sub == "list":
            jobs = app.jobs.list(state=args.state, limit=args.limit)
            if args.json:
                _emit_json(jobs)
            else:
                for job in jobs:
                    print(
                        f"{job['id']}  {job['state']:20} {job['kind']:10} due={job.get('due_at') or '-'} "
                        f"attempts={job.get('attempts', 0)} error={job.get('error') or '-'}"
                    )
                if not jobs:
                    print("No jobs.")
            return 0
        if sub == "status":
            job = app.jobs.get(args.id)
            if args.json:
                _emit_json(job)
            else:
                print(json.dumps(job, indent=2, ensure_ascii=False, default=str))
            return 0
        if sub == "logs":
            lines = app.jobs.logs(args.id, tail=args.tail)
            if args.json:
                _emit_json(lines)
            else:
                for line in lines:
                    print(f"[{line['ts']}] {line['stream']}: {line['line']}")
            return 0
        if sub == "cancel":
            job = app.jobs.cancel(args.id)
            if args.json:
                _emit_json(job)
            else:
                print(f"Job {job['id']} state={job['state']} cancel_requested={job['cancel_requested']}")
            return 0
        if sub == "retry":
            job = app.jobs.retry(args.id)
            if args.json:
                _emit_json(job)
            else:
                print(f"Job {job['id']} requeued (state={job['state']})")
            return 0
        if sub == "pause":
            job = app.jobs.pause(args.id)
            if args.json:
                _emit_json(job)
            else:
                print(f"Job {job['id']} state={job['state']} pause_requested={job.get('pause_requested')}")
            return 0
        if sub == "resume":
            job = app.jobs.resume(args.id)
            if args.json:
                _emit_json(job)
            else:
                print(f"Job {job['id']} state={job['state']} due={job.get('due_at')}")
            return 0
        if sub == "notifications":
            items = app.jobs.notifications(limit=getattr(args, "limit", 50))
            if args.json:
                _emit_json(items)
            else:
                for item in items:
                    print(f"[{item['ts']}] {item['job_id']}: {item['line']}")
                if not items:
                    print("No notifications.")
            return 0
        if sub == "worker":
            if args.daemon:
                return app.jobs.worker(
                    once=False,
                    poll_interval=args.poll,
                )
            processed = app.jobs.worker(
                once=True, poll_interval=args.poll, max_jobs=args.max_jobs
            )
            _reading_when_due(app)
            _come_back(app)
            _pages_when_due(app)
            _forwarded(app)
            _from_outside(app)
            _old_logs(app)
            if args.json:
                _emit_json({"processed": processed})
            else:
                print(f"Processed {many(processed, 'job')}.")
            return 0
        if sub == "on":
            if why := switch_timer_on(app):
                print(f"error: the timer could not be switched on: {why}", file=sys.stderr)
                return 1
            print("Reminders, alarms and jobs come by themselves now. To try it: sakura remind \"it works\" in 1m")
            return 0
        if sub == "systemd":
            action = args.systemd_command
            if action == "render":
                units = app.jobs.render_systemd_units()
                if args.json:
                    _emit_json(units)
                else:
                    for name, content in units.items():
                        print(f"# {name}\n{content}")
                return 0
            if action == "install":
                target = Path(args.dir).expanduser() if args.dir else None
                result = app.jobs.install_systemd(
                    directory=target, dry_run=args.dry_run
                )
                if args.json:
                    _emit_json(result)
                else:
                    print(
                        f"{'Would install' if args.dry_run else 'Installed'} systemd user units in {result['directory']}"
                    )
                    for name, path in result["files"].items():
                        print(f"  {name}: {path}")
                    for step in result["next_steps"]:
                        print(f"  next: {step}")
                return 0
            return 2
        return 2
    except JobApprovalRequired as exc:
        if args.json:
            _emit_json(
                {
                    "status": "approval_required",
                    "approval_id": exc.approval_id,
                    "args_digest": exc.digest,
                    "preview": exc.preview,
                    "error": str(exc),
                }
            )
        else:
            print(f"Approval required: {exc}")
            print(f"approval id: {exc.approval_id}")
            print(f"args digest: {exc.digest}")
        return 2
    except JobError as exc:
        if args.json:
            _emit_json({"status": "error", "error": str(exc)})
        else:
            print(f"error: {exc}", file=sys.stderr)
        return 1
    except (json.JSONDecodeError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
