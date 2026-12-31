"""Local mail index and triage queue from explicit local inputs.

No mail account, network or server access. Messages come from explicit `.eml` files,
directories of `.eml` files, or manual `mail add`. Attachments are not stored; only text
bodies and envelope/header metadata are indexed. Triage classifies unread messages locally
into needs-you / waiting / fyi / junk with a one-line reason.
"""

from __future__ import annotations

import email
import hashlib
import html
import json
import re
import sqlite3
from email import policy as email_policy
from email.parser import BytesParser
from email.utils import getaddresses, parseaddr, parsedate_to_datetime
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

from .plural import many
from .capabilities import ArgSpec, Capability, CapabilityContext, CapabilityError
from .contacts import city_today
from .db import utc_now
from .verify import VerificationResult

MAX_SUBJECT = 1000
MAX_BODY = 200000
MAX_NAME = 200
MAX_ID = 500
MAX_RECIPIENTS = 100
MAX_SOURCE = 300
MAILBOXES = ("inbox", "sent", "archive", "spam")
CATEGORIES = ("needs-you", "waiting", "fyi", "junk")
BAD_CHARS = frozenset(chr(code) for code in (*range(0, 9), 11, 12, *range(14, 32), 127))
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
ACTION_WORDS = (
    "please", "could you", "can you", "would you", "need you", "need your", "action required",
    "review", "approve", "approval", "confirm", "reply", "respond", "send", "share",
    "sign", "complete", "submit", "deadline", "due", "urgent", "asap", "let me know",
    "thoughts", "feedback", "waiting on you", "your input", "decision needed",
)
FOLLOW_UP_WORDS = (
    "get back to you", "will get back", "let you know", "looking into", "checking with",
    "will follow up", "will update you", "circle back", "will revert",
)
JUNK_SENDER_PARTS = {
    "noreply", "no-reply", "donotreply", "do-not-reply", "newsletter", "news", "newsletters",
    "notifications", "notification", "marketing", "promotions", "mailer-daemon", "bounces",
    "billing", "alerts", "updates",
}
FYI_WORDS = ("receipt", "invoice", "confirmation", "statement", "order", "notification", "report")
JUNK_WORDS = ("unsubscribe", "view in browser", "manage preferences", "newsletter", "promotional", "sale", "discount", "webinar", "limited time offer")
TAG_RE = re.compile(r"<[^>]+>")


class MailError(ValueError):
    pass


def _line(value: Any, field: str, max_length: int, *, required: bool = False) -> str:
    if value is None:
        value = ""
    if not isinstance(value, str):
        raise MailError(f"mail {field} must be a string")
    if any(char in BAD_CHARS for char in value) or "\n" in value or "\r" in value or "\t" in value:
        raise MailError(f"mail {field} must be one line without control characters")
    text = value.strip()
    if required and not text:
        raise MailError(f"mail {field} must not be empty")
    if len(text) > max_length:
        raise MailError(f"mail {field} exceeds {max_length} characters")
    return text


def _body_text(value: Any) -> str:
    if value is None:
        value = ""
    if not isinstance(value, str):
        raise MailError("mail body must be a string")
    text = value.replace("\r\n", "\n").replace("\r", "\n")
    if any(char in BAD_CHARS for char in text):
        raise MailError("mail body contains control characters")
    if len(text) > MAX_BODY:
        raise MailError(f"mail body exceeds {MAX_BODY} characters")
    return text.strip()


def _clean_email(value: Any, field: str, *, required: bool = False) -> str:
    if value is None:
        value = ""
    if not isinstance(value, str):
        raise MailError(f"mail {field} must be an email address")
    text = _line(value, field, 254)
    if not text:
        if required:
            raise MailError(f"mail {field} is required")
        return ""
    if not EMAIL_RE.fullmatch(text):
        raise MailError(f"invalid email address in {field}: {text}")
    return text


