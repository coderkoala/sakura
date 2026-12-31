"""Renewals and document-expiry radar from explicit local metadata.

Each record is local owner metadata: what the item is, its kind, expiry date, lead time
in days, optional reference, optional document file pointer and notes. Sakura never reads
or prints the pointed-to document contents; only the metadata is stored. Nothing is
scanned from files or calendars automatically.
"""

from __future__ import annotations

import re
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

from .plural import many
from .capabilities import ArgSpec, Capability, CapabilityContext, CapabilityError, is_sensitive_path
from .contacts import city_today
from .db import utc_now
from .verify import VerificationResult

MAX_ITEM = 200
MAX_REFERENCE = 200
MAX_FILE = 500
MAX_NOTES = 4000
BAD_CHARS = frozenset(chr(code) for code in (*range(0, 9), 11, 12, *range(14, 32), 127))
KIND_DEFAULTS = {
    "passport": 183,        # about six months: the passport six-month validity rule
    "visa": 90,
    "citizenship": 180,
    "licence": 60,
    "license": 60,
    "insurance": 30,
    "lease": 30,
    "rent": 30,
    "pollution_test": 30,
    "vehicle": 30,
    "warranty": 30,
    "domain": 60,
    "ssl": 30,
    "hosting": 30,
    "subscription": 7,
    "certificate": 30,
    "other": 30,
}
KIND_ALIASES = {
    "license": "licence",
    "driving_licence": "licence",
    "pollution": "pollution_test",
    "tls": "ssl",
    "cert": "certificate",
}
STATUSES = ("expired", "due", "later")


class RenewalError(ValueError):
    pass


def _line(value: Any, field: str, max_length: int, *, required: bool = False) -> str:
    if value is None:
        value = ""
    if not isinstance(value, str):
        raise RenewalError(f"renewal {field} must be a string")
    if any(char in BAD_CHARS for char in value) or "\n" in value or "\r" in value or "\t" in value:
        raise RenewalError(f"renewal {field} must be one line without control characters")
    text = value.strip()
    if required and not text:
        raise RenewalError(f"renewal {field} must not be empty")
    if len(text) > max_length:
        raise RenewalError(f"renewal {field} exceeds {max_length} characters")
    return text


def _notes(value: Any) -> str:
    if value is None:
        value = ""
    if not isinstance(value, str):
        raise RenewalError("renewal notes must be a string")
    text = value.replace("\r\n", "\n").replace("\r", "\n")
    if any(char in BAD_CHARS for char in text):
        raise RenewalError("renewal notes contains control characters")
    text = text.strip()
    if len(text) > MAX_NOTES:
        raise RenewalError(f"renewal notes exceeds {MAX_NOTES} characters")
    return text


def normalize_kind(raw: Any) -> str:
    if raw is None:
        raw = "other"
    if not isinstance(raw, str) or not raw.strip():
        raise RenewalError("renewal kind must not be empty")
    text = re.sub(r"[\s-]+", "_", raw.strip().lower())
    text = KIND_ALIASES.get(text, text)
    if text not in KIND_DEFAULTS:
        raise RenewalError(
            "renewal kind must be one of: " + ", ".join(sorted(KIND_DEFAULTS))
        )
    return text


def _date(value: Any, field: str, *, required: bool = False) -> str | None:
    if value is None or value == "":
        if required:
            raise RenewalError(f"renewal {field} is required as YYYY-MM-DD")
        return None
    if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value.strip()):
        raise RenewalError(f"renewal {field} must be a date as YYYY-MM-DD")
    try:
        return date.fromisoformat(value.strip()).isoformat()
    except ValueError as exc:
        raise RenewalError(f"renewal {field} is not a real date: {value}") from exc


def _timestamp(value: Any, field: str, default: str | None) -> str:
    if value is None:
        if default is None:
            raise RenewalError(f"renewal {field} is missing")
        return default
    if not isinstance(value, str) or not value.strip():
        raise RenewalError(f"renewal {field} must be an ISO-8601 timestamp")
    text = value.strip()
    candidate = text[:-1] + "+00:00" if text.endswith("Z") else text
    try:
        parsed = datetime.fromisoformat(candidate)
    except ValueError as exc:
        raise RenewalError(f"renewal {field} is not a valid ISO-8601 timestamp") from exc
    from datetime import timezone

    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc).isoformat(timespec="seconds")


