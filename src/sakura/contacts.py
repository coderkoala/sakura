"""People the owner knows: a local contact store, cards and reach-out cadence."""

from __future__ import annotations

import difflib
import json
import re
from datetime import date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from .capabilities import ArgSpec, Capability, CapabilityContext, CapabilityError
from .db import local_day, utc_now
from .verify import VerificationResult
from .words import nearest

MAX_NAME = 120
MAX_FIELD = 240
MAX_NOTES = 4000
MAX_ITEMS = 32
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
PHONE_RE = re.compile(r"^[0-9+()./ xX-]{3,40}$")
BIRTHDAY_RE = re.compile(r"^(0[1-9]|1[0-2])-(0[1-9]|[12][0-9]|3[01])$")
BAD_CHARS = frozenset(chr(code) for code in (*range(0, 9), 11, 12, *range(14, 32), 127))
EDIT_FIELDS = frozenset(
    {
        "name", "aliases", "emails", "phones", "org", "role", "how_met", "notes",
        "timezone", "language", "reply_latency_hours", "last_contacted", "birthday",
        "cadence_weeks", "tags", "vip",
    }
)


class ContactError(ValueError):
    pass


class ContactNotFound(ContactError):
    pass


class ContactAmbiguous(ContactError):
    def __init__(self, message: str, matches: list[dict[str, Any]]):
        super().__init__(message)
        self.matches = matches


def _clean(value: Any, field: str, max_length: int, *, required: bool = False, multiline: bool = False) -> str:
    if value is None:
        value = ""
    if not isinstance(value, str):
        raise ContactError(f"contact {field} must be a string")
    if multiline:
        value = value.replace("\r\n", "\n").replace("\r", "\n")
    else:
        if "\n" in value or "\r" in value or "\t" in value:
            raise ContactError(f"contact {field} must be one line")
    if any(char in BAD_CHARS for char in value):
        raise ContactError(f"contact {field} contains control characters")
    text = value.strip()
    if required and not text:
        raise ContactError(f"contact {field} must not be empty")
    if len(text) > max_length:
        raise ContactError(f"contact {field} exceeds {max_length} characters")
    return text


def _clean_list(value: Any, field: str, *, item_length: int = MAX_FIELD) -> list[str]:
    if value is None:
        return []
    if not isinstance(value, (list, tuple)):
        raise ContactError(f"contact {field} must be a list")
    if len(value) > MAX_ITEMS:
        raise ContactError(f"contact {field} allows at most {MAX_ITEMS} items")
    found: list[str] = []
    seen: set[str] = set()
    for item in value:
        text = _clean(item, field, item_length, required=True)
        key = text.casefold()
        if key not in seen:
            seen.add(key)
            found.append(text)
    return found


def _check_email(value: str) -> str:
    if not EMAIL_RE.fullmatch(value):
        raise ContactError(f"invalid email address: {value}")
    return value


def _check_phone(value: str) -> str:
    if not PHONE_RE.fullmatch(value) or sum(char.isdigit() for char in value) < 3:
        raise ContactError(f"invalid phone number: {value}")
    return value


def _check_timezone(value: str) -> str:
    if not value:
        return ""
    try:
        ZoneInfo(value)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise ContactError(f"unknown time zone: {value}") from exc
    return value


def _check_date(value: Any, field: str) -> str | None:
    if value is None or value == "":
        return None
    if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value.strip()):
        raise ContactError(f"contact {field} must be a date as YYYY-MM-DD")
    text = value.strip()
    try:
        date.fromisoformat(text)
    except ValueError as exc:
        raise ContactError(f"contact {field} is not a real date: {text}") from exc
    return text


def _check_birthday(value: Any) -> str | None:
    if value is None or value == "":
        return None
    if not isinstance(value, str) or not BIRTHDAY_RE.fullmatch(value.strip()):
        raise ContactError("contact birthday must be MM-DD")
    text = value.strip()
    month, day = (int(part) for part in text.split("-"))
    try:
        date(2000, month, day)
    except ValueError as exc:
        raise ContactError(f"contact birthday is not a real day: {text}") from exc
    return text


def _check_int(value: Any, field: str, minimum: int, maximum: int) -> int | None:
    if value is None or value == "":
        return None
    if isinstance(value, bool) or not isinstance(value, int):
        raise ContactError(f"contact {field} must be an integer")
    if not minimum <= value <= maximum:
        raise ContactError(f"contact {field} must be between {minimum} and {maximum}")
    return value


