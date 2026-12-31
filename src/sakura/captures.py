"""Unified capture inbox: quick capture now, triage later into real local destinations.

Captures are explicit local inputs (CLI, quick-capture hotkey, etc.). `add` stores the
original text plus a deterministic suggestion and writes nothing else. `accept`/`route`
explicitly creates one destination item: todo (commitments), reminder (jobs/reminders),
note (explicit memory), event (local ICS calendar) or expense (local expense record).
"""

from __future__ import annotations

import json
import re
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from typing import Any

from .plural import many
from .calendar import CalendarError, parse_datetime
from .capabilities import ArgSpec, Capability, CapabilityContext, CapabilityError
from .commitments import CommitmentError, find_deadline
from .contacts import city_today
from .db import utc_now
from .nepali import in_english
from .jobs import JobError, parse_when
from .verify import VerificationResult

MAX_TEXT = 4000
MAX_SOURCE = 80
MAX_FIELD = 2000
DESTINATIONS = ("todo", "reminder", "note", "event", "expense")
STATES = ("inbox", "triaged", "dropped")
BAD_CHARS = frozenset(chr(code) for code in (*range(0, 9), 11, 12, *range(14, 32), 127))
PREFIX_RE = re.compile(r"^\s*(todo|remind|reminder|note|event|expense)\s*:\s*(.*)$", re.IGNORECASE | re.DOTALL)
CURRENCIES = {
    "npr": "NPR", "rs": "NPR", "rs.": "NPR", "rupees": "NPR", "rupee": "NPR",
    "inr": "INR", "usd": "USD", "$": "USD", "dollar": "USD", "dollars": "USD",
    "eur": "EUR", "€": "EUR", "gbp": "GBP", "£": "GBP",
}


class CaptureError(ValueError):
    pass


def _clean_text(value: Any, field: str, max_length: int, *, multiline: bool = True, required: bool = False) -> str:
    if value is None:
        value = ""
    if not isinstance(value, str):
        raise CaptureError(f"capture {field} must be a string")
    if multiline:
        text = value.replace("\r\n", "\n").replace("\r", "\n")
    else:
        text = value
        if "\n" in text or "\r" in text or "\t" in text:
            raise CaptureError(f"capture {field} must be one line")
    if any(char in BAD_CHARS for char in text):
        raise CaptureError(f"capture {field} contains control characters")
    text = text.strip()
    if required and not text:
        raise CaptureError(f"capture {field} must not be empty")
    if len(text) > max_length:
        raise CaptureError(f"capture {field} exceeds {max_length} characters")
    return text


def _timestamp(value: Any, field: str, default: str | None) -> str:
    if value is None:
        if default is None:
            raise CaptureError(f"capture {field} is missing")
        return default
    if not isinstance(value, str) or not value.strip():
        raise CaptureError(f"capture {field} must be an ISO-8601 timestamp")
    text = value.strip()
    candidate = text[:-1] + "+00:00" if text.endswith("Z") else text
    try:
        parsed = datetime.fromisoformat(candidate)
    except ValueError as exc:
        raise CaptureError(f"capture {field} is not a valid ISO-8601 timestamp") from exc
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc).isoformat(timespec="seconds")


def _date_arg(value: Any, field: str, base: date | None = None) -> str | None:
    if value is None or value == "":
        return None
    if not isinstance(value, str):
        raise CaptureError(f"{field} must be a date as YYYY-MM-DD")
    text = value.strip()
    low = text.lower()
    base = base or city_today()
    if low == "today":
        return base.isoformat()
    if low == "tomorrow":
        return (base + timedelta(days=1)).isoformat()
    if low == "yesterday":
        return (base - timedelta(days=1)).isoformat()
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", text):
        raise CaptureError(f"{field} must be a date as YYYY-MM-DD")
    try:
        return date.fromisoformat(text).isoformat()
    except ValueError as exc:
        raise CaptureError(f"{field} is not a real date: {value}") from exc


def _clean_fragment(text: str) -> str:
    text = re.sub(r"\s+", " ", text).strip()
    text = re.sub(r"\s+(?:by|before|due|on)$", "", text, flags=re.IGNORECASE)
    return text.strip(" .,;:!?-")


