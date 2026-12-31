"""Explicit local voice/phone transcripts and deterministic action suggestions.

Transcripts are explicit local text inputs (typed text, a text/SRT/VTT file or stdin).
Sakura never records audio, never transcribes audio and makes no network calls here.
Action suggestions are pure deterministic rules over the transcript; nothing is created
in commitments, captures, jobs, memory or the calendar until `voice accept`.
"""

from __future__ import annotations

import html
import re
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from .plural import many
from .capabilities import (
    ArgSpec,
    Capability,
    CapabilityContext,
    CapabilityError,
    is_sensitive_path,
)
from .captures import CaptureError, parse_capture
from .commitments import CommitmentError, extract_commitments
from .contacts import city_today
from .db import utc_now
from .verify import VerificationResult

MAX_TITLE = 200
MAX_SOURCE = 80
MAX_LANGUAGE = 40
MAX_ORIGIN = 300
MAX_TRANSCRIPT = 120000
MAX_DURATION_S = 86400
MAX_FILE_BYTES = 2_000_000
MAX_QUOTE = 400
MAX_PREVIEW = 200
DEFAULT_DAYS = 7
MAX_DAYS = 365
DEFAULT_LIMIT = 20
MAX_LIMIT = 200
STORE_LIST_MAX = 5000
BAD_CHARS = frozenset(chr(code) for code in (*range(0, 9), 11, 12, *range(14, 32), 127))
SOURCE_RE = re.compile(r"^[a-z0-9][a-z0-9 ._-]*$")
CAPTURE_LINE_RE = re.compile(
    r"^\s*(todo|remind|reminder|note|event|expense)\s*:\s*(.+)$", re.IGNORECASE
)
CAPTION_TIMING_RE = re.compile(
    r"(?m)^\s*\d{1,2}:\d{2}(?::\d{2})?[,.]\d{3}\s*-->\s*\S+"
)
CAPTION_SUFFIXES = (".srt", ".vtt", ".webvtt")


class VoiceError(ValueError):
    pass


def _line(value: Any, field: str, max_length: int, *, required: bool = False) -> str:
    if value is None:
        value = ""
    if not isinstance(value, str):
        raise VoiceError(f"voice {field} must be a string")
    if any(char in BAD_CHARS for char in value) or "\n" in value or "\r" in value or "\t" in value:
        raise VoiceError(f"voice {field} must be one line without control characters")
    text = value.strip()
    if required and not text:
        raise VoiceError(f"voice {field} must not be empty")
    if len(text) > max_length:
        raise VoiceError(f"voice {field} exceeds {max_length} characters")
    return text


def normalize_source(value: Any) -> str:
    if value is None or value == "":
        return "voice"
    text = _line(value, "source", MAX_SOURCE, required=False).lower()
    if not text:
        return "voice"
    if not SOURCE_RE.fullmatch(text):
        raise VoiceError(
            "voice source must start with a letter or digit and use letters, digits, "
            "spaces, '_', '-' or '.'"
        )
    return text


def _language(value: Any) -> str:
    return _line(value, "language", MAX_LANGUAGE)


def _origin(value: Any) -> str:
    return _line(value, "origin", MAX_ORIGIN)


def _duration(value: Any) -> int | None:
    if value is None or value == "":
        return None
    if isinstance(value, bool) or not isinstance(value, int):
        raise VoiceError(f"voice duration_s must be an integer between 1 and {MAX_DURATION_S} seconds")
    if not 1 <= value <= MAX_DURATION_S:
        raise VoiceError(f"voice duration_s must be an integer between 1 and {MAX_DURATION_S} seconds")
    return value


def _timestamp(value: Any, field: str, default: str | None) -> str:
    if value is None or value == "":
        if default is None:
            raise VoiceError(f"voice {field} is missing")
        return default
    if not isinstance(value, str) or not value.strip():
        raise VoiceError(f"voice {field} must be an ISO-8601 timestamp")
    text = value.strip()
    candidate = text[:-1] + "+00:00" if text.endswith("Z") else text
    try:
        parsed = datetime.fromisoformat(candidate)
    except ValueError as exc:
        raise VoiceError(f"voice {field} is not a valid ISO-8601 timestamp") from exc
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc).isoformat(timespec="seconds")


def _recorded_at(value: Any, default: str | None) -> str:
    if value is None or value == "":
        if default is None:
            raise VoiceError("voice recorded_at is required as an ISO-8601 timestamp or YYYY-MM-DD")
        return default
    if not isinstance(value, str) or not value.strip():
        raise VoiceError("voice recorded_at must be an ISO-8601 timestamp or YYYY-MM-DD")
    text = value.strip()
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", text):
        try:
            day = date.fromisoformat(text)
        except ValueError as exc:
            raise VoiceError(f"voice recorded_at is not a real date: {value!r}") from exc
        return datetime(day.year, day.month, day.day, tzinfo=timezone.utc).isoformat(timespec="seconds")
    candidate = text[:-1] + "+00:00" if text.endswith("Z") else text
    try:
        parsed = datetime.fromisoformat(candidate)
    except ValueError as exc:
        raise VoiceError(f"voice recorded_at is not a valid ISO-8601 timestamp: {value!r}") from exc
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc).isoformat(timespec="seconds")