def _check_timestamp(value: Any, field: str, default: str | None) -> str:
    if value is None:
        if default is None:
            raise ContactError(f"contact {field} is missing")
        return default
    if not isinstance(value, str) or not value.strip():
        raise ContactError(f"contact {field} must be an ISO-8601 timestamp")
    text = value.strip()
    candidate = text[:-1] + "+00:00" if text.endswith("Z") else text
    try:
        parsed = datetime.fromisoformat(candidate)
    except ValueError as exc:
        raise ContactError(f"contact {field} is not a valid ISO-8601 timestamp") from exc
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=ZoneInfo("UTC"))
    return parsed.astimezone(ZoneInfo("UTC")).isoformat(timespec="seconds")


def normalize_contact_entry(raw: dict[str, Any], *, require_timestamps: bool = False) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise ContactError("invalid contact entry")
    now = utc_now()
    entry = {
        "name": _clean(raw.get("name"), "name", MAX_NAME, required=True),
        "aliases": _clean_list(raw.get("aliases", []), "aliases", item_length=MAX_NAME),
        "emails": [_check_email(item) for item in _clean_list(raw.get("emails", []), "emails")],
        "phones": [_check_phone(item) for item in _clean_list(raw.get("phones", []), "phones")],
        "org": _clean(raw.get("org", ""), "org", MAX_FIELD),
        "role": _clean(raw.get("role", ""), "role", MAX_FIELD),
        "how_met": _clean(raw.get("how_met", ""), "how_met", MAX_FIELD),
        "notes": _clean(raw.get("notes", ""), "notes", MAX_NOTES, multiline=True),
        "timezone": _check_timezone(_clean(raw.get("timezone", ""), "timezone", 64)),
        "language": _clean(raw.get("language", ""), "language", 40),
        "reply_latency_hours": _check_int(raw.get("reply_latency_hours"), "reply_latency_hours", 1, 8760),
        "last_contacted": _check_date(raw.get("last_contacted"), "last_contacted"),
        "birthday": _check_birthday(raw.get("birthday")),
        "cadence_weeks": _check_int(raw.get("cadence_weeks", 0), "cadence_weeks", 0, 520) or 0,
        "tags": _clean_list(raw.get("tags", []), "tags", item_length=40),
        "vip": bool(raw.get("vip", False)),
        "created_at": _check_timestamp(raw.get("created_at"), "created_at", None if require_timestamps else now),
        "updated_at": _check_timestamp(raw.get("updated_at"), "updated_at", None if require_timestamps else now),
    }
    return entry


def _search_text(entry: dict[str, Any]) -> str:
    parts = [
        entry["name"], *entry["aliases"], *entry["emails"], *entry["phones"],
        entry["org"], entry["role"], entry["how_met"], entry["notes"],
        *entry["tags"], entry["timezone"], entry["language"],
    ]
    return " ".join(part for part in parts if part)


