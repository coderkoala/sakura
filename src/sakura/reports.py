"""Short deterministic reports behind `?why`, `?recap` and `?status`."""

import json
from collections import Counter
from datetime import datetime, timezone
from typing import Any

from .privacy import redact_secrets
from . import shell_context
from .system import collect_status
from .terminal import clean, human_bytes


def _short(text: Any, limit: int = 400) -> str:
    value, _ = redact_secrets(str(text if text is not None else ""))
    value = clean(value).replace("\n", " ")
    return value if len(value) <= limit else value[: limit - 1] + "…"


def _local_time(value: Any) -> str:
    try:
        parsed = datetime.fromisoformat(str(value))
    except (TypeError, ValueError):
        return str(value or "-")
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone().strftime("%Y-%m-%d %H:%M:%S")


def _audit_error(app) -> dict[str, Any] | None:
    row = app.db.conn.execute(
        """SELECT * FROM execution_records
           WHERE status NOT IN ('succeeded', 'preview', 'approval_required')
           ORDER BY id DESC LIMIT 1"""
    ).fetchone()
    if row is None:
        return None
    record = dict(row)
    detail = {}
    try:
        parsed = json.loads(record.get("details_json") or "{}")
        if isinstance(parsed, dict):
            detail = parsed
    except (TypeError, ValueError, json.JSONDecodeError):
        pass
    record["_error"] = detail.get("error") or record.get("status") or "unknown failure"
    record["_at"] = record.get("started_at")
    return record


def _model_error(app) -> dict[str, Any] | None:
    row = app.db.conn.execute(
        """SELECT id, ts, provider_id, model, locality, status, error
           FROM model_calls WHERE status NOT IN ('ok', 'tool_calls')
           ORDER BY id DESC LIMIT 1"""
    ).fetchone()
    if row is None:
        return None
    record = dict(row)
    record["_at"] = record.get("ts")
    return record


def _stamp(value: Any) -> datetime:
    try:
        parsed = datetime.fromisoformat(str(value))
    except (TypeError, ValueError):
        return datetime.min.replace(tzinfo=timezone.utc)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def why_lines(app) -> list[str]:
    """Explain the newest recorded failure, from the audit log or a model call."""
    audit = _audit_error(app)
    model = _model_error(app)
    shell = shell_context.from_env()
    shell_line = shell_context.why_line(shell)
    if audit is None and model is None:
        if shell_line:
            return ["No Sakura error is on record.", shell_line]
        return ["No error is on record."]
    use_model = model is not None and (audit is None or _stamp(model["_at"]) >= _stamp(audit["_at"]))
    if use_model:
        status = str(model.get("status") or "error")
        lines = [
            f"Latest error: model call ({status}) at {_local_time(model.get('_at'))}",
            f"What: provider={model.get('provider_id') or '-'} model={model.get('model') or '-'} "
            f"locality={model.get('locality') or '-'}",
            f"Error: {_short(model.get('error') or status)}",
        ]
        error = str(model.get("error") or "").lower()
        if status == "verification_failed":
            lines.append("Next: run `sakura models verify` before using the model.")
        elif "not present" in error:
            lines.append("Next: check the configured model and provider with `sakura models status`.")
        elif "not installed" in error:
            lines.append("Next: install the local model service with `sakura models service install`.")
        elif any(word in error for word in ("refused", "does not answer", "failed to", "unavailable", "connection")):
            lines.append(
                "Next: the local model was probably not running. Ask again (Sakura starts an installed local service) "
                "or run `sakura models service start`."
            )
        else:
            lines.append("Next: check `sakura models status` and retry.")
        return [*lines, *([shell_line] if shell_line else [])]
    error = audit.get("_error")
    lines = [
        f"Latest error: {audit.get('capability_id') or 'unknown'} ({audit.get('status')}) at {_local_time(audit.get('_at'))}",
        f"What: {audit.get('actor') or '-'} -> {audit.get('source') or '-'} capability {audit.get('capability_id') or '-'}",
        f"Error: {_short(error)}",
        f"Next: inspect with `sakura audit show {audit.get('id')}`; fix the cause and try again.",
    ]
    return [*lines, *([shell_line] if shell_line else [])]