def _stamp(now: str | datetime | None) -> str:
    if now is None:
        return utc_now()
    if isinstance(now, datetime):
        parsed = now if now.tzinfo else now.replace(tzinfo=timezone.utc)
        return parsed.astimezone(timezone.utc).isoformat(timespec="seconds")
    return _timestamp(now, "timestamp", None)


def _check_chars(text: str, label: str = "voice transcript") -> None:
    if any(char in BAD_CHARS for char in text):
        raise VoiceError(f"{label} contains control characters")


def _stored_transcript(value: Any) -> str:
    if not isinstance(value, str):
        raise VoiceError("voice transcript must be a string")
    text = value.replace("\r\n", "\n").replace("\r", "\n")
    _check_chars(text)
    text = text.strip()
    if not text:
        raise VoiceError("voice transcript must not be empty")
    if len(text) > MAX_TRANSCRIPT:
        raise VoiceError(f"voice transcript exceeds {MAX_TRANSCRIPT} characters")
    return text


def _clean_plain(text: str) -> str:
    lines = [line.rstrip() for line in text.split("\n")]
    out: list[str] = []
    blank = False
    for line in lines:
        if not line.strip():
            if out and not blank:
                out.append("")
            blank = True
        else:
            out.append(line)
            blank = False
    return "\n".join(out).strip()


def _clean_captions(text: str) -> str:
    cues: list[str] = []
    cue_lines: list[str] = []
    last_line = ""
    skip_block = False

    def flush() -> None:
        nonlocal cue_lines
        if cue_lines:
            cue_text = " ".join(cue_lines)
            if not cues or cues[-1] != cue_text:
                cues.append(cue_text)
            cue_lines = []

    for raw in text.split("\n"):
        line = raw.strip()
        if skip_block:
            if not line:
                skip_block = False
            continue
        if not line:
            continue
        upper = line.upper()
        if upper.startswith("WEBVTT"):
            continue
        if upper in ("NOTE", "STYLE", "REGION") or upper.startswith(("NOTE ", "STYLE ", "REGION ")):
            skip_block = True
            continue
        if "-->" in line and CAPTION_TIMING_RE.match(line):
            flush()
            continue
        if line.isdigit():
            continue
        line = re.sub(r"<[^>]+>", "", line)
        line = re.sub(r"\{\\[^}]*\}", "", line)
        line = html.unescape(line)
        line = re.sub(r"\s+", " ", line).strip()
        if not line:
            continue
        if line == last_line:
            continue
        last_line = line
        cue_lines.append(line)
    flush()
    out_lines: list[str] = []
    paragraph = ""
    for cue in cues:
        if CAPTURE_LINE_RE.match(cue):
            if paragraph:
                out_lines.append(paragraph)
                paragraph = ""
            out_lines.append(cue)
        elif paragraph:
            paragraph = paragraph + " " + cue
        else:
            paragraph = cue
    if paragraph:
        out_lines.append(paragraph)
    return "\n".join(out_lines).strip()


def clean_transcript_input(value: Any, *, filename: str | None = None) -> str:
    """Normalize explicit transcript text, cleaning SRT/VTT captions when present."""
    if not isinstance(value, str):
        raise VoiceError("voice transcript must be a string")
    text = value.replace("\r\n", "\n").replace("\r", "\n").lstrip("\ufeff")
    _check_chars(text)
    caption = bool(filename and Path(filename).suffix.lower() in CAPTION_SUFFIXES)
    if caption or CAPTION_TIMING_RE.search(text):
        text = _clean_captions(text)
    else:
        text = _clean_plain(text)
    if not text:
        raise VoiceError("voice transcript must not be empty")
    if len(text) > MAX_TRANSCRIPT:
        raise VoiceError(f"voice transcript exceeds {MAX_TRANSCRIPT} characters")
    return text


def clean_transcript_bytes(raw: bytes, *, filename: str = "") -> str:
    if len(raw) > MAX_FILE_BYTES:
        raise VoiceError(f"transcript file exceeds {MAX_FILE_BYTES} bytes")
    if b"\x00" in raw:
        raise VoiceError("binary or audio files are not supported; provide a text transcript")
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise VoiceError("transcript file is not valid UTF-8 text") from exc
    return clean_transcript_input(text, filename=filename or None)