def _emails(value: Any, field: str) -> list[str]:
    if value is None:
        return []
    if not isinstance(value, (list, tuple)):
        raise MailError(f"mail {field} must be a list of email addresses")
    if len(value) > MAX_RECIPIENTS:
        raise MailError(f"mail {field} allows at most {MAX_RECIPIENTS} addresses")
    found: list[str] = []
    seen: set[str] = set()
    for item in value:
        text = _clean_email(item, field, required=True)
        key = text.casefold()
        if key not in seen:
            seen.add(key)
            found.append(text)
    return found


def _normalize_id(value: Any, fallback: str) -> str:
    if value is None:
        value = ""
    if not isinstance(value, str):
        value = str(value)
    text = value.strip()
    if text.startswith("<") and text.endswith(">"):
        text = text[1:-1]
    text = text.strip()
    if not text:
        text = fallback
    if any(char in BAD_CHARS for char in text) or any(char.isspace() for char in text):
        raise MailError("mail message id must not contain whitespace or control characters")
    return text[:MAX_ID]


def _received(value: Any, *, default: str | None = None) -> str:
    if value is None or value == "":
        if default is not None:
            return default
        return utc_now()
    if not isinstance(value, str) or not value.strip():
        raise MailError("mail received_at must be an ISO date-time")
    text = value.strip()
    if len(text) == 10 and re.fullmatch(r"\d{4}-\d{2}-\d{2}", text):
        text += "T00:00:00+00:00"
    candidate = text[:-1] + "+00:00" if text.endswith(("Z", "z")) else text
    try:
        parsed = datetime.fromisoformat(candidate)
    except ValueError as exc:
        raise MailError("mail received_at must be an ISO date-time") from exc
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc).isoformat(timespec="seconds")


def _timestamp(value: Any, field: str, default: str | None) -> str:
    if value is None:
        if default is None:
            raise MailError(f"mail {field} is missing")
        return default
    return _received(value)


def _search_text(entry: dict[str, Any]) -> str:
    parts = [
        entry["subject"], entry["from_name"], entry["from_email"],
        *entry["to"], *entry["cc"], entry["body"],
    ]
    return "\n".join(part for part in parts if part)


def normalize_mail_entry(raw: dict[str, Any], *, require_timestamps: bool = False) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise MailError("invalid mail entry")
    now = utc_now()
    from_name = _line(raw.get("from_name", ""), "from_name", MAX_NAME)
    from_email = _clean_email(raw.get("from_email", ""), "from_email")
    to = _emails(raw.get("to", []), "to")
    cc = _emails(raw.get("cc", []), "cc")
    subject = _line(raw.get("subject", ""), "subject", MAX_SUBJECT)
    body = _body_text(raw.get("body", ""))
    mailbox = raw.get("mailbox", "inbox")
    if mailbox not in MAILBOXES:
        raise MailError(f"mail mailbox must be one of: {', '.join(MAILBOXES)}")
    manual = raw.get("manual_category")
    if manual is not None and manual not in CATEGORIES:
        raise MailError(f"manual category must be one of: {', '.join(CATEGORIES)} or null")
    received_at = _received(raw.get("received_at"), default=None if require_timestamps else now)
    in_reply_to_raw = raw.get("in_reply_to", "")
    in_reply_to = _normalize_id(in_reply_to_raw, "") if in_reply_to_raw else ""
    seed = f"{from_email}|{','.join(to)}|{subject}|{received_at}|{body[:200]}"
    generated = "local-" + hashlib.sha256(seed.encode("utf-8")).hexdigest()[:16] + "@sakura.local"
    message_id = _normalize_id(raw.get("message_id"), generated)
    thread_source = raw.get("thread_id") or (in_reply_to or message_id)
    thread_id = _normalize_id(thread_source, message_id)
    unread = raw.get("unread")
    if unread is None:
        unread = mailbox != "sent"
    if not isinstance(unread, bool):
        raise MailError("mail unread must be a boolean")
    return {
        "message_id": message_id,
        "thread_id": thread_id,
        "mailbox": mailbox,
        "from_name": from_name,
        "from_email": from_email,
        "to": to,
        "cc": cc,
        "subject": subject,
        "body": body,
        "received_at": received_at,
        "in_reply_to": in_reply_to,
        "unread": bool(unread),
        "manual_category": manual,
        "source": _line(raw.get("source", ""), "source", MAX_SOURCE),
        "created_at": _timestamp(raw.get("created_at"), "created_at", None if require_timestamps else now),
        "updated_at": _timestamp(raw.get("updated_at"), "updated_at", None if require_timestamps else now),
    }


