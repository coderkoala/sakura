"""Local draft outbox and pre-send checks.

Drafts are explicit owner data stored in SQLite. Every draft waits in one place until the
owner approves its exact body SHA-256; any edit resets that approval. Nothing here connects
to a mail server: `mark-sent` records the local hand-off after approval.
"""

from __future__ import annotations

import difflib
import hashlib
import json
import re
from datetime import date, datetime, timedelta, timezone
from typing import Any

from .plural import many
from .capabilities import ArgSpec, Capability, CapabilityContext, CapabilityError, off_limits
from .contacts import ContactError, city_today, summary_of
from .db import utc_now
from .verify import VerificationResult

MAX_SUBJECT = 500
MAX_BODY = 100000
MAX_RECIPIENTS = 100
MAX_ATTACHMENTS = 32
MAX_ATTACHMENT_CHARS = 500
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
BAD_CHARS = frozenset(chr(code) for code in (*range(0, 9), 11, 12, *range(14, 32), 127))
STATES = ("draft", "approved", "sent")
DRAFT_FIELDS = frozenset(
    {"to", "cc", "bcc", "subject", "body", "attachments", "in_reply_to", "reply_all"}
)
ATTACHED_RE = re.compile(
    r"\b(attached|attachment|attachments|attaching|enclosed|enclosure|enclosing)\b",
    re.IGNORECASE,
)
LINK_CLAIM_RE = re.compile(
    r"\b(link below|this link|here(?:'s| is) the link|linked below|see (?:the )?link|following link)\b|\blink\s*:",
    re.IGNORECASE,
)
URL_RE = re.compile(r"https?://\S+|www\.\S+", re.IGNORECASE)
PLACEHOLDER_RES = (
    re.compile(r"\[([A-Za-z][A-Za-z0-9 _-]{0,40})\](?!\()"),
    re.compile(r"\{\{([^{}]{1,60})\}\}"),
    re.compile(r"(?<![{])\{([A-Za-z][A-Za-z0-9_]{1,40})\}(?![}])"),
    re.compile(r"\b(TODO|TBD|FIXME)\b"),
)
RELATIVE_DATE_RE = re.compile(
    r"\b(tomorrow|today|tonight|yesterday|next week|next month|this (?:morning|afternoon|evening)|"
    r"(?:next|this|on) (?:monday|tuesday|wednesday|thursday|friday|saturday|sunday))\b",
    re.IGNORECASE,
)


class DraftError(ValueError):
    pass


def _iso(now: datetime | None = None) -> str:
    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None:
        current = current.replace(tzinfo=timezone.utc)
    return current.astimezone(timezone.utc).isoformat(timespec="seconds")


def _clean_text(value: Any, field: str, max_length: int, *, multiline: bool = False, required: bool = False) -> str:
    if value is None:
        value = ""
    if not isinstance(value, str):
        raise DraftError(f"draft {field} must be a string")
    if multiline:
        value = value.replace("\r\n", "\n").replace("\r", "\n")
    elif "\n" in value or "\r" in value or "\t" in value:
        raise DraftError(f"draft {field} must be one line")
    if any(char in BAD_CHARS for char in value):
        raise DraftError(f"draft {field} contains control characters")
    if not multiline:
        value = value.strip()
    if required and not value.strip():
        raise DraftError(f"draft {field} must not be empty")
    if len(value) > max_length:
        raise DraftError(f"draft {field} exceeds {max_length} characters")
    return value


def _clean_recipients(value: Any, field: str) -> list[str]:
    if value is None:
        return []
    if not isinstance(value, (list, tuple)):
        raise DraftError(f"draft {field} must be a list")
    if len(value) > MAX_RECIPIENTS:
        raise DraftError(f"draft {field} allows at most {MAX_RECIPIENTS} addresses")
    found: list[str] = []
    seen: set[str] = set()
    for item in value:
        if not isinstance(item, str):
            raise DraftError(f"draft {field} entries must be strings")
        text = _clean_text(item, field, 254, required=True)
        if not EMAIL_RE.fullmatch(text):
            raise DraftError(f"invalid email address in {field}: {text}")
        key = text.casefold()
        if key not in seen:
            seen.add(key)
            found.append(text)
    return found


