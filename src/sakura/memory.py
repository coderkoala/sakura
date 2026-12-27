"""Explicit local memory: user and project scopes with FTS5 search.

Memory is only written through explicit add/import/restore commands. Nothing in Sakura
automatically ingests shell history, conversations or arbitrary files into memory.

Lifecycle/privacy (R11): memories may be marked `sensitive` (hidden/redacted by default
and excluded from model search/default exports unless explicitly included) and may have
an optional expiry. Expired memories are excluded from normal reads immediately and are
physically removed only by explicit prune/delete commands.
"""

from __future__ import annotations

import json
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from .db import Database, utc_now
from .privacy import write_private_json
from .words import nearest

MEMORY_EXPORT_SCHEMA = "sakura.memory-export/v2"
MEMORY_EXPORT_SCHEMAS = ("sakura.memory-export/v1", "sakura.memory-export/v2")
MAX_MEMORY_CHARS = 8000
SENSITIVITIES = ("normal", "sensitive")
SENSITIVE_PLACEHOLDER = "[sensitive memory hidden]"
_UNSET = object()


class MemoryError(ValueError):
    pass


def _now_dt(now: datetime | None = None) -> datetime:
    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None:
        current = current.replace(tzinfo=timezone.utc)
    return current.astimezone(timezone.utc)


def normalize_timestamp(value: Any, field: str = "timestamp") -> str:
    if not isinstance(value, str) or not value.strip():
        raise MemoryError(f"memory {field} must be an ISO-8601 timestamp")
    text = value.strip()
    candidate = text[:-1] + "+00:00" if text.endswith("Z") else text
    try:
        parsed = datetime.fromisoformat(candidate)
    except ValueError as exc:
        raise MemoryError(f"memory {field} is not a valid ISO-8601 timestamp") from exc
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc).isoformat(timespec="seconds")


def _is_expired(expires_at: Any, now: datetime | None = None) -> bool:
    if not expires_at:
        return False
    try:
        parsed = datetime.fromisoformat(str(expires_at))
    except ValueError:
        return False
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc) <= _now_dt(now)


def _normalize_sensitivity(value: Any) -> str:
    if value is None:
        return "normal"
    if value not in SENSITIVITIES:
        raise MemoryError(f"sensitivity must be one of: {', '.join(SENSITIVITIES)}")
    return str(value)


def _normalize_source(value: Any, default: str = "cli") -> str:
    if value is None or (isinstance(value, str) and not value.strip()):
        return default
    if not isinstance(value, str):
        raise MemoryError("memory source must be a string")
    text = value.strip()
    if "\x00" in text or len(text) > 200:
        raise MemoryError("memory source is invalid")
    return text


def _normalize_project_path(value: str | None) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str) or not value.strip():
        raise MemoryError("project scope requires a project path")
    return str(Path(value).expanduser().resolve(strict=False))


def _normalize_content(content: Any) -> str:
    if not isinstance(content, str) or not content.strip():
        raise MemoryError("memory content must be non-empty")
    content = content.strip()
    if len(content) > MAX_MEMORY_CHARS:
        raise MemoryError(f"memory content exceeds {MAX_MEMORY_CHARS} characters")
    _reject_obvious_secret(content)
    return content


def _reject_obvious_secret(content: str) -> None:
    marker = "-----BEGIN " + "PRIVATE KEY-----"
    if marker in content:
        raise MemoryError("refusing to store private key material in memory")
    if "\x00" in content:
        raise MemoryError("memory content cannot contain NUL bytes")


