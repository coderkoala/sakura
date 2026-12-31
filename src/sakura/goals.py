"""Local goals and deterministic weekly reviews.

Goals are explicit local rows with area, horizon, optional target date, progress (0–100),
notes, status and a progress-update history stored as JSON on the goal. The weekly review
is a read-only aggregation over goals, commitments, waiting replies, renewals, capture
inbox, watched-folder events and the local calendar — no model and no network.
"""

from __future__ import annotations

import json
import re
from datetime import date, datetime, timedelta, timezone
from typing import Any

from .plural import many
from .capabilities import ArgSpec, Capability, CapabilityContext, CapabilityError
from .commitments import commitment_summary
from .contacts import city_today
from .db import local_day, utc_now
from .renewals import renewal_summary
from .waiting import waiting_summary
from .verify import VerificationResult

AREAS = ("health", "work", "finance", "learning", "relationships", "personal", "other")
AREA_ALIASES = {
    "money": "finance", "career": "work", "study": "learning",
    "family": "relationships", "friends": "relationships", "self": "personal", "home": "personal",
}
HORIZONS = ("week", "month", "quarter", "year", "someday")
HORIZON_ALIASES = {
    "weekly": "week", "monthly": "month", "quarterly": "quarter", "yearly": "year",
    "annual": "year", "long": "someday", "short": "month",
}
STATUSES = ("active", "paused", "done", "dropped")
MAX_TITLE = 200
MAX_NOTES = 4000
MAX_UPDATE_NOTE = 1000
MAX_UPDATES = 500
BAD_CHARS = frozenset(chr(code) for code in (*range(0, 9), 11, 12, *range(14, 32), 127))
MONTHS = (
    "January", "February", "March", "April", "May", "June",
    "July", "August", "September", "October", "November", "December",
)


class GoalError(ValueError):
    pass


def _line(value: Any, field: str, max_length: int, *, required: bool = False) -> str:
    if value is None:
        value = ""
    if not isinstance(value, str):
        raise GoalError(f"goal {field} must be a string")
    if any(char in BAD_CHARS for char in value) or "\n" in value or "\r" in value or "\t" in value:
        raise GoalError(f"goal {field} must be one line without control characters")
    text = value.strip()
    if required and not text:
        raise GoalError(f"goal {field} must not be empty")
    if len(text) > max_length:
        raise GoalError(f"goal {field} exceeds {max_length} characters")
    return text


def _multiline(value: Any, field: str, max_length: int) -> str:
    if value is None:
        value = ""
    if not isinstance(value, str):
        raise GoalError(f"goal {field} must be a string")
    text = value.replace("\r\n", "\n").replace("\r", "\n")
    if any(char in BAD_CHARS for char in text):
        raise GoalError(f"goal {field} contains control characters")
    text = text.strip()
    if len(text) > max_length:
        raise GoalError(f"goal {field} exceeds {max_length} characters")
    return text


def _timestamp(value: Any, field: str, default: str | None) -> str:
    if value is None or value == "":
        if default is None:
            raise GoalError(f"goal {field} is missing")
        return default
    if not isinstance(value, str) or not value.strip():
        raise GoalError(f"goal {field} must be an ISO-8601 timestamp")
    text = value.strip()
    candidate = text[:-1] + "+00:00" if text.endswith("Z") else text
    try:
        parsed = datetime.fromisoformat(candidate)
    except ValueError as exc:
        raise GoalError(f"goal {field} is not a valid ISO-8601 timestamp") from exc
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc).isoformat(timespec="seconds")


def _optional_timestamp(value: Any, field: str) -> str | None:
    if value is None or value == "":
        return None
    return _timestamp(value, field, None)


def _stamp(now: str | datetime | None) -> str:
    if now is None:
        return utc_now()
    if isinstance(now, datetime):
        current = now if now.tzinfo else now.replace(tzinfo=timezone.utc)
        return current.astimezone(timezone.utc).isoformat(timespec="seconds")
    if isinstance(now, str):
        value = _timestamp(now, "now", None)
        assert value is not None
        return value
    raise GoalError("goal time must be an ISO timestamp or datetime")


def _target_date(value: Any) -> str | None:
    if value is None or value == "":
        return None
    if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value.strip()):
        raise GoalError("goal target_date must be a date as YYYY-MM-DD")
    try:
        return date.fromisoformat(value.strip()).isoformat()
    except ValueError as exc:
        raise GoalError(f"goal target_date is not a real date: {value!r}") from exc


def normalize_area(value: Any) -> str:
    if value is None or value == "":
        return "personal"
    if not isinstance(value, str):
        raise GoalError("goal area must be a string")
    text = re.sub(r"[\s-]+", "_", value.strip().lower())
    text = AREA_ALIASES.get(text, text)
    if text not in AREAS:
        raise GoalError("goal area must be one of: " + ", ".join(AREAS))
    return text