def _row_mail(row: Any) -> dict[str, Any]:
    def load(name: str) -> list[str]:
        try:
            value = json.loads(row[name] or "[]")
        except (TypeError, json.JSONDecodeError):
            return []
        return value if isinstance(value, list) else []

    return {
        "id": int(row["id"]),
        "message_id": row["message_id"],
        "thread_id": row["thread_id"],
        "mailbox": row["mailbox"],
        "from_name": row["from_name"],
        "from_email": row["from_email"],
        "to": load("to_json"),
        "cc": load("cc_json"),
        "subject": row["subject"],
        "body": row["body"],
        "received_at": row["received_at"],
        "in_reply_to": row["in_reply_to"],
        "unread": bool(row["unread"]),
        "manual_category": row["manual_category"],
        "source": row["source"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def _words_in(text: str, needles: tuple[str, ...]) -> str | None:
    low = text.lower()
    for needle in needles:
        if re.search(r"(?<![a-z])" + re.escape(needle) + r"(?![a-z])", low):
            return needle
    return None


def classify_message(message: dict[str, Any], *, me: set[str] | None = None) -> tuple[str, str]:
    me = {item.casefold() for item in (me or set())}
    if message.get("manual_category"):
        return message["manual_category"], "manual label"
    if message.get("mailbox") == "spam":
        return "junk", "in spam folder"
    sender = (message.get("from_email") or "").casefold()
    local = sender.split("@", 1)[0]
    if local in JUNK_SENDER_PARTS or local.startswith(("no-reply", "noreply", "do-not-reply")):
        return "junk", f"automated/no-reply sender ({sender})"
    text = f"{message.get('subject', '')}\n{message.get('body', '')}"
    junk = _words_in(text, JUNK_WORDS)
    if junk:
        return "junk", f"newsletter/promotional wording ({junk})"
    outgoing = message.get("mailbox") == "sent" or (sender and sender in me)
    action = _words_in(text, ACTION_WORDS)
    follow_up = _words_in(text, FOLLOW_UP_WORDS)
    if follow_up:
        return "waiting", f"sender says they will follow up ({follow_up})"
    if outgoing:
        if action or "?" in text:
            return "waiting", "you sent a request and await a reply"
        return "fyi", "outgoing message with no question/request"
    if action or "?" in text:
        if "?" in text and not action:
            return "needs-you", "asks a question"
        return "needs-you", f"asks you to act ({action or 'question'})"
    receipt = _words_in(text, FYI_WORDS)
    if receipt:
        return "fyi", f"informational receipt/notification ({receipt})"
    return "fyi", "informational message, no action asked"


def mail_summary(message: dict[str, Any], today: date, *, me: set[str] | None = None) -> dict[str, Any]:
    category, reason = classify_message(message, me=me)
    received = datetime.fromisoformat(message["received_at"])
    age_days = (today - received.astimezone().date()).days
    excerpt = " ".join((message.get("body") or "").split())[:160]
    sender = message.get("from_name") or message.get("from_email") or "(unknown sender)"
    return {
        "id": message["id"],
        "message_id": message["message_id"],
        "thread_id": message["thread_id"],
        "mailbox": message["mailbox"],
        "from_name": message.get("from_name", ""),
        "from_email": message.get("from_email", ""),
        "from": sender,
        "to": list(message.get("to") or []),
        "cc": list(message.get("cc") or []),
        "subject": message.get("subject", ""),
        "excerpt": excerpt,
        "received_at": message["received_at"],
        "age_days": age_days,
        "unread": bool(message.get("unread")),
        "category": category,
        "reason": reason,
        "manual_category": message.get("manual_category"),
    }


def clean_html(raw_html: str) -> str:
    text = re.sub(r"(?is)<(script|style).*?</\1>", " ", raw_html)
    text = re.sub(r"(?i)<br\s*/?>", "\n", text)
    text = re.sub(r"(?i)</p>", "\n", text)
    text = TAG_RE.sub(" ", text)
    text = html.unescape(text)
    return re.sub(r"[ \t]+", " ", text).strip()


def _decode_part(part: Any) -> str:
    payload = part.get_payload(decode=True)
    if payload is None:
        payload = str(part.get_payload() or "").encode("utf-8", "replace")
    charset = part.get_content_charset() or "utf-8"
    try:
        return payload.decode(charset, "replace")
    except LookupError:
        return payload.decode("utf-8", "replace")


def parse_eml(raw: bytes, *, mailbox: str = "inbox", source: str = "", now: str | None = None) -> dict[str, Any]:
    try:
        msg = BytesParser(policy=email_policy.default).parsebytes(raw)
    except Exception as exc:
        raise MailError(f"could not parse email: {exc}") from exc
    known_headers = {
        "From", "To", "Cc", "Subject", "Date", "Message-ID", "MIME-Version",
        "Content-Type", "Received", "In-Reply-To", "References",
    }
    if not any(key in known_headers for key in msg.keys()):
        raise MailError("file does not look like an email message (no email headers)")
    from_name, from_email = parseaddr(str(msg.get("From", "")))
    to = [address for _name, address in getaddresses([str(msg.get("To", ""))]) if address]
    cc = [address for _name, address in getaddresses([str(msg.get("Cc", ""))]) if address]
    subject = str(msg.get("Subject", "") or "").strip()
    body = ""
    if msg.is_multipart():
        plain: list[str] = []
        html_parts: list[str] = []
        for part in msg.walk():
            if part.is_multipart():
                continue
            if part.get_content_disposition() == "attachment":
                continue
            ctype = part.get_content_type()
            if ctype == "text/plain":
                plain.append(_decode_part(part))
            elif ctype == "text/html":
                html_parts.append(_decode_part(part))
        body = "\n".join(plain) if plain else clean_html("\n".join(html_parts))
    else:
        text = _decode_part(msg)
        body = clean_html(text) if msg.get_content_type() == "text/html" else text
    date_header = msg.get("Date")
    received = now or utc_now()
    if date_header:
        try:
            parsed = parsedate_to_datetime(str(date_header))
            if parsed is not None:
                if parsed.tzinfo is None:
                    parsed = parsed.replace(tzinfo=timezone.utc)
                received = parsed.astimezone(timezone.utc).isoformat(timespec="seconds")
        except (TypeError, ValueError):
            pass
    refs = re.findall(r"<[^>]+>|[^\s]+", str(msg.get("References", "") or ""))
    root = refs[0] if refs else str(msg.get("In-Reply-To", "") or "")
    message_id = str(msg.get("Message-ID", "") or "").strip()
    return normalize_mail_entry(
        {
            "message_id": message_id,
            "thread_id": root or message_id,
            "in_reply_to": str(msg.get("In-Reply-To", "") or ""),
            "mailbox": mailbox,
            "from_name": from_name,
            "from_email": from_email,
            "to": to,
            "cc": cc,
            "subject": subject,
            "body": body,
            "received_at": received,
            "source": source,
        }
    )


class MailStore:
    def __init__(self, db: Any):
        self.db = db

    def _insert(self, entry: dict[str, Any], *, commit: bool = True) -> dict[str, Any]:
        columns = (
            "message_id", "thread_id", "mailbox", "from_name", "from_email",
            "to_json", "cc_json", "subject", "body", "search_text", "received_at",
            "in_reply_to", "unread", "manual_category", "source", "created_at", "updated_at",
        )
        values = (
            entry["message_id"], entry["thread_id"], entry["mailbox"], entry["from_name"],
            entry["from_email"], json.dumps(entry["to"], ensure_ascii=False),
            json.dumps(entry["cc"], ensure_ascii=False), entry["subject"], entry["body"],
            _search_text(entry), entry["received_at"], entry["in_reply_to"],
            1 if entry["unread"] else 0, entry["manual_category"], entry["source"],
            entry["created_at"], entry["updated_at"],
        )
        cur = self.db.conn.execute(
            f"INSERT INTO mail_messages({', '.join(columns)}) VALUES({', '.join('?' for _ in columns)})",
            values,
        )
        if commit:
            self.db.conn.commit()
            return self.get(int(cur.lastrowid))
        return {**entry, "id": int(cur.lastrowid)}

    def insert_normalized(self, entry: dict[str, Any], *, commit: bool = True) -> dict[str, Any]:
        return self._insert(entry, commit=commit)

    def find_by_message_id(self, message_id: str) -> dict[str, Any] | None:
        row = self.db.conn.execute(
            "SELECT * FROM mail_messages WHERE message_id = ?", (message_id,)
        ).fetchone()
        return _row_mail(row) if row is not None else None

    def add(
        self,
        *,
        from_email: str,
        to: list[str] | None = None,
        cc: list[str] | None = None,
        subject: str = "",
        body: str = "",
        from_name: str = "",
        received_at: str | None = None,
        message_id: str | None = None,
        in_reply_to: str = "",
        thread_id: str | None = None,
        mailbox: str = "inbox",
        unread: bool | None = None,
        manual_category: str | None = None,
        source: str = "manual",
        now: str | datetime | None = None,
    ) -> dict[str, Any]:
        stamp = now.isoformat(timespec="seconds") if isinstance(now, datetime) else now or utc_now()
        entry = normalize_mail_entry(
            {
                "message_id": message_id,
                "thread_id": thread_id or "",
                "in_reply_to": in_reply_to,
                "mailbox": mailbox,
                "from_name": from_name,
                "from_email": from_email,
                "to": to or [],
                "cc": cc or [],
                "subject": subject,
                "body": body,
                "received_at": received_at or stamp,
                "unread": unread,
                "manual_category": manual_category,
                "source": source,
                "created_at": stamp,
                "updated_at": stamp,
            }
        )
        if self.find_by_message_id(entry["message_id"]) is not None:
            raise MailError(f"message id already indexed: {entry['message_id']}")
        return self._insert(entry)

    def import_eml(
        self,
        path: Path,
        *,
        mailbox: str = "inbox",
        unread: bool | None = None,
        now: str | datetime | None = None,
    ) -> dict[str, Any]:
        if mailbox not in MAILBOXES:
            raise MailError(f"mail mailbox must be one of: {', '.join(MAILBOXES)}")
        if path.is_dir():
            files = sorted(item for item in path.rglob("*.eml") if item.is_file())
        elif path.is_file():
            files = [path]
        else:
            raise MailError(f"there is no mail file or folder: {path}")
        stamp = now.isoformat(timespec="seconds") if isinstance(now, datetime) else now or utc_now()
        imported: list[int] = []
        skipped = 0
        for file in files:
            try:
                raw = file.read_bytes()
                entry = parse_eml(raw, mailbox=mailbox, source=str(file), now=stamp)
            except OSError as exc:
                raise MailError(f"could not read {file}: {exc}") from exc
            if unread is not None:
                entry["unread"] = bool(unread)
            if self.find_by_message_id(entry["message_id"]) is not None:
                skipped += 1
                continue
            created = self._insert(entry, commit=False)
            imported.append(created["id"])
        self.db.conn.commit()
        return {"files": len(files), "imported": imported, "imported_count": len(imported), "skipped_duplicates": skipped}

    def get(self, message_row_id: int) -> dict[str, Any]:
        row = self.db.conn.execute("SELECT * FROM mail_messages WHERE id = ?", (int(message_row_id),)).fetchone()
        if row is None:
            raise MailError(f"no mail message with id {message_row_id}")
        return _row_mail(row)

    def list(
        self,
        *,
        mailbox: str | None = None,
        unread: bool | None = None,
        limit: int = 100,
    ) -> list[dict[str, Any]]:
        limit = max(1, min(int(limit), 1000))
        clauses = []
        params: list[Any] = []
        if mailbox is not None:
            if mailbox not in MAILBOXES:
                raise MailError(f"mail mailbox must be one of: {', '.join(MAILBOXES)}")
            clauses.append("mailbox = ?")
            params.append(mailbox)
        if unread is not None:
            clauses.append("unread = ?")
            params.append(1 if unread else 0)
        where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
        rows = self.db.conn.execute(
            f"SELECT * FROM mail_messages{where} ORDER BY received_at DESC, id DESC LIMIT ?",
            (*params, limit),
        ).fetchall()
        return [_row_mail(row) for row in rows]

    def search(self, query: str, *, limit: int = 20) -> list[dict[str, Any]]:
        if not isinstance(query, str) or not query.strip():
            return []
        limit = max(1, min(int(limit), 100))
        tokens = re.findall(r"[^\W_]+", query, flags=re.UNICODE)
        if tokens:
            match = " AND ".join('"' + token.replace('"', '""') + '"' for token in tokens)
            try:
                rows = self.db.conn.execute(
                    """SELECT m.* FROM mail_fts JOIN mail_messages m ON m.id = mail_fts.rowid
                       WHERE mail_fts MATCH ? ORDER BY bm25(mail_fts), m.received_at DESC LIMIT ?""",
                    (match, limit),
                ).fetchall()
                if rows:
                    return [_row_mail(row) for row in rows]
            except sqlite3.DatabaseError:
                pass
        like = f"%{query.strip()}%"
        rows = self.db.conn.execute(
            "SELECT * FROM mail_messages WHERE search_text LIKE ? ORDER BY received_at DESC, id DESC LIMIT ?",
            (like, limit),
        ).fetchall()
        return [_row_mail(row) for row in rows]

    def mark_read(self, message_row_id: int, *, unread: bool = False) -> dict[str, Any]:
        self.get(message_row_id)
        self.db.conn.execute(
            "UPDATE mail_messages SET unread = ?, updated_at = ? WHERE id = ?",
            (1 if unread else 0, utc_now(), int(message_row_id)),
        )
        self.db.conn.commit()
        return self.get(message_row_id)

    def set_label(self, message_row_id: int, category: str | None) -> dict[str, Any]:
        self.get(message_row_id)
        if category in (None, "", "auto"):
            category = None
        elif category not in CATEGORIES:
            raise MailError(f"category must be one of: {', '.join(CATEGORIES)}, auto")
        self.db.conn.execute(
            "UPDATE mail_messages SET manual_category = ?, updated_at = ? WHERE id = ?",
            (category, utc_now(), int(message_row_id)),
        )
        self.db.conn.commit()
        return self.get(message_row_id)

    def delete(self, message_row_id: int, *, vacuum: bool = True) -> bool:
        cur = self.db.conn.execute("DELETE FROM mail_messages WHERE id = ?", (int(message_row_id),))
        self.db.conn.commit()
        removed = cur.rowcount == 1
        if removed and vacuum:
            self.db.secure_vacuum()
        return removed

    def triage(
        self,
        *,
        limit: int = 50,
        include_read: bool = False,
        today: date | None = None,
        me: set[str] | None = None,
    ) -> dict[str, Any]:
        today = today or city_today()
        limit = max(1, min(int(limit), 200))
        rows = self.db.conn.execute(
            "SELECT * FROM mail_messages ORDER BY received_at DESC, id DESC"
        ).fetchall()
        messages = [_row_mail(row) for row in rows]
        unread_total = sum(1 for item in messages if item["unread"])
        if not include_read:
            from .post import resting

            left_out = resting(self, today)
            messages = [item for item in messages if item["unread"] and item["thread_id"] not in left_out]
        summaries = [mail_summary(item, today, me=me) for item in messages]
        counts = {category: 0 for category in CATEGORIES}
        for item in summaries:
            counts[item["category"]] += 1
        selected = summaries[:limit]
        groups = {category: [item for item in selected if item["category"] == category] for category in CATEGORIES}
        return {
            "as_of": today.isoformat(),
            "unread_total": unread_total,
            "count": len(selected),
            "counts": counts,
            "groups": groups,
        }

    def thread(self, ref: str | int, *, today: date | None = None, me: set[str] | None = None) -> dict[str, Any]:
        today = today or city_today()
        text = str(ref).strip()
        if not text:
            raise MailError("thread reference must not be empty")
        messages: list[dict[str, Any]] = []
        if text.isdigit():
            try:
                anchor = self.get(int(text))
                messages = [
                    _row_mail(row) for row in self.db.conn.execute(
                        "SELECT * FROM mail_messages WHERE thread_id = ? ORDER BY received_at, id",
                        (anchor["thread_id"],),
                    ).fetchall()
                ]
            except MailError:
                messages = []
        if not messages:
            normalized = text.strip("<>")
            rows = self.db.conn.execute(
                "SELECT * FROM mail_messages WHERE thread_id = ? OR message_id = ? ORDER BY received_at, id",
                (normalized, normalized),
            ).fetchall()
            messages = [_row_mail(row) for row in rows]
        if not messages:
            rows = self.db.conn.execute(
                "SELECT * FROM mail_messages WHERE thread_id = ? ORDER BY received_at, id",
                (text,),
            ).fetchall()
            messages = [_row_mail(row) for row in rows]
        if not messages:
            raise MailError(f"no mail thread matches {ref!r}")
        participants: list[str] = []
        for message in messages:
            who = message.get("from_name") or message.get("from_email")
            if who and who not in participants:
                participants.append(who)
        latest = mail_summary(messages[-1], today, me=me)
        return {
            "thread_id": messages[0]["thread_id"],
            "participants": participants,
            "count": len(messages),
            "latest": latest,
            "messages": [mail_summary(item, today, me=me) for item in messages],
        }

    def export_data(self) -> list[dict[str, Any]]:
        rows = self.db.conn.execute("SELECT * FROM mail_messages ORDER BY id").fetchall()
        return [_row_mail(row) for row in rows]


NONE_YET = "I have no mail yet. I only know messages that were brought in with: sakura mail import."


def newest(store: "MailStore") -> dict[str, Any]:
    """The newest message in the inbox, with how many are unread."""
    rows = store.list(mailbox="inbox", limit=1)
    unread = store.db.conn.execute("SELECT count(*) FROM mail_messages WHERE mailbox = 'inbox' AND unread = 1").fetchone()[0]
    if not rows:
        return {"found": False, "unread": 0}
    return {"found": True, "unread": unread, **{key: rows[0].get(key) for key in ("id", "from_name", "from_email", "subject", "body", "received_at")}}


def newest_lines(output: dict[str, Any]) -> list[str]:
    if not output["found"]:
        return [NONE_YET]
    when = datetime.fromisoformat(output["received_at"]).astimezone()
    lines = [each.strip() for each in str(output["body"] or "").splitlines() if each.strip() and not each.lstrip().startswith(">")]
    return [f"From {output['from_name'] or output['from_email']}, {when:%A %-d %B, %H:%M}: {output['subject'] or 'no subject'}.", *(lines[:60] or ["It has no text."])]


def written_by(store: "MailStore", name: str) -> list[dict[str, Any]]:
    """Messages in the inbox from somebody with these words in the name or address, the newest first. Read ones too."""
    words = set(re.findall(r"[^\W_]+", name.lower())) - {"prof", "professor", "dr", "mr", "mrs", "ms", "sir", "the", "from"}
    return [each for each in store.list(mailbox="inbox", limit=1000) if words and words <= set(re.findall(r"[^\W_]+", f"{each.get('from_name') or ''} {each['from_email']}".lower()))]


def address_of(store: "MailStore", name: str) -> str:
    """The address somebody wrote from, when all mail under that name came from one. With two, one of them may be a stranger's."""
    found = {each["from_email"].lower() for each in written_by(store, name) if set(re.findall(r"[^\W_]+", (each.get("from_name") or "").lower())) & set(re.findall(r"[^\W_]+", name.lower()))}
    return found.pop() if len(found) == 1 else ""


def one_mail(store: "MailStore", who: str, about: str) -> dict[str, Any]:
    if not who.strip() and not about.strip():
        raise MailError("say who it is from, or what it is about")
    rows = written_by(store, who) if who.strip() else store.list(mailbox="inbox", limit=1000)
    if about.strip():
        fits = {each["id"] for each in store.search(about, limit=100)}
        rows = [each for each in rows if each["id"] in fits] or (rows if who.strip() else [])
    if not rows:
        return {"found": False, "any": bool(store.list(mailbox="inbox", limit=1))}
    body = str(rows[0].get("body") or "")
    return {"found": True, **{key: rows[0].get(key) for key in ("id", "from_name", "from_email", "subject", "received_at")}, "body": body[:8000], "cut": len(body) > 8000,
            "others": [{"id": each["id"], "from": each.get("from_name") or each["from_email"], "subject": each["subject"], "received_at": each["received_at"]} for each in rows[1:6]]}


def one_mail_lines(output: dict[str, Any]) -> list[str]:
    if not output["found"]:
        return ["No mail in the inbox fits that." if output["any"] else NONE_YET]
    return [*newest_lines(output), *(["The mail goes on after this."] if output["cut"] else []), *([f"There are more that fit: {', '.join(each['subject'] or 'no subject' for each in output['others'])}."] if output["others"] else [])]


def unread_lines(output: dict[str, Any]) -> list[str]:
    if not output["found"]:
        return [NONE_YET]
    if not output["unread"]:
        return ["No, nothing is unread."]
    return [f"{output['unread']} message{'s are' if output['unread'] > 1 else ' is'} unread. The newest is from {output['from_name'] or output['from_email']}: {output['subject'] or 'no subject'}."]


def triage_lines(output: dict[str, Any]) -> list[str]:
    groups = output.get("groups") or {}
    if not output.get("count"):
        return ["Your mail triage queue is empty."]
    lines = [
        f"Mail triage ({output['count']} shown of {output.get('unread_total', output['count'])} unread): "
        + ", ".join(f"{name}={output['counts'][name]}" for name in CATEGORIES)
    ]
    labels = {"needs-you": "NEEDS-YOU", "waiting": "WAITING", "fyi": "FYI", "junk": "JUNK"}
    for category in CATEGORIES:
        for item in groups.get(category, []):
            subject = item.get("subject") or "(no subject)"
            lines.append(
                f"{labels[category]} #{item['id']} — {item['from']} — {subject} — "
                f"{item['age_days']}d — {item['reason']}"
            )
    return lines


def _store(ctx: CapabilityContext) -> MailStore:
    store = getattr(ctx, "mail", None)
    if store is None:
        raise CapabilityError("mail store is not available in this context")
    return store


def _triage_preview(args: dict[str, Any], ctx: CapabilityContext) -> dict[str, Any]:
    return {"mutates": False, "limit": args["limit"], "effect": "read the local mail index and classify unread messages"}


def _triage_run(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
    return _store(ctx).triage(limit=args["limit"], today=city_today())


def _triage_verify(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> VerificationResult:
    try:
        today = date.fromisoformat(output["as_of"])
    except (KeyError, TypeError, ValueError):
        return VerificationResult(False, "mail triage missing its date", {})
    fresh = _store(ctx).triage(limit=args["limit"], today=today)
    if fresh != output:
        return VerificationResult(False, "mail index changed during the triage check", {})
    return VerificationResult(True, f"{many(output.get('count', 0), 'unread message')} classified", {"count": output.get("count", 0)})


def _triage_answer(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> list[str]:
    return triage_lines(output)


def mail_capabilities() -> list[Capability]:
    return [
        Capability(
            id="mail.triage",
            description="Show the local mail triage queue: unread messages grouped as needs-you, waiting, FYI or junk with a one-line reason.",
            args={"limit": ArgSpec("int", "maximum messages to show", default=20, min_value=1, max_value=100)},
            risk=frozenset({"read"}),
            permission="read-only local mail index triage",
            idempotency="read-only; safe to retry",
            rollback="none needed (read-only)",
            preview_fn=_triage_preview,
            run_fn=_triage_run,
            verify_fn=_triage_verify,
            timeout_s=10.0,
            examples=(
                ("what needs my attention in mail", {}),
                ("triage my mail", {}),
                ("what mail needs a reply", {}),
                ("show my mail triage", {}),
                ("check my mail queue", {}),
            ),
            on_shelf=True,
            phrases=("mail", "triage", "inbox", "unread mail"),
            answer_fn=_triage_answer,
        )
    ]