def read_transcript_file(path: str | Path) -> tuple[str, str]:
    p = Path(path).expanduser()
    if is_sensitive_path(p) or is_sensitive_path(p.resolve(strict=False)):
        raise VoiceError(f"refusing to read a sensitive path: {p}")
    try:
        stat = p.stat()
    except OSError as exc:
        raise VoiceError(f"could not read transcript file {p}: {exc}") from exc
    if not p.is_file():
        raise VoiceError(f"transcript path is not a file: {p}")
    if stat.st_size > MAX_FILE_BYTES:
        raise VoiceError(f"transcript file exceeds {MAX_FILE_BYTES} bytes")
    try:
        raw = p.read_bytes()
    except OSError as exc:
        raise VoiceError(f"could not read transcript file {p}: {exc}") from exc
    text = clean_transcript_bytes(raw, filename=p.name)
    return text, p.name


def _derive_title(transcript: str) -> str:
    for line in transcript.split("\n"):
        collapsed = re.sub(r"\s+", " ", line).strip(" -\t")
        if collapsed:
            if len(collapsed) > 80:
                return collapsed[:77] + "..."
            return collapsed
    return "Voice memo"


def normalize_voice_entry(raw: dict[str, Any], *, require_timestamps: bool = False) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise VoiceError("invalid voice memo entry")
    now = utc_now()
    transcript = _stored_transcript(raw.get("transcript"))
    title = _line(raw.get("title"), "title", MAX_TITLE, required=True)
    source = normalize_source(raw.get("source", "voice"))
    recorded_at = _recorded_at(
        raw.get("recorded_at"), None if require_timestamps else now
    )
    language = _language(raw.get("language", ""))
    duration_s = _duration(raw.get("duration_s"))
    origin = _origin(raw.get("origin", ""))
    created_at = _timestamp(
        raw.get("created_at"), "created_at", None if require_timestamps else now
    )
    updated_at = _timestamp(
        raw.get("updated_at"), "updated_at", None if require_timestamps else now
    )
    return {
        "title": title,
        "source": source,
        "recorded_at": recorded_at,
        "language": language,
        "duration_s": duration_s,
        "origin": origin,
        "transcript": transcript,
        "created_at": created_at,
        "updated_at": updated_at,
    }