class MemoryStore:
    def __init__(self, db: Database, *, default_ttl_days: int = 0):
        self.db = db
        if default_ttl_days < 0:
            raise MemoryError("memory_default_ttl_days must be >= 0")
        self.default_ttl_days = int(default_ttl_days)

    def _decorate(
        self,
        item: dict[str, Any],
        *,
        reveal_sensitive: bool,
        now: datetime | None = None,
    ) -> dict[str, Any]:
        out = dict(item)
        out.setdefault("sensitivity", "normal")
        out.setdefault("expires_at", None)
        out["expired"] = _is_expired(out.get("expires_at"), now)
        if out.get("sensitivity") == "sensitive" and not reveal_sensitive:
            out["content"] = SENSITIVE_PLACEHOLDER
            if "snippet" in out:
                out["snippet"] = SENSITIVE_PLACEHOLDER
            out["redacted"] = True
        else:
            out["redacted"] = False
        return out

    def normalize_entry(
        self,
        raw: dict[str, Any],
        *,
        default_source: str = "import",
        require_timestamps: bool = False,
    ) -> dict[str, Any]:
        if not isinstance(raw, dict):
            raise MemoryError("invalid memory entry")
        scope = raw.get("scope")
        if scope not in ("user", "project"):
            raise MemoryError("scope must be 'user' or 'project'")
        content = _normalize_content(raw.get("content"))
        normalized_path = _normalize_project_path(raw.get("project_path")) if scope == "project" else None
        if scope == "project" and normalized_path is None:
            raise MemoryError("project scope requires a project path")
        sensitivity = _normalize_sensitivity(raw.get("sensitivity", "normal"))
        expires_raw = raw.get("expires_at")
        expires_at = (
            normalize_timestamp(expires_raw, "expires_at") if expires_raw is not None else None
        )
        source = _normalize_source(raw.get("source"), default=default_source)
        now = utc_now()
        created_raw = raw.get("created_at")
        updated_raw = raw.get("updated_at")
        if created_raw is None and require_timestamps:
            raise MemoryError("memory entry is missing created_at")
        if updated_raw is None and require_timestamps:
            raise MemoryError("memory entry is missing updated_at")
        created_at = normalize_timestamp(created_raw, "created_at") if created_raw else now
        updated_at = normalize_timestamp(updated_raw, "updated_at") if updated_raw else now
        return {
            "scope": scope,
            "project_path": normalized_path,
            "content": content,
            "sensitivity": sensitivity,
            "expires_at": expires_at,
            "source": source,
            "created_at": created_at,
            "updated_at": updated_at,
        }

    def add(
        self,
        scope: str,
        content: str,
        *,
        project_path: str | None = None,
        source: str = "cli",
        sensitivity: str = "normal",
        expires_at: str | None = None,
        now: datetime | None = None,
    ) -> dict[str, Any]:
        if scope not in ("user", "project"):
            raise MemoryError("scope must be 'user' or 'project'")
        content = _normalize_content(content)
        sensitivity = _normalize_sensitivity(sensitivity)
        source = _normalize_source(source)
        normalized_path = _normalize_project_path(project_path) if scope == "project" else None
        if scope == "project" and normalized_path is None:
            raise MemoryError("project scope requires a project path")
        current = _now_dt(now)
        now_iso = current.isoformat(timespec="seconds")
        if expires_at is not None:
            expires_at = normalize_timestamp(expires_at, "expires_at")
        elif self.default_ttl_days > 0:
            expires_at = (current + timedelta(days=self.default_ttl_days)).isoformat(
                timespec="seconds"
            )
        cur = self.db.conn.execute(
            """INSERT INTO memories(
                   scope, project_path, content, created_at, updated_at, source, sensitivity, expires_at
               ) VALUES(?,?,?,?,?,?,?,?)""",
            (
                scope,
                normalized_path,
                content,
                now_iso,
                now_iso,
                source,
                sensitivity,
                expires_at,
            ),
        )
        self.db.conn.commit()
        return self.get(int(cur.lastrowid))

    def get(
        self,
        memory_id: int,
        *,
        reveal_sensitive: bool = True,
        now: datetime | None = None,
    ) -> dict[str, Any]:
        row = self.db.conn.execute("SELECT * FROM memories WHERE id = ?", (int(memory_id),)).fetchone()
        if row is None:
            raise MemoryError(f"memory not found: {memory_id}")
        return self._decorate(dict(row), reveal_sensitive=reveal_sensitive, now=now)

    def list(
        self,
        scope: str | None = None,
        project_path: str | None = None,
        *,
        include_expired: bool = False,
        include_sensitive: bool = True,
        reveal_sensitive: bool = False,
        now: datetime | None = None,
    ) -> list[dict[str, Any]]:
        if scope is not None and scope not in ("user", "project"):
            raise MemoryError("scope must be 'user' or 'project'")
        clauses = []
        params: list[Any] = []
        if scope:
            clauses.append("scope = ?")
            params.append(scope)
        if project_path is not None:
            normalized = _normalize_project_path(project_path)
            clauses.append("scope = 'project' AND project_path = ?")
            params.append(normalized)
        sql = "SELECT * FROM memories"
        if clauses:
            sql += " WHERE " + " AND ".join(clauses)
        sql += " ORDER BY id ASC"
        rows = self.db.conn.execute(sql, params).fetchall()
        current = _now_dt(now)
        items: list[dict[str, Any]] = []
        for row in rows:
            item = dict(row)
            if not include_sensitive and item.get("sensitivity", "normal") == "sensitive":
                continue
            if not include_expired and _is_expired(item.get("expires_at"), current):
                continue
            items.append(self._decorate(item, reveal_sensitive=reveal_sensitive, now=current))
        return items

    def search(
        self,
        query: str,
        *,
        scope: str | None = None,
        project_path: str | None = None,
        limit: int = 20,
        include_expired: bool = False,
        include_sensitive: bool = False,
        reveal_sensitive: bool = False,
        now: datetime | None = None,
    ) -> list[dict[str, Any]]:
        if not isinstance(query, str) or not query.strip():
            return []
        if scope is not None and scope not in ("user", "project"):
            raise MemoryError("scope must be 'user' or 'project'")
        tokens = re.findall(r"[^\W_]+", query, flags=re.UNICODE)
        limit = max(1, min(int(limit), 100))
        current = _now_dt(now)
        now_iso = current.isoformat(timespec="seconds")
        clauses = []
        params: list[Any] = []
        if scope:
            clauses.append("m.scope = ?")
            params.append(scope)
        if project_path is not None:
            clauses.append("m.project_path = ?")
            params.append(_normalize_project_path(project_path))
        if not include_expired:
            clauses.append("(m.expires_at IS NULL OR m.expires_at > ?)")
            params.append(now_iso)
        if not include_sensitive:
            clauses.append("m.sensitivity = 'normal'")
        extra = (" AND " + " AND ".join(clauses)) if clauses else ""
        rows = None
        if tokens:
            match = " AND ".join('"' + token.replace('"', '""') + '"' for token in tokens)
            sql = f"""
                SELECT m.*, snippet(memories_fts, 0, '[', ']', '...', 12) AS snippet
                FROM memories_fts
                JOIN memories m ON m.id = memories_fts.rowid
                WHERE memories_fts MATCH ?{extra}
                ORDER BY bm25(memories_fts), m.id
                LIMIT ?
            """
            try:
                rows = self.db.conn.execute(sql, [match, *params, limit]).fetchall()
                if not rows:  # none has all of the words
                    allowed = {row[0] for row in self.db.conn.execute(f"SELECT m.id FROM memories m WHERE 1{extra}", params)}
                    some, ids = nearest(self.db.conn, "memories_fts", query, 200, allowed)
                    near = self.db.conn.execute(sql, [some, *params, 200]).fetchall() if ids else []
                    rows = sorted((row for row in near if row["id"] in ids), key=lambda row: ids.index(row["id"]))[:limit]
            except Exception:
                rows = None
        if rows is None:
            # Fallback substring search only if FTS is unavailable/failed.
            like = f"%{query.strip()}%"
            sql = f"SELECT m.* FROM memories m WHERE m.content LIKE ?{extra} ORDER BY m.id LIMIT ?"
            rows = self.db.conn.execute(sql, [like, *params, limit]).fetchall()
        return [
            self._decorate(dict(row), reveal_sensitive=reveal_sensitive, now=current)
            for row in rows
        ]

    def edit(
        self,
        memory_id: int,
        content: str,
        *,
        sensitivity: str | None = None,
        expires_at: Any = _UNSET,
        now: datetime | None = None,
    ) -> dict[str, Any]:
        existing = self.get(memory_id, reveal_sensitive=True)
        content = _normalize_content(content)
        new_sensitivity = (
            _normalize_sensitivity(sensitivity)
            if sensitivity is not None
            else existing.get("sensitivity", "normal")
        )
        if expires_at is _UNSET:
            new_expires = existing.get("expires_at")
        elif expires_at is None:
            new_expires = None
        else:
            new_expires = normalize_timestamp(expires_at, "expires_at")
        updated_at = _now_dt(now).isoformat(timespec="seconds")
        self.db.conn.execute(
            """UPDATE memories
               SET content = ?, sensitivity = ?, expires_at = ?, updated_at = ?
               WHERE id = ?""",
            (content, new_sensitivity, new_expires, updated_at, int(memory_id)),
        )
        self.db.conn.commit()
        return self.get(existing["id"])

    def delete(self, memory_id: int, *, vacuum: bool = True) -> bool:
        cur = self.db.conn.execute("DELETE FROM memories WHERE id = ?", (int(memory_id),))
        self.db.conn.commit()
        removed = cur.rowcount == 1
        if removed and vacuum:
            self.db.secure_vacuum()
        return removed

    def count(
        self,
        scope: str | None = None,
        *,
        include_expired: bool = False,
        include_sensitive: bool = True,
        now: datetime | None = None,
    ) -> int:
        if scope is not None and scope not in ("user", "project"):
            raise MemoryError("scope must be 'user' or 'project'")
        clauses = []
        params: list[Any] = []
        if scope:
            clauses.append("scope = ?")
            params.append(scope)
        if not include_sensitive:
            clauses.append("sensitivity = 'normal'")
        sql = "SELECT scope, sensitivity, expires_at FROM memories"
        if clauses:
            sql += " WHERE " + " AND ".join(clauses)
        rows = self.db.conn.execute(sql, params).fetchall()
        current = _now_dt(now)
        return sum(
            1
            for row in rows
            if include_expired or not _is_expired(row["expires_at"], current)
        )

    def prune_expired(
        self,
        *,
        apply: bool = False,
        vacuum: bool = True,
        now: datetime | None = None,
    ) -> dict[str, Any]:
        current = _now_dt(now)
        rows = self.db.conn.execute(
            "SELECT id, expires_at FROM memories WHERE expires_at IS NOT NULL ORDER BY id"
        ).fetchall()
        ids = [
            int(row["id"])
            for row in rows
            if _is_expired(row["expires_at"], current)
        ]
        if apply and ids:
            self.db.conn.executemany(
                "DELETE FROM memories WHERE id = ?", [(memory_id,) for memory_id in ids]
            )
            self.db.conn.commit()
            if vacuum:
                self.db.secure_vacuum()
        return {
            "cutoff": current.isoformat(timespec="seconds"),
            "count": len(ids),
            "ids": ids,
            "applied": bool(apply),
        }

    def export_data(self, *, include_sensitive: bool = False) -> dict[str, Any]:
        all_items = self.list(
            include_expired=True,
            include_sensitive=True,
            reveal_sensitive=True,
        )
        active = [item for item in all_items if not item["expired"]]
        expired = [item for item in all_items if item["expired"]]
        omitted_sensitive = (
            0
            if include_sensitive
            else sum(
                1 for item in active if item["sensitivity"] == "sensitive"
            )
        )
        included = [
            item
            for item in active
            if include_sensitive or item["sensitivity"] != "sensitive"
        ]
        return {
            "schema_version": MEMORY_EXPORT_SCHEMA,
            "exported_at": utc_now(),
            "include_sensitive": bool(include_sensitive),
            "omitted_sensitive": omitted_sensitive,
            "omitted_expired": len(expired),
            "memories": [
                {
                    "scope": item["scope"],
                    "project_path": item["project_path"],
                    "content": item["content"],
                    "created_at": item["created_at"],
                    "updated_at": item["updated_at"],
                    "source": item["source"],
                    "sensitivity": item["sensitivity"],
                    "expires_at": item["expires_at"],
                }
                for item in included
            ],
        }

    def export_to(self, path: str | Path, *, include_sensitive: bool = False) -> Path:
        return write_private_json(path, self.export_data(include_sensitive=include_sensitive))

    def import_data(self, payload: dict[str, Any]) -> int:
        if not isinstance(payload, dict):
            raise MemoryError("memory import must be a JSON object")
        schema = payload.get("schema_version")
        if schema not in MEMORY_EXPORT_SCHEMAS:
            raise MemoryError(f"unsupported memory export schema: {schema!r}")
        items = payload.get("memories")
        if not isinstance(items, list):
            raise MemoryError("memory import is missing memories list")
        normalized = [
            self.normalize_entry(raw, default_source="import") for raw in items
        ]
        try:
            for entry in normalized:
                self.db.conn.execute(
                    """INSERT INTO memories(
                           scope, project_path, content, created_at, updated_at,
                           source, sensitivity, expires_at
                       ) VALUES(?,?,?,?,?,?,?,?)""",
                    (
                        entry["scope"],
                        entry["project_path"],
                        entry["content"],
                        entry["created_at"],
                        entry["updated_at"],
                        entry["source"],
                        entry["sensitivity"],
                        entry["expires_at"],
                    ),
                )
            self.db.conn.commit()
        except Exception:
            self.db.conn.rollback()
            raise
        return len(normalized)

    def import_from(self, path: str | Path) -> int:
        p = Path(path).expanduser()
        try:
            payload = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise MemoryError(f"could not read memory export {p}: {exc}") from exc
        return self.import_data(payload)
