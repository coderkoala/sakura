"""Local commitment extraction and tracking from explicit text.

`extract_commitments(text, ...)` is pure and saves nothing: it suggests tasks and resolved
deadlines from explicit snippets such as "I'll send the quote by Friday" or "Can you send
the quote by Friday?". The owner accepts a suggestion explicitly with `commitments accept`
(or adds one with `commitments add`), and only then is it stored in SQLite.
"""

from __future__ import annotations

import re
from datetime import date, datetime, timedelta, timezone
from typing import Any

from .plural import many
from .capabilities import ArgSpec, Capability, CapabilityContext, CapabilityError
from .contacts import city_today
from .db import utc_now
from .verify import VerificationResult

MAX_TASK = 500
MAX_TEXT = 2000
MAX_SOURCE = 200
MAX_DUE_TEXT = 120
STATES = ("open", "done", "dropped")
DIRECTIONS = ("sent", "incoming", "unknown")
BAD_CHARS = frozenset(chr(code) for code in (*range(0, 9), 11, 12, *range(14, 32), 127))
CURLY = str.maketrans({"\u2019": "'", "\u2018": "'", "\u201c": '"', "\u201d": '"'})

OBLIGATION_RE = re.compile(
    r"(?i)\b(?P<prefix>"
    r"i(?:'ll| will| am going to|'m going to| need to| have to| promised to| must)|"
    r"we(?:'ll| will| need to| have to| must)|"
    r"you (?:should|need to|have to|must)|"
    r"please|can you|could you|would you|will you"
    r")\b"
)
INCOMING_PREFIXES = ("please", "can you", "could you", "would you", "will you", "you ")
MONTHS = {
    "jan": 1, "january": 1, "feb": 2, "february": 2, "mar": 3, "march": 3,
    "apr": 4, "april": 4, "may": 5, "jun": 6, "june": 6, "jul": 7, "july": 7,
    "aug": 8, "august": 8, "sep": 9, "sept": 9, "september": 9, "oct": 10,
    "october": 10, "nov": 11, "november": 11, "dec": 12, "december": 12,
}
WEEKDAYS = {
    "monday": 0, "tuesday": 1, "wednesday": 2, "thursday": 3,
    "friday": 4, "saturday": 5, "sunday": 6,
}
MONTH_RE = "|".join(sorted(MONTHS, key=len, reverse=True))
WEEKDAY_RE = "|".join(WEEKDAYS)


class CommitmentError(ValueError):
    pass


def _line(value: Any, field: str, max_length: int, *, required: bool = False) -> str:
    if value is None:
        value = ""
    if not isinstance(value, str):
        raise CommitmentError(f"commitment {field} must be a string")
    if any(char in BAD_CHARS for char in value) or "\n" in value or "\r" in value or "\t" in value:
        raise CommitmentError(f"commitment {field} must be one line without control characters")
    text = value.strip()
    if required and not text:
        raise CommitmentError(f"commitment {field} must not be empty")
    if len(text) > max_length:
        raise CommitmentError(f"commitment {field} exceeds {max_length} characters")
    return text


def _text(value: Any, field: str, max_length: int) -> str:
    if value is None:
        value = ""
    if not isinstance(value, str):
        raise CommitmentError(f"commitment {field} must be a string")
    text = value.replace("\r\n", "\n").replace("\r", "\n")
    if any(char in BAD_CHARS for char in text):
        raise CommitmentError(f"commitment {field} contains control characters")
    text = text.strip()
    if len(text) > max_length:
        raise CommitmentError(f"commitment {field} exceeds {max_length} characters")
    return text


def _date(value: Any, field: str, *, required: bool = False) -> str | None:
    if value is None or value == "":
        if required:
            raise CommitmentError(f"commitment {field} is required as YYYY-MM-DD")
        return None
    if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value.strip()):
        raise CommitmentError(f"commitment {field} must be a date as YYYY-MM-DD")
    try:
        return date.fromisoformat(value.strip()).isoformat()
    except ValueError as exc:
        raise CommitmentError(f"commitment {field} is not a real date: {value}") from exc


def _timestamp(value: Any, field: str, default: str | None) -> str:
    if value is None:
        if default is None:
            raise CommitmentError(f"commitment {field} is missing")
        return default
    if not isinstance(value, str) or not value.strip():
        raise CommitmentError(f"commitment {field} must be an ISO-8601 timestamp")
    text = value.strip()
    candidate = text[:-1] + "+00:00" if text.endswith("Z") else text
    try:
        parsed = datetime.fromisoformat(candidate)
    except ValueError as exc:
        raise CommitmentError(f"commitment {field} is not a valid ISO-8601 timestamp") from exc
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc).isoformat(timespec="seconds")