def normalize_renewal_entry(raw: dict[str, Any], *, require_timestamps: bool = False) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise RenewalError("invalid renewal entry")
    now = utc_now()
    item = _line(raw.get("item"), "item", MAX_ITEM, required=True)
    kind = normalize_kind(raw.get("kind", "other"))
    expires_on = _date(raw.get("expires_on"), "expires_on", required=True)
    lead_raw = raw.get("lead_days")
    if lead_raw is None or lead_raw == "":
        lead_days = KIND_DEFAULTS[kind]
    else:
        if isinstance(lead_raw, bool) or not isinstance(lead_raw, int):
            raise RenewalError("renewal lead_days must be an integer")
        if not 0 <= lead_raw <= 3650:
            raise RenewalError("renewal lead_days must be between 0 and 3650")
        lead_days = lead_raw
    file_path = _line(raw.get("file_path", ""), "file_path", MAX_FILE)
    if file_path and is_sensitive_path(Path(file_path)):
        raise RenewalError("refusing a sensitive file pointer")
    return {
        "item": item,
        "kind": kind,
        "expires_on": expires_on,
        "lead_days": lead_days,
        "reference": _line(raw.get("reference", ""), "reference", MAX_REFERENCE),
        "file_path": file_path,
        "notes": _notes(raw.get("notes", "")),
        "created_at": _timestamp(raw.get("created_at"), "created_at", None if require_timestamps else now),
        "updated_at": _timestamp(raw.get("updated_at"), "updated_at", None if require_timestamps else now),
    }