def _clean_attachments(value: Any) -> list[str]:
    if value is None:
        return []
    if not isinstance(value, (list, tuple)):
        raise DraftError("draft attachments must be a list")
    if len(value) > MAX_ATTACHMENTS:
        raise DraftError(f"draft attachments allows at most {MAX_ATTACHMENTS} items")
    found: list[str] = []
    seen: set[str] = set()
    for item in value:
        if not isinstance(item, str):
            raise DraftError("draft attachment names must be strings")
        text = _clean_text(item, "attachments", MAX_ATTACHMENT_CHARS, required=True)
        if text not in seen:
            seen.add(text)
            found.append(text)
    return found


def _check_timestamp(value: Any, field: str, default: str | None) -> str | None:
    if value is None:
        if default is None:
            return None
        return default
    if not isinstance(value, str) or not value.strip():
        raise DraftError(f"draft {field} must be an ISO-8601 timestamp")
    text = value.strip()
    candidate = text[:-1] + "+00:00" if text.endswith("Z") else text
    try:
        parsed = datetime.fromisoformat(candidate)
    except ValueError as exc:
        raise DraftError(f"draft {field} is not a valid ISO-8601 timestamp") from exc
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc).isoformat(timespec="seconds")


def body_sha256(body: str) -> str:
    return hashlib.sha256(body.encode("utf-8")).hexdigest()


def normalize_draft_entry(raw: dict[str, Any], *, require_timestamps: bool = False) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise DraftError("invalid draft entry")
    now = utc_now()
    body = _clean_text(raw.get("body"), "body", MAX_BODY, multiline=True, required=True)
    digest = body_sha256(body)
    supplied = raw.get("body_sha256")
    if supplied is not None and str(supplied).lower() != digest:
        raise DraftError("draft body SHA-256 does not match the body")
    state = raw.get("state", "draft")
    if state not in STATES:
        raise DraftError(f"draft state must be one of: {', '.join(STATES)}")
    created_at = _check_timestamp(raw.get("created_at"), "created_at", None if require_timestamps else now)
    updated_at = _check_timestamp(raw.get("updated_at"), "updated_at", None if require_timestamps else now)
    approved_at = _check_timestamp(raw.get("approved_at"), "approved_at", None)
    approved_sha256 = raw.get("approved_sha256")
    if approved_sha256 is not None:
        if not isinstance(approved_sha256, str) or not re.fullmatch(r"[0-9a-fA-F]{64}", approved_sha256):
            raise DraftError("draft approved_sha256 is invalid")
        approved_sha256 = approved_sha256.lower()
    sent_at = _check_timestamp(raw.get("sent_at"), "sent_at", None)
    if state == "draft":
        approved_at = None
        approved_sha256 = None
        sent_at = None
    elif state == "approved":
        if not approved_at or approved_sha256 != digest:
            raise DraftError("an approved draft needs approved_at and approved_sha256 matching its body")
        sent_at = None
    elif state == "sent":
        if not approved_at or approved_sha256 != digest or not sent_at:
            raise DraftError("a sent draft needs approved_at, approved_sha256 and sent_at")
    return {
        "to": _clean_recipients(raw.get("to", []), "to"),
        "cc": _clean_recipients(raw.get("cc", []), "cc"),
        "bcc": _clean_recipients(raw.get("bcc", []), "bcc"),
        "subject": _clean_text(raw.get("subject", ""), "subject", MAX_SUBJECT),
        "body": body,
        "attachments": _clean_attachments(raw.get("attachments", [])),
        "in_reply_to": _clean_text(raw.get("in_reply_to", ""), "in_reply_to", MAX_SUBJECT),
        "reply_all": bool(raw.get("reply_all", False)),
        "state": state,
        "body_sha256": digest,
        "approved_at": approved_at,
        "approved_sha256": approved_sha256,
        "sent_at": sent_at,
        "created_at": created_at,
        "updated_at": updated_at,
    }


