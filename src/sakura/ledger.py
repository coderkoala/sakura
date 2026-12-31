"""Read-only action ledger and trust-level view over existing local records.

The action ledger aggregates execution audit records, approval requests, undo history
and jobs into one local view. The trust-level view derives each registered capability's
trust level (observe / confirm / owner-only) from its risk/approval metadata and adds
usage/approval/undo/job history. Both are read-only and never alter approvals, audit
records, jobs or undo records.
"""

import json
import os
import re
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from .plural import many
from .capabilities import ArgSpec, Capability, CapabilityContext, CapabilityError
from .contacts import city_today
from .privacy import redact_secrets
from .verify import VerificationResult

DEFAULT_DAYS = 7
MAX_DAYS = 365
LEVEL_NAMES = ("observe", "confirm", "owner_only")
LEVEL_ORDER = {name: index for index, name in enumerate(LEVEL_NAMES)}
LEVEL_LABELS = {"observe": "Observe", "confirm": "Confirm", "owner_only": "Owner-only"}
LEVEL_DESCRIPTIONS = {
    "observe": "runs without approval (local read-only)",
    "confirm": "requires exact approval before changing local data",
    "owner_only": "special rights, external, irreversible/destructive or always-approval; exact approval every time",
}
ACTIVE_JOB_STATES = ("queued", "scheduled", "running", "approval_required", "paused")
KNOWN_JOB_STATES = (
    "queued", "scheduled", "running", "approval_required", "paused",
    "succeeded", "failed", "verification_failed", "cancelled", "denied",
)
FAILED_JOB_STATES = ("failed", "verification_failed")
BAD_CHARS = frozenset(chr(code) for code in (*range(0, 9), 11, 12, *range(14, 32), 127))


class LedgerError(ValueError):
    pass


def _parse_date(value: Any, field: str) -> date:
    if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value.strip()):
        raise LedgerError(f"{field} must be a date as YYYY-MM-DD")
    try:
        return date.fromisoformat(value.strip())
    except ValueError as exc:
        raise LedgerError(f"{field} is not a real date: {value!r}") from exc