def normalize_horizon(value: Any) -> str:
    if value is None or value == "":
        return "month"
    if not isinstance(value, str):
        raise GoalError("goal horizon must be a string")
    text = value.strip().lower()
    text = HORIZON_ALIASES.get(text, text)
    if text not in HORIZONS:
        raise GoalError("goal horizon must be one of: " + ", ".join(HORIZONS))
    return text


def _progress(value: Any, default: int = 0) -> int:
    if value is None:
        return default
    if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= 100:
        raise GoalError("goal progress must be an integer between 0 and 100")
    return value


def _normalize_updates(raw: Any, default_stamp: str, *, require_timestamps: bool) -> list[dict[str, Any]]:
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise GoalError("goal updates must be a list")
    if len(raw) > MAX_UPDATES:
        raise GoalError(f"goal has more than {MAX_UPDATES} updates")
    updates: list[dict[str, Any]] = []
    seen_ids: set[int] = set()
    for index, item in enumerate(raw):
        if not isinstance(item, dict):
            raise GoalError("goal update must be an object")
        progress = _progress(item.get("progress"), 0)
        note = _multiline(item.get("note", ""), "update note", MAX_UPDATE_NOTE)
        created_at = _timestamp(
            item.get("created_at"), "update created_at", None if require_timestamps else default_stamp
        )
        raw_id = item.get("id")
        if raw_id is None:
            update_id = index + 1
        elif isinstance(raw_id, bool) or not isinstance(raw_id, int) or raw_id < 1:
            raise GoalError("goal update id must be a positive integer")
        else:
            update_id = raw_id
        if update_id in seen_ids:
            raise GoalError(f"duplicate goal update id: {update_id}")
        seen_ids.add(update_id)
        updates.append({"id": update_id, "progress": progress, "note": note, "created_at": created_at})
    return updates


def normalize_goal_entry(raw: dict[str, Any], *, require_timestamps: bool = False) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise GoalError("invalid goal entry")
    now = utc_now()
    status = raw.get("status") or "active"
    if status not in STATUSES:
        raise GoalError("goal status must be one of: " + ", ".join(STATUSES))
    created_at = _timestamp(
        raw.get("created_at"), "created_at", None if require_timestamps else now
    )
    updated_at = _timestamp(
        raw.get("updated_at"), "updated_at", None if require_timestamps else created_at
    )
    return {
        "title": _line(raw.get("title"), "title", MAX_TITLE, required=True),
        "area": normalize_area(raw.get("area", "personal")),
        "horizon": normalize_horizon(raw.get("horizon", "month")),
        "target_date": _target_date(raw.get("target_date")),
        "progress": _progress(raw.get("progress"), 0),
        "notes": _multiline(raw.get("notes", ""), "notes", MAX_NOTES),
        "status": status,
        "updates": _normalize_updates(raw.get("updates"), updated_at or now, require_timestamps=require_timestamps),
        "created_at": created_at,
        "updated_at": updated_at,
        "done_at": _optional_timestamp(raw.get("done_at"), "done_at"),
    }


def _row_goal(row: Any) -> dict[str, Any]:
    try:
        updates = json.loads(row["updates_json"] or "[]")
    except (TypeError, json.JSONDecodeError):
        updates = []
    return {
        "id": int(row["id"]),
        "title": row["title"],
        "area": row["area"],
        "horizon": row["horizon"],
        "target_date": row["target_date"],
        "progress": int(row["progress"]),
        "notes": row["notes"],
        "status": row["status"],
        "updates": updates if isinstance(updates, list) else [],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
        "done_at": row["done_at"],
    }


def _ts_date(value: str | None) -> date | None:
    day = local_day(value)
    return date.fromisoformat(day) if day else None


def decorate_goal(goal: dict[str, Any], today: date) -> dict[str, Any]:
    out = dict(goal)
    target = date.fromisoformat(goal["target_date"]) if goal.get("target_date") else None
    out["days_until_target"] = (target - today).days if target else None
    out["overdue_days"] = (today - target).days if target and target < today else None
    if target is None:
        out["target_state"] = "none"
    elif target < today:
        out["target_state"] = "overdue"
    elif target == today:
        out["target_state"] = "today"
    elif (target - today).days <= 7:
        out["target_state"] = "soon"
    else:
        out["target_state"] = "later"
    updates = goal.get("updates") or []
    out["update_count"] = len(updates)
    out["last_update_at"] = updates[-1]["created_at"] if updates else None
    activity = _ts_date(goal.get("updated_at") or goal.get("created_at"))
    out["stale_days"] = max(0, (today - activity).days) if activity else None
    out["needs_attention"] = bool(
        goal.get("status") == "active"
        and (
            out["target_state"] == "overdue"
            or (out["target_state"] in ("today", "soon") and int(goal.get("progress", 0)) < 100)
        )
    )
    return out