def _row_draft(row: Any) -> dict[str, Any]:
    def load(name: str) -> list[str]:
        try:
            value = json.loads(row[name] or "[]")
        except (TypeError, json.JSONDecodeError):
            return []
        return value if isinstance(value, list) else []

    return {
        "id": int(row["id"]),
        "to": load("to_json"),
        "cc": load("cc_json"),
        "bcc": load("bcc_json"),
        "subject": row["subject"],
        "body": row["body"],
        "attachments": load("attachments_json"),
        "in_reply_to": row["in_reply_to"],
        "reply_all": bool(row["reply_all"]),
        "state": row["state"],
        "body_sha256": row["body_sha256"],
        "approved_at": row["approved_at"],
        "approved_sha256": row["approved_sha256"],
        "sent_at": row["sent_at"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def _issue(code: str, severity: str, message: str, **extra: Any) -> dict[str, Any]:
    return {"code": code, "severity": severity, "message": message, **extra}


def _suggest_date(phrase: str, drafted: date) -> str:
    low = phrase.casefold()
    if low == "tomorrow":
        return (drafted + timedelta(days=1)).isoformat()
    if low in ("today", "tonight"):
        return drafted.isoformat()
    if low == "yesterday":
        return (drafted - timedelta(days=1)).isoformat()
    if low == "next week":
        return (drafted + timedelta(days=7)).isoformat()
    return ""


def send_check(
    draft: dict[str, Any],
    *,
    contacts: Any = None,
    today: date | None = None,
) -> dict[str, Any]:
    today = today or city_today()
    blockers: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []
    recipients = [*draft["to"], *draft["cc"], *draft["bcc"]]
    if named := off_limits(f"{draft['subject']}\n{draft['body']}"):
        blockers.append(_issue("off_limits", "blocker", f"it holds words that you never want sent: {named!r} (sakura never)"))
    if not recipients:
        blockers.append(_issue("no_recipient", "blocker", "there is no recipient in to, cc or bcc"))
    body = draft.get("body", "")
    subject = draft.get("subject", "")
    text_for_claims = subject + "\n" + body

    if ATTACHED_RE.search(text_for_claims) and not draft.get("attachments"):
        blockers.append(
            _issue(
                "mentions_attachment_without_one",
                "blocker",
                "you wrote about an attachment but none is attached",
            )
        )
    if LINK_CLAIM_RE.search(text_for_claims) and not URL_RE.search(text_for_claims):
        blockers.append(
            _issue("mentions_link_without_url", "blocker", "you mentioned a link but there is no URL in the draft")
        )
    placeholders: list[str] = []
    for pattern in PLACEHOLDER_RES:
        for match in pattern.finditer(body):
            found = match.group(0).strip()
            if found not in placeholders:
                placeholders.append(found)
    if placeholders:
        blockers.append(
            _issue(
                "unresolved_placeholder",
                "blocker",
                "unresolved placeholder(s): " + ", ".join(placeholders[:10]),
                matches=placeholders,
            )
        )
    relative = []
    for match in RELATIVE_DATE_RE.finditer(body):
        phrase = match.group(1)
        if phrase.casefold() not in [item.casefold() for item in relative]:
            relative.append(phrase)
    if relative:
        drafted = datetime.fromisoformat(draft["created_at"]).astimezone().date()
        pieces = []
        for phrase in relative:
            suggested = _suggest_date(phrase, drafted)
            pieces.append(f"'{phrase}'" + (f" (then {suggested})" if suggested else ""))
        warnings.append(
            _issue(
                "relative_date",
                "warning",
                "relative date wording can slip while a draft waits: "
                + ", ".join(pieces)
                + f"; it was drafted {drafted.isoformat()} and today is {today.isoformat()}",
                matches=relative,
            )
        )
    if not subject.strip():
        warnings.append(_issue("no_subject", "warning", "the subject is empty"))
    if (draft.get("cc") or draft.get("bcc")) and not draft.get("reply_all"):
        warnings.append(
            _issue(
                "reply_all_unconfirmed",
                "warning",
                "this draft copies cc/bcc recipients but is not marked reply-all; confirm with --reply-all or remove them",
            )
        )
    seen: dict[str, str] = {}
    for field, emails in (("to", draft["to"]), ("cc", draft["cc"]), ("bcc", draft["bcc"])):
        for email in emails:
            key = email.casefold()
            if key in seen:
                warnings.append(
                    _issue(
                        "duplicate_recipient",
                        "warning",
                        f"{email} appears more than once (in {seen[key]} and {field})",
                    )
                )
            else:
                seen[key] = field
    cards: list[dict[str, Any]] = []
    if contacts is not None and contacts.count() > 0:
        known: dict[str, dict[str, Any]] = {}
        for contact in contacts.list(limit=100000):
            for email in contact["emails"]:
                known[email.casefold()] = contact
        seen_cards: set[int] = set()
        for email in recipients:
            contact = known.get(email.casefold())
            if contact is not None:
                if contact["id"] not in seen_cards:
                    seen_cards.add(contact["id"])
                    cards.append({**summary_of(contact, today), "matched_email": email})
                continue
            warnings.append(
                _issue(
                    "recipient_not_in_contacts",
                    "warning",
                    f"{email} is not in your contacts; check that it is the right person",
                    email=email,
                )
            )
            near = difflib.get_close_matches(email, list(known), n=1, cutoff=0.8)
            if near:
                warnings.append(
                    _issue(
                        "possible_recipient_typo",
                        "warning",
                        f"{email} looks close to {near[0]} in your contacts; did you mean {near[0]}?",
                        email=email,
                        suggestion=near[0],
                    )
                )
    return {
        "draft_id": draft["id"],
        "body_sha256": draft["body_sha256"],
        "as_of": today.isoformat(),
        "passed": not blockers and not warnings,
        "blockers": blockers,
        "warnings": warnings,
        "recipient_cards": cards,
    }


def _stamp(value: str | datetime | None) -> str | None:
    if value is None:
        return None
    return _iso(value) if isinstance(value, datetime) else value


class DraftStore:
    def __init__(self, db: Any):
        self.db = db

    def _insert(self, entry: dict[str, Any]) -> int:
        columns = (
            "to_json", "cc_json", "bcc_json", "subject", "body", "attachments_json",
            "in_reply_to", "reply_all", "state", "body_sha256", "approved_at",
            "approved_sha256", "sent_at", "created_at", "updated_at",
        )
        values = (
            json.dumps(entry["to"], ensure_ascii=False),
            json.dumps(entry["cc"], ensure_ascii=False),
            json.dumps(entry["bcc"], ensure_ascii=False),
            entry["subject"],
            entry["body"],
            json.dumps(entry["attachments"], ensure_ascii=False),
            entry["in_reply_to"],
            1 if entry["reply_all"] else 0,
            entry["state"],
            entry["body_sha256"],
            entry["approved_at"],
            entry["approved_sha256"],
            entry["sent_at"],
            entry["created_at"],
            entry["updated_at"],
        )
        cur = self.db.conn.execute(
            f"INSERT INTO drafts({', '.join(columns)}) VALUES({', '.join('?' for _ in columns)})",
            values,
        )
        return int(cur.lastrowid)

    def insert_normalized(self, entry: dict[str, Any], *, commit: bool = True) -> dict[str, Any]:
        draft_id = self._insert(entry)
        if commit:
            self.db.conn.commit()
            return self.get(draft_id)
        return {**entry, "id": draft_id}

    def add(
        self,
        *,
        body: str,
        to: list[str] | None = None,
        cc: list[str] | None = None,
        bcc: list[str] | None = None,
        subject: str = "",
        attachments: list[str] | None = None,
        in_reply_to: str = "",
        reply_all: bool = False,
        now: str | datetime | None = None,
    ) -> dict[str, Any]:
        stamp = _stamp(now) or utc_now()
        entry = normalize_draft_entry(
            {
                "to": to or [],
                "cc": cc or [],
                "bcc": bcc or [],
                "subject": subject,
                "body": body,
                "attachments": attachments or [],
                "in_reply_to": in_reply_to,
                "reply_all": reply_all,
                "state": "draft",
                "created_at": stamp,
                "updated_at": stamp,
            }
        )
        draft_id = self._insert(entry)
        self.db.conn.commit()
        return self.get(draft_id)

    def get(self, draft_id: int) -> dict[str, Any]:
        row = self.db.conn.execute("SELECT * FROM drafts WHERE id = ?", (int(draft_id),)).fetchone()
        if row is None:
            raise DraftError(f"no draft with id {draft_id}")
        return _row_draft(row)

    def list(self, *, state: str | None = None, limit: int = 1000) -> list[dict[str, Any]]:
        limit = max(1, min(int(limit), 5000))
        if state in (None, "all"):
            rows = self.db.conn.execute(
                "SELECT * FROM drafts ORDER BY id LIMIT ?", (limit,)
            ).fetchall()
        elif state == "waiting":
            rows = self.db.conn.execute(
                "SELECT * FROM drafts WHERE state IN ('draft','approved') ORDER BY id LIMIT ?",
                (limit,),
            ).fetchall()
        elif state in STATES:
            rows = self.db.conn.execute(
                "SELECT * FROM drafts WHERE state = ? ORDER BY id LIMIT ?",
                (state, limit),
            ).fetchall()
        else:
            raise DraftError("draft state must be draft, approved, sent, waiting or all")
        return [_row_draft(row) for row in rows]

    def count(self, state: str | None = None) -> int:
        if state is None:
            return int(self.db.conn.execute("SELECT COUNT(*) FROM drafts").fetchone()[0])
        if state not in STATES:
            raise DraftError(f"unknown draft state: {state}")
        return int(
            self.db.conn.execute("SELECT COUNT(*) FROM drafts WHERE state = ?", (state,)).fetchone()[0]
        )

    def edit(self, draft_id: int, **changes: Any) -> dict[str, Any]:
        unknown = set(changes) - DRAFT_FIELDS
        if unknown:
            raise DraftError(f"unknown draft field(s): {', '.join(sorted(unknown))}")
        if not changes:
            raise DraftError("no changes given")
        existing = self.get(draft_id)
        if existing["state"] == "sent":
            raise DraftError(f"draft #{draft_id} was marked sent and cannot be edited")
        merged = {key: existing[key] for key in DRAFT_FIELDS}
        merged.update(changes)
        entry = normalize_draft_entry(
            {
                **merged,
                "state": "draft",
                "created_at": existing["created_at"],
                "updated_at": utc_now(),
            }
        )
        columns = (
            "to_json", "cc_json", "bcc_json", "subject", "body", "attachments_json",
            "in_reply_to", "reply_all", "state", "body_sha256", "approved_at",
            "approved_sha256", "sent_at", "updated_at",
        )
        self.db.conn.execute(
            f"UPDATE drafts SET {', '.join(f'{col} = ?' for col in columns)} WHERE id = ?",
            (
                json.dumps(entry["to"], ensure_ascii=False),
                json.dumps(entry["cc"], ensure_ascii=False),
                json.dumps(entry["bcc"], ensure_ascii=False),
                entry["subject"],
                entry["body"],
                json.dumps(entry["attachments"], ensure_ascii=False),
                entry["in_reply_to"],
                1 if entry["reply_all"] else 0,
                entry["state"],
                entry["body_sha256"],
                entry["approved_at"],
                entry["approved_sha256"],
                entry["sent_at"],
                entry["updated_at"],
                int(draft_id),
            ),
        )
        self.db.conn.commit()
        return self.get(draft_id)

    def delete(self, draft_id: int, *, vacuum: bool = True) -> bool:
        cur = self.db.conn.execute("DELETE FROM drafts WHERE id = ?", (int(draft_id),))
        self.db.conn.commit()
        removed = cur.rowcount == 1
        if removed and vacuum:
            self.db.secure_vacuum()
        return removed

    def check(self, draft_id: int, *, contacts: Any = None, today: date | None = None) -> dict[str, Any]:
        return send_check(self.get(draft_id), contacts=contacts, today=today)

    def approve(
        self,
        draft_id: int,
        sha256: str,
        *,
        acknowledge_warnings: bool = False,
        contacts: Any = None,
        today: date | None = None,
        now: str | datetime | None = None,
    ) -> dict[str, Any]:
        draft = self.get(draft_id)
        if draft["state"] == "sent":
            raise DraftError(f"draft #{draft_id} was already marked sent")
        if not isinstance(sha256, str) or not re.fullmatch(r"[0-9a-fA-F]{64}", sha256.strip()):
            raise DraftError("body SHA-256 must be 64 hexadecimal characters")
        supplied = sha256.strip().lower()
        if supplied != draft["body_sha256"]:
            raise DraftError(
                f"body SHA-256 does not match draft #{draft_id}: current body is {draft['body_sha256']}"
            )
        report = send_check(draft, contacts=contacts, today=today)
        if report["blockers"]:
            raise DraftError(
                "send-check blockers: " + "; ".join(item["message"] for item in report["blockers"])
            )
        if report["warnings"] and not acknowledge_warnings:
            raise DraftError(
                "send-check warnings: "
                + "; ".join(item["message"] for item in report["warnings"])
                + ". Fix them or pass --acknowledge-warnings"
            )
        if draft["state"] == "approved" and draft["approved_sha256"] == draft["body_sha256"]:
            return draft
        stamp = _stamp(now) or utc_now()
        self.db.conn.execute(
            "UPDATE drafts SET state = 'approved', approved_at = ?, approved_sha256 = ?, updated_at = ? WHERE id = ?",
            (stamp, draft["body_sha256"], stamp, int(draft_id)),
        )
        self.db.conn.commit()
        return self.get(draft_id)

    def mark_sent(
        self,
        draft_id: int,
        sha256: str,
        *,
        now: str | datetime | None = None,
    ) -> dict[str, Any]:
        draft = self.get(draft_id)
        if draft["state"] == "draft":
            raise DraftError(f"draft #{draft_id} is not approved yet")
        if draft["state"] == "sent":
            raise DraftError(f"draft #{draft_id} was already marked sent")
        if not isinstance(sha256, str) or not re.fullmatch(r"[0-9a-fA-F]{64}", sha256.strip()):
            raise DraftError("body SHA-256 must be 64 hexadecimal characters")
        supplied = sha256.strip().lower()
        if supplied != draft["body_sha256"] or draft["approved_sha256"] != draft["body_sha256"]:
            raise DraftError(f"body SHA-256 does not match the approved draft #{draft_id}")
        stamp = _stamp(now) or utc_now()
        self.db.conn.execute(
            "UPDATE drafts SET state = 'sent', sent_at = ?, updated_at = ? WHERE id = ?",
            (stamp, stamp, int(draft_id)),
        )
        self.db.conn.commit()
        return self.get(draft_id)

    def export_data(self) -> list[dict[str, Any]]:
        return [self.get(item["id"]) for item in self.list(state="all", limit=5000)]


def summary_line(draft: dict[str, Any]) -> str:
    to = ", ".join(draft.get("to") or []) or "(no recipient)"
    subject = draft.get("subject") or "(no subject)"
    extra = []
    if draft.get("cc"):
        extra.append(f"cc={len(draft['cc'])}")
    if draft.get("bcc"):
        extra.append(f"bcc={len(draft['bcc'])}")
    if draft.get("attachments"):
        extra.append(f"attachments={len(draft['attachments'])}")
    more = f" ({', '.join(extra)})" if extra else ""
    return (
        f"#{draft['id']} [{draft['state']}] to={to}{more} "
        f"subject={subject!r} sha={str(draft.get('body_sha256', ''))[:12]}"
    )


def queue_summary(draft: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": draft["id"],
        "state": draft["state"],
        "to": list(draft["to"]),
        "cc": list(draft["cc"]),
        "bcc": list(draft["bcc"]),
        "subject": draft["subject"],
        "attachments": list(draft["attachments"]),
        "in_reply_to": draft["in_reply_to"],
        "reply_all": draft["reply_all"],
        "body_sha256": draft["body_sha256"],
        "created_at": draft["created_at"],
        "updated_at": draft["updated_at"],
    }


def _draft_store(ctx: CapabilityContext) -> DraftStore:
    store = getattr(ctx, "drafts", None)
    if store is None:
        raise CapabilityError("draft store is not available in this context")
    return store


def _queue_preview(args: dict[str, Any], ctx: CapabilityContext) -> dict[str, Any]:
    return {"mutates": False, "effect": "list drafts waiting in the local outbox"}


def _queue_run(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
    today = city_today()
    drafts = _draft_store(ctx).list(state="waiting", limit=50)
    return {"as_of": today.isoformat(), "count": len(drafts), "drafts": [queue_summary(item) for item in drafts]}


def _queue_verify(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> VerificationResult:
    try:
        date.fromisoformat(output["as_of"])
    except (KeyError, TypeError, ValueError):
        return VerificationResult(False, "draft queue missing its date", {})
    drafts = output.get("drafts")
    if not isinstance(drafts, list) or output.get("count") != len(drafts):
        return VerificationResult(False, "draft queue result invalid", {})
    fresh = [queue_summary(item) for item in _draft_store(ctx).list(state="waiting", limit=50)]
    if fresh != drafts:
        return VerificationResult(False, "drafts changed during the queue check", {})
    return VerificationResult(True, f"{many(len(drafts), 'draft')} waiting in the outbox", {"count": len(drafts)})


def _queue_answer(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> list[str]:
    drafts = output.get("drafts") or []
    if not drafts:
        return ["No drafts are waiting in the outbox."]
    lines = ["Drafts waiting in the outbox:"]
    for draft in drafts:
        lines.append(summary_line(draft))
    return lines


def _check_preview(args: dict[str, Any], ctx: CapabilityContext) -> dict[str, Any]:
    return {"mutates": False, "draft_id": args["id"], "effect": "run pre-send checks on one local draft"}


def _check_run(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
    today = city_today()
    try:
        draft = _draft_store(ctx).get(args["id"])
        report = _draft_store(ctx).check(args["id"], contacts=ctx.contacts, today=today)
    except DraftError as exc:
        raise CapabilityError(str(exc)) from exc
    return _with_spelling(ctx, draft, report)


def _with_spelling(ctx: CapabilityContext, draft: dict[str, Any], report: dict[str, Any]) -> dict[str, Any]:
    """The report, and what the owner's glossary writes in another way."""
    from .upkeep import spellings

    found = spellings(ctx.records, f"{draft['subject']}\n{draft['body']}") if ctx.records is not None else []
    more = [_issue("spelling", "warning", f"you write {right!r}, not {wrong!r}") for wrong, right in found]
    return {**report, "warnings": [*report["warnings"], *more], "passed": report["passed"] and not more, "state": draft["state"], "subject": draft["subject"]}


def _check_capability_verify(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> VerificationResult:
    try:
        today = date.fromisoformat(output["as_of"])
        draft = _draft_store(ctx).get(args["id"])
        fresh = _draft_store(ctx).check(args["id"], contacts=ctx.contacts, today=today)
    except (KeyError, TypeError, ValueError, DraftError) as exc:
        return VerificationResult(False, str(exc), {})
    expected = _with_spelling(ctx, draft, fresh)
    if expected != output:
        return VerificationResult(False, "draft changed during the send-check", {})
    if fresh["blockers"]:
        return VerificationResult(True, f"send-check found {many(len(fresh['blockers']), 'blocker')}", {"draft_id": args["id"]})
    return VerificationResult(True, f"send-check passed for draft #{args['id']}", {"draft_id": args["id"]})


def _check_answer(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> list[str]:
    if output.get("passed"):
        return [f"Draft #{args['id']} passed send-check (body SHA-256 {output['body_sha256']})."]
    lines = [f"Draft #{args['id']} needs attention before sending:"]
    for item in [*output.get("blockers", []), *output.get("warnings", [])]:
        lines.append(f"{item['severity']} [{item['code']}]: {item['message']}")
    return lines


def draft_capabilities() -> list[Capability]:
    return [
        Capability(
            id="drafts.queue",
            description="List drafts waiting in the local outbox for review and approval.",
            args={},
            risk=frozenset({"read"}),
            permission="read-only local draft queue",
            idempotency="read-only; safe to retry",
            rollback="none needed (read-only)",
            preview_fn=_queue_preview,
            run_fn=_queue_run,
            verify_fn=_queue_verify,
            timeout_s=10.0,
            examples=(
                ("what drafts are waiting", {}),
                ("show my draft outbox", {}),
                ("what is in my outbox", {}),
                ("list drafts", {}),
            ),
            on_shelf=True,
            answer_fn=_queue_answer,
        ),
        Capability(
            id="drafts.check",
            description="Run the pre-send guard on one local draft: attachments, links, placeholders, recipients and dates.",
            args={"id": ArgSpec("int", "draft id", required=True, min_value=1)},
            risk=frozenset({"read"}),
            permission="read-only local draft check",
            idempotency="read-only; safe to retry",
            rollback="none needed (read-only)",
            preview_fn=_check_preview,
            run_fn=_check_run,
            verify_fn=_check_capability_verify,
            timeout_s=10.0,
            examples=(
                ("check draft 1", {"id": 1}),
                ("send-check draft 1", {"id": 1}),
                ("is draft 1 ready to send", {"id": 1}),
            ),
            on_shelf=True,
            answer_fn=_check_answer,
        ),
    ]