def _row_memo(row: Any) -> dict[str, Any]:
    return {
        "id": int(row["id"]),
        "title": row["title"],
        "source": row["source"],
        "recorded_at": row["recorded_at"],
        "language": row["language"],
        "duration_s": int(row["duration_s"]) if row["duration_s"] is not None else None,
        "origin": row["origin"],
        "transcript": row["transcript"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def _memo_id(value: Any) -> int:
    if isinstance(value, bool):
        raise VoiceError("voice memo id must be an integer")
    if isinstance(value, int):
        ident = value
    elif isinstance(value, str) and value.strip().isdigit():
        ident = int(value.strip())
    else:
        raise VoiceError("voice memo id must be an integer")
    if ident < 1:
        raise VoiceError("voice memo id must be a positive integer")
    return ident


class VoiceStore:
    def __init__(self, db: Any):
        self.db = db

    def _insert(self, entry: dict[str, Any], *, commit: bool = True) -> dict[str, Any]:
        columns = (
            "title", "source", "recorded_at", "language", "duration_s", "origin",
            "transcript", "created_at", "updated_at",
        )
        values = tuple(entry[column] for column in columns)
        cur = self.db.conn.execute(
            f"INSERT INTO voice_memos({', '.join(columns)}) VALUES({', '.join('?' for _ in columns)})",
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
        transcript: str,
        *,
        title: str = "",
        source: str = "voice",
        recorded_at: str | None = None,
        language: str = "",
        duration_s: int | None = None,
        origin: str = "",
        now: str | datetime | None = None,
    ) -> dict[str, Any]:
        cleaned = clean_transcript_input(transcript)
        stamp = _stamp(now)
        final_title = _line(title, "title", MAX_TITLE) or _derive_title(cleaned)
        entry = normalize_voice_entry(
            {
                "title": final_title,
                "source": source,
                "recorded_at": _recorded_at(recorded_at, stamp),
                "language": language,
                "duration_s": duration_s,
                "origin": origin,
                "transcript": cleaned,
                "created_at": stamp,
                "updated_at": stamp,
            }
        )
        return self._insert(entry)

    def import_file(
        self,
        path: str | Path,
        *,
        title: str = "",
        source: str = "voice",
        recorded_at: str | None = None,
        language: str = "",
        duration_s: int | None = None,
        origin: str = "",
        now: str | datetime | None = None,
    ) -> dict[str, Any]:
        text, name = read_transcript_file(path)
        return self.add(
            text,
            title=title,
            source=source,
            recorded_at=recorded_at,
            language=language,
            duration_s=duration_s,
            origin=origin or name,
            now=now,
        )

    def get(self, memo_id: Any) -> dict[str, Any]:
        ident = _memo_id(memo_id)
        row = self.db.conn.execute("SELECT * FROM voice_memos WHERE id = ?", (ident,)).fetchone()
        if row is None:
            raise VoiceError(f"no voice memo with id {ident}")
        return _row_memo(row)

    def resolve(self, ref: Any) -> dict[str, Any]:
        return self.get(ref)

    def list(self, *, source: str | None = None, limit: int = 500) -> list[dict[str, Any]]:
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= STORE_LIST_MAX:
            raise VoiceError(f"limit must be between 1 and {STORE_LIST_MAX}")
        if source is not None and source != "":
            clean_source = normalize_source(source)
            rows = self.db.conn.execute(
                "SELECT * FROM voice_memos WHERE source = ? ORDER BY recorded_at DESC, id DESC LIMIT ?",
                (clean_source, limit),
            ).fetchall()
        else:
            rows = self.db.conn.execute(
                "SELECT * FROM voice_memos ORDER BY recorded_at DESC, id DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [_row_memo(row) for row in rows]

    def edit(self, memo_id: Any, **changes: Any) -> dict[str, Any]:
        allowed = {
            "title", "transcript", "source", "recorded_at", "language",
            "duration_s", "origin",
        }
        unknown = set(changes) - allowed
        if unknown:
            raise VoiceError(f"unknown voice memo field(s): {', '.join(sorted(unknown))}")
        if not changes:
            raise VoiceError("no changes given")
        existing = self.get(memo_id)
        merged: dict[str, Any] = {key: existing[key] for key in allowed}
        merged.update(changes)
        if "transcript" in changes:
            merged["transcript"] = clean_transcript_input(merged["transcript"])
        title = _line(merged.get("title"), "title", MAX_TITLE)
        if not title:
            title = _derive_title(_stored_transcript(merged["transcript"]))
        entry = normalize_voice_entry(
            {
                "title": title,
                "source": merged.get("source"),
                "recorded_at": merged.get("recorded_at"),
                "language": merged.get("language"),
                "duration_s": merged.get("duration_s"),
                "origin": merged.get("origin"),
                "transcript": _stored_transcript(merged["transcript"]),
                "created_at": existing["created_at"],
                "updated_at": _stamp(None),
            }
        )
        self.db.conn.execute(
            """UPDATE voice_memos SET title = ?, source = ?, recorded_at = ?,
                   language = ?, duration_s = ?, origin = ?, transcript = ?, updated_at = ?
               WHERE id = ?""",
            (
                entry["title"], entry["source"], entry["recorded_at"], entry["language"],
                entry["duration_s"], entry["origin"], entry["transcript"], entry["updated_at"],
                existing["id"],
            ),
        )
        self.db.conn.commit()
        return self.get(existing["id"])

    def delete(self, memo_id: Any, *, vacuum: bool = True) -> bool:
        try:
            existing = self.get(memo_id)
        except VoiceError:
            return False
        cur = self.db.conn.execute("DELETE FROM voice_memos WHERE id = ?", (existing["id"],))
        self.db.conn.commit()
        removed = cur.rowcount == 1
        if removed and vacuum:
            self.db.secure_vacuum()
        return removed

    def export_data(self) -> list[dict[str, Any]]:
        rows = self.db.conn.execute("SELECT * FROM voice_memos ORDER BY id").fetchall()
        return [_row_memo(row) for row in rows]


# ---------------------------------------------------------------------------
# Deterministic action suggestions and summaries


def _clip_quote(text: str, max_length: int = MAX_QUOTE) -> str:
    collapsed = re.sub(r"\s+", " ", text).strip()
    if len(collapsed) <= max_length:
        return collapsed
    return collapsed[: max_length - 3] + "..."


def extract_voice_suggestions(
    memo: dict[str, Any],
    *,
    today: date | None = None,
    now: datetime | None = None,
) -> list[dict[str, Any]]:
    """Return deterministic action suggestions for one transcript; saves nothing."""
    if now is None:
        if today is not None:
            current = datetime(
                today.year, today.month, today.day, 12, 0
            ).astimezone()
        else:
            current = datetime.now(timezone.utc)
    else:
        current = now if now.tzinfo else now.replace(tzinfo=timezone.utc)
    base = today or current.astimezone().date()
    transcript = memo.get("transcript")
    if not isinstance(transcript, str):
        raise VoiceError("voice transcript must be a string")
    found: list[dict[str, Any]] = []
    seen: set[tuple[Any, ...]] = set()
    for raw_line in transcript.split("\n"):
        line = raw_line.strip()
        if not line:
            continue
        explicit = CAPTURE_LINE_RE.match(line)
        if explicit:
            try:
                parsed = parse_capture(line, now=current, base_date=base)
            except CaptureError:
                continue
            key = ("capture", parsed["destination"], line.casefold())
            if key in seen:
                continue
            seen.add(key)
            found.append(
                {
                    "kind": "capture",
                    "destination": parsed["destination"],
                    "text": _clip_quote(line),
                    "fields": parsed["fields"],
                    "quote": _clip_quote(line),
                }
            )
            continue
        try:
            commitments = extract_commitments(line, base=base, direction="auto")
        except CommitmentError:
            continue
        for item in commitments:
            key = (
                "commitment",
                item["task"].casefold(),
                item.get("due_date"),
                item.get("direction"),
            )
            if key in seen:
                continue
            seen.add(key)
            found.append(
                {
                    "kind": "commitment",
                    "destination": "todo",
                    "task": item["task"],
                    "due_date": item.get("due_date"),
                    "due_text": item.get("due_text", ""),
                    "direction": item.get("direction", "unknown"),
                    "text": item["task"],
                    "quote": _clip_quote(item.get("text", "")),
                }
            )
    for index, suggestion in enumerate(found, start=1):
        suggestion["index"] = index
    return found


def suggestion_summary(suggestion: dict[str, Any]) -> str:
    dest = suggestion.get("destination", "note")
    fields = suggestion.get("fields") or {}
    if suggestion.get("kind") == "commitment":
        text = f"{suggestion.get('task', '')}"
        due = suggestion.get("due_date")
        tail = f" — due {due}" if due else ""
        direction = suggestion.get("direction")
        if direction and direction != "unknown":
            tail += f" ({direction})"
        return f"#{suggestion.get('index', '?')} [{dest}] {text}{tail}"
    if dest == "todo":
        due = fields.get("due_date")
        tail = f" — due {due}" if due else ""
        return f"#{suggestion.get('index', '?')} [todo] {fields.get('task') or suggestion.get('text', '')}{tail}"
    if dest == "reminder":
        at = fields.get("at")
        tail = f" — at {at}" if at else ""
        return f"#{suggestion.get('index', '?')} [reminder] {fields.get('text') or suggestion.get('text', '')}{tail}"
    if dest == "note":
        return f"#{suggestion.get('index', '?')} [note] {fields.get('text') or suggestion.get('text', '')}"
    if dest == "event":
        start = fields.get("start")
        tail = f" — start {start}" if start else ""
        return f"#{suggestion.get('index', '?')} [event] {fields.get('summary') or suggestion.get('text', '')}{tail}"
    if dest == "expense":
        return (
            f"#{suggestion.get('index', '?')} [expense] {fields.get('currency', 'NPR')} "
            f"{fields.get('amount', '')} {fields.get('note', '')} ({fields.get('spent_on', '')})"
        )
    return f"#{suggestion.get('index', '?')} [{dest}] {suggestion.get('text', '')}"


def suggestion_lines(suggestions: list[dict[str, Any]]) -> list[str]:
    if not suggestions:
        return ["No action suggestions found in this transcript."]
    lines = [suggestion_summary(item) for item in suggestions]
    lines.append("Accept one with: sakura voice accept MEMO_ID INDEX")
    return lines


def memo_preview(memo: dict[str, Any]) -> str:
    text = re.sub(r"\s+", " ", str(memo.get("transcript") or "")).strip()
    if len(text) <= MAX_PREVIEW:
        return text
    return text[: MAX_PREVIEW - 3] + "..."


def memo_summary(memo: dict[str, Any], *, suggestion_count: int | None = None) -> dict[str, Any]:
    summary: dict[str, Any] = {
        "id": memo["id"],
        "title": memo["title"],
        "source": memo["source"],
        "recorded_at": memo["recorded_at"],
        "language": memo.get("language", ""),
        "duration_s": memo.get("duration_s"),
        "origin": memo.get("origin", ""),
        "chars": len(memo.get("transcript", "")),
        "preview": memo_preview(memo),
        "created_at": memo.get("created_at"),
        "updated_at": memo.get("updated_at"),
    }
    if suggestion_count is not None:
        summary["suggestion_count"] = suggestion_count
    return summary


def format_memo(memo: dict[str, Any]) -> str:
    details = [f"{len(memo.get('transcript', ''))} chars"]
    if memo.get("duration_s") is not None:
        details.append(f"{memo['duration_s']}s")
    if memo.get("language"):
        details.append(str(memo["language"]))
    if memo.get("origin"):
        details.append(f"from {memo['origin']}")
    return (
        f"#{memo['id']} [{memo['source']}] {memo['recorded_at']} — "
        f"{memo['title']} ({', '.join(details)})"
    )


# ---------------------------------------------------------------------------
# Read-only verified capabilities


def _parse_date(value: Any, field: str) -> date:
    if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value.strip()):
        raise VoiceError(f"{field} must be a date as YYYY-MM-DD")
    try:
        return date.fromisoformat(value.strip())
    except ValueError as exc:
        raise VoiceError(f"{field} is not a real date: {value!r}") from exc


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


def _validate_window(
    *, days: Any, limit: Any, source: Any
) -> tuple[int, int, str | None]:
    if isinstance(days, bool) or not isinstance(days, int) or not 1 <= days <= MAX_DAYS:
        raise VoiceError(f"days must be between 1 and {MAX_DAYS}")
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= MAX_LIMIT:
        raise VoiceError(f"limit must be between 1 and {MAX_LIMIT}")
    clean_source = normalize_source(source) if source not in (None, "") else None
    return days, limit, clean_source


def _window_memos(
    store: VoiceStore,
    *,
    end_date: date,
    days: int,
    source: str | None,
) -> tuple[date, list[dict[str, Any]]]:
    start = end_date - timedelta(days=days - 1)
    memos = store.list(source=source, limit=STORE_LIST_MAX)
    selected = []
    for memo in memos:
        day = _local_date(memo["recorded_at"])
        if day is not None and start <= day <= end_date:
            selected.append(memo)
    return start, selected


def _reference_for(end_date: date) -> datetime:
    return datetime(end_date.year, end_date.month, end_date.day, 12, 0).astimezone()


def build_voice_memos(
    store: VoiceStore,
    *,
    end_date: date,
    days: int = DEFAULT_DAYS,
    source: str | None = None,
    limit: int = DEFAULT_LIMIT,
) -> dict[str, Any]:
    days, limit, clean_source = _validate_window(days=days, limit=limit, source=source)
    start, filtered = _window_memos(
        store, end_date=end_date, days=days, source=clean_source
    )
    reference = _reference_for(end_date)
    summaries = []
    for memo in filtered[:limit]:
        count = len(extract_voice_suggestions(memo, today=end_date, now=reference))
        summaries.append(memo_summary(memo, suggestion_count=count))
    return {
        "on": end_date.isoformat(),
        "from_date": start.isoformat(),
        "to_date": end_date.isoformat(),
        "days": days,
        "source": clean_source,
        "limit": limit,
        "count": len(filtered),
        "returned": len(summaries),
        "memos": summaries,
    }


def build_voice_actions(
    store: VoiceStore,
    *,
    end_date: date,
    days: int = DEFAULT_DAYS,
    source: str | None = None,
    limit: int = DEFAULT_LIMIT,
) -> dict[str, Any]:
    days, limit, clean_source = _validate_window(days=days, limit=limit, source=source)
    start, filtered = _window_memos(
        store, end_date=end_date, days=days, source=clean_source
    )
    reference = _reference_for(end_date)
    actions: list[dict[str, Any]] = []
    total = 0
    memos_with_actions = 0
    for memo in filtered:
        suggestions = extract_voice_suggestions(memo, today=end_date, now=reference)
        if suggestions:
            memos_with_actions += 1
        total += len(suggestions)
        for suggestion in suggestions:
            if len(actions) >= limit:
                continue
            actions.append(
                {
                    "memo_id": memo["id"],
                    "memo_title": memo["title"],
                    "memo_source": memo["source"],
                    "recorded_at": memo["recorded_at"],
                    **suggestion,
                }
            )
    return {
        "on": end_date.isoformat(),
        "from_date": start.isoformat(),
        "to_date": end_date.isoformat(),
        "days": days,
        "source": clean_source,
        "limit": limit,
        "count": total,
        "memos": len(filtered),
        "memos_with_actions": memos_with_actions,
        "returned": len(actions),
        "actions": actions,
    }


def voice_memos_lines(output: dict[str, Any]) -> list[str]:
    days = output["days"]
    to_date = output["to_date"]
    if output["count"] == 0:
        return [
            f"No voice memos in the {many(days, 'day')} ending {to_date}. "
            "Add one with: sakura voice add TEXT or sakura voice import FILE"
        ]
    shown = (
        f" (showing {output['returned']})"
        if output.get("returned", output["count"]) < output["count"]
        else ""
    )
    lines = [
        f"Voice memos — last {many(days, 'day')} ending {to_date}: {many(output['count'], 'memo')}{shown}"
    ]
    for memo in output["memos"]:
        suggestions = memo.get("suggestion_count", 0)
        lines.append(
            f"#{memo['id']} [{memo['source']}] {memo['recorded_at']} — {memo['title']} "
            f"({memo['chars']} chars, {many(suggestions, 'action suggestion')})"
        )
        if memo.get("preview"):
            lines.append(f"  {memo['preview']}")
    return lines


def voice_actions_lines(output: dict[str, Any]) -> list[str]:
    days = output["days"]
    to_date = output["to_date"]
    if output["count"] == 0:
        return [
            f"No voice action suggestions in the {many(days, 'day')} ending {to_date}. "
            "Add one with: sakura voice add TEXT or sakura voice import FILE"
        ]
    shown = (
        f" (showing {output['returned']})"
        if output.get("returned", output["count"]) < output["count"]
        else ""
    )
    lines = [
        f"Voice actions — last {many(days, 'day')} ending {to_date}: {many(output['count'], 'suggestion')} "
        f"in {many(output['memos_with_actions'], 'memo')}{shown}"
    ]
    for action in output["actions"]:
        lines.append(
            f"- memo #{action['memo_id']} {suggestion_summary(action)} — {action['memo_title']}"
        )
    lines.append("Accept one with: sakura voice accept MEMO_ID INDEX")
    return lines


def _store(ctx: CapabilityContext) -> VoiceStore:
    store = getattr(ctx, "voice", None)
    if store is None:
        raise CapabilityError("voice memo store is not available in this context")
    return store


def _memos_preview(args: dict[str, Any], ctx: CapabilityContext) -> dict[str, Any]:
    return {"mutates": False, "effect": "read local voice/phone memos and count deterministic action suggestions"}


def _actions_preview(args: dict[str, Any], ctx: CapabilityContext) -> dict[str, Any]:
    return {"mutates": False, "effect": "read local voice/phone transcripts and list deterministic action suggestions"}


def _memos_run(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
    try:
        end = _parse_date(args["on"], "on") if args.get("on") else city_today()
        return build_voice_memos(
            _store(ctx),
            end_date=end,
            days=int(args.get("days", DEFAULT_DAYS)),
            source=args.get("source"),
            limit=int(args.get("limit", DEFAULT_LIMIT)),
        )
    except (VoiceError, ValueError) as exc:
        raise CapabilityError(str(exc)) from exc


def _actions_run(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
    try:
        end = _parse_date(args["on"], "on") if args.get("on") else city_today()
        return build_voice_actions(
            _store(ctx),
            end_date=end,
            days=int(args.get("days", DEFAULT_DAYS)),
            source=args.get("source"),
            limit=int(args.get("limit", DEFAULT_LIMIT)),
        )
    except (VoiceError, ValueError) as exc:
        raise CapabilityError(str(exc)) from exc


def _memos_verify(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> VerificationResult:
    try:
        end = date.fromisoformat(output["to_date"])
        days = int(output["days"])
        limit = int(output["limit"])
        source = output.get("source")
        fresh = build_voice_memos(
            _store(ctx), end_date=end, days=days, source=source, limit=limit
        )
    except (KeyError, TypeError, ValueError, VoiceError) as exc:
        return VerificationResult(False, f"voice memos output invalid: {exc}", {})
    if fresh != output:
        return VerificationResult(False, "voice memos changed during verification", {})
    return VerificationResult(
        True,
        f"voice memos checked ({many(fresh['count'], 'memo')} in {many(days, 'day')})",
        {"count": fresh["count"], "returned": fresh["returned"], "days": days},
    )


def _actions_verify(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> VerificationResult:
    try:
        end = date.fromisoformat(output["to_date"])
        days = int(output["days"])
        limit = int(output["limit"])
        source = output.get("source")
        fresh = build_voice_actions(
            _store(ctx), end_date=end, days=days, source=source, limit=limit
        )
    except (KeyError, TypeError, ValueError, VoiceError) as exc:
        return VerificationResult(False, f"voice actions output invalid: {exc}", {})
    if fresh != output:
        return VerificationResult(False, "voice action suggestions changed during verification", {})
    return VerificationResult(
        True,
        f"voice actions checked ({many(fresh['count'], 'suggestion')} in {many(fresh['memos_with_actions'], 'memo')})",
        {"count": fresh["count"], "returned": fresh["returned"], "memos": fresh["memos"]},
    )


def _memos_answer(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> list[str]:
    """For somebody who asks: no counts of characters and no numbers. `sakura voice` has those."""
    found = output["memos"]
    if not found:
        return ["There is no voice memo from the last " + ("day." if output["days"] == 1 else f"{output['days']} days.")]
    if args.get("limit") == 1:
        return [f"{_when_said(found[0])}: {ctx.voice.get(found[0]['id'])['transcript']}"]
    several = f"{output['count']} voice memos" if output["count"] != 1 else "One voice memo"
    return [f"{several}:", *(f"- {_when_said(each)}: {each['title']}" for each in found)]


def _when_said(memo: dict[str, Any]) -> str:
    said = str(memo["recorded_at"])
    try:
        when = datetime.fromisoformat(said)
    except ValueError:
        return said
    when = when.astimezone() if when.tzinfo else when
    days = (datetime.now().date() - when.date()).days
    day = {0: "Today", 1: "Yesterday"}.get(days) or (f"{when:%A}" if 0 < days < 7 else f"{when:%-d %B}")
    return f"{day}, {when:%H:%M}" if len(said) > 10 else day


def _actions_answer(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> list[str]:
    return voice_actions_lines(output)


def voice_capabilities() -> list[Capability]:
    common_args = {
        "days": ArgSpec(
            "int", f"look back this many local days ending on the report date (default {DEFAULT_DAYS})",
            default=DEFAULT_DAYS, min_value=1, max_value=MAX_DAYS,
        ),
        "on": ArgSpec(
            "str", "report window ending on this local date YYYY-MM-DD (default today)",
            pattern=r"\d{4}-\d{2}-\d{2}", max_length=10,
        ),
        "source": ArgSpec(
            "str", "only memos from this source label (for example voice, phone or meeting)",
            max_length=MAX_SOURCE, pattern=r".*\S.*",
        ),
        "limit": ArgSpec(
            "int", f"maximum entries to return (default {DEFAULT_LIMIT})",
            default=DEFAULT_LIMIT, min_value=1, max_value=MAX_LIMIT,
        ),
    }
    return [
        Capability(
            id="voice.memos",
            description="Show recent explicit local voice/phone memo transcripts and their action suggestion counts.",
            args=dict(common_args),
            risk=frozenset({"read"}),
            permission="read local voice/phone memo transcripts",
            idempotency="read-only; safe to retry",
            rollback="none needed (read-only)",
            preview_fn=_memos_preview,
            run_fn=_memos_run,
            verify_fn=_memos_verify,
            timeout_s=15.0,
            on_shelf=True,
            examples=(
                ("what are my voice memos", {}),
                ("show my voice memos", {}),
                ("recent voice memos", {}),
                ("what are my voice notes", {}),
                ("show my phone notes", {}),
                ("voice memo summary", {}),
                ("read my last voice memo", {"limit": 1, "days": 365}),
                ("read me my last voice memo", {"limit": 1, "days": 365}),
                ("what was my last voice memo", {"limit": 1, "days": 365}),
                ("what is in my last voice memo", {"limit": 1, "days": 365}),
            ),
            phrases=("voice memos", "voice memo", "phone memos", "voice transcripts"),
            answer_fn=_memos_answer,
        ),
        Capability(
            id="voice.actions",
            description="Show deterministic action suggestions (tasks with deadlines and explicit capture lines) from recent local voice/phone transcripts.",
            args=dict(common_args),
            risk=frozenset({"read"}),
            permission="read local voice/phone transcripts and extract action suggestions",
            idempotency="read-only; safe to retry",
            rollback="none needed (read-only)",
            preview_fn=_actions_preview,
            run_fn=_actions_run,
            verify_fn=_actions_verify,
            timeout_s=15.0,
            on_shelf=True,
            examples=(
                ("what actions are in my voice memos", {}),
                ("action items from my voice memos", {}),
                ("action items from my voice notes", {}),
                ("what are the actions in my voice notes", {}),
                ("todos from my voice memos", {}),
                ("what did I say I need to do", {}),
            ),
            phrases=("voice actions", "voice action items", "actions in voice", "voice todos"),
            answer_fn=_actions_answer,
        ),
        Capability(
            id="voice.keep",
            description="Keep what the owner just dictated as a voice memo: its words, not the sound.",
            args={"text": ArgSpec("text", "the words", required=True, max_length=100_000), "seconds": ArgSpec("int", "how long it took to say", min_value=0, max_value=86400, default=0)},
            risk=frozenset({"modify"}),
            permission="keep a voice memo in Sakura",
            idempotency="not safe to repeat: a second memo",
            rollback="undo.last, or `sakura voice delete`",
            preview_fn=lambda args, ctx: {"mutates": True, "effect": f"keep a voice memo of {len(args['text'].split())} words"},
            run_fn=lambda ctx, args: {key: each for key, each in ctx.voice.add(args["text"], duration_s=args["seconds"] or None).items() if key in ("id", "title")},
            verify_fn=lambda ctx, args, output: VerificationResult(ctx.voice.get(output["id"])["transcript"] == clean_transcript_input(args["text"]), "read it back"),
            answer_fn=lambda ctx, args, output: f"The voice memo is kept: {output['title']}.",
            timeout_s=10.0,
            owner_only=True,
            log_fn=lambda value: {key: each if key in ("capability", "mutates", "id") else "(not kept)" for key, each in value.items()} if isinstance(value, dict) else value,
            phrases=("record a voice memo",),
        ),
    ]
