"""Deterministic daily brief over Sakura's explicit local stores.

Aggregates today and a short upcoming window from calendar, active reminders, open
commitments, active goals, waiting replies, renewal radar, unread mail triage, capture
inbox, watched-folder events, wellbeing trends and pending approvals. Strictly read-only:
no store is modified, no approval expiry cleanup is run, and no model/network is used.
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone
from typing import Any

from .plural import many
from .capabilities import ArgSpec, Capability, CapabilityContext, CapabilityError
from .commitments import commitment_summary
from .contacts import city_today
from .goals import goal_summary
from .limits import without
from .renewals import renewal_summary
from .records import KINDS as RECORD_KINDS, due_line as cards_line, exam_lines, line as record_line
from .waiting import waiting_summary
from .wellbeing import build_wellbeing_trends
from .verify import VerificationResult

DEFAULT_DAYS = 3
MAX_DAYS = 14
MAX_LIST = 10
MAX_FOCUS = 12
ACTIVE_JOB_STATES = ("queued", "scheduled", "running", "approval_required", "paused")
MAIL_CATEGORIES = ("needs-you", "waiting", "fyi", "junk")


class BriefError(ValueError):
    pass


def _parse_date(value: Any, field: str = "date") -> date:
    if not isinstance(value, str):
        raise BriefError(f"{field} must be a date as YYYY-MM-DD")
    text = value.strip()
    if len(text) != 10 or text[4] != "-" or text[7] != "-" or not text.replace("-", "").isdigit():
        raise BriefError(f"{field} must be a date as YYYY-MM-DD")
    try:
        return date.fromisoformat(text)
    except ValueError as exc:
        raise BriefError(f"{field} is not a real date: {value!r}") from exc


def _app_for(stores: Any) -> Any:
    app = getattr(stores, "app", None)
    if app is not None:
        return app
    if hasattr(stores, "jobs") and hasattr(stores, "db"):
        return stores
    return None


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


def _capped(items: list[dict[str, Any]], limit: int = MAX_LIST) -> list[dict[str, Any]]:
    return items[:limit]


def _event_item(event: dict[str, Any], today: date) -> dict[str, Any]:
    start_text = event.get("start_local") or event.get("start")
    end_text = event.get("end_local") or event.get("end")
    is_today = False
    day = None
    try:
        start = datetime.fromisoformat(str(start_text))
        end = datetime.fromisoformat(str(end_text))
        day = start.date().isoformat()
        if start.tzinfo is None:
            today_start = datetime.combine(today, time.min)
        else:
            today_start = datetime.combine(today, time.min, tzinfo=start.tzinfo)
        is_today = start < today_start + timedelta(days=1) and end > today_start
    except (TypeError, ValueError):
        pass
    return {
        "uid": event.get("uid", ""),
        "summary": event.get("summary", ""),
        "start": event.get("start", ""),
        "end": event.get("end", ""),
        "start_local": start_text or "",
        "end_local": end_text or "",
        "timezone": event.get("timezone", ""),
        "location": event.get("location", ""),
        "date": day,
        "is_today": is_today,
    }


def build_daily_brief(
    stores: Any,
    today: date,
    *,
    days: int = DEFAULT_DAYS,
) -> dict[str, Any]:
    if isinstance(days, bool) or not isinstance(days, int) or not 1 <= days <= MAX_DAYS:
        raise BriefError(f"days must be between 1 and {MAX_DAYS}")
    today = _parse_date(today.isoformat(), "today")
    end_date = today + timedelta(days=days - 1)
    app = _app_for(stores)

    calendar_store = getattr(stores, "calendar", None)
    calendar_section: dict[str, Any] = {"count": 0, "today_count": 0, "events": []}
    if calendar_store is not None:
        try:
            raw_events = calendar_store.list_events(
                from_date=today.isoformat(), to_date=end_date.isoformat()
            )
            items = [_event_item(event, today) for event in raw_events]
            items.sort(key=lambda item: (item.get("start_local") or item.get("start") or "", item.get("uid") or ""))
            calendar_section = {
                "count": len(items),
                "today_count": sum(1 for item in items if item["is_today"]),
                "events": _capped(items),
            }
        except Exception as exc:
            calendar_section = {
                "count": 0,
                "today_count": 0,
                "events": [],
                "error": str(exc),
            }

    commitment_store = getattr(stores, "commitments", None)
    commitments_section: dict[str, Any] = {
        "open": 0,
        "overdue": [], "overdue_total": 0,
        "due_today": [], "due_today_total": 0,
        "upcoming": [], "upcoming_total": 0,
    }
    if commitment_store is not None:
        open_items = commitment_store.list(status="open", today=today)
        summaries = [commitment_summary(item, today) for item in open_items]
        overdue = [item for item in summaries if item["due_state"] == "overdue"]
        due_today = [item for item in summaries if item["due_state"] == "today"]
        upcoming = [
            item for item in summaries
            if item["due_state"] == "upcoming"
            and item.get("due_date") is not None
            and item["due_date"] <= end_date.isoformat()
        ]
        commitments_section = {
            "open": len(summaries),
            "overdue": _capped(overdue),
            "overdue_total": len(overdue),
            "due_today": _capped(due_today),
            "due_today_total": len(due_today),
            "upcoming": _capped(upcoming),
            "upcoming_total": len(upcoming),
        }

    goal_store = getattr(stores, "goals", None)
    goals_section: dict[str, Any] = {
        "active": 0,
        "overdue": [], "overdue_total": 0,
        "due_today": [], "due_today_total": 0,
        "due_next": [], "due_next_total": 0,
    }
    if goal_store is not None:
        active_goals = goal_store.list(status="active", today=today)
        summaries = [goal_summary(item, today) for item in active_goals]
        overdue = [item for item in summaries if item["target_state"] == "overdue"]
        due_today = [item for item in summaries if item["target_state"] == "today"]
        due_next = [
            item for item in summaries
            if item.get("target_date") is not None
            and today.isoformat() < item["target_date"] <= end_date.isoformat()
        ]
        goals_section = {
            "active": len(summaries),
            "overdue": _capped(overdue),
            "overdue_total": len(overdue),
            "due_today": _capped(due_today),
            "due_today_total": len(due_today),
            "due_next": _capped(due_next),
            "due_next_total": len(due_next),
        }

    waiting_store = getattr(stores, "waiting", None)
    waiting_section: dict[str, Any] = {
        "open": 0, "overdue": [], "overdue_total": 0, "items": [], "items_total": 0,
    }
    if waiting_store is not None:
        waiting_items = waiting_store.list(state="waiting", today=today)
        summaries = [waiting_summary(item, today) for item in waiting_items]
        overdue = [
            item for item in summaries
            if item.get("overdue_days") is not None and item["overdue_days"] > 0
        ]
        waiting_section = {
            "open": len(summaries),
            "overdue": _capped(overdue),
            "overdue_total": len(overdue),
            "items": _capped(summaries),
            "items_total": len(summaries),
        }

    renewal_store = getattr(stores, "renewals", None)
    renewals_section: dict[str, Any] = {"count": 0, "items": []}
    if renewal_store is not None:
        radar = renewal_store.radar(today=today)
        summaries = [renewal_summary(item, today) for item in radar]
        renewals_section = {"count": len(summaries), "items": _capped(summaries)}

    mail_store = getattr(stores, "mail", None)
    mail_section: dict[str, Any] = {
        "unread_total": 0,
        "counts": {name: 0 for name in MAIL_CATEGORIES},
        "needs_you": [],
        "needs_you_total": 0,
    }
    if mail_store is not None:
        triage = mail_store.triage(limit=200, today=today)
        needs = triage.get("groups", {}).get("needs-you", [])
        needs_items = [
            {
                "id": item["id"],
                "from": item.get("from", ""),
                "subject": item.get("subject", ""),
                "age_days": item.get("age_days", 0),
                "reason": item.get("reason", ""),
            }
            for item in needs
        ]
        mail_section = {
            "unread_total": int(triage.get("unread_total", 0)),
            "counts": {name: int((triage.get("counts") or {}).get(name, 0)) for name in MAIL_CATEGORIES},
            "needs_you": _capped(needs_items),
            "needs_you_total": int((triage.get("counts") or {}).get("needs-you", 0)),
        }

    capture_store = getattr(stores, "captures", None)
    captures_section: dict[str, Any] = {"inbox": 0, "items": []}
    if capture_store is not None:
        inbox = capture_store.list(state="inbox", limit=1000)
        items = [
            {
                "id": item["id"],
                "text": item["text"] if len(item["text"]) <= 200 else item["text"][:197] + "...",
                "suggested_destination": item.get("suggested_destination", "note"),
                "created_at": item.get("created_at", ""),
            }
            for item in inbox
        ]
        captures_section = {"inbox": len(inbox), "items": _capped(items)}

    watcher_store = getattr(stores, "watchers", None)
    watchers_section: dict[str, Any] = {"folders": 0, "pending": 0, "items": []}
    if watcher_store is not None:
        folders = watcher_store.list()
        pending_events = watcher_store.list_events(state="new", limit=100)
        watchers_section = {
            "folders": len(folders),
            "pending": sum(int(item.get("pending", 0)) for item in folders),
            "items": _capped(
                [
                    {
                        "id": event["id"],
                        "folder": event["folder"],
                        "kind": event["kind"],
                        "rel_path": event["rel_path"],
                        "size": event.get("size"),
                        "detected_at": event.get("detected_at"),
                    }
                    for event in pending_events
                ]
            ),
        }

    wellbeing_store = getattr(stores, "wellbeing", None)
    wellbeing_section: dict[str, Any] = {
        "checked_in_today": False,
        "streak": 0,
        "latest": None,
        "week_count": 0,
        "week_days": 7,
        "week_missing_days": 7,
        "week_averages": {"mood": None, "energy": None, "sleep_hours": None, "stress": None},
    }
    if wellbeing_store is not None:
        trend = build_wellbeing_trends(wellbeing_store, end_date=today, days=7)
        latest = trend.get("latest")
        wellbeing_section = {
            "checked_in_today": bool(latest and latest.get("date") == today.isoformat()),
            "streak": int(trend.get("current_streak", 0)),
            "latest": latest,
            "week_count": int(trend.get("count", 0)),
            "week_days": 7,
            "week_missing_days": int(trend.get("missing_days", 7)),
            "week_averages": dict(trend.get("averages") or {}),
        }

    reminders_section: dict[str, Any] = {
        "active": 0,
        "overdue": [], "overdue_total": 0,
        "today": [], "today_total": 0,
        "upcoming": [], "upcoming_total": 0,
    }
    jobs = getattr(app, "jobs", None) if app is not None else None
    if jobs is not None:
        active_jobs = jobs.list(limit=5000)
        active_count = 0
        overdue: list[dict[str, Any]] = []
        due_today: list[dict[str, Any]] = []
        upcoming: list[dict[str, Any]] = []
        for job in active_jobs:
            if job.get("kind") != "reminder" or job.get("state") not in ACTIVE_JOB_STATES:
                continue
            active_count += 1
            payload = job.get("payload") if isinstance(job.get("payload"), dict) else {}
            message = str(payload.get("message") or payload.get("text") or "")
            due_day = _local_date(job.get("due_at"))
            if due_day is None:
                continue
            item = {
                "id": job.get("id", ""),
                "message": message,
                "due_at": job.get("due_at", ""),
                "due_date": due_day.isoformat(),
                "state": job.get("state", ""),
            }
            if due_day < today:
                overdue.append(item)
            elif due_day == today:
                due_today.append(item)
            elif today < due_day <= end_date:
                upcoming.append(item)
        sort_key = lambda item: (item.get("due_at") or "", item.get("id") or "")
        overdue.sort(key=sort_key)
        due_today.sort(key=sort_key)
        upcoming.sort(key=sort_key)
        reminders_section = {
            "active": active_count,
            "overdue": _capped(overdue),
            "overdue_total": len(overdue),
            "today": _capped(due_today),
            "today_total": len(due_today),
            "upcoming": _capped(upcoming),
            "upcoming_total": len(upcoming),
        }

    approvals_section: dict[str, Any] = {"pending": 0, "items": [], "items_total": 0}
    db = getattr(app, "db", None) if app is not None else None
    if db is not None:
        rows = db.conn.execute(
            "SELECT id, capability_id, expires_at, created_at FROM approvals "
            "WHERE status = 'pending' ORDER BY created_at, id"
        ).fetchall()
        items = [
            {
                "id": row["id"],
                "capability_id": row["capability_id"],
                "expires_at": row["expires_at"],
                "created_at": row["created_at"],
            }
            for row in rows
        ]
        approvals_section = {
            "pending": len(items),
            "items": items[:MAX_LIST],
            "items_total": len(items),
        }

    # Private kinds are only counted: a brief may be read aloud, or sent to the screen of a phone.
    record_store = getattr(stores, "records", None)
    coming = record_store.coming(today) if record_store is not None else []
    named = [item for item in coming if RECORD_KINDS[item["kind"]].area != "health"]
    records_section: dict[str, Any] = {
        "due_total": len(coming),
        "health_total": len(coming) - len(named),
        "items": [{"id": item["id"], "kind": item["kind"], "title": item["title"], "state": item["state"], "next_due": item["next_due"],
                   "line": record_line(item, today)} for item in named[:MAX_LIST]],
    }

    focus: list[str] = []
    if record_store is not None and (cards := cards_line(record_store, today)):
        focus.append(cards)
    focus += exam_lines(record_store, today) if record_store is not None else []
    if approvals_section["pending"]:
        focus.append(f"{many(approvals_section['pending'], 'approval')} waiting for your decision")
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
        focus.append(f"Renewal {item['status']}: {item['item']} ({item['expires_on']})")
    for item in reminders_section["overdue"]:
        focus.append(f"Reminder overdue: {item['message']} (due {item['due_date']})")
    if record_store is not None:  # only those with a number that the owner has set: a drawer that is empty for good is no news
        short = [f"{each['title']}: {each['count']:g} left" for each in record_store.list("part", today=today) if each.get("short") and "low" in (each.get("fields") or {})]
        if short:
            records_section["running_out"] = _capped(short)
    for item in records_section["items"]:
        if item["state"] in ("overdue", "today"):
            focus.append(item["line"])
    if records_section["health_total"]:
        focus.append(f"{many(records_section['health_total'], 'health record')} due: sakura records due")
    for event in calendar_section["events"]:
        if event["is_today"]:
            focus.append(_event_focus_line(event))
    for item in goals_section["due_today"]:
        focus.append(f"Goal due today: #{item['id']} {item['title']} ({item['progress']}%)")
    for item in goals_section["due_next"]:
        focus.append(
            f"Goal due {item['target_date']}: #{item['id']} {item['title']} ({item['progress']}%)"
        )
    for item in commitments_section["due_today"]:
        focus.append(f"Commitment due today: #{item['id']} {item['task']}")
    for item in commitments_section["upcoming"]:
        focus.append(f"Commitment due {item['due_date']}: #{item['id']} {item['task']}")
    for item in reminders_section["today"]:
        focus.append(f"Reminder today: {item['message']}")
    for item in reminders_section["upcoming"]:
        focus.append(f"Reminder due {item['due_date']}: {item['message']}")
    if mail_section["needs_you_total"]:
        focus.append(f"{many(mail_section['needs_you_total'], 'mail message')} need you")
    if captures_section["inbox"]:
        focus.append(f"{many(captures_section['inbox'], 'capture')} waiting in the capture inbox")
    if watchers_section["pending"]:
        focus.append(f"{many(watchers_section['pending'], 'new watched-file event')} to review")

    return without({
        "as_of": today.isoformat(),
        "window": {
            "from": today.isoformat(),
            "to": end_date.isoformat(),
            "days": days,
        },
        "approvals": approvals_section,
        "calendar": calendar_section,
        "reminders": reminders_section,
        "commitments": commitments_section,
        "goals": goals_section,
        "waiting": waiting_section,
        "renewals": renewals_section,
        "mail": mail_section,
        "captures": captures_section,
        "watchers": watchers_section,
        "wellbeing": wellbeing_section,
        "records": records_section,
        "focus": focus[:MAX_FOCUS],
        "focus_total": len(focus),
    })


def _event_focus_line(event: dict[str, Any]) -> str:
    start_text = event.get("start_local") or event.get("start") or ""
    end_text = event.get("end_local") or event.get("end") or ""
    try:
        start = datetime.fromisoformat(str(start_text))
        end = datetime.fromisoformat(str(end_text))
        if start.date() == end.date():
            when = f"{start.strftime('%H:%M')}–{end.strftime('%H:%M')}"
        else:
            when = f"{start.strftime('%Y-%m-%d %H:%M')} to {end.strftime('%Y-%m-%d %H:%M')}"
    except (TypeError, ValueError):
        when = str(start_text)
    where = f" (where: {event['location']})" if event.get("location") else ""
    return f"Today {when}: {event.get('summary') or '(untitled)'}{where}"


def _event_line(event: dict[str, Any]) -> str:
    start_text = event.get("start_local") or event.get("start") or ""
    end_text = event.get("end_local") or event.get("end") or ""
    try:
        start = datetime.fromisoformat(str(start_text))
        end = datetime.fromisoformat(str(end_text))
        day = start.strftime("%Y-%m-%d")
        if start.date() == end.date():
            when = f"{day} {start.strftime('%H:%M')}–{end.strftime('%H:%M')}"
        else:
            when = f"{day} {start.strftime('%H:%M')} to {end.strftime('%Y-%m-%d %H:%M')}"
    except (TypeError, ValueError):
        when = str(start_text)
    where = f" (where: {event['location']})" if event.get("location") else ""
    return f"- {when}: {event.get('summary') or '(untitled)'}{where} [{event.get('uid')}]"


def _format_wellbeing_latest(latest: dict[str, Any] | None) -> str:
    if not latest:
        return ""
    parts = [f"mood {latest['mood']}/5"] if latest.get("mood") is not None else []
    if latest.get("energy") is not None:
        parts.append(f"energy {latest['energy']}/5")
    if latest.get("sleep_hours") is not None:
        parts.append(f"sleep {latest['sleep_hours']:g}h")
    if latest.get("stress") is not None:
        parts.append(f"stress {latest['stress']}/5")
    return f"Latest {latest.get('date')}: " + ", ".join(parts)


def brief_lines(output: dict[str, Any]) -> list[str]:
    today = date.fromisoformat(output["as_of"])
    window = output.get("window") or {}
    days = int(window.get("days", DEFAULT_DAYS))
    end_text = window.get("to", output["as_of"])
    lines = [
        f"Daily brief — {today.strftime('%a %d %b %Y')} "
        f"(window {output['as_of']}..{end_text}, {many(days, 'day')})"
    ]
    head = len(lines)
    focus = output.get("focus") or []
    if focus:
        lines.append("Focus:")
        for item in focus:
            lines.append(f"- {item}")
        total = int(output.get("focus_total", len(focus)))
        if total > len(focus):
            lines.append(f"... and {total - len(focus)} more.")

    calendar = output.get("calendar") or {}
    if calendar.get("error") or calendar.get("events"):
        lines.append(
            f"Calendar: {many(calendar.get('count', 0), 'event')} in window "
            f"({calendar.get('today_count', 0)} today)"
        )
    if calendar.get("error"):
        lines.append(f"- calendar error: {calendar['error']}")
    elif calendar.get("events"):
        for event in calendar["events"]:
            lines.append(_event_line(event))

    reminders = output.get("reminders") or {}
    if reminders.get("active"):
        lines.append(
            f"Reminders: {reminders.get('active', 0)} active; "
            f"{reminders.get('overdue_total', 0)} overdue, "
            f"{reminders.get('today_total', 0)} today, "
            f"{reminders.get('upcoming_total', 0)} upcoming"
        )
    if reminders.get("overdue_total") or reminders.get("today_total") or reminders.get("upcoming_total"):
        for label, key in (("overdue", "overdue"), ("today", "today"), ("upcoming", "upcoming")):
            for item in reminders.get(key) or []:
                lines.append(f"- [{label}] {item['message']} (due {item['due_date']})")

    commitments = output.get("commitments") or {}
    if commitments.get("open"):
        lines.append(
            f"Commitments: {commitments.get('open', 0)} open; "
            f"{commitments.get('overdue_total', 0)} overdue, "
            f"{commitments.get('due_today_total', 0)} due today, "
            f"{commitments.get('upcoming_total', 0)} upcoming"
        )
    if commitments.get("open"):
        for label, key in (("overdue", "overdue"), ("today", "due_today"), ("upcoming", "upcoming")):
            for item in commitments.get(key) or []:
                due = f" — due {item['due_date']}" if item.get("due_date") else ""
                lines.append(f"- [{label}] #{item['id']} {item['task']}{due}")

    goals = output.get("goals") or {}
    if goals.get("active"):
        lines.append(
            f"Goals: {goals.get('active', 0)} active; "
            f"{goals.get('overdue_total', 0)} overdue, "
            f"{goals.get('due_today_total', 0)} due today, "
            f"{goals.get('due_next_total', 0)} due in window"
        )
    if goals.get("active"):
        for label, key in (("overdue", "overdue"), ("today", "due_today"), ("upcoming", "due_next")):
            for item in goals.get(key) or []:
                target = f" — target {item['target_date']}" if item.get("target_date") else ""
                lines.append(
                    f"- [{label}] #{item['id']} {item['title']} ({item['progress']}%){target}"
                )

    waiting = output.get("waiting") or {}
    if waiting.get("open"):
        lines.append(
            f"Waiting: {waiting.get('open', 0)} open; {waiting.get('overdue_total', 0)} overdue"
        )
    if waiting.get("open"):
        for item in waiting.get("items") or []:
            expected = f"expected {item['expected_by']}" if item.get("expected_by") else "no expected date"
            lines.append(
                f"- {item['person']} — {item['question']} ({expected}, {many(item['age_days'], 'day')} old)"
            )

    renewals = output.get("renewals") or {}
    if renewals.get("count"):
        lines.append(f"Renewals: {renewals.get('count', 0)} due/expired")
    if renewals.get("count"):
        for item in renewals.get("items") or []:
            lines.append(
                f"- [{item['status']}] {item['item']} ({item['kind']}) — "
                f"expires {item['expires_on']} ({many(item['days_until_expiry'], 'day')})"
            )

    mail = output.get("mail") or {}
    counts = mail.get("counts") or {}
    if mail.get("unread_total"):
        lines.append(
            f"Mail: {mail.get('unread_total', 0)} unread ("
            + ", ".join(f"{name} {counts.get(name, 0)}" for name in MAIL_CATEGORIES)
            + ")"
        )
    if mail.get("unread_total"):
        if mail.get("needs_you"):
            for item in mail["needs_you"]:
                lines.append(
                    f"- #{item['id']} {item['from']} — {item.get('subject') or '(no subject)'} "
                    f"({item.get('age_days', 0)}d) — {item.get('reason', '')}"
                )
            if mail.get("needs_you_total", 0) > len(mail["needs_you"]):
                lines.append(f"... and {mail['needs_you_total'] - len(mail['needs_you'])} more needs-you.")
        else:
            lines.append("- no unread mail needs you")

    captures = output.get("captures") or {}
    if captures.get("inbox"):
        lines.append(f"Captures: {captures.get('inbox', 0)} in inbox")
    if captures.get("inbox"):
        for item in captures.get("items") or []:
            lines.append(f"- #{item['id']} [{item['suggested_destination']}] {item['text']}")

    watchers = output.get("watchers") or {}
    if watchers.get("pending"):
        lines.append(
            f"Watchers: {watchers.get('pending', 0)} pending across "
            f"{many(watchers.get('folders', 0), 'folder')}"
        )
    if watchers.get("pending"):
        for item in watchers.get("items") or []:
            lines.append(f"- {item['kind']} {item['rel_path']} ({item['folder']})")

    wellbeing = output.get("wellbeing") or {}
    status = "checked in today" if wellbeing.get("checked_in_today") else "no check-in today"
    if wellbeing.get("latest") or wellbeing.get("week_count"):
        lines.append(
            f"Wellbeing: {status}; 7-day streak {wellbeing.get('streak', 0)}, "
            f"{wellbeing.get('week_count', 0)}/7 check-ins"
        )
    latest = wellbeing.get("latest")
    if latest:
        lines.append(f"- {_format_wellbeing_latest(latest)}")
    averages = wellbeing.get("week_averages") or {}
    average_parts = []
    for key, label, suffix in (
        ("mood", "mood", "/5"),
        ("energy", "energy", "/5"),
        ("sleep_hours", "sleep", "h"),
        ("stress", "stress", "/5"),
    ):
        value = averages.get(key)
        if value is not None:
            average_parts.append(f"{label} {value:g}{suffix}")
    if average_parts:
        lines.append("- 7-day average: " + ", ".join(average_parts))

    records = output.get("records") or {}
    if records.get("due_total"):
        lines.append(f"Records: {records['due_total']} due or coming up")
        lines += [f"- {item['line']}" for item in records["items"]]
        if records["health_total"]:
            lines.append(f"- {records['health_total']} about health: sakura records due")

    if records.get("running_out"):
        lines.append(f"Running out: {', '.join(records['running_out'])}")

    approvals = output.get("approvals") or {}
    if approvals.get("pending"):
        lines.append(f"Approvals: {approvals.get('pending', 0)} pending")
    if approvals.get("pending"):
        for item in approvals.get("items") or []:
            lines.append(f"- {item['id']} {item['capability_id']} (expires {item['expires_at']})")
    if len(lines) == head:
        lines.append("Nothing is planned, due or waiting for you.")
    return lines


def _preview(args: dict[str, Any], ctx: CapabilityContext) -> dict[str, Any]:
    return {
        "mutates": False,
        "effect": "read local calendar, reminders, commitments, goals, waiting, renewals, mail, captures, watchers, wellbeing, records and pending approvals for a daily brief",
    }


def _run(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
    try:
        day = _parse_date(args["on"], "on") if args.get("on") else city_today()
        return build_daily_brief(
            ctx, day, days=int(args.get("days", DEFAULT_DAYS))
        )
    except (BriefError, ValueError) as exc:
        raise CapabilityError(str(exc)) from exc


def _verify(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> VerificationResult:
    try:
        today = date.fromisoformat(output["as_of"])
        days = int(output["window"]["days"])
        fresh = build_daily_brief(ctx, today, days=days)
    except (KeyError, TypeError, ValueError, BriefError) as exc:
        return VerificationResult(False, f"daily brief output invalid: {exc}", {})
    if fresh != output:
        return VerificationResult(False, "daily brief inputs changed during verification", {})
    return VerificationResult(
        True,
        f"daily brief for {output['as_of']} checked "
        f"({many(len(output.get('focus') or []), 'focus item')})",
        {
            "as_of": output["as_of"],
            "days": days,
            "focus": output.get("focus_total", 0),
        },
    )


def _answer(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> list[str]:
    return brief_lines(output)


def brief_capabilities() -> list[Capability]:
    return [
        Capability(
            id="brief.daily",
            description=(
                "Build a deterministic daily brief from local calendar, reminders, commitments, "
                "goals, waiting replies, renewals, mail, captures, watchers, wellbeing and pending approvals."
            ),
            args={
                "on": ArgSpec(
                    "str", "report date YYYY-MM-DD (default today)",
                    pattern=r"\d{4}-\d{2}-\d{2}", max_length=10,
                ),
                "days": ArgSpec(
                    "int", f"number of local days starting on the report date (default {DEFAULT_DAYS}; 1 = today only)",
                    default=DEFAULT_DAYS, min_value=1, max_value=MAX_DAYS,
                ),
            },
            risk=frozenset({"read"}),
            permission=(
                "read local calendar, reminders, commitments, goals, waiting replies, "
                "renewals, mail, captures, watchers, wellbeing and pending approvals"
            ),
            idempotency="read-only; safe to retry",
            rollback="none needed (read-only)",
            preview_fn=_preview,
            run_fn=_run,
            verify_fn=_verify,
            timeout_s=15.0,
            on_shelf=True,
            examples=(
                ("daily brief", {}),
                ("morning brief", {}),
                ("show my daily brief", {}),
                ("what should I do today", {}),
                ("brief me", {}),
                ("start my day", {}),
                ("what is on my plate today", {}),
            ),
            phrases=("daily brief", "morning brief", "today's brief", "what is on today", "start my day"),
            answer_fn=_answer,
        )
    ]