def goal_summary(goal: dict[str, Any], today: date) -> dict[str, Any]:
    full = decorate_goal(goal, today)
    notes = full.get("notes") or ""
    return {
        "id": full["id"],
        "title": full["title"],
        "area": full["area"],
        "horizon": full["horizon"],
        "target_date": full["target_date"],
        "progress": full["progress"],
        "notes": notes if len(notes) <= 240 else notes[:237] + "...",
        "status": full["status"],
        "created_at": full["created_at"],
        "updated_at": full["updated_at"],
        "done_at": full["done_at"],
        "days_until_target": full["days_until_target"],
        "overdue_days": full["overdue_days"],
        "target_state": full["target_state"],
        "update_count": full["update_count"],
        "last_update_at": full["last_update_at"],
        "stale_days": full["stale_days"],
        "needs_attention": full["needs_attention"],
    }


def format_goal(goal: dict[str, Any], today: date) -> str:
    full = decorate_goal(goal, today)
    line = (
        f"#{full['id']} [{full['status']}] {full['title']} "
        f"({full['area']}/{full['horizon']}) — {full['progress']}%"
    )
    if full.get("target_date"):
        if full["target_state"] == "overdue":
            when = f"target {full['target_date']} ({many(full['overdue_days'], 'day')} overdue)"
        elif full["target_state"] == "today":
            when = f"target {full['target_date']} (today)"
        else:
            when = f"target {full['target_date']} (in {many(full['days_until_target'], 'day')})"
        line += f" — {when}"
    if full["update_count"]:
        line += f" — {many(full['update_count'], 'update')}"
    return line