def _parse_reminder(rest: str, now: datetime) -> dict[str, Any]:
    rest = rest.strip()
    message = rest
    when = None
    if "@" in rest:
        left, right = rest.rsplit("@", 1)
        if left.strip() and right.strip():
            message, when = left.strip(), right.strip()
    else:
        patterns = (
            r"^(.*?)\s+(in\s+(?:\d+)\s*(?:s|sec|secs|seconds|m|min|mins|minutes|h|hour|hours|d|day|days))\s*$",
            r"^(.*?)\s+at\s+(.+)$",
            r"^(.*?)\s+((?:today|tomorrow)\s+\d{1,2}(?::\d{2})?\s*(?:am|pm)?)\s*$",
            r"^(.*?)\s+(\d{4}-\d{2}-\d{2}[T ]\d{1,2}:\d{2}(?::\d{2})?(?:\s*(?:Z|[+-]\d{2}:\d{2}))?)\s*$",
        )
        for pattern in patterns:
            match = re.match(pattern, rest, flags=re.IGNORECASE)
            if match and match.group(1).strip() and match.group(2).strip():
                message, when = match.group(1).strip(), match.group(2).strip()
                break
    message = _clean_fragment(message) or rest
    fields: dict[str, Any] = {"text": message}
    if when:
        clean_when = re.sub(r"^at\s+", "", when.strip(), flags=re.IGNORECASE)
        try:
            fields["at"] = parse_when(clean_when, now)
        except JobError:
            fields["at"] = None
        fields["at_text"] = when.strip()
    else:
        fields["at"] = None
    return fields


EVENT_WHEN_RE = re.compile(
    r"^(?P<date>\d{4}-\d{2}-\d{2})[T ](?P<start>\d{1,2}:\d{2})(?::(?P<start_sec>\d{2}))?"
    r"(?:\s*[-–]\s*(?P<end>\d{1,2}:\d{2})(?::(?P<end_sec>\d{2}))?)?"
    r"(?:\s+(?P<tz>UTC|[A-Za-z_]+/[A-Za-z_+-]+))?$"
)


def _clock(value: str, seconds: str | None = None) -> str:
    hour, minute = value.split(":", 1)
    return f"{int(hour):02d}:{int(minute):02d}" + (f":{int(seconds):02d}" if seconds else ":00")


def _day_in_words(rest: str, now: datetime) -> str:
    """`dentist tomorrow 3pm` and `dentist 2027-01-04 10:00` with the day and the hour in front, where they are read."""
    said = re.match(r"^(?P<what>.*?\S)\s+(?P<when>(?:today|tomorrow)\s+(?:at\s+)?\d{1,2}(?::\d{2})?\s*(?:am|pm)?|\d{4}-\d{2}-\d{2}[T ]\d{1,2}:\d{2})$", rest, flags=re.IGNORECASE)
    if not said or "@" in rest:
        return rest
    try:
        start = datetime.fromisoformat(parse_when(said["when"], now)).astimezone()
    except JobError:
        return rest
    return f"{start:%Y-%m-%d %H:%M} {said['what']}"


def _parse_event(rest: str, now: datetime) -> dict[str, Any]:
    rest = _day_in_words(rest.strip(), now)
    summary = rest
    when = None
    if "@" in rest:
        left, right = rest.rsplit("@", 1)
        if left.strip() and right.strip():
            summary, when = left.strip(), right.strip()
    else:
        match = re.match(
            r"^(?P<when>\d{4}-\d{2}-\d{2}[T ]\d{1,2}:\d{2}(?::\d{2})?(?:\s*[-–]\s*\d{1,2}:\d{2}(?::\d{2})?)?(?:\s+(?:UTC|[A-Za-z_]+/[A-Za-z_+-]+))?)\s+(?P<summary>.+)$",
            rest,
        )
        if match:
            when, summary = match.group("when").strip(), match.group("summary").strip()
    summary = _clean_fragment(summary) or rest
    fields: dict[str, Any] = {"summary": summary, "start": None, "end": None}
    if when:
        match = EVENT_WHEN_RE.fullmatch(when.strip())
        if not match:
            fields["start_text"] = when.strip()
            return fields
        start_clock = _clock(match.group("start"), match.group("start_sec"))
        start_text = f"{match.group('date')}T{start_clock}"
        try:
            start_dt = datetime.fromisoformat(start_text)
        except ValueError as exc:
            raise CaptureError(f"invalid event start: {when}") from exc
        if match.group("end"):
            end_clock = _clock(match.group("end"), match.group("end_sec"))
            end_text = f"{match.group('date')}T{end_clock}"
            end_dt = datetime.fromisoformat(end_text)
            if end_dt <= start_dt:
                raise CaptureError("event end must be after start")
        else:
            end_dt = start_dt + timedelta(hours=1)
        fields["start"] = start_dt.strftime("%Y-%m-%dT%H:%M:%S")
        fields["end"] = end_dt.strftime("%Y-%m-%dT%H:%M:%S")
        if match.group("tz"):
            fields["timezone"] = match.group("tz")
    return fields


