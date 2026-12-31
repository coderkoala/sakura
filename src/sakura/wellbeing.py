"""Explicit local wellbeing check-ins and deterministic trend summaries.

One self-reported check-in per local date: mood (1–5, required), optional energy and
stress (1–5), optional sleep hours (0–24) and an optional private note. Trends compare a
window with the previous equal-length window. Everything is local; no model, network or
medical advice is involved.
"""

from __future__ import annotations

import math
import re
from datetime import date, datetime, timedelta, timezone
from typing import Any

from .capabilities import ArgSpec, Capability, CapabilityContext, CapabilityError
from .contacts import city_today
from .db import utc_now
from .verify import VerificationResult

MAX_NOTE = 2000
DEFAULT_DAYS = 14
MAX_DAYS = 365
BAD_CHARS = frozenset(chr(code) for code in (*range(0, 9), 11, 12, *range(14, 32), 127))
METRICS = ("mood", "energy", "sleep_hours", "stress")
METRIC_LABELS = {"mood": "Mood", "energy": "Energy", "sleep_hours": "Sleep", "stress": "Stress"}


class WellbeingError(ValueError):
    pass


def _clean_note(value: Any) -> str:
    if value is None:
        value = ""
    if not isinstance(value, str):
        raise WellbeingError("wellbeing note must be a string")
    text = value.replace("\r\n", "\n").replace("\r", "\n")
    if any(char in BAD_CHARS for char in text):
        raise WellbeingError("wellbeing note contains control characters")
    text = text.strip()
    if len(text) > MAX_NOTE:
        raise WellbeingError(f"wellbeing note exceeds {MAX_NOTE} characters")
    return text


def _date(value: Any, field: str = "date") -> str:
    if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value.strip()):
        raise WellbeingError(f"wellbeing {field} must be a date as YYYY-MM-DD")
    try:
        return date.fromisoformat(value.strip()).isoformat()
    except ValueError as exc:
        raise WellbeingError(f"wellbeing {field} is not a real date: {value!r}") from exc


def _scale(value: Any, field: str, *, required: bool = False) -> int | None:
    if value is None or value == "":
        if required:
            raise WellbeingError(f"wellbeing {field} is required (integer 1-5)")
        return None
    if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= 5:
        raise WellbeingError(f"wellbeing {field} must be an integer between 1 and 5")
    return value


def _sleep(value: Any) -> float | None:
    if value is None or value == "":
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise WellbeingError("wellbeing sleep_hours must be a number between 0 and 24")
    number = float(value)
    if not math.isfinite(number) or not 0 <= number <= 24:
        raise WellbeingError("wellbeing sleep_hours must be a number between 0 and 24")
    return number


def _timestamp(value: Any, field: str, default: str | None) -> str:
    if value is None or value == "":
        if default is None:
            raise WellbeingError(f"wellbeing {field} is missing")
        return default
    if not isinstance(value, str) or not value.strip():
        raise WellbeingError(f"wellbeing {field} must be an ISO-8601 timestamp")
    text = value.strip()
    candidate = text[:-1] + "+00:00" if text.endswith("Z") else text
    try:
        parsed = datetime.fromisoformat(candidate)
    except ValueError as exc:
        raise WellbeingError(f"wellbeing {field} is not a valid ISO-8601 timestamp") from exc
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc).isoformat(timespec="seconds")


def _stamp(now: str | datetime | None) -> str:
    if now is None:
        return utc_now()
    if isinstance(now, datetime):
        current = now if now.tzinfo else now.replace(tzinfo=timezone.utc)
        return current.astimezone(timezone.utc).isoformat(timespec="seconds")
    if isinstance(now, str):
        return _timestamp(now, "now", None)
    raise WellbeingError("wellbeing time must be an ISO timestamp or datetime")


def normalize_checkin_entry(raw: dict[str, Any], *, require_timestamps: bool = False) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise WellbeingError("invalid wellbeing entry")
    now = utc_now()
    return {
        "date": _date(raw.get("date")),
        "mood": _scale(raw.get("mood"), "mood", required=True),
        "energy": _scale(raw.get("energy"), "energy"),
        "sleep_hours": _sleep(raw.get("sleep_hours")),
        "stress": _scale(raw.get("stress"), "stress"),
        "note": _clean_note(raw.get("note", "")),
        "created_at": _timestamp(
            raw.get("created_at"), "created_at", None if require_timestamps else now
        ),
        "updated_at": _timestamp(
            raw.get("updated_at"), "updated_at", None if require_timestamps else now
        ),
    }