class GoalStore:
    def __init__(self, db: Any):
        self.db = db

    def _insert(self, entry: dict[str, Any], *, commit: bool = True) -> dict[str, Any]:
        columns = (
            "title", "area", "horizon", "target_date", "progress", "notes",
            "status", "updates_json", "created_at", "updated_at", "done_at",
        )
        values = (
            entry["title"], entry["area"], entry["horizon"], entry["target_date"],
            entry["progress"], entry["notes"], entry["status"],
            json.dumps(entry["updates"], ensure_ascii=False), entry["created_at"],
            entry["updated_at"], entry["done_at"],
        )
        cur = self.db.conn.execute(
            f"INSERT INTO goals({', '.join(columns)}) VALUES({', '.join('?' for _ in columns)})",
            values,
        )
        if commit:
            self.db.conn.commit()
            return self.get(int(cur.lastrowid))
        return {**entry, "id": int(cur.lastrowid)}

    def insert_normalized(self, entry: dict[str, Any], *, commit: bool = True) -> dict[str, Any]:
        return self._insert(entry, commit=commit)

    def add(
        self,
        title: str,
        *,
        area: str = "personal",
        horizon: str = "month",
        target_date: str | None = None,
        progress: int = 0,
        notes: str = "",
        now: str | datetime | None = None,
    ) -> dict[str, Any]:
        stamp = _stamp(now)
        entry = normalize_goal_entry(
            {
                "title": title, "area": area, "horizon": horizon,
                "target_date": target_date, "progress": progress, "notes": notes,
                "status": "active", "updates": [], "created_at": stamp,
                "updated_at": stamp, "done_at": None,
            }
        )
        return self._insert(entry)

    def get(self, goal_id: int) -> dict[str, Any]:
        row = self.db.conn.execute("SELECT * FROM goals WHERE id = ?", (int(goal_id),)).fetchone()
        if row is None:
            raise GoalError(f"no goal with id {goal_id}")
        return _row_goal(row)

    def list(
        self,
        *,
        status: str | None = "active",
        area: str | None = None,
        horizon: str | None = None,
        today: date | None = None,
        within_days: int | None = None,
        limit: int = 1000,
    ) -> list[dict[str, Any]]:
        limit = max(1, min(int(limit), 5000))
        if status in (None, "all"):
            rows = self.db.conn.execute(
                "SELECT * FROM goals ORDER BY CASE WHEN target_date IS NULL THEN 1 ELSE 0 END, target_date, id LIMIT ?",
                (limit,),
            ).fetchall()
        else:
            if status not in STATUSES:
                raise GoalError("goal status must be active, paused, done, dropped or all")
            rows = self.db.conn.execute(
                "SELECT * FROM goals WHERE status = ? ORDER BY CASE WHEN target_date IS NULL THEN 1 ELSE 0 END, target_date, id LIMIT ?",
                (status, limit),
            ).fetchall()
        items = [_row_goal(row) for row in rows]
        if area is not None and area != "":
            wanted_area = normalize_area(area)
            items = [item for item in items if item["area"] == wanted_area]
        if horizon is not None and horizon != "":
            wanted_horizon = normalize_horizon(horizon)
            items = [item for item in items if item["horizon"] == wanted_horizon]
        if within_days is not None:
            if isinstance(within_days, bool) or not isinstance(within_days, int) or not 0 <= within_days <= 3650:
                raise GoalError("within_days must be between 0 and 3650")
            base = today or city_today()
            end = base + timedelta(days=within_days)
            items = [
                item for item in items
                if item.get("target_date") and date.fromisoformat(item["target_date"]) <= end
            ]
        return items

    def edit(self, goal_id: int, **changes: Any) -> dict[str, Any]:
        allowed = {"title", "area", "horizon", "target_date", "notes"}
        unknown = set(changes) - allowed
        if unknown:
            raise GoalError(f"unknown goal field(s): {', '.join(sorted(unknown))}")
        if not changes:
            raise GoalError("no changes given")
        existing = self.get(goal_id)
        merged = {key: existing[key] for key in allowed}
        merged.update(changes)
        entry = normalize_goal_entry(
            {
                **merged, "progress": existing["progress"], "status": existing["status"],
                "updates": existing["updates"], "created_at": existing["created_at"],
                "updated_at": _stamp(None), "done_at": existing["done_at"],
            }
        )
        self.db.conn.execute(
            """UPDATE goals SET title = ?, area = ?, horizon = ?, target_date = ?,
                   notes = ?, updated_at = ? WHERE id = ?""",
            (
                entry["title"], entry["area"], entry["horizon"], entry["target_date"],
                entry["notes"], entry["updated_at"], int(goal_id),
            ),
        )
        self.db.conn.commit()
        return self.get(goal_id)

    def update(
        self,
        goal_id: int,
        *,
        progress: int | None = None,
        note: str = "",
        now: str | datetime | None = None,
    ) -> dict[str, Any]:
        goal = self.get(goal_id)
        if goal["status"] == "dropped":
            raise GoalError(f"goal #{goal_id} is dropped")
        clean_note = _multiline(note, "update note", MAX_UPDATE_NOTE)
        if progress is None and not clean_note:
            raise GoalError("give --progress and/or --note for a goal update")
        new_progress = goal["progress"] if progress is None else _progress(progress, goal["progress"])
        stamp = _stamp(now)
        updates = list(goal["updates"])
        next_id = max((int(item.get("id", 0)) for item in updates), default=0) + 1
        update = {"id": next_id, "progress": new_progress, "note": clean_note, "created_at": stamp}
        updates.append(update)
        self.db.conn.execute(
            "UPDATE goals SET progress = ?, updates_json = ?, updated_at = ? WHERE id = ?",
            (new_progress, json.dumps(updates, ensure_ascii=False), stamp, int(goal_id)),
        )
        self.db.conn.commit()
        return update

    def updates(self, goal_id: int) -> list[dict[str, Any]]:
        return list(self.get(goal_id)["updates"])

    def set_status(self, goal_id: int, status: str, *, now: str | datetime | None = None) -> dict[str, Any]:
        if status not in STATUSES:
            raise GoalError("goal status must be one of: " + ", ".join(STATUSES))
        goal = self.get(goal_id)
        if goal["status"] == status:
            return goal
        stamp = _stamp(now)
        done_at = stamp if status == "done" else None
        self.db.conn.execute(
            "UPDATE goals SET status = ?, done_at = ?, updated_at = ? WHERE id = ?",
            (status, done_at, stamp, int(goal_id)),
        )
        self.db.conn.commit()
        return self.get(goal_id)

    def done(self, goal_id: int, *, now: str | datetime | None = None) -> dict[str, Any]:
        goal = self.get(goal_id)
        if goal["status"] == "dropped":
            raise GoalError(f"goal #{goal_id} was dropped")
        return self.set_status(goal_id, "done", now=now)

    def pause(self, goal_id: int, *, now: str | datetime | None = None) -> dict[str, Any]:
        return self.set_status(goal_id, "paused", now=now)

    def resume(self, goal_id: int, *, now: str | datetime | None = None) -> dict[str, Any]:
        return self.set_status(goal_id, "active", now=now)

    def drop(self, goal_id: int, *, now: str | datetime | None = None) -> dict[str, Any]:
        return self.set_status(goal_id, "dropped", now=now)

    def reopen(self, goal_id: int, *, now: str | datetime | None = None) -> dict[str, Any]:
        return self.set_status(goal_id, "active", now=now)

    def delete(self, goal_id: int, *, vacuum: bool = True) -> bool:
        cur = self.db.conn.execute("DELETE FROM goals WHERE id = ?", (int(goal_id),))
        self.db.conn.commit()
        removed = cur.rowcount == 1
        if removed and vacuum:
            self.db.secure_vacuum()
        return removed

    def export_data(self) -> list[dict[str, Any]]:
        rows = self.db.conn.execute("SELECT * FROM goals ORDER BY id").fetchall()
        return [_row_goal(row) for row in rows]