def normalize_commitment_entry(raw: dict[str, Any], *, require_timestamps: bool = False) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise CommitmentError("invalid commitment entry")
    now = utc_now()
    direction = raw.get("direction", "unknown")
    if direction not in DIRECTIONS:
        raise CommitmentError(f"commitment direction must be one of: {', '.join(DIRECTIONS)}")
    status = raw.get("status", "open")
    if status not in STATES:
        raise CommitmentError(f"commitment status must be one of: {', '.join(STATES)}")
    done_at = raw.get("done_at")
    if done_at is not None:
        done_at = _timestamp(done_at, "done_at", None)
    if status != "done":
        done_at = None
    elif done_at is None:
        done_at = now
    return {
        "task": _line(raw.get("task"), "task", MAX_TASK, required=True),
        "due_date": _date(raw.get("due_date"), "due_date"),
        "due_text": _line(raw.get("due_text", ""), "due_text", MAX_DUE_TEXT),
        "text": _text(raw.get("text", ""), "text", MAX_TEXT),
        "direction": direction,
        "source": _line(raw.get("source", ""), "source", MAX_SOURCE),
        "status": status,
        "done_at": done_at,
        "created_at": _timestamp(raw.get("created_at"), "created_at", None if require_timestamps else now),
        "updated_at": _timestamp(raw.get("updated_at"), "updated_at", None if require_timestamps else now),
    }


