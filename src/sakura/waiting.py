"""Reply-debt tracker: questions/requests sent and still awaiting an answer.

Explicit local data only. Nothing is read from mail automatically. An item records who
was asked, what was asked, when it was sent, optional expected reply date, channel and
notes. The nudge helper builds a draft for the existing draft outbox; it never sends.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any

from .plural import many
from .capabilities import ArgSpec, Capability, CapabilityContext, CapabilityError
from .contacts import city_today
from .db import utc_now
from .verify import VerificationResult

MAX_PERSON = 120
MAX_QUESTION = 2000
MAX_NOTE = 4000
STATES = ("waiting", "answered", "closed")
BAD_CHARS = frozenset(chr(code) for code in (*range(0, 9), 11, 12, *range(14, 32), 127))


class WaitingError(ValueError):
    pass


def _line(value: Any, field: str, max_length: int, *, required: bool = False) -> str:
    if value is None:
        value = ""
    if not isinstance(value, str):
        raise WaitingError(f"waiting {field} must be a string")
    if any(char in BAD_CHARS for char in value) or "\n" in value or "\r" in value or "\t" in value:
        raise WaitingError(f"waiting {field} must be one line without control characters")
    text = value.strip()
    if required and not text:
        raise WaitingError(f"waiting {field} must not be empty")
    if len(text) > max_length:
        raise WaitingError(f"waiting {field} exceeds {max_length} characters")
    return text


def _multiline(value: Any, field: str, max_length: int, *, required: bool = False) -> str:
    if value is None:
        value = ""
    if not isinstance(value, str):
        raise WaitingError(f"waiting {field} must be a string")
    text = value.replace("\r\n", "\n").replace("\r", "\n")
    if any(char in BAD_CHARS for char in text):
        raise WaitingError(f"waiting {field} contains control characters")
    text = text.strip()
    if required and not text:
        raise WaitingError(f"waiting {field} must not be empty")
    if len(text) > max_length:
        raise WaitingError(f"waiting {field} exceeds {max_length} characters")
    return text


def _date(value: Any, field: str, *, required: bool = False) -> str | None:
    if value is None or value == "":
        if required:
            raise WaitingError(f"waiting {field} is required as YYYY-MM-DD")
        return None
    if not isinstance(value, str):
        raise WaitingError(f"waiting {field} must be a date as YYYY-MM-DD")
    text = value.strip()
    try:
        parsed = date.fromisoformat(text)
    except ValueError as exc:
        raise WaitingError(f"waiting {field} must be a date as YYYY-MM-DD") from exc
    if len(text) != 10:
        raise WaitingError(f"waiting {field} must be a date as YYYY-MM-DD")
    return parsed.isoformat()


def _timestamp(value: Any, field: str, default: str | None) -> str:
    if value is None:
        if default is None:
            raise WaitingError(f"waiting {field} is missing")
        return default
    if not isinstance(value, str) or not value.strip():
        raise WaitingError(f"waiting {field} must be an ISO-8601 timestamp")
    text = value.strip()
    candidate = text[:-1] + "+00:00" if text.endswith("Z") else text
    try:
        parsed = datetime.fromisoformat(candidate)
    except ValueError as exc:
        raise WaitingError(f"waiting {field} is not a valid ISO-8601 timestamp") from exc
    from datetime import timezone

    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc).isoformat(timespec="seconds")


def normalize_waiting_entry(raw: dict[str, Any], *, require_timestamps: bool = False) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise WaitingError("invalid waiting entry")
    now = utc_now()
    person = _line(raw.get("person"), "person", MAX_PERSON, required=True)
    question = _multiline(raw.get("question"), "question", MAX_QUESTION, required=True)
    sent_at = _date(raw.get("sent_at"), "sent_at", required=True)
    expected_by = _date(raw.get("expected_by"), "expected_by")
    if expected_by and sent_at and expected_by < sent_at:
        raise WaitingError("waiting expected_by must not be before sent_at")
    state = raw.get("state", "waiting")
    if state not in STATES:
        raise WaitingError(f"waiting state must be one of: {', '.join(STATES)}")
    answered_at = _date(raw.get("answered_at"), "answered_at")
    if state == "waiting":
        answered_at = None
    elif state == "answered" and not answered_at:
        answered_at = city_today().isoformat()
    return {
        "person": person,
        "question": question,
        "sent_at": sent_at,
        "expected_by": expected_by,
        "channel": _line(raw.get("channel", ""), "channel", 40),
        "note": _multiline(raw.get("note", ""), "note", MAX_NOTE),
        "state": state,
        "answered_at": answered_at,
        "created_at": _timestamp(raw.get("created_at"), "created_at", None if require_timestamps else now),
        "updated_at": _timestamp(raw.get("updated_at"), "updated_at", None if require_timestamps else now),
    }


def _row_item(row: Any) -> dict[str, Any]:
    return {
        "id": int(row["id"]),
        "person": row["person"],
        "question": row["question"],
        "sent_at": row["sent_at"],
        "expected_by": row["expected_by"],
        "channel": row["channel"],
        "note": row["note"],
        "state": row["state"],
        "answered_at": row["answered_at"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def decorate_waiting(item: dict[str, Any], today: date) -> dict[str, Any]:
    out = dict(item)
    sent = date.fromisoformat(item["sent_at"])
    out["age_days"] = (today - sent).days
    expected = date.fromisoformat(item["expected_by"]) if item.get("expected_by") else None
    out["expected_in_days"] = (expected - today).days if expected else None
    out["overdue_days"] = (today - expected).days if expected and expected < today else None
    return out


def waiting_summary(item: dict[str, Any], today: date) -> dict[str, Any]:
    full = decorate_waiting(item, today)
    note = full.get("note") or ""
    return {
        "id": full["id"],
        "person": full["person"],
        "question": full["question"],
        "sent_at": full["sent_at"],
        "age_days": full["age_days"],
        "expected_by": full["expected_by"],
        "expected_in_days": full["expected_in_days"],
        "overdue_days": full["overdue_days"],
        "channel": full["channel"],
        "state": full["state"],
        "answered_at": full["answered_at"],
        "note": note if len(note) <= 240 else note[:237] + "...",
    }


class WaitingStore:
    def __init__(self, db: Any):
        self.db = db

    def _insert(self, entry: dict[str, Any], *, commit: bool = True) -> dict[str, Any]:
        columns = (
            "person", "question", "sent_at", "expected_by", "channel", "note",
            "state", "answered_at", "created_at", "updated_at",
        )
        values = tuple(entry[column] for column in columns)
        cur = self.db.conn.execute(
            f"INSERT INTO waiting_items({', '.join(columns)}) VALUES({', '.join('?' for _ in columns)})",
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
        person: str,
        question: str,
        *,
        sent_at: str,
        expected_by: str | None = None,
        channel: str = "",
        note: str = "",
        now: str | datetime | None = None,
    ) -> dict[str, Any]:
        stamp = now.isoformat(timespec="seconds") if isinstance(now, datetime) else now or utc_now()
        entry = normalize_waiting_entry(
            {
                "person": person,
                "question": question,
                "sent_at": sent_at,
                "expected_by": expected_by,
                "channel": channel,
                "note": note,
                "state": "waiting",
                "created_at": stamp,
                "updated_at": stamp,
            }
        )
        return self._insert(entry)

    def get(self, item_id: int) -> dict[str, Any]:
        row = self.db.conn.execute("SELECT * FROM waiting_items WHERE id = ?", (int(item_id),)).fetchone()
        if row is None:
            raise WaitingError(f"no waiting item with id {item_id}")
        return _row_item(row)

    def list(
        self,
        *,
        state: str | None = "waiting",
        person: str | None = None,
        older_than_days: int = 0,
        today: date | None = None,
        limit: int = 1000,
    ) -> list[dict[str, Any]]:
        limit = max(1, min(int(limit), 5000))
        if state in (None, "all"):
            rows = self.db.conn.execute("SELECT * FROM waiting_items ORDER BY sent_at, id LIMIT ?", (limit,)).fetchall()
        else:
            if state not in STATES:
                raise WaitingError("waiting state must be waiting, answered, closed or all")
            rows = self.db.conn.execute(
                "SELECT * FROM waiting_items WHERE state = ? ORDER BY sent_at, id LIMIT ?",
                (state, limit),
            ).fetchall()
        items = [_row_item(row) for row in rows]
        needle = (person or "").strip().casefold()
        if needle:
            items = [item for item in items if needle in item["person"].casefold()]
        if older_than_days > 0:
            if today is None:
                today = city_today()
            items = [item for item in items if (today - date.fromisoformat(item["sent_at"])).days >= older_than_days]
        return items

    def answer(self, item_id: int, *, when: date | None = None) -> dict[str, Any]:
        item = self.get(item_id)
        if item["state"] == "answered":
            return item
        if item["state"] == "closed":
            raise WaitingError(f"waiting item #{item_id} is closed")
        day = (when or city_today()).isoformat()
        stamp = utc_now()
        self.db.conn.execute(
            "UPDATE waiting_items SET state = 'answered', answered_at = ?, updated_at = ? WHERE id = ?",
            (day, stamp, int(item_id)),
        )
        self.db.conn.commit()
        return self.get(item_id)

    def close(self, item_id: int) -> dict[str, Any]:
        item = self.get(item_id)
        if item["state"] == "closed":
            return item
        if item["state"] == "answered":
            raise WaitingError(f"waiting item #{item_id} was already answered")
        stamp = utc_now()
        self.db.conn.execute(
            "UPDATE waiting_items SET state = 'closed', updated_at = ? WHERE id = ?",
            (stamp, int(item_id)),
        )
        self.db.conn.commit()
        return self.get(item_id)

    def delete(self, item_id: int, *, vacuum: bool = True) -> bool:
        cur = self.db.conn.execute("DELETE FROM waiting_items WHERE id = ?", (int(item_id),))
        self.db.conn.commit()
        removed = cur.rowcount == 1
        if removed and vacuum:
            self.db.secure_vacuum()
        return removed

    def export_data(self) -> list[dict[str, Any]]:
        rows = self.db.conn.execute("SELECT * FROM waiting_items ORDER BY id").fetchall()
        return [_row_item(row) for row in rows]


def build_nudge_draft(item: dict[str, Any], recipient_name: str | None = None) -> dict[str, Any]:
    """The envelope/text for a nudge draft; the caller passes it to the draft outbox."""
    lines = [line.strip() for line in item["question"].splitlines() if line.strip()]
    question = " ".join(lines) if lines else "my earlier question"
    topic = question.rstrip("?.! ")[:120] or "my earlier question"
    who = (recipient_name or item["person"]).strip()
    first = who.split()[0] if who else "there"
    subject = f"Following up: {topic}"[:500]
    body = (
        f"Hi {first},\n\n"
        f"I wanted to follow up on the question I sent you on {item['sent_at']}:\n\n"
        f"\"{question[:800]}\"\n\n"
        "Could you let me know when you get a chance?\n\n"
        "Thanks,"
    )
    return {"subject": subject, "body": body}


def _store(ctx: CapabilityContext) -> WaitingStore:
    store = getattr(ctx, "waiting", None)
    if store is None:
        raise CapabilityError("waiting store is not available in this context")
    return store


def _list_preview(args: dict[str, Any], ctx: CapabilityContext) -> dict[str, Any]:
    return {
        "mutates": False,
        "person": args.get("person"),
        "older_than_days": args["older_than_days"],
        "effect": "read the local reply-debt tracker",
    }


def _list_run(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
    today = city_today()
    items = _store(ctx).list(
        state="waiting",
        person=args.get("person"),
        older_than_days=args["older_than_days"],
        today=today,
        limit=100,
    )
    summaries = [waiting_summary(item, today) for item in items]
    return {"as_of": today.isoformat(), "person": args.get("person"), "older_than_days": args["older_than_days"], "count": len(summaries), "items": summaries}


def _list_verify(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> VerificationResult:
    try:
        today = date.fromisoformat(output["as_of"])
    except (KeyError, TypeError, ValueError):
        return VerificationResult(False, "waiting list missing its date", {})
    items = _store(ctx).list(
        state="waiting",
        person=args.get("person"),
        older_than_days=args["older_than_days"],
        today=today,
        limit=100,
    )
    fresh = [waiting_summary(item, today) for item in items]
    if fresh != output.get("items") or output.get("count") != len(fresh):
        return VerificationResult(False, "waiting items changed during the check", {})
    return VerificationResult(True, f"{many(len(fresh), 'waiting item')} checked", {"count": len(fresh)})


def _list_answer(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> list[str]:
    items = output.get("items") or []
    person = args.get("person")
    pretty = " ".join(part[:1].upper() + part[1:] for part in (person or "").split())
    if not items:
        return [f"Nothing is waiting on {pretty}." if person else "You are not waiting on any replies."]
    lines = ["Waiting on replies:" if not person else f"Waiting on {pretty}:"]
    for item in items:
        extra = f"; expected {item['expected_by']} ({many(item['overdue_days'], 'day')} overdue)" if item.get("overdue_days") is not None else (f"; expected {item['expected_by']}" if item.get("expected_by") else "")
        question = " ".join(str(item["question"]).split())
        lines.append(f"#{item['id']} {item['person']} — {many(item['age_days'], 'day')} waiting: {question} (sent {item['sent_at']}){extra}")
    return lines


def waiting_capabilities() -> list[Capability]:
    return [
        Capability(
            id="waiting.list",
            description="List questions or requests sent to people that are still waiting for a reply.",
            args={
                "person": ArgSpec("str", "only items for this person (name substring)", max_length=120, pattern=r".*\S.*"),
                "older_than_days": ArgSpec("int", "only items waiting at least this many days", default=0, min_value=0, max_value=3650),
            },
            risk=frozenset({"read"}),
            permission="read-only local reply-debt tracker",
            idempotency="read-only; safe to retry",
            rollback="none needed (read-only)",
            preview_fn=_list_preview,
            run_fn=_list_run,
            verify_fn=_list_verify,
            timeout_s=10.0,
            examples=(
                ("what am I waiting on", {}),
                ("what am I waiting for", {}),
                ("what replies am I waiting for", {}),
                ("who owes me an answer", {}),
                ("what is still unanswered", {}),
                ("waiting on Priya", {"person": "priya"}),
                ("waiting on Priya for 4 days", {"person": "priya", "older_than_days": 4}),
            ),
            on_shelf=True,
            phrases=("waiting", "reply debt", "unanswered", "follow up"),
            answer_fn=_list_answer,
        )
    ]