# ---------------------------------------------------------------------------
# Capabilities and weekly review


def build_goals_payload(
    store: GoalStore,
    today: date,
    *,
    status: str = "active",
    area: str | None = None,
    horizon: str | None = None,
    within_days: int | None = None,
) -> dict[str, Any]:
    today = date.fromisoformat(today.isoformat())
    items = store.list(
        status=status, area=area, horizon=horizon, today=today, within_days=within_days
    )
    all_items = store.list(status="all", today=today)
    counts = {name: 0 for name in STATUSES}
    overdue = 0
    due_soon = 0
    for item in all_items:
        counts[item["status"]] += 1
        if item["status"] == "active":
            decorated = decorate_goal(item, today)
            if decorated["target_state"] == "overdue":
                overdue += 1
            elif decorated["target_state"] in ("today", "soon"):
                due_soon += 1
    return {
        "as_of": today.isoformat(),
        "status": status,
        "area": normalize_area(area) if area else None,
        "horizon": normalize_horizon(horizon) if horizon else None,
        "within_days": within_days,
        "count": len(items),
        "goals": [goal_summary(item, today) for item in items],
        "summary": {**counts, "overdue": overdue, "due_soon": due_soon},
    }


def goals_lines(output: dict[str, Any]) -> list[str]:
    items = output.get("goals") or []
    summary = output.get("summary") or {}
    if not items:
        status = output.get("status") or "active"
        if output.get("within_days") is not None:
            return [f"No {status} goals due within {output['within_days']} day{'' if output['within_days'] == 1 else 's'}."]
        if status == "active":
            return ["No active goals."]
        if status == "all":
            return ["No goals."]
        return [f"No {status} goals."]
    label = "Goals" if output.get("status") == "all" else f"{str(output.get('status', 'active')).capitalize()} goals"
    lines = [f"{label} ({len(items)}):"]
    for item in items[:10]:
        line = f"- #{item['id']} {item['title']}" + (f", {item['progress']}% done" if item["progress"] else "")
        if item.get("target_date"):
            by = f"{date.fromisoformat(item['target_date']):%-d %B %Y}"
            days = item["overdue_days"] if item["target_state"] == "overdue" else item["days_until_target"]
            line += (f", was due on {by}, {days} day{'' if days == 1 else 's'} ago" if item["target_state"] == "overdue" else ", due today" if item["target_state"] == "today"
                     else f", by {by}" + (f" ({days} day{'' if days == 1 else 's'} left)" if days <= 60 else ""))
        if item.get("status") != "active":
            line += f" [{item['status']}]"
        lines.append(line)
    if len(items) > 10:
        lines.append(f"... and {len(items) - 10} more.")
    if summary.get("overdue"):
        lines.append(f"Overdue active goals: {summary['overdue']}.")
    if summary.get("due_soon"):
        lines.append(f"Active goals due within 7 days: {summary['due_soon']}.")
    return lines


def _goals_store(ctx: CapabilityContext) -> GoalStore:
    store = getattr(ctx, "goals", None)
    if store is None:
        raise CapabilityError("goal store is not available in this context")
    return store


def _goals_preview(args: dict[str, Any], ctx: CapabilityContext) -> dict[str, Any]:
    return {"mutates": False, "effect": "read local goals with progress, target dates and due states"}