def _row_renewal(row: Any) -> dict[str, Any]:
    return {
        "id": int(row["id"]),
        "item": row["item"],
        "kind": row["kind"],
        "expires_on": row["expires_on"],
        "lead_days": int(row["lead_days"]),
        "reference": row["reference"],
        "file_path": row["file_path"],
        "notes": row["notes"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def decorate_renewal(item: dict[str, Any], today: date) -> dict[str, Any]:
    out = dict(item)
    expires = date.fromisoformat(item["expires_on"])
    alert = expires - timedelta(days=int(item["lead_days"]))
    days = (expires - today).days
    out["alert_on"] = alert.isoformat()
    out["days_until_expiry"] = days
    out["days_until_alert"] = (alert - today).days
    if days < 0:
        out["status"] = "expired"
    elif days <= int(item["lead_days"]):
        out["status"] = "due"
    else:
        out["status"] = "later"
    return out


def renewal_summary(item: dict[str, Any], today: date) -> dict[str, Any]:
    full = decorate_renewal(item, today)
    notes = full.get("notes") or ""
    return {
        "id": full["id"],
        "item": full["item"],
        "kind": full["kind"],
        "expires_on": full["expires_on"],
        "lead_days": full["lead_days"],
        "alert_on": full["alert_on"],
        "days_until_expiry": full["days_until_expiry"],
        "days_until_alert": full["days_until_alert"],
        "status": full["status"],
        "reference": full["reference"],
        "file_path": full["file_path"],
        "notes": notes if len(notes) <= 240 else notes[:237] + "...",
        "updated_at": full["updated_at"],
    }


def format_renewal(item: dict[str, Any], today: date) -> str:
    full = decorate_renewal(item, today)
    if full["days_until_expiry"] < 0:
        expiry = f"expired {full['expires_on']} ({many(abs(full['days_until_expiry']), 'day')} ago)"
    elif full["days_until_expiry"] == 0:
        expiry = f"expires today ({full['expires_on']})"
    else:
        expiry = (
            f"expires {full['expires_on']} (in {many(full['days_until_expiry'], 'day')}, "
            f"alert from {full['alert_on']}, lead {many(full['lead_days'], 'day')})"
        )
    extra = []
    if full.get("reference"):
        extra.append(f"ref={full['reference']}")
    if full.get("file_path"):
        extra.append(f"file={full['file_path']}")
    more = f" — {' — '.join(extra)}" if extra else ""
    return f"#{full['id']} [{full['status']}] {full['item']} ({full['kind']}) — {expiry}{more}"


class RenewalStore:
    def __init__(self, db: Any):
        self.db = db

    def _insert(self, entry: dict[str, Any], *, commit: bool = True) -> dict[str, Any]:
        columns = (
            "item", "kind", "expires_on", "lead_days", "reference", "file_path",
            "notes", "created_at", "updated_at",
        )
        values = tuple(entry[column] for column in columns)
        cur = self.db.conn.execute(
            f"INSERT INTO renewals({', '.join(columns)}) VALUES({', '.join('?' for _ in columns)})",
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
        item: str,
        *,
        kind: str = "other",
        expires_on: str,
        lead_days: int | None = None,
        reference: str = "",
        file_path: str = "",
        notes: str = "",
        now: str | datetime | None = None,
    ) -> dict[str, Any]:
        stamp = now.isoformat(timespec="seconds") if isinstance(now, datetime) else now or utc_now()
        entry = normalize_renewal_entry(
            {
                "item": item,
                "kind": kind,
                "expires_on": expires_on,
                "lead_days": lead_days,
                "reference": reference,
                "file_path": file_path,
                "notes": notes,
                "created_at": stamp,
                "updated_at": stamp,
            }
        )
        return self._insert(entry)

    def get(self, item_id: int) -> dict[str, Any]:
        row = self.db.conn.execute("SELECT * FROM renewals WHERE id = ?", (int(item_id),)).fetchone()
        if row is None:
            raise RenewalError(f"no renewal with id {item_id}")
        return _row_renewal(row)

    def list(
        self,
        *,
        kind: str | None = None,
        status: str | None = None,
        today: date | None = None,
        limit: int = 1000,
    ) -> list[dict[str, Any]]:
        limit = max(1, min(int(limit), 5000))
        if kind is not None and kind != "":
            kind = normalize_kind(kind)
        today = today or city_today()
        rows = self.db.conn.execute(
            "SELECT * FROM renewals ORDER BY expires_on, id LIMIT ?", (limit,)
        ).fetchall()
        items = [_row_renewal(row) for row in rows]
        if kind:
            items = [item for item in items if item["kind"] == kind]
        if status is not None and status != "all":
            if status not in STATUSES:
                raise RenewalError("renewal status must be expired, due, later or all")
            items = [item for item in items if decorate_renewal(item, today)["status"] == status]
        return items

    def radar(
        self,
        *,
        today: date | None = None,
        within_days: int | None = None,
        kind: str | None = None,
    ) -> list[dict[str, Any]]:
        today = today or city_today()
        if within_days is not None:
            if isinstance(within_days, bool) or not isinstance(within_days, int) or not 0 <= within_days <= 3650:
                raise RenewalError("within_days must be between 0 and 3650")
        items = [decorate_renewal(item, today) for item in self.list(kind=kind, today=today)]
        if within_days is not None:
            selected = [item for item in items if item["days_until_expiry"] <= within_days]
        else:
            selected = [item for item in items if item["days_until_expiry"] <= item["lead_days"]]
        return selected

    def edit(self, item_id: int, **changes: Any) -> dict[str, Any]:
        allowed = {"item", "kind", "expires_on", "lead_days", "reference", "file_path", "notes"}
        unknown = set(changes) - allowed
        if unknown:
            raise RenewalError(f"unknown renewal field(s): {', '.join(sorted(unknown))}")
        if not changes:
            raise RenewalError("no changes given")
        existing = self.get(item_id)
        merged = {key: existing[key] for key in allowed}
        merged.update(changes)
        if changes.get("kind") is not None and "lead_days" not in changes:
            merged["lead_days"] = None
        entry = normalize_renewal_entry(
            {**merged, "created_at": existing["created_at"], "updated_at": utc_now()}
        )
        columns = (
            "item", "kind", "expires_on", "lead_days", "reference", "file_path",
            "notes", "updated_at",
        )
        self.db.conn.execute(
            f"UPDATE renewals SET {', '.join(f'{col} = ?' for col in columns)} WHERE id = ?",
            (
                entry["item"], entry["kind"], entry["expires_on"], entry["lead_days"],
                entry["reference"], entry["file_path"], entry["notes"], entry["updated_at"],
                int(item_id),
            ),
        )
        self.db.conn.commit()
        return self.get(item_id)

    def delete(self, item_id: int, *, vacuum: bool = True) -> bool:
        cur = self.db.conn.execute("DELETE FROM renewals WHERE id = ?", (int(item_id),))
        self.db.conn.commit()
        removed = cur.rowcount == 1
        if removed and vacuum:
            self.db.secure_vacuum()
        return removed

    def export_data(self) -> list[dict[str, Any]]:
        rows = self.db.conn.execute("SELECT * FROM renewals ORDER BY id").fetchall()
        return [_row_renewal(row) for row in rows]


def _store(ctx: CapabilityContext) -> RenewalStore:
    store = getattr(ctx, "renewals", None)
    if store is None:
        raise CapabilityError("renewal store is not available in this context")
    return store


def _radar_preview(args: dict[str, Any], ctx: CapabilityContext) -> dict[str, Any]:
    return {
        "mutates": False,
        "within_days": args.get("within_days"),
        "kind": args.get("kind"),
        "effect": "read local renewal/document-expiry metadata and calculate lead-time alerts",
    }


def _radar_run(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
    today = city_today()
    items = _store(ctx).radar(
        today=today, within_days=args.get("within_days"), kind=args.get("kind")
    )
    summaries = [renewal_summary(item, today) for item in items]
    return {
        "as_of": today.isoformat(),
        "within_days": args.get("within_days"),
        "kind": args.get("kind"),
        "count": len(summaries),
        "items": summaries,
    }


def _radar_verify(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> VerificationResult:
    try:
        today = date.fromisoformat(output["as_of"])
    except (KeyError, TypeError, ValueError):
        return VerificationResult(False, "renewal radar missing its date", {})
    items = _store(ctx).radar(
        today=today, within_days=args.get("within_days"), kind=args.get("kind")
    )
    fresh = [renewal_summary(item, today) for item in items]
    if fresh != output.get("items") or output.get("count") != len(fresh):
        return VerificationResult(False, "renewal items changed during the check", {})
    return VerificationResult(True, f"{many(len(fresh), 'renewal alert')} checked", {"count": len(fresh)})


def radar_lines(output: dict[str, Any]) -> list[str]:
    items = output.get("items") or []
    within = output.get("within_days")
    if not items:
        if within is not None:
            return [f"Nothing is expiring within {many(within, 'day')}."]
        return ["No renewals need attention right now."]
    heading = (
        f"Expiring within {many(within, 'day')}:" if within is not None else "Renewals needing attention:"
    )
    lines = [heading]
    for item in items:
        if item["status"] == "expired":
            when = f"expired {item['expires_on']} ({many(abs(item['days_until_expiry']), 'day')} ago)"
        elif item["days_until_expiry"] == 0:
            when = f"expires today ({item['expires_on']})"
        else:
            when = f"expires {item['expires_on']} (in {many(item['days_until_expiry'], 'day')}, lead {many(item['lead_days'], 'day')})"
        doc = f" — document: {Path(item['file_path']).name}" if item.get("file_path") else ""
        lines.append(f"#{item['id']} {item['item']} [{item['kind']}] — {when}{doc}")
    return lines


def _radar_answer(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> list[str]:
    return radar_lines(output)


EXAMPLE_KINDS = ("passport", "visa", "licence", "insurance", "vehicle", "warranty", "domain", "lease", "other")


def _month_to_date(value: Any) -> Any:
    """Accept YYYY-MM as the first of that month, so "March 2028" (which the model renders 2028-03) is taken."""
    if isinstance(value, str) and re.fullmatch(r"\d{4}-\d{2}", value.strip()):
        return value.strip() + "-01"
    return value


def _add_preview(args: dict[str, Any], ctx: CapabilityContext) -> dict[str, Any]:
    entry = normalize_renewal_entry({"item": args["item"], "kind": args.get("kind", "other"), "expires_on": _month_to_date(args["expires_on"]), "lead_days": args.get("lead_days")})
    return {"mutates": True, "effect": f"track {entry['item']} ({entry['kind']}), expires {entry['expires_on']}, warn {entry['lead_days']} days before{'. That day is over already' if entry['expires_on'] < city_today().isoformat() else ''}", "expires_on": entry["expires_on"], "lead_days": entry["lead_days"]}


def _add_run(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
    try:
        row = _store(ctx).add(args["item"], kind=args.get("kind", "other"), expires_on=_month_to_date(args["expires_on"]), lead_days=args.get("lead_days"))
    except RenewalError as exc:
        raise CapabilityError(str(exc)) from exc
    return {"id": row["id"], "item": row["item"], "kind": row["kind"], "expires_on": row["expires_on"], "lead_days": row["lead_days"]}


def _add_verify(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> VerificationResult:
    try:
        row = _store(ctx).get(output["id"])
    except RenewalError as exc:
        return VerificationResult(False, str(exc), {})
    good = row["expires_on"] == output["expires_on"] and row["item"] == output["item"]
    return VerificationResult(good, "the renewal is tracked" if good else "the renewal is not as it was asked for", {})


def _add_answer(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> str:
    return f"I'll track {output['item']} — expires {output['expires_on']}, and I'll warn you {output['lead_days']} days before."


def renewal_capabilities() -> list[Capability]:
    return [
        Capability(
            id="renewals.add",
            description="Record that a document or subscription expires on a date, so Sakura warns before it lapses: a passport, visa, licence, insurance, domain or warranty.",
            args={
                "item": ArgSpec("str", "what expires, such as 'passport' or 'bike insurance'", required=True, max_length=MAX_ITEM, pattern=r".*\S.*"),
                "expires_on": ArgSpec("str", "the expiry date as YYYY-MM-DD (or YYYY-MM for a whole month)", required=True, max_length=10),
                "kind": ArgSpec("str", "the sort of thing, such as passport, visa, insurance; else other", max_length=40, pattern=r".*\S.*"),
                "lead_days": ArgSpec("int", "how many days before to warn; a sensible default is used if left out", min_value=0, max_value=3650),
            },
            risk=frozenset({"modify"}),
            permission="write a renewal into the local records",
            idempotency="each approved call adds one renewal",
            rollback="sakura renewals delete ID",
            always_approval=True,
            preview_fn=_add_preview,
            run_fn=_add_run,
            verify_fn=_add_verify,
            answer_fn=_add_answer,
            on_shelf=True,
            model_local_only=True,
            timeout_s=10.0,
            phrases=("expires", "expiry", "renew", "passport expires", "insurance expires", "visa expires", "runs out"),
        ),
        Capability(
            id="renewals.radar",
            description="Show renewals and document expiries inside their lead-time alert window.",
            args={
                "within_days": ArgSpec("int", "show anything expiring within this many days (includes expired)", min_value=0, max_value=3650),
                "kind": ArgSpec("str", "optional kind filter such as passport, insurance or domain", max_length=40, pattern=r".*\S.*"),
            },
            risk=frozenset({"read"}),
            permission="read-only local renewals/document-expiry metadata",
            idempotency="read-only; safe to retry",
            rollback="none needed (read-only)",
            preview_fn=_radar_preview,
            run_fn=_radar_run,
            verify_fn=_radar_verify,
            timeout_s=10.0,
            examples=(
                ("what renewals are due", {}),
                ("what is expiring soon", {}),
                ("what documents are expiring", {}),
                ("renewals radar", {}),
                ("what is expiring in 30 days", {"within_days": 30}),
            ),
            on_shelf=True,
            phrases=("renewals", "expiry", "document expiry", "expiring"),
            answer_fn=_radar_answer,
        )
    ]