def _local_date(timestamp: Any) -> date | None:
    if not timestamp:
        return None
    try:
        parsed = datetime.fromisoformat(str(timestamp).replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone().date()


def _within(timestamp: Any, start: date, end: date) -> bool:
    day = _local_date(timestamp)
    return bool(day and start <= day <= end)


def resolve_ledger_window(
    today: date,
    *,
    on: str | None = None,
    days: int | None = None,
    since: str | None = None,
    until: str | None = None,
) -> tuple[date, date]:
    if days is not None:
        if isinstance(days, bool) or not isinstance(days, int) or not 1 <= days <= MAX_DAYS:
            raise LedgerError(f"days must be between 1 and {MAX_DAYS}")
    if on is not None:
        if days is not None or since is not None or until is not None:
            raise LedgerError("use on alone, or days/since/until")
        day = _parse_date(on, "on")
        return day, day
    if days is not None and (since is not None or until is not None):
        raise LedgerError("use days alone, or since/until")
    if since is not None or until is not None:
        end = _parse_date(until, "until") if until is not None else today
        start = _parse_date(since, "since") if since is not None else end - timedelta(days=6)
        if start > end:
            raise LedgerError("since must not be after until")
        return start, end
    count = DEFAULT_DAYS if days is None else days
    return today - timedelta(days=count - 1), today


def _safe_text(value: Any, max_length: int) -> str:
    text = str(value or "")
    text = redact_secrets(text)[0]
    if any(char in BAD_CHARS for char in text):
        text = "".join(char for char in text if char not in BAD_CHARS)
    return text if len(text) <= max_length else text[: max_length - 3] + "..."


def _decode_json(raw: Any, default: Any) -> Any:
    if not raw:
        return default
    try:
        value = json.loads(raw)
    except (TypeError, json.JSONDecodeError):
        return default
    return value if isinstance(value, type(default)) else default


def _job_label(kind: str, payload: dict[str, Any]) -> str:
    if kind == "reminder":
        return "reminder"
    if kind == "capability":
        return str(payload.get("capability_id") or "capability")
    if kind == "command":
        argv = payload.get("argv") or []
        if argv and isinstance(argv[0], str):
            return "command: " + Path(argv[0]).name
        return "command"
    return kind or "job"


def _approval_rows(app: Any) -> list[dict[str, Any]]:
    rows = app.db.conn.execute("SELECT * FROM approvals ORDER BY created_at, id").fetchall()
    out: list[dict[str, Any]] = []
    for row in rows:
        item = dict(row)
        preview = _decode_json(item.get("preview_json"), {})
        out.append(
            {
                "id": item["id"],
                "capability_id": item["capability_id"],
                "actor": item["actor"],
                "source": item["source"],
                "status": item["status"],
                "created_at": item["created_at"],
                "expires_at": item["expires_at"],
                "decided_at": item.get("decided_at"),
                "used_at": item.get("used_at"),
                "used_by_job": item.get("used_by_job"),
                "args_digest": item.get("args_digest"),
                "preview_effect": _safe_text(preview.get("effect", ""), 240),
                "preview_mutates": bool(preview.get("mutates", False)),
            }
        )
    return out


def _undo_rows(app: Any, limit: int = 10000) -> list[dict[str, Any]]:
    rows = app.db.conn.execute(
        "SELECT * FROM undo_records ORDER BY id DESC LIMIT ?", (limit,)
    ).fetchall()
    out: list[dict[str, Any]] = []
    for row in rows:
        item = dict(row)
        actions = _decode_json(item.get("actions_json"), [])
        out.append(
            {
                "id": int(item["id"]),
                "audit_id": int(item["audit_id"]) if item.get("audit_id") is not None else None,
                "capability_id": item["capability_id"],
                "summary": _safe_text(item.get("summary", ""), 200),
                "created_at": item["created_at"],
                "state": item["state"],
                "actions_count": len(actions),
                "error": _safe_text(item.get("error"), 200) if item.get("error") else None,
            }
        )
    return out


def _job_rows(app: Any, limit: int = 5000) -> list[dict[str, Any]]:
    rows = app.db.conn.execute(
        "SELECT * FROM jobs ORDER BY created_at DESC, id DESC LIMIT ?", (limit,)
    ).fetchall()
    out: list[dict[str, Any]] = []
    for row in rows:
        item = dict(row)
        payload = _decode_json(item.get("payload_json"), {})
        out.append(
            {
                "id": item["id"],
                "kind": item["kind"],
                "label": _job_label(item["kind"], payload),
                "state": item["state"],
                "due_at": item.get("due_at"),
                "created_at": item["created_at"],
                "updated_at": item.get("updated_at"),
                "finished_at": item.get("finished_at"),
                "attempts": int(item.get("attempts") or 0),
                "error": _safe_text(item.get("error"), 200) if item.get("error") else None,
                "capability_id": payload.get("capability_id") if item["kind"] == "capability" else None,
            }
        )
    return out


def _action_summary(app: Any, record: dict[str, Any], undo_by_audit: dict[int, dict[str, Any]]) -> dict[str, Any]:
    capability_id = record.get("capability_id") or ""
    capability = app.registry.get(capability_id) if app.registry.has(capability_id) else None
    risks = sorted(capability.risk) if capability is not None else []
    verification = record.get("verification") if isinstance(record.get("verification"), dict) else None
    details = record.get("details") if isinstance(record.get("details"), dict) else {}
    error = details.get("error") if isinstance(details, dict) else None
    return {
        "id": int(record["id"]),
        "started_at": record.get("started_at"),
        "finished_at": record.get("finished_at"),
        "capability_id": capability_id,
        "actor": record.get("actor"),
        "source": record.get("source"),
        "policy_decision": record.get("policy_decision"),
        "status": record.get("status"),
        "approval_id": record.get("approval_id"),
        "verification": (
            {
                "passed": verification.get("passed"),
                "message": _safe_text(verification.get("message", ""), 240),
            }
            if verification is not None
            else None
        ),
        "error": _safe_text(error, 240) if error else None,
        "risk": risks,
        "mutating": bool(set(risks) - {"read"}),
        "approval_required": bool(
            record.get("approval_id")
            or record.get("policy_decision") == "approval_required"
            or record.get("status") in ("approval_required", "approval_invalid")
        ),
        "undo": undo_by_audit.get(int(record["id"])),
    }


def build_action_ledger(
    app: Any,
    from_date: date,
    to_date: date,
    *,
    as_of: date | None = None,
    capability: str | None = None,
    actor: str | None = None,
    status: str | None = None,
    limit: int = 50,
    approvals_only: bool = False,
) -> dict[str, Any]:
    if from_date > to_date:
        raise LedgerError("from_date must not be after to_date")
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 200:
        raise LedgerError("limit must be between 1 and 200")
    for label, value in (("capability", capability), ("actor", actor), ("status", status)):
        if value is not None:
            if not isinstance(value, str) or not value.strip() or len(value) > 120:
                raise LedgerError(f"{label} filter must be a non-empty string up to 120 characters")
            if any(char in BAD_CHARS for char in value):
                raise LedgerError(f"{label} filter contains control characters")
    capability = capability.strip() if capability else None
    actor = actor.strip() if actor else None
    status = status.strip() if status else None

    undo_rows = _undo_rows(app)
    undo_by_audit = {
        int(item["audit_id"]): {"id": item["id"], "state": item["state"]}
        for item in undo_rows
        if item.get("audit_id") is not None
    }
    records = app.audit.list(limit=20000)
    filtered: list[dict[str, Any]] = []
    for record in records:
        if not _within(record.get("started_at"), from_date, to_date):
            continue
        if capability is not None and record.get("capability_id") != capability:
            continue
        if actor is not None and record.get("actor") != actor:
            continue
        if status is not None and record.get("status") != status:
            continue
        filtered.append(record)
    action_summaries = [_action_summary(app, record, undo_by_audit) for record in filtered]
    shown = action_summaries[:limit]
    counts = {
        "total": len(action_summaries),
        "returned": len(shown),
        "succeeded": 0,
        "failed": 0,
        "denied": 0,
        "approval_required": 0,
        "other": 0,
        "mutating": sum(1 for item in action_summaries if item["mutating"]),
        "by_actor": {"user": 0, "model": 0, "other": 0},
    }
    for item in action_summaries:
        st = item.get("status")
        if st == "succeeded":
            counts["succeeded"] += 1
        elif st in ("failed", "verification_failed"):
            counts["failed"] += 1
        elif st == "denied":
            counts["denied"] += 1
        elif st in ("approval_required", "approval_invalid"):
            counts["approval_required"] += 1
        else:
            counts["other"] += 1
        who = item.get("actor")
        counts["by_actor"][who if who in ("user", "model") else "other"] += 1

    approvals = _approval_rows(app)
    approval_counts = {name: 0 for name in ("pending", "approved", "denied", "used", "expired")}
    for item in approvals:
        approval_counts[item["status"]] = approval_counts.get(item["status"], 0) + 1
    pending = [
        {
            "id": item["id"], "capability_id": item["capability_id"], "actor": item["actor"],
            "source": item["source"], "created_at": item["created_at"],
            "expires_at": item["expires_at"], "args_digest": item["args_digest"],
            "preview_effect": item["preview_effect"], "preview_mutates": item["preview_mutates"],
        }
        for item in sorted(approvals, key=lambda row: (row["created_at"], row["id"]), reverse=True)
        if item["status"] == "pending"
    ]
    requests_in_window = [
        {
            "id": item["id"], "capability_id": item["capability_id"], "actor": item["actor"],
            "source": item["source"], "status": item["status"], "created_at": item["created_at"],
            "decided_at": item["decided_at"], "used_at": item["used_at"],
            "expires_at": item["expires_at"], "args_digest": item["args_digest"],
            "preview_effect": item["preview_effect"], "preview_mutates": item["preview_mutates"],
        }
        for item in sorted(approvals, key=lambda row: (row["created_at"], row["id"]), reverse=True)
        if _within(item["created_at"], from_date, to_date)
    ][:20]
    approvals_section = {
        "counts": approval_counts,
        "pending": pending,
        "requests_in_window": len(
            [
                item for item in approvals
                if _within(item["created_at"], from_date, to_date)
            ]
        ),
        "requests": requests_in_window,
    }

    undo_counts = {"active": 0, "undone": 0, "failed": 0}
    for item in undo_rows:
        undo_counts[item["state"]] = undo_counts.get(item["state"], 0) + 1
    undo_section = {
        "counts": undo_counts,
        "active": [
            {
                "id": item["id"], "capability_id": item["capability_id"],
                "summary": item["summary"], "created_at": item["created_at"],
                "actions_count": item["actions_count"],
            }
            for item in undo_rows if item["state"] == "active"
        ][:50],
    }

    job_rows = _job_rows(app)
    job_state_counts = {name: 0 for name in KNOWN_JOB_STATES}
    for row in app.db.conn.execute("SELECT state, COUNT(*) AS count FROM jobs GROUP BY state").fetchall():
        job_state_counts[row["state"]] = int(row["count"])
    active_jobs = [
        {
            "id": item["id"], "kind": item["kind"], "label": item["label"],
            "state": item["state"], "due_at": item["due_at"],
            "created_at": item["created_at"], "attempts": item["attempts"],
        }
        for item in job_rows if item["state"] in ACTIVE_JOB_STATES
    ][:50]
    recent_failed = [
        {
            "id": item["id"], "kind": item["kind"], "label": item["label"],
            "state": item["state"], "finished_at": item["finished_at"],
            "error": item["error"],
        }
        for item in sorted(
            (
                row for row in job_rows
                if row["state"] in FAILED_JOB_STATES
                and _within(row.get("finished_at"), from_date, to_date)
            ),
            key=lambda row: (row.get("finished_at") or "", row["id"]),
            reverse=True,
        )
    ][:20]
    jobs_section = {
        "counts": job_state_counts,
        "active": active_jobs,
        "active_count": sum(job_state_counts.get(name, 0) for name in ACTIVE_JOB_STATES),
        "failed_count": sum(job_state_counts.get(name, 0) for name in FAILED_JOB_STATES),
        "recent_failed": recent_failed,
    }

    return {
        "as_of": (as_of or to_date).isoformat(),
        "from_date": from_date.isoformat(),
        "to_date": to_date.isoformat(),
        "filters": {"capability": capability, "actor": actor, "status": status},
        "approvals_only": bool(approvals_only),
        "counts": counts,
        "actions": shown,
        "approvals": approvals_section,
        "undo": undo_section,
        "jobs": jobs_section,
    }


def _trust_level(capability: Capability) -> str:
    risks = set(capability.risk)
    if (
        capability.always_approval
        or capability.alone
        or risks & {"destructive", "privileged", "irreversible", "external"}
    ):
        return "owner_only"
    if risks == {"read"}:
        return "observe"
    return "confirm"


def build_trust_payload(app: Any) -> dict[str, Any]:
    capabilities = app.registry.list()
    records = app.audit.list(limit=20000)
    per_cap: dict[str, dict[str, Any]] = {}

    def slot(capability_id: str) -> dict[str, Any]:
        return per_cap.setdefault(
            capability_id,
            {
                "uses": 0, "succeeded": 0, "failed": 0, "denied": 0,
                "approval_required": 0, "last_used_at": None,
            },
        )

    overall = {
        "audit_records": len(records),
        "actions_succeeded": 0,
        "actions_failed": 0,
        "actions_denied": 0,
        "actions_approval_required": 0,
    }
    for record in records:
        capability_id = record.get("capability_id") or ""
        item = slot(capability_id)
        item["uses"] += 1
        st = record.get("status")
        if st == "succeeded":
            item["succeeded"] += 1
            overall["actions_succeeded"] += 1
        elif st in ("failed", "verification_failed"):
            item["failed"] += 1
            overall["actions_failed"] += 1
        elif st == "denied":
            item["denied"] += 1
            overall["actions_denied"] += 1
        elif st in ("approval_required", "approval_invalid"):
            item["approval_required"] += 1
            overall["actions_approval_required"] += 1
        started = record.get("started_at")
        if started and (item["last_used_at"] is None or started > item["last_used_at"]):
            item["last_used_at"] = started

    approvals = _approval_rows(app)
    approval_counts = {name: 0 for name in ("pending", "approved", "denied", "used", "expired")}
    per_cap_pending: dict[str, int] = {}
    per_cap_used: dict[str, int] = {}
    for item in approvals:
        approval_counts[item["status"]] = approval_counts.get(item["status"], 0) + 1
        if item["status"] == "pending":
            per_cap_pending[item["capability_id"]] = per_cap_pending.get(item["capability_id"], 0) + 1
        elif item["status"] == "used":
            per_cap_used[item["capability_id"]] = per_cap_used.get(item["capability_id"], 0) + 1

    undo_rows = _undo_rows(app)
    undo_counts = {"active": 0, "undone": 0, "failed": 0}
    per_cap_undo: dict[str, int] = {}
    for item in undo_rows:
        undo_counts[item["state"]] = undo_counts.get(item["state"], 0) + 1
        if item["state"] == "active":
            per_cap_undo[item["capability_id"]] = per_cap_undo.get(item["capability_id"], 0) + 1

    job_rows = _job_rows(app)
    job_state_counts = {name: 0 for name in KNOWN_JOB_STATES}
    for row in app.db.conn.execute("SELECT state, COUNT(*) AS count FROM jobs GROUP BY state").fetchall():
        job_state_counts[row["state"]] = int(row["count"])
    per_cap_jobs: dict[str, int] = {}
    for item in job_rows:
        if item["state"] in ACTIVE_JOB_STATES and item.get("capability_id"):
            per_cap_jobs[item["capability_id"]] = per_cap_jobs.get(item["capability_id"], 0) + 1

    entries: list[dict[str, Any]] = []
    groups: dict[str, list[str]] = {name: [] for name in LEVEL_NAMES}
    for capability in capabilities:
        level = _trust_level(capability)
        groups[level].append(capability.id)
        stats = per_cap.get(
            capability.id,
            {"uses": 0, "succeeded": 0, "failed": 0, "denied": 0, "approval_required": 0, "last_used_at": None},
        )
        entries.append(
            {
                "id": capability.id,
                "description": capability.description,
                "trust_level": level,
                "risk": sorted(capability.risk),
                "model_local_only": bool(capability.model_local_only),
                "on_shelf": bool(capability.on_shelf),
                "always_approval": bool(capability.always_approval),
                "alone": bool(capability.alone),
                "runs_without_asking": level == "observe",
                "requires_approval": level != "observe",
                **stats,
                "pending_approvals": per_cap_pending.get(capability.id, 0),
                "approvals_used": per_cap_used.get(capability.id, 0),
                "active_undo": per_cap_undo.get(capability.id, 0),
                "active_jobs": per_cap_jobs.get(capability.id, 0),
            }
        )
    entries.sort(key=lambda item: (LEVEL_ORDER[item["trust_level"]], item["id"]))
    audit_chain = app.audit.verify_chain()
    counts = {
        "capabilities": len(entries),
        "observe": len(groups["observe"]),
        "confirm": len(groups["confirm"]),
        "owner_only": len(groups["owner_only"]),
        "requires_approval": len(groups["confirm"]) + len(groups["owner_only"]),
        "runs_without_asking": len(groups["observe"]),
        **overall,
        "approvals_pending": approval_counts["pending"],
        "approvals_approved": approval_counts["approved"],
        "approvals_denied": approval_counts["denied"],
        "approvals_used": approval_counts["used"],
        "approvals_expired": approval_counts["expired"],
        "undo_active": undo_counts["active"],
        "undo_undone": undo_counts["undone"],
        "undo_failed": undo_counts["failed"],
        "jobs_active": sum(job_state_counts.get(name, 0) for name in ACTIVE_JOB_STATES),
        "jobs_failed": sum(job_state_counts.get(name, 0) for name in FAILED_JOB_STATES),
    }
    return {
        "levels": [
            {
                "name": name,
                "description": LEVEL_DESCRIPTIONS[name],
                "count": len(groups[name]),
            }
            for name in LEVEL_NAMES
        ],
        "counts": counts,
        "groups": groups,
        "capabilities": entries,
        "guardrails": {
            "exact_argument_digest": True,
            "single_use_approvals": True,
            "approval_ttl_seconds": int(app.config.approval_ttl_seconds),
            "audit_chain_ok": bool(audit_chain.get("ok")),
            "audit_records": int(audit_chain.get("records", 0)),
            "modes": {
                "web": app.config.web_mode,
                "browser": app.config.browser_mode,
                "screen": app.config.screen_mode,
            },
        },
    }


def approval_lines(output: dict[str, Any]) -> list[str]:
    approvals = output.get("approvals") or {}
    counts = approvals.get("counts") or {}
    lines = [
        f"Approvals: pending {counts.get('pending', 0)}, approved {counts.get('approved', 0)}, "
        f"denied {counts.get('denied', 0)}, used {counts.get('used', 0)}, expired {counts.get('expired', 0)}"
    ]
    lines.append(f"Requests in this window: {approvals.get('requests_in_window', 0)}")
    pending = approvals.get("pending") or []
    if not pending:
        lines.append("No pending approvals.")
        return lines
    lines.append(f"Pending approvals ({len(pending)}):")
    for item in pending[:10]:
        effect = f" — {item['preview_effect']}" if item.get("preview_effect") else ""
        lines.append(
            f"  {item['id']} {item['capability_id']} ({item['actor']}/{item['source']}) "
            f"expires {item['expires_at']}{effect}"
        )
    if len(pending) > 10:
        lines.append(f"  ... and {len(pending) - 10} more.")
    return lines


def ledger_lines(
    output: dict[str, Any], *, max_actions: int | None = None, include_approvals: bool = True
) -> list[str]:
    from_date = output.get("from_date")
    to_date = output.get("to_date")
    title = (
        f"Action ledger — {from_date} (as of {output.get('as_of')})"
        if from_date == to_date
        else f"Action ledger — {from_date} to {to_date} (as of {output.get('as_of')})"
    )
    lines = [title]
    if output.get("approvals_only"):
        return lines + approval_lines(output)
    counts = output.get("counts") or {}
    lines.append(
        f"Actions: {counts.get('returned', 0)} shown of {counts.get('total', 0)} — "
        f"succeeded: {counts.get('succeeded', 0)}, failed: {counts.get('failed', 0)}, "
        f"denied: {counts.get('denied', 0)}, approval_required: {counts.get('approval_required', 0)}, "
        f"other: {counts.get('other', 0)}, mutating: {counts.get('mutating', 0)}"
    )
    actions = output.get("actions") or []
    if not actions:
        lines.append("  no matching actions in this window.")
    else:
        limit = len(actions) if max_actions is None else max_actions
        for item in actions[:limit]:
            flags = [str(item.get("status"))]
            verification = item.get("verification")
            if isinstance(verification, dict):
                flags.append("verified" if verification.get("passed") else "verification failed")
            if item.get("approval_id"):
                flags.append(f"approval {item['approval_id']}")
            if item.get("mutating"):
                flags.append("changes data")
            undo = item.get("undo")
            if isinstance(undo, dict):
                flags.append("undoable" if undo.get("state") == "active" else f"undo {undo.get('state')}")
            error = f" — {item['error']}" if item.get("error") else ""
            lines.append(
                f"- #{item['id']} {item.get('started_at')} {item.get('actor')}/{item.get('source')} "
                f"{item.get('capability_id')} [{', '.join(flags)}]{error}"
            )
        if len(actions) > limit:
            lines.append(f"... and {many(len(actions) - limit, 'more action')}.")
    if include_approvals:
        lines.extend(approval_lines(output))
    undo = output.get("undo") or {}
    undo_counts = undo.get("counts") or {}
    lines.append(
        f"Undo: active {undo_counts.get('active', 0)}, undone {undo_counts.get('undone', 0)}, "
        f"failed {undo_counts.get('failed', 0)}"
    )
    for item in (undo.get("active") or [])[:10]:
        lines.append(
            f"  #{item['id']} {item['capability_id']} — {item['summary']} "
            f"({many(item['actions_count'], 'change')})"
        )
    jobs = output.get("jobs") or {}
    job_counts = jobs.get("counts") or {}
    lines.append(
        f"Jobs: active {jobs.get('active_count', 0)} "
        f"(scheduled {job_counts.get('scheduled', 0)}, queued {job_counts.get('queued', 0)}, "
        f"paused {job_counts.get('paused', 0)}, running {job_counts.get('running', 0)}), "
        f"failed {jobs.get('failed_count', 0)}"
    )
    for item in (jobs.get("active") or [])[:10]:
        lines.append(
            f"  {item['id']} {item['state']} {item['kind']} {item['label']} due {item.get('due_at')}"
        )
    for item in (jobs.get("recent_failed") or [])[:5]:
        error = f" — {item['error']}" if item.get("error") else ""
        lines.append(
            f"  failed {item['id']} {item['kind']} {item['label']} at {item.get('finished_at')}{error}"
        )
    return lines


def trust_lines(output: dict[str, Any], *, max_ids: int = 30) -> list[str]:
    lines = ["Trust levels (read-only view; policy is unchanged)"]
    for level in output.get("levels") or []:
        name = level["name"]
        ids = (output.get("groups") or {}).get(name) or []
        lines.append(f"{LEVEL_LABELS.get(name, name)} — {level['description']}: {level['count']} capability(ies)")
        if ids:
            shown = ids[:max_ids]
            suffix = f", ... and {len(ids) - len(shown)} more" if len(ids) > len(shown) else ""
            lines.append("  " + ", ".join(shown) + suffix)
    counts = output.get("counts") or {}
    guardrails = output.get("guardrails") or {}
    lines.append(
        f"History: audit {counts.get('audit_records', 0)} (succeeded {counts.get('actions_succeeded', 0)}, "
        f"failed {counts.get('actions_failed', 0)}, denied {counts.get('actions_denied', 0)}, "
        f"approval_required {counts.get('actions_approval_required', 0)}); "
        f"approvals pending {counts.get('approvals_pending', 0)}, approved {counts.get('approvals_approved', 0)}, "
        f"denied {counts.get('approvals_denied', 0)}, used {counts.get('approvals_used', 0)}, "
        f"expired {counts.get('approvals_expired', 0)}; "
        f"undo active {counts.get('undo_active', 0)}; jobs active {counts.get('jobs_active', 0)}, "
        f"failed {counts.get('jobs_failed', 0)}"
    )
    modes = guardrails.get("modes") or {}
    lines.append(
        f"Guardrails: exact-argument digest {guardrails.get('exact_argument_digest')}, "
        f"single-use approvals {guardrails.get('single_use_approvals')}, "
        f"approval TTL {guardrails.get('approval_ttl_seconds')}s, "
        f"audit chain {'ok' if guardrails.get('audit_chain_ok') else 'FAILED'} "
        f"({guardrails.get('audit_records', 0)} records); "
        f"modes web={modes.get('web')} browser={modes.get('browser')} screen={modes.get('screen')}"
    )
    return lines


# ---------------------------------------------------------------------------
# Capabilities


def _app(ctx: CapabilityContext) -> Any:
    app = getattr(ctx, "app", None)
    if app is None:
        raise CapabilityError("application context is not available")
    return app


def _ledger_preview(args: dict[str, Any], ctx: CapabilityContext) -> dict[str, Any]:
    if args.get("approvals_only"):
        effect = "read pending local approval requests"
    else:
        effect = "read local audit, approval, undo and job records for the action ledger"
    return {"mutates": False, "effect": effect}


def _ledger_run(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
    app = _app(ctx)
    try:
        today = city_today()
        from_date, to_date = resolve_ledger_window(
            today, on=args.get("on"), days=args.get("days"),
            since=args.get("since"), until=args.get("until"),
        )
        return build_action_ledger(
            app, from_date, to_date, as_of=today,
            capability=args.get("capability"), actor=args.get("actor"),
            status=args.get("status"), limit=int(args.get("limit", 50)),
            approvals_only=bool(args.get("approvals_only", False)),
        )
    except LedgerError as exc:
        raise CapabilityError(str(exc)) from exc


def _ledger_verify(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> VerificationResult:
    app = _app(ctx)
    try:
        from_date = date.fromisoformat(output["from_date"])
        to_date = date.fromisoformat(output["to_date"])
        as_of = date.fromisoformat(output["as_of"])
        fresh = build_action_ledger(
            app, from_date, to_date, as_of=as_of,
            capability=args.get("capability"), actor=args.get("actor"),
            status=args.get("status"), limit=int(args.get("limit", 50)),
            approvals_only=bool(args.get("approvals_only", False)),
        )
    except (KeyError, TypeError, ValueError, LedgerError) as exc:
        return VerificationResult(False, f"action ledger output invalid: {exc}", {})
    if fresh != output:
        return VerificationResult(False, "action ledger records changed during verification", {})
    return VerificationResult(
        True,
        f"action ledger checked ({many(fresh['counts']['total'], 'matching action')}, "
        f"{many(len(fresh['approvals']['pending']), 'pending approval')})",
        {
            "actions": fresh["counts"]["total"],
            "pending_approvals": len(fresh["approvals"]["pending"]),
        },
    )


def _ledger_answer(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> list[str]:
    if output.get("approvals_only"):
        return ledger_lines(output, include_approvals=True)
    return ledger_lines(output, max_actions=8)


def _trust_preview(args: dict[str, Any], ctx: CapabilityContext) -> dict[str, Any]:
    return {
        "mutates": False,
        "effect": "read capability risk/approval metadata and local usage/approval/undo/job history",
    }


def _trust_run(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
    return build_trust_payload(_app(ctx))


def _trust_verify(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> VerificationResult:
    fresh = build_trust_payload(_app(ctx))
    if fresh != output:
        return VerificationResult(False, "trust records changed during verification", {})
    counts = fresh["counts"]
    return VerificationResult(
        True,
        f"trust levels checked ({counts['capabilities']} capabilities: {counts['observe']} observe, "
        f"{counts['confirm']} confirm, {counts['owner_only']} owner-only)",
        {name: counts[name] for name in ("capabilities", "observe", "confirm", "owner_only")},
    )


def _trust_answer(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> list[str]:
    return trust_lines(output, max_ids=20)


def ledger_capabilities() -> list[Capability]:
    return [
        Capability(
            id="ledger.actions",
            description="Show what Sakura did from the action ledger (audit, approvals, undo, jobs).",
            args={
                "on": ArgSpec("str", "single local date YYYY-MM-DD to report", pattern=r"\d{4}-\d{2}-\d{2}", max_length=10),
                "days": ArgSpec(
                    "int", "number of local days ending today (1 = today; default 7)",
                    min_value=1, max_value=MAX_DAYS,
                ),
                "since": ArgSpec("str", "first local date YYYY-MM-DD (with until or ending today)", pattern=r"\d{4}-\d{2}-\d{2}", max_length=10),
                "until": ArgSpec("str", "last local date YYYY-MM-DD (with since or last 7 days ending until)", pattern=r"\d{4}-\d{2}-\d{2}", max_length=10),
                "capability": ArgSpec("str", "only actions for this capability id", max_length=120, pattern=r".*\S.*"),
                "actor": ArgSpec("str", "only actions requested by user or model", choices=("user", "model")),
                "status": ArgSpec("str", "only actions with this audit status", max_length=40, pattern=r".*\S.*"),
                "limit": ArgSpec("int", "maximum actions to return", default=50, min_value=1, max_value=200),
                "approvals_only": ArgSpec("bool", "show only approval counts, requests and pending approvals"),
            },
            risk=frozenset({"read"}),
            permission="read local audit, approval, undo and job records",
            idempotency="read-only; safe to retry",
            rollback="none needed (read-only)",
            preview_fn=_ledger_preview,
            run_fn=_ledger_run,
            verify_fn=_ledger_verify,
            timeout_s=15.0,
            on_shelf=True,
            examples=(
                ("what did sakura do today", {"days": 1}),
                ("what did sakura do recently", {}),
                ("what did sakura do", {}),
                ("action ledger", {}),
                ("show action ledger", {}),
                ("what actions did sakura take", {}),
                ("what is waiting for my approval", {"approvals_only": True}),
                ("pending approvals", {"approvals_only": True}),
                ("show pending approvals", {"approvals_only": True}),
            ),
            phrases=("action ledger", "audit log", "pending approvals", "what sakura did"),
            answer_fn=_ledger_answer,
        ),
        Capability(
            id="trust.levels",
            description="Show capability trust levels and usage, approval, undo and job history from local records.",
            args={},
            risk=frozenset({"read"}),
            permission="read capability risk/approval metadata and local usage history",
            idempotency="read-only; safe to retry",
            rollback="none needed (read-only)",
            preview_fn=_trust_preview,
            run_fn=_trust_run,
            verify_fn=_trust_verify,
            timeout_s=15.0,
            on_shelf=True,
            examples=(
                ("what are sakura's trust levels", {}),
                ("trust levels", {}),
                ("show trust levels", {}),
                ("what can sakura do without asking", {}),
                ("what can sakura do on its own", {}),
                ("what needs my approval", {}),
            ),
            phrases=("trust levels", "approval rules", "capability trust"),
            answer_fn=_trust_answer,
        ),
    ]