def _parse_expense(rest: str, base: date) -> dict[str, Any]:
    text = rest.strip()
    spent_on = base.isoformat()
    date_match = re.search(r"\s+on\s+(\d{4}-\d{2}-\d{2})\s*$", text, flags=re.IGNORECASE)
    if date_match:
        try:
            spent_on = date.fromisoformat(date_match.group(1)).isoformat()
        except ValueError as exc:
            raise CaptureError(f"invalid expense date: {date_match.group(1)}") from exc
        text = text[:date_match.start()].strip()
    currency_token = r"(?:NPR|Rs\.?|INR|USD|EUR|GBP|rupees?|dollars?)"
    amount = None
    currency = None
    note = ""
    first = re.match(
        r"^(?P<cur>NPR|Rs\.?|INR|USD|EUR|GBP|\$|€|£)\s*(?P<amt>\d+(?:\.\d{1,2})?)\s*(?P<note>.*)$",
        text, flags=re.IGNORECASE,
    )
    second = re.match(
        rf"^(?P<amt>\d+(?:\.\d{{1,2}})?)\s*(?P<cur>{currency_token})?\s*(?P<note>.*)$",
        text, flags=re.IGNORECASE,
    )
    match = first or second
    if not match:
        raise CaptureError("expense needs an amount, such as 'expense: 450 NPR lunch'")
    amount_text = match.group("amt")
    currency_raw = match.group("cur") or ""
    currency = CURRENCIES.get(currency_raw.casefold(), currency_raw.upper() or "NPR")
    note = _clean_fragment(match.group("note")) or "expense"
    try:
        amount = Decimal(amount_text)
    except InvalidOperation as exc:
        raise CaptureError(f"invalid expense amount: {amount_text}") from exc
    if amount <= 0:
        raise CaptureError("expense amount must be positive")
    if not re.fullmatch(r"[A-Z]{3}", currency):
        raise CaptureError(f"invalid currency: {currency}")
    return {
        "amount": format(amount, "f"),
        "currency": currency,
        "note": note,
        "spent_on": spent_on,
    }


def parse_capture(text: str, *, now: datetime | None = None, base_date: date | None = None) -> dict[str, Any]:
    if not isinstance(text, str) or not text.strip():
        raise CaptureError("capture text must not be empty")
    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None:
        current = current.replace(tzinfo=timezone.utc)
    base = base_date or current.astimezone().date()
    cleaned = text.replace("\r\n", "\n").replace("\r", "\n").strip()
    if len(cleaned) > MAX_TEXT:
        raise CaptureError(f"capture text exceeds {MAX_TEXT} characters")
    cleaned = in_english(cleaned, base)
    match = PREFIX_RE.match(cleaned)
    if match:
        kind = match.group(1).lower()
        rest = match.group(2).strip()
        if kind in ("remind", "reminder"):
            return {"destination": "reminder", "fields": _parse_reminder(rest, current)}
        if kind == "todo":
            deadline = find_deadline(rest, base)
            task = rest
            due = None
            due_text = ""
            if deadline:
                due_date, raw_date, start, end = deadline
                due = due_date.isoformat()
                due_text = raw_date.strip()
                task = _clean_fragment(rest[:start] + " " + rest[end:]) or rest
            return {"destination": "todo", "fields": {"task": task, "due_date": due, "due_text": due_text}}
        if kind == "event":
            return {"destination": "event", "fields": _parse_event(rest, current)}
        if kind == "expense":
            return {"destination": "expense", "fields": _parse_expense(rest, base)}
        return {"destination": "note", "fields": {"text": rest}}
    if re.match(r"^remind\b", cleaned, flags=re.IGNORECASE):
        rest = re.sub(r"^remind(?:\s+me)?(?:\s+to)?\s*", "", cleaned, flags=re.IGNORECASE).strip()
        return {"destination": "reminder", "fields": _parse_reminder(rest, current)}
    if re.match(r"^todo\b", cleaned, flags=re.IGNORECASE):
        rest = re.sub(r"^todo\s*", "", cleaned, flags=re.IGNORECASE).strip()
        deadline = find_deadline(rest, base)
        task = rest
        due = None
        due_text = ""
        if deadline:
            due_date, raw_date, start, end = deadline
            due = due_date.isoformat()
            due_text = raw_date.strip()
            task = _clean_fragment(rest[:start] + " " + rest[end:]) or rest
        return {"destination": "todo", "fields": {"task": task, "due_date": due, "due_text": due_text}}
    if re.match(r"^(?:NPR|Rs\.?|INR|USD|EUR|GBP|\$|€|£)\s*\d|\d+(?:\.\d{1,2})?\s*(?:NPR|Rs\.?|INR|USD|EUR|GBP)\b", cleaned, flags=re.IGNORECASE):
        try:
            return {"destination": "expense", "fields": _parse_expense(cleaned, base)}
        except CaptureError:
            pass
    return {"destination": "note", "fields": {"text": cleaned}}