def recap_lines(app, *, now: datetime | None = None) -> list[str]:
    """What Sakura did today, by the computer's local date."""
    local_now = (now if now is not None else datetime.now()).astimezone()
    start_local = local_now.replace(hour=0, minute=0, second=0, microsecond=0)
    cutoff = start_local.astimezone(timezone.utc).isoformat(timespec="seconds")
    records = [
        dict(row)
        for row in app.db.conn.execute(
            "SELECT id, capability_id, status, started_at FROM execution_records WHERE started_at >= ? ORDER BY id",
            (cutoff,),
        ).fetchall()
    ]
    model_counts = {
        str(row["status"]): int(row["count"])
        for row in app.db.conn.execute(
            "SELECT status, COUNT(*) AS count FROM model_calls WHERE ts >= ? GROUP BY status",
            (cutoff,),
        ).fetchall()
    }
    model_total = sum(model_counts.values())
    if not records and not model_total:
        return ["Nothing recorded today."]
    succeeded = sum(record["status"] == "succeeded" for record in records)
    failed = len(records) - succeeded
    lines = [
        f"Sakura today ({start_local.strftime('%Y-%m-%d')} local): "
        f"{len(records)} action{'s' if len(records) != 1 else ''}, "
        f"{succeeded} succeeded, {failed} failed; "
        f"{model_total} model call{'s' if model_total != 1 else ''}."
    ]
    by_capability: dict[str, Counter] = {}
    for record in records:
        by_capability.setdefault(str(record["capability_id"]), Counter())[str(record["status"])] += 1
    for capability in sorted(by_capability):
        counts = by_capability[capability]
        total = sum(counts.values())
        parts = ", ".join(f"{count} {status}" for status, count in sorted(counts.items()))
        lines.append(f"  {capability}: {total} ({parts})")
    if records:
        recent = records[-5:]
        lines.append(
            "  latest: "
            + "; ".join(
                f"{_local_time(record['started_at'])[11:]} {record['capability_id']} {record['status']}"
                for record in recent
            )
        )
    if model_total:
        parts = ", ".join(f"{count} {status}" for status, count in sorted(model_counts.items()))
        lines.append(f"  model calls: {parts}")
    return lines


def status_line(app) -> str:
    """Exactly one line about this computer, the configured model role and web mode."""
    facts = collect_status(include_gpu=False)
    memory = facts.get("memory") or {}
    disk = facts.get("disk") or {}
    load = facts.get("load_average") or []
    load_text = f"{load[0]:.2f}" if load else "n/a"
    role = app.config.default_role
    try:
        model = app.models.active_status(role, probe=False)
        model_text = (
            f"{role} {model.model or '-'} ({model.provider_id or '-'}, {model.locality or '-'})"
        )
    except Exception:
        model_text = f"{role} -"
    web_mode = getattr(getattr(app, "web", None), "mode", "off")
    return (
        f"{clean(str(facts.get('hostname') or 'unknown'))}: "
        f"RAM {human_bytes(memory.get('available_bytes', 0))} free of {human_bytes(memory.get('total_bytes', 0))}, "
        f"disk / {human_bytes(disk.get('free_bytes', 0))} free of {human_bytes(disk.get('total_bytes', 0))}, "
        f"load {load_text}; model {clean(model_text)}; web {web_mode}"
    )


def report_lines(app, name: str) -> list[str]:
    if name == "why":
        return why_lines(app)
    if name == "recap":
        return recap_lines(app)
    if name == "status":
        return [status_line(app)]
    raise ValueError(f"unknown report: {name}")