def _goals_run(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
    try:
        return build_goals_payload(
            _goals_store(ctx),
            city_today(),
            status=args.get("status", "active"),
            area=args.get("area"),
            horizon=args.get("horizon"),
            within_days=args.get("within_days"),
        )
    except GoalError as exc:
        raise CapabilityError(str(exc)) from exc


def _goals_verify(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> VerificationResult:
    try:
        today = date.fromisoformat(output["as_of"])
        fresh = build_goals_payload(
            _goals_store(ctx),
            today,
            status=args.get("status", "active"),
            area=args.get("area"),
            horizon=args.get("horizon"),
            within_days=args.get("within_days"),
        )
    except (KeyError, TypeError, ValueError, GoalError) as exc:
        return VerificationResult(False, f"goals output invalid: {exc}", {})
    if fresh != output:
        return VerificationResult(False, "goal records changed during verification", {})
    return VerificationResult(
        True,
        f"{many(fresh['count'], 'goal')} checked ({fresh['summary']['active']} active, {fresh['summary']['overdue']} overdue)",
        {"count": fresh["count"], **fresh["summary"]},
    )


def _goals_answer(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> list[str]:
    return goals_lines(output)


def _ts_in_week(value: str | None, week_from: date, week_to: date) -> bool:
    day = _ts_date(value)
    return bool(day and week_from <= day <= week_to)


def build_weekly_review(stores: Any, today: date) -> dict[str, Any]:
    today = date.fromisoformat(today.isoformat())
    week_from = today - timedelta(days=6)
    next_to = today + timedelta(days=7)

    goal_store = getattr(stores, "goals", None)
    goals_section: dict[str, Any] = {
        "counts": {name: 0 for name in STATUSES},
        "active": [],
        "overdue": [],
        "due_soon": [],
        "done_this_week": [],
        "updated_this_week": [],
    }
    if goal_store is not None:
        all_goals = goal_store.list(status="all", today=today)
        decorated = [goal_summary(item, today) for item in all_goals]
        for item in decorated:
            goals_section["counts"][item["status"]] += 1
        active = [item for item in decorated if item["status"] == "active"]
        goals_section["active"] = active
        goals_section["overdue"] = [item for item in active if item["target_state"] == "overdue"]
        goals_section["due_soon"] = [
            item for item in active if item["target_state"] in ("today", "soon")
        ]
        goals_section["done_this_week"] = [
            item for item in decorated
            if item["status"] == "done" and _ts_in_week(item.get("done_at"), week_from, today)
        ]
        updates_this_week: list[dict[str, Any]] = []
        for goal in all_goals:
            for update in goal.get("updates") or []:
                if _ts_in_week(update.get("created_at"), week_from, today):
                    updates_this_week.append(
                        {
                            "goal_id": goal["id"],
                            "title": goal["title"],
                            "progress": int(update.get("progress", goal["progress"])),
                            "note": update.get("note", ""),
                            "created_at": update.get("created_at"),
                        }
                    )
        updates_this_week.sort(key=lambda row: (row["created_at"] or "", row["goal_id"], row["progress"]))
        goals_section["updated_this_week"] = updates_this_week

    commitment_store = getattr(stores, "commitments", None)
    commitments_section: dict[str, Any] = {
        "open": 0, "overdue": [], "due_soon": [], "done_this_week": [],
    }
    if commitment_store is not None:
        open_items = commitment_store.list(status="open", today=today)
        open_summaries = [commitment_summary(item, today) for item in open_items]
        commitments_section["open"] = len(open_summaries)
        commitments_section["overdue"] = [
            item for item in open_summaries if item["due_state"] == "overdue"
        ]
        commitments_section["due_soon"] = [
            item for item in open_summaries
            if item.get("due_date") and item["due_state"] in ("today", "upcoming")
            and item["days_until_due"] is not None and 0 <= item["days_until_due"] <= 7
        ]
        done_items = commitment_store.list(status="done", today=today)
        commitments_section["done_this_week"] = [
            commitment_summary(item, today)
            for item in done_items
            if _ts_in_week(item.get("done_at"), week_from, today)
        ]

    waiting_store = getattr(stores, "waiting", None)
    waiting_section: dict[str, Any] = {"open": 0, "overdue": [], "items": []}
    if waiting_store is not None:
        waiting_items = waiting_store.list(state="waiting", today=today)
        waiting_summaries = [waiting_summary(item, today) for item in waiting_items]
        waiting_section["open"] = len(waiting_summaries)
        waiting_section["items"] = waiting_summaries
        waiting_section["overdue"] = [
            item for item in waiting_summaries
            if item.get("overdue_days") is not None and item["overdue_days"] > 0
        ]

    renewal_store = getattr(stores, "renewals", None)
    renewals_section: dict[str, Any] = {"due": 0, "items": []}
    if renewal_store is not None:
        renewal_items = [renewal_summary(item, today) for item in renewal_store.radar(today=today)]
        renewals_section["due"] = len(renewal_items)
        renewals_section["items"] = renewal_items

    capture_store = getattr(stores, "captures", None)
    captures_section: dict[str, Any] = {"inbox": 0, "items": []}
    if capture_store is not None:
        inbox = capture_store.list(state="inbox", limit=1000)
        captures_section["inbox"] = len(inbox)
        captures_section["items"] = [
            {
                "id": item["id"],
                "text": item["text"] if len(item["text"]) <= 200 else item["text"][:197] + "...",
                "suggested_destination": item["suggested_destination"],
                "created_at": item["created_at"],
            }
            for item in inbox
        ]

    watcher_store = getattr(stores, "watchers", None)
    watchers_section: dict[str, Any] = {"folders": 0, "pending": 0, "items": []}
    if watcher_store is not None:
        folders = watcher_store.list()
        pending_events = watcher_store.list_events(state="new", limit=100)
        watchers_section["folders"] = len(folders)
        watchers_section["pending"] = sum(int(item.get("pending", 0)) for item in folders)
        watchers_section["items"] = [
            {
                "id": event["id"], "folder": event["folder"], "kind": event["kind"],
                "rel_path": event["rel_path"], "size": event["size"],
                "detected_at": event["detected_at"],
            }
            for event in pending_events
        ]

    calendar_store = getattr(stores, "calendar", None)
    calendar_section: dict[str, Any] = {"upcoming": 0, "items": []}
    if calendar_store is not None:
        try:
            events = calendar_store.list_events(
                from_date=today.isoformat(), to_date=next_to.isoformat()
            )
            calendar_section["upcoming"] = len(events)
            calendar_section["items"] = [
                {
                    "uid": event.get("uid"), "summary": event.get("summary"),
                    "start": event.get("start"), "end": event.get("end"),
                    "location": event.get("location", ""),
                }
                for event in sorted(events, key=lambda item: (item.get("start", ""), item.get("uid", "")))
            ]
        except Exception as exc:
            calendar_section["error"] = str(exc)

    focus: list[str] = []
    for item in goals_section["overdue"]:
        focus.append(
            f"Goal overdue: #{item['id']} {item['title']} "
            f"({many(item['overdue_days'], 'day')} overdue, {item['progress']}%)"
        )
    for item in commitments_section["overdue"]:
        focus.append(f"Commitment overdue: #{item['id']} {item['task']} (due {item['due_date']})")
    for item in waiting_section["overdue"]:
        focus.append(
            f"Waiting overdue: {item['person']} — {item['question']} (expected {item['expected_by']})"
        )
    for item in renewals_section["items"]:
        focus.append(
            f"Renewal {item['status']}: {item['item']} ({item['expires_on']})"
        )
    for item in goals_section["due_soon"]:
        focus.append(
            f"Goal due {item['target_date']}: #{item['id']} {item['title']} ({item['progress']}%)"
        )
    for item in commitments_section["due_soon"]:
        focus.append(f"Commitment due {item['due_date']}: #{item['id']} {item['task']}")
    if captures_section["inbox"]:
        focus.append(f"{many(captures_section['inbox'], 'capture')} waiting in the capture inbox")
    if watchers_section["pending"]:
        focus.append(f"{many(watchers_section['pending'], 'new watched-file event')} to review")
    if waiting_section["open"] and not waiting_section["overdue"]:
        focus.append(f"{many(waiting_section['open'], 'question')} awaiting reply")

    highlights: list[str] = []
    for item in goals_section["done_this_week"]:
        highlights.append(f"Goal done: #{item['id']} {item['title']}")
    for update in goals_section["updated_this_week"]:
        note = f" — {update['note']}" if update.get("note") else ""
        highlights.append(
            f"Goal update: #{update['goal_id']} {update['title']} → {update['progress']}%{note}"
        )
    for item in commitments_section["done_this_week"]:
        highlights.append(f"Commitment done: #{item['id']} {item['task']}")

    return {
        "as_of": today.isoformat(),
        "window": {
            "from": week_from.isoformat(),
            "to": today.isoformat(),
            "next_7_days_to": next_to.isoformat(),
        },
        "goals": goals_section,
        "commitments": commitments_section,
        "waiting": waiting_section,
        "renewals": renewals_section,
        "captures": captures_section,
        "watchers": watchers_section,
        "calendar": calendar_section,
        "focus": focus[:8],
        "focus_total": len(focus),
        "highlights": highlights,
    }


def _short_date(value: date) -> str:
    return f"{value.day} {MONTHS[value.month - 1][:3]}"


def review_lines(output: dict[str, Any]) -> list[str]:
    today = date.fromisoformat(output["as_of"])
    week_from = date.fromisoformat(output["window"]["from"])
    if (week_from.year, week_from.month) == (today.year, today.month):
        window = f"{_short_date(week_from)} – {_short_date(today)} {today.year}"
    else:
        window = f"{_short_date(week_from)} {week_from.year} – {_short_date(today)} {today.year}"
    goals = output.get("goals") or {}
    commitments = output.get("commitments") or {}
    waiting = output.get("waiting") or {}
    renewals = output.get("renewals") or {}
    captures = output.get("captures") or {}
    watchers = output.get("watchers") or {}
    calendar = output.get("calendar") or {}
    counts = goals.get("counts") or {}
    lines = [
        f"Weekly review — {window} (as of {today.isoformat()})",
        f"Goals: {counts.get('active', 0)} active, {counts.get('paused', 0)} paused, "
        f"{len(goals.get('done_this_week') or [])} done this week; "
        f"{len(goals.get('overdue') or [])} overdue, {len(goals.get('due_soon') or [])} due soon",
        f"Commitments: {commitments.get('open', 0)} open; "
        f"{len(commitments.get('overdue') or [])} overdue, "
        f"{len(commitments.get('due_soon') or [])} due in next 7 days; "
        f"{len(commitments.get('done_this_week') or [])} done this week",
        f"Waiting: {waiting.get('open', 0)} open; {len(waiting.get('overdue') or [])} overdue",
        f"Renewals: {renewals.get('due', 0)} due/expired",
        f"Captures: {captures.get('inbox', 0)} in inbox",
        f"Watchers: {watchers.get('pending', 0)} pending across {many(watchers.get('folders', 0), 'folder')}",
        f"Calendar: {many(calendar.get('upcoming', 0), 'event')} in next 7 days",
    ]
    focus = output.get("focus") or []
    lines.append("Focus:")
    if focus:
        for item in focus:
            lines.append(f"- {item}")
        if output.get("focus_total", len(focus)) > len(focus):
            lines.append(f"... and {output['focus_total'] - len(focus)} more.")
    else:
        lines.append("- nothing urgent found")
    highlights = output.get("highlights") or []
    if highlights:
        lines.append("Highlights:")
        for item in highlights:
            lines.append(f"- {item}")
    return lines


def _review_preview(args: dict[str, Any], ctx: CapabilityContext) -> dict[str, Any]:
    return {
        "mutates": False,
        "effect": "read local goals, commitments, waiting, renewals, captures, watchers and calendar for a weekly review",
    }


def _review_run(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
    if args.get("on"):
        try:
            day = date.fromisoformat(args["on"])
        except ValueError as exc:
            raise CapabilityError(f"review date is not a real date: {args['on']!r}") from exc
    else:
        day = city_today()
    return build_weekly_review(ctx, day)


def _review_verify(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> VerificationResult:
    try:
        today = date.fromisoformat(output["as_of"])
        fresh = build_weekly_review(ctx, today)
    except (KeyError, TypeError, ValueError) as exc:
        return VerificationResult(False, f"weekly review output invalid: {exc}", {})
    if fresh != output:
        return VerificationResult(False, "weekly review inputs changed during verification", {})
    return VerificationResult(
        True,
        f"weekly review for {output['as_of']} checked "
        f"({many(len(output.get('focus') or []), 'focus item')})",
        {"as_of": output["as_of"], "focus": output.get("focus_total", 0)},
    )


def _review_answer(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> list[str]:
    return review_lines(output)


def goal_capabilities() -> list[Capability]:
    return [
        Capability(
            id="goals.list",
            description="Show local goals with progress, target dates and due states.",
            args={
                "status": ArgSpec(
                    "str", "goal status filter", default="active",
                    choices=("active", "paused", "done", "dropped", "all"),
                ),
                "area": ArgSpec("str", "goal area filter such as health, work, finance or learning", max_length=40),
                "horizon": ArgSpec("str", "goal horizon filter", choices=HORIZONS),
                "within_days": ArgSpec(
                    "int", "show goals with a target within this many days (includes overdue)",
                    min_value=0, max_value=3650,
                ),
            },
            risk=frozenset({"read"}),
            permission="read local goals",
            idempotency="read-only; safe to retry",
            rollback="none needed (read-only)",
            preview_fn=_goals_preview,
            run_fn=_goals_run,
            verify_fn=_goals_verify,
            timeout_s=10.0,
            on_shelf=True,
            examples=(
                ("what are my goals", {}),
                ("show my goals", {}),
                ("what are my active goals", {}),
                ("how are my goals going", {}),
                ("list my goals", {}),
                ("what goals are due", {}),
                ("what goals are due this week", {"within_days": 7}),
                ("what goals are due soon", {"within_days": 14}),
                ("what are my paused goals", {"status": "paused"}),
                ("what goals did I finish", {"status": "done"}),
            ),
            phrases=("goals", "goal progress", "targets"),
            answer_fn=_goals_answer,
        ),
        Capability(
            id="review.weekly",
            description="Build a weekly review of local goals, commitments, waiting replies, renewals, captures, watchers and calendar.",
            args={
                "on": ArgSpec(
                    "str", "review as of date YYYY-MM-DD (default today)",
                    pattern=r"\d{4}-\d{2}-\d{2}", max_length=10,
                ),
            },
            risk=frozenset({"read"}),
            permission="read local goals, commitments, waiting, renewals, captures, watchers and calendar",
            idempotency="read-only; safe to retry",
            rollback="none needed (read-only)",
            preview_fn=_review_preview,
            run_fn=_review_run,
            verify_fn=_review_verify,
            timeout_s=15.0,
            on_shelf=True,
            examples=(
                ("weekly review", {}),
                ("do my weekly review", {}),
                ("my weekly review", {}),
                ("week review", {}),
                ("how did my week go", {}),
                ("what should I focus on this week", {}),
            ),
            phrases=("weekly review", "week review", "weekly recap"),
            answer_fn=_review_answer,
        ),
    ]