def _row_capture(row: Any) -> dict[str, Any]:
    def load(name: str) -> dict[str, Any]:
        try:
            value = json.loads(row[name] or "{}")
        except (TypeError, json.JSONDecodeError):
            return {}
        return value if isinstance(value, dict) else {}

    return {
        "id": int(row["id"]),
        "text": row["text"],
        "source": row["source"],
        "state": row["state"],
        "suggested_destination": row["suggested_destination"],
        "suggested_fields": load("suggested_fields_json"),
        "destination": row["destination"],
        "fields": load("fields_json"),
        "target_ref": row["target_ref"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
        "triaged_at": row["triaged_at"],
    }


def _row_expense(row: Any) -> dict[str, Any]:
    return {
        "id": int(row["id"]),
        "capture_id": row["capture_id"],
        "amount": row["amount"],
        "currency": row["currency"],
        "note": row["note"],
        "spent_on": row["spent_on"],
        "source": row["source"],
        "created_at": row["created_at"],
    }


def normalize_capture_entry(raw: dict[str, Any], *, require_timestamps: bool = False) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise CaptureError("invalid capture entry")
    now = utc_now()
    state = raw.get("state", "inbox")
    if state not in STATES:
        raise CaptureError(f"capture state must be one of: {', '.join(STATES)}")
    suggested = raw.get("suggested_destination", "note")
    if suggested not in DESTINATIONS:
        raise CaptureError(f"capture suggested destination must be one of: {', '.join(DESTINATIONS)}")
    destination = raw.get("destination")
    if destination in ("", None):
        destination = None
    elif destination not in DESTINATIONS:
        raise CaptureError(f"capture destination must be one of: {', '.join(DESTINATIONS)}")
    suggested_fields = raw.get("suggested_fields", {})
    if not isinstance(suggested_fields, dict):
        raise CaptureError("capture suggested_fields must be an object")
    fields = raw.get("fields", {})
    if not isinstance(fields, dict):
        raise CaptureError("capture fields must be an object")
    return {
        "text": _clean_text(raw.get("text"), "text", MAX_TEXT, required=True),
        "source": _clean_text(raw.get("source", "cli"), "source", MAX_SOURCE, multiline=False) or "cli",
        "state": state,
        "suggested_destination": suggested,
        "suggested_fields": suggested_fields,
        "destination": destination,
        "fields": fields,
        "target_ref": _clean_text(raw.get("target_ref", ""), "target_ref", 200, multiline=False),
        "created_at": _timestamp(raw.get("created_at"), "created_at", None if require_timestamps else now),
        "updated_at": _timestamp(raw.get("updated_at"), "updated_at", None if require_timestamps else now),
        "triaged_at": _timestamp(raw.get("triaged_at"), "triaged_at", None) if raw.get("triaged_at") is not None else None,
    }


def normalize_expense_entry(raw: dict[str, Any], *, require_timestamps: bool = False) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise CaptureError("invalid expense entry")
    now = utc_now()
    amount_text = raw.get("amount")
    if not isinstance(amount_text, str) or not re.fullmatch(r"\d+(?:\.\d+)?", amount_text.strip()):
        raise CaptureError("expense amount must be a non-negative number string")
    try:
        amount = Decimal(amount_text.strip())
    except InvalidOperation as exc:
        raise CaptureError("invalid expense amount") from exc
    if amount <= 0:
        raise CaptureError("expense amount must be positive")
    currency = _clean_text(raw.get("currency", "NPR"), "currency", 8, multiline=False).upper() or "NPR"
    if not re.fullmatch(r"[A-Z]{3}", currency):
        raise CaptureError("expense currency must be a 3-letter code")
    spent_on = _date_arg(raw.get("spent_on"), "spent_on") or city_today().isoformat()
    capture_id = raw.get("capture_id")
    if capture_id is not None and (isinstance(capture_id, bool) or not isinstance(capture_id, int)):
        raise CaptureError("expense capture_id must be an integer or null")
    return {
        "capture_id": capture_id,
        "amount": format(amount, "f"),
        "currency": currency,
        "note": _clean_text(raw.get("note", ""), "note", MAX_FIELD, multiline=False),
        "spent_on": spent_on,
        "source": _clean_text(raw.get("source", ""), "source", MAX_SOURCE, multiline=False),
        "created_at": _timestamp(raw.get("created_at"), "created_at", None if require_timestamps else now),
    }


def capture_summary(item: dict[str, Any]) -> str:
    fields = item.get("suggested_fields") or {}
    dest = item["suggested_destination"]
    text = " ".join(item["text"].split())
    extra = ""
    if dest == "todo" and fields.get("due_date"):
        extra = f" (due {fields['due_date']})"
    elif dest == "reminder" and fields.get("at"):
        extra = f" (at {datetime.fromisoformat(fields['at']).astimezone():%a %-d %b %Y %H:%M})"
    elif dest == "event" and fields.get("start"):
        extra = f" (start {fields['start']})"
    elif dest == "expense" and fields.get("amount"):
        extra = f" ({fields.get('currency', 'NPR')} {fields['amount']})"
    return f"#{item['id']} [{dest}]{extra} — {text}"


class CaptureStore:
    def __init__(self, db: Any):
        self.db = db

    def _insert_capture(self, entry: dict[str, Any], *, commit: bool = True) -> dict[str, Any]:
        columns = (
            "text", "source", "state", "suggested_destination", "suggested_fields_json",
            "destination", "fields_json", "target_ref", "created_at", "updated_at", "triaged_at",
        )
        values = (
            entry["text"], entry["source"], entry["state"], entry["suggested_destination"],
            json.dumps(entry["suggested_fields"], ensure_ascii=False), entry["destination"],
            json.dumps(entry["fields"], ensure_ascii=False), entry["target_ref"],
            entry["created_at"], entry["updated_at"], entry["triaged_at"],
        )
        cur = self.db.conn.execute(
            f"INSERT INTO captures({', '.join(columns)}) VALUES({', '.join('?' for _ in columns)})",
            values,
        )
        if commit:
            self.db.conn.commit()
            return self.get(int(cur.lastrowid))
        return {**entry, "id": int(cur.lastrowid)}

    def insert_normalized(self, entry: dict[str, Any], *, commit: bool = True) -> dict[str, Any]:
        return self._insert_capture(entry, commit=commit)

    def insert_expense_normalized(self, entry: dict[str, Any], *, commit: bool = True) -> dict[str, Any]:
        columns = ("capture_id", "amount", "currency", "note", "spent_on", "source", "created_at")
        values = tuple(entry[column] for column in columns)
        cur = self.db.conn.execute(
            f"INSERT INTO expenses({', '.join(columns)}) VALUES({', '.join('?' for _ in columns)})",
            values,
        )
        if commit:
            self.db.conn.commit()
            return self.get_expense(int(cur.lastrowid))
        return {**entry, "id": int(cur.lastrowid)}

    def add(self, text: str, *, source: str = "cli", now: str | datetime | None = None) -> dict[str, Any]:
        current = now or datetime.now(timezone.utc)
        if isinstance(current, str):
            parsed_now = datetime.fromisoformat(current.replace("Z", "+00:00"))
            stamp = _timestamp(current, "created_at", None)
            current = parsed_now if parsed_now.tzinfo else parsed_now.replace(tzinfo=timezone.utc)
        else:
            if current.tzinfo is None:
                current = current.replace(tzinfo=timezone.utc)
            stamp = _timestamp(current.isoformat(timespec="seconds"), "created_at", None)
        clean = _clean_text(text, "text", MAX_TEXT, required=True)
        source_text = _clean_text(source or "cli", "source", MAX_SOURCE, multiline=False) or "cli"
        suggestion = parse_capture(clean, now=current)
        entry = normalize_capture_entry(
            {
                "text": clean,
                "source": source_text,
                "state": "inbox",
                "suggested_destination": suggestion["destination"],
                "suggested_fields": suggestion["fields"],
                "destination": None,
                "fields": {},
                "target_ref": "",
                "created_at": stamp,
                "updated_at": stamp,
                "triaged_at": None,
            }
        )
        return self._insert_capture(entry)

    def get(self, capture_id: int) -> dict[str, Any]:
        row = self.db.conn.execute("SELECT * FROM captures WHERE id = ?", (int(capture_id),)).fetchone()
        if row is None:
            raise CaptureError(f"no capture with id {capture_id}")
        return _row_capture(row)

    def list(self, *, state: str | None = "inbox", limit: int = 100) -> list[dict[str, Any]]:
        limit = max(1, min(int(limit), 1000))
        if state in (None, "all"):
            rows = self.db.conn.execute("SELECT * FROM captures ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
        else:
            if state not in STATES:
                raise CaptureError("capture state must be inbox, triaged, dropped or all")
            rows = self.db.conn.execute(
                "SELECT * FROM captures WHERE state = ? ORDER BY id DESC LIMIT ?", (state, limit)
            ).fetchall()
        return [_row_capture(row) for row in rows]

    def expenses(self, limit: int = 100) -> list[dict[str, Any]]:
        rows = self.db.conn.execute(
            "SELECT * FROM expenses ORDER BY id DESC LIMIT ?", (max(1, min(int(limit), 1000)),)
        ).fetchall()
        return [_row_expense(row) for row in rows]

    def edit_expense(self, expense_id: int, **changes: str) -> dict[str, Any]:
        entry = normalize_expense_entry({**self.get_expense(expense_id), **changes})
        self.db.conn.execute("UPDATE expenses SET amount = ?, currency = ?, note = ?, spent_on = ? WHERE id = ?", (entry["amount"], entry["currency"], entry["note"], entry["spent_on"], int(expense_id)))
        self.db.conn.commit()
        return self.get_expense(expense_id)

    def drop_expense(self, expense_id: int) -> dict[str, Any]:
        """One that was noted by mistake."""
        item = self.get_expense(expense_id)
        self.db.conn.execute("DELETE FROM expenses WHERE id = ?", (item["id"],))
        self.db.conn.commit()
        self.db.secure_vacuum()
        return item

    def get_expense(self, expense_id: int) -> dict[str, Any]:
        row = self.db.conn.execute("SELECT * FROM expenses WHERE id = ?", (int(expense_id),)).fetchone()
        if row is None:
            raise CaptureError(f"no expense with id {expense_id}")
        return _row_expense(row)

    def _complete(self, capture_id: int, destination: str, fields: dict[str, Any], target_ref: str, stamp: str) -> dict[str, Any]:
        self.db.conn.execute(
            """UPDATE captures SET state = 'triaged', destination = ?, fields_json = ?,
                   target_ref = ?, triaged_at = ?, updated_at = ? WHERE id = ?""",
            (destination, json.dumps(fields, ensure_ascii=False), target_ref, stamp, stamp, int(capture_id)),
        )
        self.db.conn.commit()
        return self.get(capture_id)

    def route(
        self,
        capture_id: int,
        destination: str | None = None,
        overrides: dict[str, Any] | None = None,
        *,
        memory: Any = None,
        jobs: Any = None,
        calendar: Any = None,
        commitments: Any = None,
        now: datetime | None = None,
    ) -> dict[str, Any]:
        item = self.get(capture_id)
        if item["state"] != "inbox":
            raise CaptureError(f"capture #{capture_id} is {item['state']}, not in the inbox")
        dest = destination or item["suggested_destination"]
        if dest not in DESTINATIONS:
            raise CaptureError(f"destination must be one of: {', '.join(DESTINATIONS)}")
        fields = dict(item["suggested_fields"] or {})
        for key, value in (overrides or {}).items():
            if value is not None:
                fields[key] = value
        current = now or datetime.now(timezone.utc)
        if current.tzinfo is None:
            current = current.replace(tzinfo=timezone.utc)
        stamp = current.astimezone(timezone.utc).isoformat(timespec="seconds")
        base = current.astimezone().date()
        if dest == "todo":
            if commitments is None:
                raise CaptureError("todo destination is not available")
            task = _clean_fragment(str(fields.get("task") or item["text"])) or item["text"]
            due = _date_arg(fields.get("due_date"), "due_date", base)
            try:
                created = commitments.add(
                    task, due_date=due, due_text=str(fields.get("due_text") or ""),
                    text=item["text"], direction="unknown", source="capture", now=stamp,
                )
            except CommitmentError as exc:
                raise CaptureError(str(exc)) from exc
            target = str(created["id"])
            normalized = {"task": task, "due_date": due, "due_text": str(fields.get("due_text") or "")}
            result: Any = created
        elif dest == "reminder":
            if jobs is None:
                raise CaptureError("reminder destination is not available")
            message = _clean_text(fields.get("text") or item["text"], "reminder text", MAX_FIELD, multiline=False)
            at = fields.get("at")
            if not at:
                raise CaptureError("reminder needs a time: pass --at WHEN (for example tomorrow 09:00 or +2h)")
            try:
                due_at = parse_when(str(at), current)
                created = jobs.submit_reminder(message, due_at=due_at)
            except (JobError, ValueError) as exc:
                raise CaptureError(str(exc)) from exc
            target = str(created["id"])
            normalized = {"text": message, "at": due_at}
            result = created
        elif dest == "note":
            if memory is None:
                raise CaptureError("note destination is not available")
            text = _clean_text(fields.get("text") or item["text"], "note text", MAX_TEXT, required=True)
            try:
                created = memory.add("user", text, source="capture")
            except Exception as exc:
                raise CaptureError(str(exc)) from exc
            target = str(created["id"])
            normalized = {"text": text}
            result = created
        elif dest == "event":
            if calendar is None:
                raise CaptureError("event destination is not available")
            summary = _clean_fragment(str(fields.get("summary") or item["text"])) or item["text"]
            start = fields.get("start")
            if not start:
                raise CaptureError("event needs a start: pass --start ISO (and --end ISO, or a one-hour default)")
            tz_name = fields.get("timezone")
            try:
                tz, tz_resolved = calendar.zone(tz_name)
                start_dt = parse_datetime(str(start), tz, "start")
                end = fields.get("end")
                end_dt = parse_datetime(str(end), tz, "end") if end else start_dt + timedelta(hours=1)
                if end_dt <= start_dt:
                    raise CalendarError("event end must be after start")
                created = calendar.add_event(
                    summary, start_dt.isoformat(), end_dt.isoformat(),
                    description=str(fields.get("description") or ""),
                    location=str(fields.get("location") or ""),
                    timezone_name=tz_resolved, now=current,
                )
            except CalendarError as exc:
                raise CaptureError(str(exc)) from exc
            target = created["uid"]
            normalized = {
                "summary": summary, "start": start_dt.isoformat(), "end": end_dt.isoformat(),
                "timezone": tz_resolved,
            }
            result = created
        else:
            amount = fields.get("amount")
            if amount is None or str(amount).strip() == "":
                raise CaptureError("expense needs an amount, such as --amount 450")
            try:
                parsed_amount = Decimal(str(amount).strip())
            except InvalidOperation as exc:
                raise CaptureError(f"invalid expense amount: {amount}") from exc
            if parsed_amount <= 0:
                raise CaptureError("expense amount must be positive")
            currency = str(fields.get("currency") or "NPR").strip().upper() or "NPR"
            if not re.fullmatch(r"[A-Z]{3}", currency):
                raise CaptureError("expense currency must be a 3-letter code")
            spent_on = _date_arg(fields.get("spent_on"), "spent_on", base) or base.isoformat()
            note = _clean_text(fields.get("note") or item["text"], "expense note", MAX_FIELD, multiline=False)
            row = normalize_expense_entry(
                {
                    "capture_id": int(capture_id),
                    "amount": format(parsed_amount, "f"),
                    "currency": currency,
                    "note": note,
                    "spent_on": spent_on,
                    "source": item["source"],
                    "created_at": stamp,
                }
            )
            created = self.insert_expense_normalized(row, commit=False)
            self.db.conn.commit()
            target = str(created["id"])
            normalized = {"amount": row["amount"], "currency": currency, "note": note, "spent_on": spent_on}
            result = created
        capture = self._complete(capture_id, dest, normalized, target, stamp)
        return {"capture": capture, "destination": dest, "target_ref": target, "result": result}

    def drop(self, capture_id: int, *, now: str | None = None) -> dict[str, Any]:
        item = self.get(capture_id)
        if item["state"] == "triaged":
            raise CaptureError(f"capture #{capture_id} was already triaged")
        stamp = now or utc_now()
        self.db.conn.execute(
            "UPDATE captures SET state = 'dropped', updated_at = ? WHERE id = ?",
            (stamp, int(capture_id)),
        )
        self.db.conn.commit()
        return self.get(capture_id)

    def delete(self, capture_id: int, *, vacuum: bool = True) -> bool:
        cur = self.db.conn.execute("DELETE FROM captures WHERE id = ?", (int(capture_id),))
        self.db.conn.commit()
        removed = cur.rowcount == 1
        if removed and vacuum:
            self.db.secure_vacuum()
        return removed

    def export_data(self) -> list[dict[str, Any]]:
        rows = self.db.conn.execute("SELECT * FROM captures ORDER BY id").fetchall()
        return [_row_capture(row) for row in rows]

    def export_expenses(self) -> list[dict[str, Any]]:
        rows = self.db.conn.execute("SELECT * FROM expenses ORDER BY id").fetchall()
        return [_row_expense(row) for row in rows]


def _store(ctx: CapabilityContext) -> CaptureStore:
    store = getattr(ctx, "captures", None)
    if store is None:
        raise CapabilityError("capture store is not available in this context")
    return store


def _inbox_preview(args: dict[str, Any], ctx: CapabilityContext) -> dict[str, Any]:
    return {"mutates": False, "effect": "read the local capture inbox and suggestions"}


def _inbox_run(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
    items = _store(ctx).list(state="inbox", limit=args["limit"])
    return {"as_of": city_today().isoformat(), "count": len(items), "items": items}


def _inbox_verify(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> VerificationResult:
    try:
        date.fromisoformat(output["as_of"])
    except (KeyError, TypeError, ValueError):
        return VerificationResult(False, "capture inbox missing its date", {})
    fresh = _store(ctx).list(state="inbox", limit=args["limit"])
    if fresh != output.get("items") or output.get("count") != len(fresh):
        return VerificationResult(False, "capture inbox changed during the check", {})
    return VerificationResult(True, f"{many(len(fresh), 'capture')} in the inbox", {"count": len(fresh)})


def _inbox_answer(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> list[str]:
    items = output.get("items") or []
    if not items:
        return ["Your capture inbox is empty."]
    lines = ["Capture inbox:"]
    for item in items:
        lines.append(capture_summary(item))
    return lines


def capture_capabilities() -> list[Capability]:
    return [
        Capability(
            id="captures.inbox",
            description="List untriaged quick-capture items and what destination they suggest.",
            args={"limit": ArgSpec("int", "maximum items to show", default=20, min_value=1, max_value=100)},
            risk=frozenset({"read"}),
            permission="read-only local capture inbox",
            idempotency="read-only; safe to retry",
            rollback="none needed (read-only)",
            preview_fn=_inbox_preview,
            run_fn=_inbox_run,
            verify_fn=_inbox_verify,
            timeout_s=10.0,
            examples=(
                ("what is in my capture inbox", {}),
                ("show my capture inbox", {}),
                ("what did I capture", {}),
                ("capture inbox", {}),
                ("check my capture inbox", {}),
            ),
            on_shelf=True,
            phrases=("capture", "inbox", "quick capture"),
            answer_fn=_inbox_answer,
        )
    ]