def _row_commitment(row: Any) -> dict[str, Any]:
    return {
        "id": int(row["id"]),
        "task": row["task"],
        "due_date": row["due_date"],
        "due_text": row["due_text"],
        "text": row["text"],
        "direction": row["direction"],
        "source": row["source"],
        "status": row["status"],
        "done_at": row["done_at"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def _month_day(year: int, month: int, day: int, base: date) -> date | None:
    try:
        candidate = date(year, month, day)
    except ValueError:
        return None
    if candidate < base and year == base.year:
        try:
            candidate = date(year + 1, month, day)
        except ValueError:
            return None
    return candidate


def _find_deadline(text: str, base: date) -> tuple[date, str, int, int] | None:
    lowered = text.lower()
    candidates: list[tuple[int, int, date, str]] = []
    patterns: list[tuple[str, Any]] = [
        (r"\b(?:(?:by|before|due|on)\s+)?\d{4}-\d{2}-\d{2}\b", "iso"),
        (r"\b(?:(?:by|before|due|on)\s+)?(?:%s)\.?\s+\d{1,2}(?:st|nd|rd|th)?(?:,?\s*\d{4})?\b" % MONTH_RE, "month_first"),
        (r"\b(?:(?:by|before|due|on)\s+)?\d{1,2}(?:st|nd|rd|th)?\s+(?:%s)\b(?:,?\s*\d{4})?" % MONTH_RE, "day_first"),
        (r"\b(?:(?:by|before|due|on)\s+)?(?:today|tonight|tomorrow|end of (?:the )?week|eow)\b", "relative"),
        (r"\b(?:by\s+)?in\s+\d+\s+(?:days?|weeks?)\b", "in_n"),
        (r"\b(?:by\s+)?next\s+week\b", "next_week"),
        (r"\b(?:(?:by|before|due|on|this|next)\s+)?(?:%s)\b" % WEEKDAY_RE, "weekday"),
    ]
    for pattern, kind in patterns:
        for match in re.finditer(pattern, lowered, flags=re.IGNORECASE):
            raw = text[match.start():match.end()].strip()
            due: date | None = None
            if kind == "iso":
                iso_match = re.search(r"\d{4}-\d{2}-\d{2}", raw)
                try:
                    due = date.fromisoformat(iso_match.group(0)) if iso_match else None
                except ValueError:
                    due = None
            elif kind == "month_first":
                m = re.search(r"(?P<month>%s)\.?\s+(?P<day>\d{1,2})(?:st|nd|rd|th)?(?:,?\s*(?P<year>\d{4}))?" % MONTH_RE, raw, re.IGNORECASE)
                if m:
                    month = MONTHS[m.group("month").lower()]
                    year = int(m.group("year")) if m.group("year") else base.year
                    due = _month_day(year, month, int(m.group("day")), base)
            elif kind == "day_first":
                m = re.search(r"(?P<day>\d{1,2})(?:st|nd|rd|th)?\s+(?P<month>%s)(?:,?\s*(?P<year>\d{4}))?" % MONTH_RE, raw, re.IGNORECASE)
                if m:
                    month = MONTHS[m.group("month").lower()]
                    year = int(m.group("year")) if m.group("year") else base.year
                    due = _month_day(year, month, int(m.group("day")), base)
            elif kind == "relative":
                low = raw.lower()
                if "tomorrow" in low:
                    due = base + timedelta(days=1)
                elif "today" in low or "tonight" in low:
                    due = base
                elif "end of" in low or "eow" in low:
                    delta = (4 - base.weekday()) % 7
                    due = base + timedelta(days=delta)
            elif kind == "in_n":
                m = re.search(r"in\s+(\d+)\s+(days?|weeks?)", raw, re.IGNORECASE)
                if m:
                    amount = int(m.group(1))
                    due = base + timedelta(days=amount * (7 if m.group(2).lower().startswith("week") else 1))
            elif kind == "next_week":
                due = base + timedelta(days=7)
            elif kind == "weekday":
                m = re.search(r"(?:(?P<pre>by|before|due|on|this|next)\s+)?(?P<day>%s)" % WEEKDAY_RE, raw, re.IGNORECASE)
                if m:
                    target = WEEKDAYS[m.group("day").lower()]
                    delta = (target - base.weekday()) % 7
                    if (m.group("pre") or "").lower() == "next":
                        delta += 7
                    due = base + timedelta(days=delta)
            if due is not None:
                candidates.append((match.start(), match.end(), due, raw))
    if not candidates:
        return None
    candidates.sort(key=lambda item: (item[0], -(item[1] - item[0])))
    start, end, due, raw = candidates[0]
    return due, raw, start, end


def find_deadline(text: str, base: date | None = None) -> tuple[date, str, int, int] | None:
    """Public wrapper for deterministic deadline detection in explicit text."""
    return _find_deadline(text, base or city_today())


def _clean_task(text: str) -> str:
    text = re.sub(r"\s+", " ", text).strip()
    text = re.sub(r"^(?:to|that)\s+", "", text, flags=re.IGNORECASE)
    while True:
        cleaned = re.sub(r"\s+(?:by|before|due|on)$", "", text, flags=re.IGNORECASE)
        cleaned = cleaned.strip(" .,;:!?-")
        cleaned = re.sub(r"\s+(?:by|before|due|on)$", "", cleaned, flags=re.IGNORECASE)
        cleaned = cleaned.strip(" .,;:!?-")
        if cleaned == text:
            break
        text = cleaned
    return text[:MAX_TASK]


def extract_commitments(
    text: str,
    *,
    base: date | None = None,
    direction: str = "auto",
    source: str = "",
) -> list[dict[str, Any]]:
    if not isinstance(text, str):
        raise CommitmentError("commitment text must be a string")
    if direction not in (*DIRECTIONS, "auto"):
        raise CommitmentError("direction must be auto, sent, incoming or unknown")
    base = base or city_today()
    normalized = text.translate(CURLY)
    sentences = [part.strip(" \t-*>") for part in re.split(r"(?<=[.!?])\s+|\n+", normalized) if part and part.strip(" \t-*>")]
    found: list[dict[str, Any]] = []
    seen: set[tuple[str, str | None, str]] = set()
    for sentence in sentences:
        for obligation in OBLIGATION_RE.finditer(sentence):
            rest = sentence[obligation.end():].strip()
            if not rest:
                continue
            prefix = obligation.group("prefix").lower()
            inferred = "incoming" if prefix.startswith(INCOMING_PREFIXES) else "sent"
            item_direction = inferred if direction == "auto" else direction
            deadline = _find_deadline(rest, base)
            due_date = ""
            due_text = ""
            if deadline:
                due, raw_date, start, end = deadline
                due_date = due.isoformat()
                due_text = raw_date.strip()
                rest = (rest[:start] + " " + rest[end:]).strip()
            task = _clean_task(rest)
            if not task:
                continue
            key = (task.casefold(), due_date or None, item_direction)
            if key in seen:
                continue
            seen.add(key)
            found.append(
                {
                    "task": task,
                    "due_date": due_date or None,
                    "due_text": due_text,
                    "text": sentence[:MAX_TEXT],
                    "direction": item_direction,
                    "source": source[:MAX_SOURCE],
                }
            )
    return found


def decorate_commitment(item: dict[str, Any], today: date) -> dict[str, Any]:
    out = dict(item)
    due = date.fromisoformat(item["due_date"]) if item.get("due_date") else None
    out["days_until_due"] = (due - today).days if due else None
    out["overdue_days"] = (today - due).days if due and due < today else None
    if due is None:
        out["due_state"] = "no_deadline"
    elif due < today:
        out["due_state"] = "overdue"
    elif due == today:
        out["due_state"] = "today"
    else:
        out["due_state"] = "upcoming"
    return out


def commitment_summary(item: dict[str, Any], today: date) -> dict[str, Any]:
    full = decorate_commitment(item, today)
    text = full.get("text") or ""
    return {
        "id": full["id"],
        "task": full["task"],
        "due_date": full["due_date"],
        "due_text": full["due_text"],
        "days_until_due": full["days_until_due"],
        "overdue_days": full["overdue_days"],
        "due_state": full["due_state"],
        "direction": full["direction"],
        "source": full["source"],
        "status": full["status"],
        "done_at": full["done_at"],
        "text": text if len(text) <= 240 else text[:237] + "...",
    }


class CommitmentStore:
    def __init__(self, db: Any):
        self.db = db

    def _insert(self, entry: dict[str, Any], *, commit: bool = True) -> dict[str, Any]:
        columns = (
            "task", "due_date", "due_text", "text", "direction", "source",
            "status", "done_at", "created_at", "updated_at",
        )
        values = tuple(entry[column] for column in columns)
        cur = self.db.conn.execute(
            f"INSERT INTO commitments({', '.join(columns)}) VALUES({', '.join('?' for _ in columns)})",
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
        task: str,
        *,
        due_date: str | None = None,
        due_text: str = "",
        text: str = "",
        direction: str = "unknown",
        source: str = "cli",
        now: str | datetime | None = None,
    ) -> dict[str, Any]:
        stamp = now.isoformat(timespec="seconds") if isinstance(now, datetime) else now or utc_now()
        entry = normalize_commitment_entry(
            {
                "task": task,
                "due_date": due_date,
                "due_text": due_text,
                "text": text,
                "direction": direction,
                "source": source,
                "status": "open",
                "created_at": stamp,
                "updated_at": stamp,
            }
        )
        return self._insert(entry)

    def accept(
        self,
        suggestion: dict[str, Any],
        *,
        source: str = "",
        direction: str | None = None,
        now: str | datetime | None = None,
    ) -> dict[str, Any]:
        if not isinstance(suggestion, dict) or not suggestion.get("task"):
            raise CommitmentError("invalid commitment suggestion")
        return self.add(
            suggestion["task"],
            due_date=suggestion.get("due_date"),
            due_text=suggestion.get("due_text", ""),
            text=suggestion.get("text", ""),
            direction=direction or suggestion.get("direction", "unknown"),
            source=source or suggestion.get("source", ""),
            now=now,
        )

    def get(self, item_id: int) -> dict[str, Any]:
        row = self.db.conn.execute("SELECT * FROM commitments WHERE id = ?", (int(item_id),)).fetchone()
        if row is None:
            raise CommitmentError(f"no commitment with id {item_id}")
        return _row_commitment(row)

    def list(
        self,
        *,
        status: str | None = "open",
        within_days: int | None = None,
        today: date | None = None,
        limit: int = 1000,
    ) -> list[dict[str, Any]]:
        limit = max(1, min(int(limit), 5000))
        if status in (None, "all"):
            rows = self.db.conn.execute(
                "SELECT * FROM commitments ORDER BY CASE WHEN due_date IS NULL THEN 1 ELSE 0 END, due_date, id LIMIT ?",
                (limit,),
            ).fetchall()
        else:
            if status not in STATES:
                raise CommitmentError("commitment status must be open, done, dropped or all")
            rows = self.db.conn.execute(
                "SELECT * FROM commitments WHERE status = ? ORDER BY CASE WHEN due_date IS NULL THEN 1 ELSE 0 END, due_date, id LIMIT ?",
                (status, limit),
            ).fetchall()
        items = [_row_commitment(row) for row in rows]
        if within_days is not None:
            if today is None:
                today = city_today()
            if isinstance(within_days, bool) or not isinstance(within_days, int) or not 0 <= within_days <= 3650:
                raise CommitmentError("within_days must be between 0 and 3650")
            horizon = today + timedelta(days=within_days)
            items = [
                item for item in items
                if item.get("due_date") and date.fromisoformat(item["due_date"]) <= horizon
            ]
        return items

    def done(self, item_id: int, *, now: str | datetime | None = None) -> dict[str, Any]:
        item = self.get(item_id)
        if item["status"] == "done":
            return item
        if item["status"] == "dropped":
            raise CommitmentError(f"commitment #{item_id} was dropped")
        stamp = now.isoformat(timespec="seconds") if isinstance(now, datetime) else now or utc_now()
        self.db.conn.execute(
            "UPDATE commitments SET status = 'done', done_at = ?, updated_at = ? WHERE id = ?",
            (stamp, stamp, int(item_id)),
        )
        self.db.conn.commit()
        return self.get(item_id)

    def drop(self, item_id: int) -> dict[str, Any]:
        item = self.get(item_id)
        if item["status"] == "dropped":
            return item
        if item["status"] == "done":
            raise CommitmentError(f"commitment #{item_id} is already done")
        self.db.conn.execute(
            "UPDATE commitments SET status = 'dropped', updated_at = ? WHERE id = ?",
            (utc_now(), int(item_id)),
        )
        self.db.conn.commit()
        return self.get(item_id)

    def delete(self, item_id: int, *, vacuum: bool = True) -> bool:
        cur = self.db.conn.execute("DELETE FROM commitments WHERE id = ?", (int(item_id),))
        self.db.conn.commit()
        removed = cur.rowcount == 1
        if removed and vacuum:
            self.db.secure_vacuum()
        return removed

    def export_data(self) -> list[dict[str, Any]]:
        rows = self.db.conn.execute("SELECT * FROM commitments ORDER BY id").fetchall()
        return [_row_commitment(row) for row in rows]


def _store(ctx: CapabilityContext) -> CommitmentStore:
    store = getattr(ctx, "commitments", None)
    if store is None:
        raise CapabilityError("commitment store is not available in this context")
    return store


def _list_preview(args: dict[str, Any], ctx: CapabilityContext) -> dict[str, Any]:
    return {
        "mutates": False,
        "within_days": args.get("within_days"),
        "effect": "read open local commitments and their deadlines",
    }


def _list_run(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
    today = city_today()
    items = _store(ctx).list(
        status="open", within_days=args.get("within_days"), today=today, limit=100
    )
    summaries = [commitment_summary(item, today) for item in items]
    return {"as_of": today.isoformat(), "within_days": args.get("within_days"), "count": len(summaries), "commitments": summaries}


def _list_verify(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> VerificationResult:
    try:
        today = date.fromisoformat(output["as_of"])
    except (KeyError, TypeError, ValueError):
        return VerificationResult(False, "commitment list missing its date", {})
    items = _store(ctx).list(
        status="open", within_days=args.get("within_days"), today=today, limit=100
    )
    fresh = [commitment_summary(item, today) for item in items]
    if fresh != output.get("commitments") or output.get("count") != len(fresh):
        return VerificationResult(False, "commitments changed during the check", {})
    return VerificationResult(True, f"{many(len(fresh), 'open commitment')} checked", {"count": len(fresh)})


def _list_answer(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> list[str]:
    items = output.get("commitments") or []
    if not items:
        if args.get("within_days") is not None:
            return ["No open commitments are due in that window."]
        return ["No open commitments."]
    lines = ["Open commitments:"]
    for item in items:
        if item["due_state"] == "overdue":
            due = f"due {item['due_date']} ({many(item['overdue_days'], 'day')} overdue)"
        elif item["due_state"] == "today":
            due = f"due today ({item['due_date']})"
        elif item["due_state"] == "upcoming":
            due = f"due {item['due_date']} (in {many(item['days_until_due'], 'day')})"
        else:
            due = "no deadline"
        lines.append(f"#{item['id']} {item['task']} — {due}")
    return lines


def commitment_capabilities() -> list[Capability]:
    return [
        Capability(
            id="commitments.list",
            description="List open local commitments and promised tasks with their deadlines.",
            args={
                "within_days": ArgSpec("int", "only deadlines within this many days (includes overdue)", min_value=0, max_value=3650),
            },
            risk=frozenset({"read"}),
            permission="read-only local commitment tracker",
            idempotency="read-only; safe to retry",
            rollback="none needed (read-only)",
            preview_fn=_list_preview,
            run_fn=_list_run,
            verify_fn=_list_verify,
            timeout_s=10.0,
            examples=(
                ("what did I promise", {}),
                ("what commitments do I have", {}),
                ("what do I owe", {}),
                ("what did I promise for today", {"within_days": 0}),
                ("what did I promise this week", {"within_days": 7}),
            ),
            on_shelf=True,
            phrases=("commitments", "promises", "deadlines"),
            answer_fn=_list_answer,
        )
    ]