def _row_checkin(row: Any) -> dict[str, Any]:
    return {
        "id": int(row["id"]),
        "date": row["date"],
        "mood": int(row["mood"]),
        "energy": int(row["energy"]) if row["energy"] is not None else None,
        "sleep_hours": float(row["sleep_hours"]) if row["sleep_hours"] is not None else None,
        "stress": int(row["stress"]) if row["stress"] is not None else None,
        "note": row["note"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def _entry_summary(item: dict[str, Any]) -> dict[str, Any]:
    return {
        "date": item["date"],
        "mood": item["mood"],
        "energy": item["energy"],
        "sleep_hours": item["sleep_hours"],
        "stress": item["stress"],
    }


def checkin_summary(item: dict[str, Any]) -> dict[str, Any]:
    out = dict(item)
    note = out.get("note") or ""
    out["note"] = note if len(note) <= 240 else note[:237] + "..."
    return out


def format_checkin(item: dict[str, Any]) -> str:
    parts = [f"mood {item['mood']}/5"]
    if item.get("energy") is not None:
        parts.append(f"energy {item['energy']}/5")
    if item.get("sleep_hours") is not None:
        parts.append(f"sleep {item['sleep_hours']:g}h")
    if item.get("stress") is not None:
        parts.append(f"stress {item['stress']}/5")
    note = (item.get("note") or "").strip()
    if note:
        one = " ".join(note.split())
        parts.append("note: " + (one if len(one) <= 120 else one[:117] + "..."))
    return f"#{item['id']} {item['date']} — " + ", ".join(parts)


class WellbeingStore:
    def __init__(self, db: Any):
        self.db = db

    def _insert(self, entry: dict[str, Any], *, commit: bool = True) -> dict[str, Any]:
        columns = (
            "date", "mood", "energy", "sleep_hours", "stress", "note",
            "created_at", "updated_at",
        )
        values = tuple(entry[column] for column in columns)
        cur = self.db.conn.execute(
            f"INSERT INTO wellbeing_checkins({', '.join(columns)}) VALUES({', '.join('?' for _ in columns)})",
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
        *,
        mood: int,
        date: str | None = None,
        energy: int | None = None,
        sleep_hours: float | None = None,
        stress: int | None = None,
        note: str = "",
        now: str | datetime | None = None,
    ) -> dict[str, Any]:
        stamp = _stamp(now)
        day = _date(date) if date else city_today().isoformat()
        entry = normalize_checkin_entry(
            {
                "date": day, "mood": mood, "energy": energy, "sleep_hours": sleep_hours,
                "stress": stress, "note": note, "created_at": stamp, "updated_at": stamp,
            }
        )
        existing = self.db.conn.execute(
            "SELECT id FROM wellbeing_checkins WHERE date = ?", (day,)
        ).fetchone()
        if existing is not None:
            raise WellbeingError(
                f"a wellbeing check-in for {day} already exists (#{existing['id']}); use edit"
            )
        try:
            return self._insert(entry)
        except Exception as exc:
            if "UNIQUE" in str(exc).upper():
                raise WellbeingError(
                    f"a wellbeing check-in for {day} already exists; use edit"
                ) from exc
            raise

    def get(self, checkin_id: int) -> dict[str, Any]:
        row = self.db.conn.execute(
            "SELECT * FROM wellbeing_checkins WHERE id = ?", (int(checkin_id),)
        ).fetchone()
        if row is None:
            raise WellbeingError(f"no wellbeing check-in with id {checkin_id}")
        return _row_checkin(row)

    def get_by_date(self, day: str) -> dict[str, Any]:
        clean = _date(day)
        row = self.db.conn.execute(
            "SELECT * FROM wellbeing_checkins WHERE date = ?", (clean,)
        ).fetchone()
        if row is None:
            raise WellbeingError(f"no wellbeing check-in for {clean}")
        return _row_checkin(row)

    def resolve(self, ref: Any) -> dict[str, Any]:
        if isinstance(ref, dict):
            return ref
        if isinstance(ref, int) and not isinstance(ref, bool):
            return self.get(ref)
        if not isinstance(ref, str) or not ref.strip():
            raise WellbeingError("give a wellbeing check-in date YYYY-MM-DD or id")
        text = ref.strip()
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", text):
            return self.get_by_date(text)
        if text.isdigit():
            return self.get(int(text))
        raise WellbeingError(f"no wellbeing check-in for {ref!r} (use a date YYYY-MM-DD or id)")

    def list(
        self,
        *,
        from_date: str | None = None,
        to_date: str | None = None,
        days: int | None = None,
        today: date | None = None,
        limit: int = 365,
    ) -> list[dict[str, Any]]:
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 5000:
            raise WellbeingError("limit must be between 1 and 5000")
        if days is not None:
            if isinstance(days, bool) or not isinstance(days, int) or not 1 <= days <= MAX_DAYS:
                raise WellbeingError(f"days must be between 1 and {MAX_DAYS}")
            if from_date is not None or to_date is not None:
                raise WellbeingError("use days alone, or from_date/to_date")
            end = today or city_today()
            start = end - timedelta(days=days - 1)
            from_date, to_date = start.isoformat(), end.isoformat()
        start = _date(from_date, "from_date") if from_date else None
        end = _date(to_date, "to_date") if to_date else None
        if start and end and start > end:
            raise WellbeingError("from_date must not be after to_date")
        clauses: list[str] = []
        params: list[Any] = []
        if start:
            clauses.append("date >= ?")
            params.append(start)
        if end:
            clauses.append("date <= ?")
            params.append(end)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        rows = self.db.conn.execute(
            f"SELECT * FROM wellbeing_checkins {where} ORDER BY date DESC, id DESC LIMIT ?",
            (*params, limit),
        ).fetchall()
        return [_row_checkin(row) for row in rows]

    def edit(self, ref: Any, **changes: Any) -> dict[str, Any]:
        allowed = {"mood", "energy", "sleep_hours", "stress", "note"}
        unknown = set(changes) - allowed
        if unknown:
            raise WellbeingError(f"unknown wellbeing field(s): {', '.join(sorted(unknown))}")
        if not changes:
            raise WellbeingError("no changes given")
        existing = self.resolve(ref)
        merged = {key: existing[key] for key in allowed}
        merged.update(changes)
        entry = normalize_checkin_entry(
            {
                **merged, "date": existing["date"], "created_at": existing["created_at"],
                "updated_at": _stamp(None),
            }
        )
        self.db.conn.execute(
            """UPDATE wellbeing_checkins SET mood = ?, energy = ?, sleep_hours = ?,
                   stress = ?, note = ?, updated_at = ? WHERE id = ?""",
            (
                entry["mood"], entry["energy"], entry["sleep_hours"], entry["stress"],
                entry["note"], entry["updated_at"], existing["id"],
            ),
        )
        self.db.conn.commit()
        return self.get(existing["id"])

    def delete(self, ref: Any, *, vacuum: bool = True) -> bool:
        try:
            existing = self.resolve(ref)
        except WellbeingError:
            return False
        cur = self.db.conn.execute(
            "DELETE FROM wellbeing_checkins WHERE id = ?", (existing["id"],)
        )
        self.db.conn.commit()
        removed = cur.rowcount == 1
        if removed and vacuum:
            self.db.secure_vacuum()
        return removed

    def export_data(self) -> list[dict[str, Any]]:
        rows = self.db.conn.execute(
            "SELECT * FROM wellbeing_checkins ORDER BY id"
        ).fetchall()
        return [_row_checkin(row) for row in rows]


# ---------------------------------------------------------------------------
# Trend summaries and capability


def _average(items: list[dict[str, Any]], metric: str) -> float | None:
    values = [float(item[metric]) for item in items if item.get(metric) is not None]
    if not values:
        return None
    return round(sum(values) / len(values), 2)


def _delta(current: float | None, previous: float | None) -> float | None:
    if current is None or previous is None:
        return None
    value = round(current - previous, 2)
    return 0.0 if value == 0 else value


def build_wellbeing_trends(store: WellbeingStore, *, end_date: date, days: int = DEFAULT_DAYS) -> dict[str, Any]:
    if isinstance(days, bool) or not isinstance(days, int) or not 1 <= days <= MAX_DAYS:
        raise WellbeingError(f"days must be between 1 and {MAX_DAYS}")
    start = end_date - timedelta(days=days - 1)
    previous_end = start - timedelta(days=1)
    previous_start = previous_end - timedelta(days=days - 1)
    current = store.list(
        from_date=start.isoformat(), to_date=end_date.isoformat(), limit=MAX_DAYS + 1
    )
    previous = store.list(
        from_date=previous_start.isoformat(), to_date=previous_end.isoformat(),
        limit=MAX_DAYS + 1,
    )
    current_sorted = sorted(current, key=lambda item: item["date"])
    current_averages = {metric: _average(current_sorted, metric) for metric in METRICS}
    previous_averages = {metric: _average(previous, metric) for metric in METRICS}
    deltas = {
        metric: _delta(current_averages[metric], previous_averages[metric])
        for metric in METRICS
    }
    dates = {item["date"] for item in current_sorted}
    streak = 0
    cursor = end_date
    while cursor.isoformat() in dates:
        streak += 1
        cursor -= timedelta(days=1)
    count = len(current_sorted)
    latest = _entry_summary(current_sorted[-1]) if current_sorted else None
    return {
        "as_of": end_date.isoformat(),
        "from_date": start.isoformat(),
        "to_date": end_date.isoformat(),
        "days": days,
        "count": count,
        "missing_days": days - count,
        "coverage_pct": round(count / days * 100, 1),
        "averages": current_averages,
        "previous": {
            "from_date": previous_start.isoformat(),
            "to_date": previous_end.isoformat(),
            "count": len(previous),
            "averages": previous_averages,
        },
        "deltas": deltas,
        "current_streak": streak,
        "latest": latest,
        "entries": [_entry_summary(item) for item in current_sorted],
    }


def _format_value(metric: str, value: float | None) -> str:
    if value is None:
        return "no data"
    if metric == "sleep_hours":
        return f"{value:g} h/night"
    return f"{value:g}/5"


def trend_lines(output: dict[str, Any]) -> list[str]:
    days = output["days"]
    to_date = output["to_date"]
    if output["count"] == 0:
        return [
            f"No wellbeing check-ins in the {days} day(s) ending {to_date}. "
            "Say how you feel, from 1 to 5, and how long you slept, or: sakura wellbeing add --mood 1-5"
        ]
    lines = [
        f"Wellbeing — last {days} day(s) ending {to_date}: {output['count']} check-in(s), "
        f"{output['missing_days']} day(s) missing, current streak {output['current_streak']} day(s)."
    ]
    for metric in METRICS:
        value = output["averages"].get(metric)
        if value is None:
            continue
        delta = output["deltas"].get(metric)
        line = f"- {METRIC_LABELS[metric]}: {_format_value(metric, value)}"
        if delta is not None:
            if delta == 0:
                line += " (same as previous window)"
            else:
                direction = "up" if delta > 0 else "down"
                line += f" ({direction} {abs(delta):g} vs previous {days} day(s))"
        lines.append(line)
    latest = output.get("latest")
    if latest:
        tail = f"Latest {latest['date']}: mood {latest['mood']}/5"
        for metric, label in (("energy", "energy"), ("sleep_hours", "sleep"), ("stress", "stress")):
            if latest.get(metric) is not None:
                tail += f", {label} {_format_value(metric, float(latest[metric]))}"
        lines.append(tail)
    return lines


def _store(ctx: CapabilityContext) -> WellbeingStore:
    store = getattr(ctx, "wellbeing", None)
    if store is None:
        raise CapabilityError("wellbeing store is not available in this context")
    return store


def _trends_preview(args: dict[str, Any], ctx: CapabilityContext) -> dict[str, Any]:
    return {
        "mutates": False,
        "effect": "read local self-reported wellbeing check-ins and calculate trend summaries",
    }


def _trends_run(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
    try:
        if args.get("on"):
            end = date.fromisoformat(_date(args["on"], "on"))
        else:
            end = city_today()
        return build_wellbeing_trends(
            _store(ctx), end_date=end, days=int(args.get("days", DEFAULT_DAYS))
        )
    except (WellbeingError, ValueError) as exc:
        raise CapabilityError(str(exc)) from exc


def _trends_verify(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> VerificationResult:
    try:
        end = date.fromisoformat(output["to_date"])
        days = int(output["days"])
        fresh = build_wellbeing_trends(_store(ctx), end_date=end, days=days)
    except (KeyError, TypeError, ValueError, WellbeingError) as exc:
        return VerificationResult(False, f"wellbeing output invalid: {exc}", {})
    if fresh != output:
        return VerificationResult(False, "wellbeing records changed during verification", {})
    return VerificationResult(
        True,
        f"wellbeing trends checked ({fresh['count']} check-in(s) in {days} day(s), "
        f"streak {fresh['current_streak']})",
        {"count": fresh["count"], "days": days, "streak": fresh["current_streak"]},
    )


def _trends_answer(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> list[str]:
    return trend_lines(output)


def _note_values(args: dict[str, Any], ctx: CapabilityContext) -> tuple[dict[str, Any] | None, dict[str, Any]]:
    """What is there for today, and what is new."""
    try:
        old = _store(ctx).get_by_date(city_today().isoformat())
    except WellbeingError:
        old = None
    new = {key: float(args[key]) if key == "sleep_hours" else args[key] for key in (*METRICS, "note") if args.get(key) is not None}
    if new.get("sleep_hours", 0) > 24:
        raise CapabilityError("a night has no more than 24 hours")
    if old is None and "mood" not in new and "sleep_hours" in new:
        raise CapabilityError(f"not noted yet. Answer what they said first, in a few words. The first note of a day needs how they feel, too. Say that the {new['sleep_hours']:g} hours are not written down yet, and ask how they feel today from 1 (bad) to 5 (very good). "
                              f"With their number call this again with mood and sleep_hours={new['sleep_hours']:g}")
    if old is None and "mood" not in new:
        raise CapabilityError("nothing is noted. Answer what they said first, kindly and like a person. Only then may you offer to note today from 1 (bad) to 5 (very good)")
    if not new:
        raise CapabilityError("say what to note")
    return old, new


def _note_effect(args: dict[str, Any], ctx: CapabilityContext) -> dict[str, Any]:
    _old, new = _note_values(args, ctx)
    told = [f"{METRIC_LABELS[key].lower()} {f'{new[key]:g} hours' if key == 'sleep_hours' else f'{new[key]} of 5'}" for key in METRICS if key in new]
    return {"mutates": True, "effect": f"note for today: {', '.join([*told, *([new['note']] if new.get('note') else [])])}"}


def _note_run(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
    old, new = _note_values(args, ctx)
    try:
        return {"checkin": _store(ctx).add(**new) if old is None else _store(ctx).edit(old["id"], **new)}
    except WellbeingError as exc:
        raise CapabilityError(str(exc)) from exc


def _note_kept(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> VerificationResult:
    kept = _store(ctx).get_by_date(city_today().isoformat())
    good = all(kept.get(key) == (float(args[key]) if key == "sleep_hours" else args[key]) for key in METRICS if args.get(key) is not None)
    return VerificationResult(good, "it is noted" if good else "it is not noted as it was said")


def wellbeing_capabilities() -> list[Capability]:
    return [
        Capability(
            id="wellbeing.add",
            description="Write down how the owner feels today and how long they slept: \"I slept six hours\", \"I feel tired\". Once a day; more is added to it.",
            args={
                "mood": ArgSpec("int", "how they feel, 1 (bad) to 5 (very good), as they said it. Ask, do not guess", min_value=1, max_value=5),
                "sleep_hours": ArgSpec("str", "hours of sleep last night, such as 6 or 7.5", pattern=r"\d{1,2}(?:\.\d{1,2})?"),
                "energy": ArgSpec("int", "1 to 5", min_value=1, max_value=5),
                "stress": ArgSpec("int", "1 to 5", min_value=1, max_value=5),
                "note": ArgSpec("str", "a few words of theirs", max_length=500),
            },
            risk=frozenset({"modify"}),
            permission="change what you keep in Sakura",
            idempotency="safe to repeat",
            rollback="undo that, or sakura wellbeing edit",
            preview_fn=_note_effect,
            run_fn=_note_run,
            verify_fn=_note_kept,
            answer_fn=lambda ctx, args, output: "Noted for today.",
            timeout_s=10.0,
            on_shelf=True,
            model_local_only=True,
            phrases=("I slept", "hours of sleep", "I feel", "I'm feeling", "my mood", "slept badly", "slept well"),
        ),
        Capability(
            id="wellbeing.trends",
            description="Show self-reported wellbeing check-in trends (mood, energy, sleep, stress) from local records.",
            args={
                "days": ArgSpec(
                    "int", f"look back this many days ending on the report date (default {DEFAULT_DAYS})",
                    default=DEFAULT_DAYS, min_value=1, max_value=MAX_DAYS,
                ),
                "on": ArgSpec(
                    "str", "report window ending on this local date YYYY-MM-DD (default today)",
                    pattern=r"\d{4}-\d{2}-\d{2}", max_length=10,
                ),
            },
            risk=frozenset({"read"}),
            permission="read local self-reported wellbeing check-ins",
            idempotency="read-only; safe to retry",
            rollback="none needed (read-only)",
            preview_fn=_trends_preview,
            run_fn=_trends_run,
            verify_fn=_trends_verify,
            timeout_s=10.0,
            on_shelf=True,
            examples=(
                ("wellbeing trends", {}),
                ("show my wellbeing trend", {}),
                ("wellbeing check-in summary", {}),
                ("how have I been feeling", {}),
                ("how is my mood", {}),
                ("how are my energy levels", {}),
                ("how have I been sleeping", {}),
                ("how is my sleep", {}),
                ("how am I doing this week", {"days": 7}),
                ("how have I been this week", {"days": 7}),
            ),
            phrases=("wellbeing", "check-in", "mood", "sleep", "energy", "stress"),
            answer_fn=_trends_answer,
        )
    ]