def _row_contact(row: Any) -> dict[str, Any]:
    def load(name: str) -> list[str]:
        try:
            value = json.loads(row[name] or "[]")
        except (TypeError, json.JSONDecodeError):
            return []
        return value if isinstance(value, list) else []

    return {
        "id": int(row["id"]),
        "name": row["name"],
        "aliases": load("aliases_json"),
        "emails": load("emails_json"),
        "phones": load("phones_json"),
        "org": row["org"],
        "role": row["role"],
        "how_met": row["how_met"],
        "notes": row["notes"],
        "timezone": row["timezone"],
        "language": row["language"],
        "reply_latency_hours": row["reply_latency_hours"],
        "last_contacted": row["last_contacted"],
        "birthday": row["birthday"],
        "cadence_weeks": int(row["cadence_weeks"] or 0),
        "tags": load("tags_json"),
        "vip": bool(row["vip"]),
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def _decorate(contact: dict[str, Any], today: date) -> dict[str, Any]:
    out = dict(contact)
    last = contact.get("last_contacted")
    out["last_spoke_days_ago"] = (today - date.fromisoformat(last)).days if last else None
    due = None
    if contact.get("cadence_weeks", 0) > 0:
        base = date.fromisoformat(last) if last else date.fromisoformat(local_day(contact["created_at"]))
        due = base + timedelta(weeks=int(contact["cadence_weeks"]))
    out["reach_out_due"] = due.isoformat() if due else None
    out["reach_out_overdue_days"] = (today - due).days if due and due <= today else None
    return out


def summary_of(contact: dict[str, Any], today: date | None = None) -> dict[str, Any]:
    today = today or date.today()
    full = _decorate(contact, today)
    notes = full.get("notes") or ""
    keys = (
        "id", "name", "aliases", "emails", "phones", "org", "role", "how_met",
        "timezone", "language", "reply_latency_hours", "last_contacted",
        "last_spoke_days_ago", "birthday", "cadence_weeks", "reach_out_due",
        "reach_out_overdue_days", "tags", "vip",
    )
    out = {key: full.get(key) for key in keys}
    out["notes"] = notes if len(notes) <= 240 else notes[:237] + "..."
    return out


def city_today() -> date:
    return datetime.now().astimezone().date()


class ContactStore:
    def __init__(self, db: Any):
        self.db = db

    def _insert(self, entry: dict[str, Any]) -> int:
        columns = (
            "name", "aliases_json", "emails_json", "phones_json", "org", "role",
            "how_met", "notes", "timezone", "language", "reply_latency_hours",
            "last_contacted", "birthday", "cadence_weeks", "tags_json", "vip",
            "search_text", "created_at", "updated_at",
        )
        values = (
            entry["name"],
            json.dumps(entry["aliases"], ensure_ascii=False),
            json.dumps(entry["emails"], ensure_ascii=False),
            json.dumps(entry["phones"], ensure_ascii=False),
            entry["org"],
            entry["role"],
            entry["how_met"],
            entry["notes"],
            entry["timezone"],
            entry["language"],
            entry["reply_latency_hours"],
            entry["last_contacted"],
            entry["birthday"],
            entry["cadence_weeks"],
            json.dumps(entry["tags"], ensure_ascii=False),
            1 if entry["vip"] else 0,
            _search_text(entry),
            entry["created_at"],
            entry["updated_at"],
        )
        cur = self.db.conn.execute(
            f"INSERT INTO contacts({', '.join(columns)}) VALUES({', '.join('?' for _ in columns)})",
            values,
        )
        return int(cur.lastrowid)

    def insert_normalized(self, entry: dict[str, Any], *, commit: bool = True) -> dict[str, Any]:
        contact_id = self._insert(entry)
        if commit:
            self.db.conn.commit()
            return self.get(contact_id)
        return {**entry, "id": contact_id}

    def add(
        self,
        name: str,
        *,
        aliases: list[str] | None = None,
        emails: list[str] | None = None,
        phones: list[str] | None = None,
        org: str = "",
        role: str = "",
        how_met: str = "",
        notes: str = "",
        timezone: str = "",
        language: str = "",
        reply_latency_hours: int | None = None,
        last_contacted: str | None = None,
        birthday: str | None = None,
        cadence_weeks: int = 0,
        tags: list[str] | None = None,
        vip: bool = False,
        now: str | None = None,
    ) -> dict[str, Any]:
        entry = normalize_contact_entry(
            {
                "name": name,
                "aliases": aliases or [],
                "emails": emails or [],
                "phones": phones or [],
                "org": org,
                "role": role,
                "how_met": how_met,
                "notes": notes,
                "timezone": timezone,
                "language": language,
                "reply_latency_hours": reply_latency_hours,
                "last_contacted": last_contacted,
                "birthday": birthday,
                "cadence_weeks": cadence_weeks,
                "tags": tags or [],
                "vip": vip,
                "created_at": now,
                "updated_at": now,
            }
        )
        contact_id = self._insert(entry)
        self.db.conn.commit()
        return self.get(contact_id)

    def get(self, contact_id: int) -> dict[str, Any]:
        row = self.db.conn.execute("SELECT * FROM contacts WHERE id = ?", (int(contact_id),)).fetchone()
        if row is None:
            raise ContactNotFound(f"no contact with id {contact_id}")
        return _row_contact(row)

    def list(self, limit: int = 1000) -> list[dict[str, Any]]:
        rows = self.db.conn.execute(
            "SELECT * FROM contacts ORDER BY name COLLATE NOCASE, id LIMIT ?",
            (max(1, min(int(limit), 1000)),),
        ).fetchall()
        return [_row_contact(row) for row in rows]

    def count(self) -> int:
        return int(self.db.conn.execute("SELECT COUNT(*) FROM contacts").fetchone()[0])

    def search(self, query: str, limit: int = 10) -> list[dict[str, Any]]:
        if not isinstance(query, str) or not query.strip():
            return []
        tokens = re.findall(r"[^\W_]+", query, flags=re.UNICODE)
        limit = max(1, min(int(limit), 100))
        rows = None
        if tokens:
            match = " AND ".join('"' + token.replace('"', '""') + '"' for token in tokens)
            sql = """
                SELECT c.* FROM contacts_fts
                JOIN contacts c ON c.id = contacts_fts.rowid
                WHERE contacts_fts MATCH ?
                ORDER BY bm25(contacts_fts), c.id
                LIMIT ?
            """
            try:
                rows = self.db.conn.execute(sql, [match, limit]).fetchall()
                if not rows:
                    allowed = {row[0] for row in self.db.conn.execute("SELECT id FROM contacts")}
                    some, ids = nearest(self.db.conn, "contacts_fts", query, 200, allowed)
                    near = self.db.conn.execute(sql, [some, 200]).fetchall() if ids else []
                    rows = sorted(
                        (row for row in near if row["id"] in ids),
                        key=lambda row: ids.index(row["id"]),
                    )[:limit]
            except Exception:
                rows = None
        if rows is None:
            like = f"%{query.strip()}%"
            rows = self.db.conn.execute(
                "SELECT * FROM contacts WHERE search_text LIKE ? ORDER BY name COLLATE NOCASE, id LIMIT ?",
                (like, limit),
            ).fetchall()
        return [_row_contact(row) for row in rows]

    def edit(self, contact_id: int, **changes: Any) -> dict[str, Any]:
        unknown = set(changes) - EDIT_FIELDS
        if unknown:
            raise ContactError(f"unknown contact field(s): {', '.join(sorted(unknown))}")
        existing = self.get(contact_id)
        merged = {key: existing[key] for key in EDIT_FIELDS}
        merged.update(changes)
        merged["created_at"] = existing["created_at"]
        merged["updated_at"] = utc_now()
        entry = normalize_contact_entry(merged)
        columns = (
            "name", "aliases_json", "emails_json", "phones_json", "org", "role",
            "how_met", "notes", "timezone", "language", "reply_latency_hours",
            "last_contacted", "birthday", "cadence_weeks", "tags_json", "vip",
            "search_text", "updated_at",
        )
        self.db.conn.execute(
            f"UPDATE contacts SET {', '.join(f'{col} = ?' for col in columns)} WHERE id = ?",
            (
                entry["name"],
                json.dumps(entry["aliases"], ensure_ascii=False),
                json.dumps(entry["emails"], ensure_ascii=False),
                json.dumps(entry["phones"], ensure_ascii=False),
                entry["org"],
                entry["role"],
                entry["how_met"],
                entry["notes"],
                entry["timezone"],
                entry["language"],
                entry["reply_latency_hours"],
                entry["last_contacted"],
                entry["birthday"],
                entry["cadence_weeks"],
                json.dumps(entry["tags"], ensure_ascii=False),
                1 if entry["vip"] else 0,
                _search_text(entry),
                entry["updated_at"],
                int(contact_id),
            ),
        )
        self.db.conn.commit()
        return self.get(contact_id)

    def delete(self, contact_id: int, *, vacuum: bool = True) -> bool:
        cur = self.db.conn.execute("DELETE FROM contacts WHERE id = ?", (int(contact_id),))
        self.db.conn.commit()
        removed = cur.rowcount == 1
        if removed and vacuum:
            self.db.secure_vacuum()
        return removed

    def export_data(self) -> list[dict[str, Any]]:
        return [self.get(item["id"]) for item in self.list(limit=100000)]

    def resolve(self, ref: str | int) -> dict[str, Any]:
        text = re.sub(r"^(?:my|our) (?=\w)", "", str(ref).strip(), flags=re.I)
        if not text:
            raise ContactNotFound("no contact was named")
        if text.isdigit():
            try:
                return self.get(int(text))
            except ContactNotFound:
                pass
        needle = text.casefold()
        exact: list[dict[str, Any]] = []
        for contact in self.list(limit=100000):
            keys = {
                contact["name"].casefold(),
                *(alias.casefold() for alias in contact["aliases"]),
                *(email.casefold() for email in contact["emails"]),
                *(phone.casefold() for phone in contact["phones"]),
            }
            if needle in keys:
                exact.append(contact)
        if len(exact) == 1:
            return exact[0]
        candidates = exact or self.search(text, limit=50)
        if len(candidates) == 1:
            return candidates[0]
        today = city_today()
        matches = [summary_of(item, today) for item in candidates]
        if matches:
            listed = ", ".join(f"#{item['id']} {item['name']}" for item in matches[:8])
            raise ContactAmbiguous(f"more than one contact matches {text!r}: {listed}", matches)
        names = {key.casefold(): contact["name"] for contact in self.list(limit=100000) for key in (contact["name"], *contact["name"].split(), *contact["aliases"])}
        near = list(dict.fromkeys(names[each] for each in difflib.get_close_matches(needle, names, 3, 0.7)))
        raise ContactNotFound(f"no contact matches {text!r}" + (f". Did you mean {' or '.join(near)}?" if near else ""))

    def card(self, ref: str | int, *, today: date | None = None) -> dict[str, Any]:
        today = today or city_today()
        return _decorate(self.resolve(ref), today)

    def lookup(self, ref: str | int, *, today: date | None = None) -> dict[str, Any]:
        today = today or city_today()
        try:
            contact = self.resolve(ref)
        except ContactAmbiguous as exc:
            return {
                "query": ref,
                "found": False,
                "ambiguous": True,
                "as_of": today.isoformat(),
                "contact": None,
                "matches": exc.matches,
            }
        except ContactNotFound:
            return {
                "query": ref,
                "found": False,
                "ambiguous": False,
                "as_of": today.isoformat(),
                "contact": None,
                "matches": [],
            }
        return {
            "query": ref,
            "found": True,
            "ambiguous": False,
            "as_of": today.isoformat(),
            "contact": _decorate(contact, today),
            "matches": [],
        }

    def due(self, *, today: date | None = None, within_days: int = 0) -> list[dict[str, Any]]:
        today = today or city_today()
        horizon = today + timedelta(days=max(0, int(within_days)))
        soon: list[tuple[str, str, int, dict[str, Any]]] = []
        for contact in self.list(limit=100000):
            decorated = _decorate(contact, today)
            due_text = decorated.get("reach_out_due")
            if not due_text:
                continue
            due = date.fromisoformat(due_text)
            if due <= horizon:
                soon.append((due_text, contact["name"].casefold(), contact["id"], summary_of(contact, today)))
        soon.sort()
        return [item[3] for item in soon]


def format_card(contact: dict[str, Any]) -> list[str]:
    headline = contact["name"]
    if contact.get("vip"):
        headline += " (VIP)"
    lines = [headline]
    title = " — ".join(part for part in (contact.get("role"), contact.get("org")) if part)
    if title:
        lines.append(title)
    if contact.get("aliases"):
        lines.append("Also known as: " + ", ".join(contact["aliases"]))
    if contact.get("emails"):
        lines.append("Email: " + ", ".join(contact["emails"]))
    if contact.get("phones"):
        lines.append("Phone: " + ", ".join(contact["phones"]))
    if contact.get("how_met"):
        lines.append("How you met: " + contact["how_met"])
    if contact.get("last_contacted"):
        days = contact.get("last_spoke_days_ago")
        ago = f" ({days} days ago)" if days is not None else ""
        lines.append(f"Last spoke: {contact['last_contacted']}{ago}")
    else:
        lines.append("Last spoke: not recorded")
    if contact.get("reply_latency_hours"):
        lines.append(f"Typical reply latency: about {contact['reply_latency_hours']} hour(s)")
    place = " / ".join(part for part in (contact.get("timezone"), contact.get("language")) if part)
    if place:
        lines.append("Timezone / language: " + place)
    if contact.get("birthday"):
        lines.append("Birthday: " + contact["birthday"])
    if contact.get("cadence_weeks"):
        due = contact.get("reach_out_due")
        overdue = contact.get("reach_out_overdue_days")
        note = f"; {overdue} day(s) overdue" if overdue is not None else ""
        lines.append(f"Reach-out cadence: every {contact['cadence_weeks']} week(s); due {due}{note}")
    if contact.get("tags"):
        lines.append("Tags: " + ", ".join(contact["tags"]))
    if contact.get("notes"):
        lines.append("Remember: " + contact["notes"].replace("\n", "\n  "))
    return lines


def summary_line(contact: dict[str, Any]) -> str:
    parts = [f"#{contact['id']} {contact['name']}"]
    if contact.get("vip"):
        parts.append("VIP")
    title = " at ".join(part for part in (contact.get("role"), contact.get("org")) if part)
    if title:
        parts.append(title)
    if contact.get("emails"):
        parts.append(contact["emails"][0])
    if contact.get("last_contacted"):
        days = contact.get("last_spoke_days_ago")
        if days is not None:
            parts.append(f"last spoke {days} day(s) ago")
    return " — ".join(parts)


def _store(ctx: CapabilityContext) -> ContactStore:
    store = getattr(ctx, "contacts", None)
    if store is None:
        raise CapabilityError("contact store is not available in this context")
    return store


def _find_preview(args: dict[str, Any], ctx: CapabilityContext) -> dict[str, Any]:
    return {"mutates": False, "query": args["query"], "limit": args["limit"], "effect": "read-only search over local contacts"}


def _find_run(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
    today = city_today()
    results = _store(ctx).search(args["query"], limit=args["limit"])
    summaries = [summary_of(item, today) for item in results]
    return {"query": args["query"], "as_of": today.isoformat(), "count": len(summaries), "contacts": summaries}


def _find_verify(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> VerificationResult:
    try:
        today = date.fromisoformat(output["as_of"])
    except (KeyError, TypeError, ValueError):
        return VerificationResult(False, "contact search missing its date", {})
    contacts = output.get("contacts")
    if not isinstance(contacts, list) or output.get("count") != len(contacts):
        return VerificationResult(False, "contact search result invalid", {})
    fresh = [summary_of(item, today) for item in _store(ctx).search(args["query"], limit=args["limit"])]
    if fresh != contacts:
        return VerificationResult(False, "contacts changed during the search", {})
    return VerificationResult(True, f"contact search returned {len(contacts)} match(es)", {"count": len(contacts)})


def _find_answer(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> list[str]:
    contacts = output.get("contacts") or []
    if not contacts:
        return [f"No contacts match {args['query']!r}."]
    return [summary_line(item) for item in contacts]


def _card_preview(args: dict[str, Any], ctx: CapabilityContext) -> dict[str, Any]:
    return {"mutates": False, "name": args["name"], "effect": "read one local contact card"}


def _looked_up(ctx: CapabilityContext, name: str, today: date) -> dict[str, Any]:
    found = _store(ctx).lookup(name, today=today)
    if not found.get("found") and not found.get("ambiguous") and ROLE.search(name):  # else she asks who the landlord is, and writes nothing
        found["to_write_to_them"] = f"no card is needed: call drafts.write now with to={name!r}, and the owner fills in the address"
    return found


ROLE = re.compile(r"\b(?:landlord|landlady|neighbou?r|boss|manager|teacher|professor|supervisor|doctor|dentist|bank|school|university|company|office|support)\b", re.I)


def _card_run(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
    return _looked_up(ctx, args["name"], city_today())


def _card_verify(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> VerificationResult:
    try:
        today = date.fromisoformat(output["as_of"])
    except (KeyError, TypeError, ValueError):
        return VerificationResult(False, "contact card missing its date", {})
    fresh = _looked_up(ctx, args["name"], today)
    if fresh != output:
        return VerificationResult(False, "contact card changed during the check", {})
    if output.get("found"):
        name = (output.get("contact") or {}).get("name")
        return VerificationResult(True, f"contact card for {name} read from local store", {"id": (output.get("contact") or {}).get("id")})
    if output.get("ambiguous"):
        return VerificationResult(True, f"{len(output.get('matches') or [])} contacts match {args['name']!r}", {})
    return VerificationResult(True, f"no contact matches {args['name']!r}", {})


def _card_answer(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> list[str] | None:
    if output.get("found") and isinstance(output.get("contact"), dict):
        contact = output["contact"]
        lines = [f"Contact #{contact['id']}"] + format_card(contact)
        return lines
    if output.get("ambiguous"):
        listed = "; ".join(summary_line(item) for item in (output.get("matches") or [])[:8])
        return [f"More than one contact matches {args['name']!r}: {listed}. Use a contact id with `sakura contacts show ID`."]
    return None


def _due_preview(args: dict[str, Any], ctx: CapabilityContext) -> dict[str, Any]:
    return {"mutates": False, "within_days": args["within_days"], "effect": "list local contacts whose reach-out cadence is due"}


def _due_run(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
    today = city_today()
    contacts = _store(ctx).due(today=today, within_days=args["within_days"])
    return {"as_of": today.isoformat(), "within_days": args["within_days"], "count": len(contacts), "contacts": contacts}


def _due_verify(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> VerificationResult:
    try:
        today = date.fromisoformat(output["as_of"])
    except (KeyError, TypeError, ValueError):
        return VerificationResult(False, "reach-out list missing its date", {})
    contacts = output.get("contacts")
    if not isinstance(contacts, list) or output.get("count") != len(contacts):
        return VerificationResult(False, "reach-out list invalid", {})
    fresh = _store(ctx).due(today=today, within_days=args["within_days"])
    if fresh != contacts:
        return VerificationResult(False, "contacts due for a reach-out changed during the check", {})
    return VerificationResult(True, f"{len(contacts)} contact(s) due for a reach-out", {"count": len(contacts)})


def _due_answer(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> list[str]:
    contacts = output.get("contacts") or []
    if not contacts:
        return ["No contacts are due for a reach-out."]
    lines = ["Contacts due for a reach-out:"]
    for item in contacts:
        overdue = item.get("reach_out_overdue_days")
        if overdue is not None and overdue > 0:
            when = f"due {item['reach_out_due']} ({overdue} day(s) overdue)"
        elif overdue == 0:
            when = f"due today ({item['reach_out_due']})"
        else:
            when = f"due {item.get('reach_out_due')}"
        lines.append(f"{summary_line(item)} — {when}")
    return lines


def contact_capabilities() -> list[Capability]:
    card_spec = ArgSpec("str", "person's name, alias, email, phone or contact id", required=True, max_length=200, pattern=r".*\S.*")
    query_spec = ArgSpec("str", "words from a name, email, organisation or details", required=True, max_length=200, pattern=r".*\S.*")
    return [
        Capability(
            id="contacts.find",
            description="Search the owner's local contacts by name, email, phone, organisation or private details.",
            args={
                "query": query_spec,
                "limit": ArgSpec("int", "maximum results", default=10, min_value=1, max_value=50),
            },
            risk=frozenset({"read"}),
            permission="read-only local contact search",
            idempotency="read-only; safe to retry",
            rollback="none needed (read-only)",
            preview_fn=_find_preview,
            run_fn=_find_run,
            verify_fn=_find_verify,
            timeout_s=10.0,
            examples=(
                ("look up contact Priya", {"query": "priya"}),
                ("look up Priya in my contacts", {"query": "priya"}),
                ("who do I know at Acme", {"query": "acme"}),
                ("who knows about plumbing", {"query": "plumbing"}),
            ),
            on_shelf=True,
            answer_fn=_find_answer,
        ),
        Capability(
            id="contacts.card",
            description="Show the local contact card for a person: contact details, last spoke, timezone, language and things to remember.",
            args={"name": card_spec},
            risk=frozenset({"read"}),
            permission="read one local contact card",
            idempotency="read-only; safe to retry",
            rollback="none needed (read-only)",
            preview_fn=_card_preview,
            run_fn=_card_run,
            verify_fn=_card_verify,
            timeout_s=10.0,
            examples=(
                ("contact card for Priya", {"name": "priya"}),
                ("show contact Priya", {"name": "priya"}),
                ("what is Priya's email", {"name": "priya"}),
                ("what is Priya's phone number", {"name": "priya"}),
                ("who is Priya", {"name": "priya"}),
                ("tell me about Priya", {"name": "priya"}),
            ),
            on_shelf=True,
            answer_fn=_card_answer,
        ),
        Capability(
            id="contacts.due",
            description="List local contacts whose reach-out cadence is due or coming due soon.",
            args={"within_days": ArgSpec("int", "look ahead this many days", default=0, min_value=0, max_value=365)},
            risk=frozenset({"read"}),
            permission="read-only local contact cadence check",
            idempotency="read-only; safe to retry",
            rollback="none needed (read-only)",
            preview_fn=_due_preview,
            run_fn=_due_run,
            verify_fn=_due_verify,
            timeout_s=10.0,
            examples=(
                ("who should I reach out to", {}),
                ("who am I overdue to contact", {}),
                ("which contacts are due", {}),
                ("contacts to catch up with", {}),
                ("who should I catch up with", {}),
            ),
            on_shelf=True,
            answer_fn=_due_answer,
        ),
    ]

