"""Private data lifecycle: memory/conversation bundle export, restore, prune, delete, verify.

Bundles are versioned JSON with a canonical SHA-256 integrity digest. Sensitive memories
are excluded unless explicitly requested. Restore defaults to a read-only preview; merge
skips existing memories/conversations, while replace requires `--confirm-replace`.
Explicit deletes/prunes use SQLite secure_delete + VACUUM.
"""

import hashlib
import hmac
import json
import stat
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from .audit import AuditLog
from .conversations import ConversationError, ConversationStore
from .db import Database, utc_now
from .memory import MemoryError, MemoryStore
from .privacy import (
    file_mode,
    is_owner_only,
    mode_string,
    write_private_json,
)

DATA_EXPORT_SCHEMA = "sakura.data-export/v1"


class DataError(ValueError):
    def __init__(self, message: str, *, code: str = "data_error"):
        super().__init__(message)
        self.code = code


def _bundle_digest(bundle: dict[str, Any]) -> str:
    body = {key: value for key, value in bundle.items() if key != "integrity"}
    canonical = json.dumps(
        body, sort_keys=True, ensure_ascii=False, separators=(",", ":")
    ).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()


def _memory_key(entry: dict[str, Any]) -> tuple[Any, ...]:
    return (
        entry.get("scope"),
        entry.get("project_path"),
        entry.get("content"),
        entry.get("sensitivity", "normal"),
        entry.get("expires_at"),
    )


class DataManager:
    def __init__(
        self,
        db: Database,
        paths,
        memory: MemoryStore,
        conversations: ConversationStore,
        audit: AuditLog,
        *,
        conversation_retention_days: int = 0,
    ):
        self.db = db
        self.paths = paths
        self.memory = memory
        self.conversations = conversations
        self.audit = audit
        self.conversation_retention_days = int(conversation_retention_days)

    # ------------------------------------------------------------------
    # export / bundle validation

    def export_data(self, *, include_sensitive: bool = False) -> dict[str, Any]:
        memories = self.memory.export_data(include_sensitive=include_sensitive)
        conversations = self.conversations.export_data()
        bundle: dict[str, Any] = {
            "schema_version": DATA_EXPORT_SCHEMA,
            "exported_at": utc_now(),
            "include_sensitive": bool(include_sensitive),
            "omitted_sensitive_memories": memories["omitted_sensitive"],
            "omitted_expired_memories": memories["omitted_expired"],
            "memories": memories["memories"],
            "conversations": conversations["conversations"],
        }
        bundle["integrity"] = {
            "algorithm": "sha256",
            "digest": _bundle_digest(bundle),
        }
        return bundle

    def export_to(self, path: str | Path, *, include_sensitive: bool = False) -> Path:
        return write_private_json(path, self.export_data(include_sensitive=include_sensitive))

    def _validate_bundle(self, payload: Any) -> dict[str, Any]:
        if not isinstance(payload, dict):
            raise DataError("data export must be a JSON object", code="backup_schema")
        if payload.get("schema_version") != DATA_EXPORT_SCHEMA:
            raise DataError(
                f"unsupported data export schema: {payload.get('schema_version')!r}",
                code="backup_schema",
            )
        integrity = payload.get("integrity")
        if (
            not isinstance(integrity, dict)
            or integrity.get("algorithm") != "sha256"
            or not isinstance(integrity.get("digest"), str)
        ):
            raise DataError("data export is missing its SHA-256 integrity digest", code="backup_integrity")
        expected = _bundle_digest(payload)
        if not hmac.compare_digest(expected, integrity["digest"].lower()):
            raise DataError("data export checksum mismatch (file was modified or corrupt)", code="backup_checksum")
        memories_raw = payload.get("memories")
        conversations_raw = payload.get("conversations")
        if not isinstance(memories_raw, list) or not isinstance(conversations_raw, list):
            raise DataError("data export requires memories and conversations lists", code="backup_invalid_entry")
        try:
            memories = [
                self.memory.normalize_entry(
                    raw, default_source="export", require_timestamps=True
                )
                for raw in memories_raw
            ]
        except MemoryError as exc:
            raise DataError(f"invalid memory entry: {exc}", code="backup_invalid_entry") from exc
        conversations: list[dict[str, Any]] = []
        seen_ids: set[str] = set()
        try:
            for raw in conversations_raw:
                normalized = self.conversations.normalize_conversation_entry(raw)
                if normalized["conversation_id"] in seen_ids:
                    raise DataError(
                        f"duplicate conversation_id in bundle: {normalized['conversation_id']}",
                        code="backup_invalid_entry",
                    )
                seen_ids.add(normalized["conversation_id"])
                conversations.append(normalized)
        except ConversationError as exc:
            raise DataError(f"invalid conversation entry: {exc}", code="backup_invalid_entry") from exc
        return {
            "schema_version": DATA_EXPORT_SCHEMA,
            "exported_at": payload.get("exported_at"),
            "include_sensitive": bool(payload.get("include_sensitive", False)),
            "omitted_sensitive_memories": int(payload.get("omitted_sensitive_memories") or 0),
            "omitted_expired_memories": int(payload.get("omitted_expired_memories") or 0),
            "memories": memories,
            "conversations": conversations,
        }

    def _load_bundle_file(self, path: str | Path) -> dict[str, Any]:
        p = Path(path).expanduser()
        try:
            payload = json.loads(p.read_text(encoding="utf-8"))
        except OSError as exc:
            raise DataError(f"could not read data export {p}: {exc}", code="backup_unreadable") from exc
        except json.JSONDecodeError as exc:
            raise DataError(f"data export {p} is not valid JSON", code="backup_invalid_json") from exc
        return self._validate_bundle(payload)

    # ------------------------------------------------------------------
    # restore

    def restore_from(
        self,
        path: str | Path,
        *,
        apply: bool = False,
        replace: bool = False,
        confirm_replace: bool = False,
    ) -> dict[str, Any]:
        p = Path(path).expanduser()
        warnings: list[dict[str, str]] = []
        try:
            mode = file_mode(p)
            if not is_owner_only(mode):
                warnings.append(
                    {
                        "code": "backup_permissions",
                        "message": f"backup file has mode {mode_string(mode)}; expected owner-only 0600",
                    }
                )
        except OSError:
            pass
        validated = self._load_bundle_file(p)
        if apply and replace and not confirm_replace:
            raise DataError(
                "replace restore requires --confirm-replace in addition to --replace --apply",
                code="replace_confirmation_required",
            )
        memories = validated["memories"]
        conversations = validated["conversations"]

        existing_memory_keys = {
            _memory_key(item)
            for item in self.memory.list(
                include_expired=True, include_sensitive=True, reveal_sensitive=True
            )
        }
        existing_conversation_ids = {
            item["conversation_id"]
            for item in self.conversations.list_conversations(limit=100000)
        }
        if replace:
            memories_to_add = list(memories)
            conversations_to_add = list(conversations)
        else:
            memories_to_add = [
                entry for entry in memories if _memory_key(entry) not in existing_memory_keys
            ]
            conversations_to_add = [
                entry
                for entry in conversations
                if entry["conversation_id"] not in existing_conversation_ids
            ]
        messages_to_add = sum(len(conv["messages"]) for conv in conversations_to_add)
        result: dict[str, Any] = {
            "file": str(p),
            "schema_version": DATA_EXPORT_SCHEMA,
            "mode": "replace" if replace else "merge",
            "applied": False,
            "include_sensitive": validated["include_sensitive"],
            "omitted_sensitive_memories": validated["omitted_sensitive_memories"],
            "omitted_expired_memories": validated["omitted_expired_memories"],
            "memories": {
                "in_bundle": len(memories),
                "to_add": len(memories_to_add),
                "skipped_existing": len(memories) - len(memories_to_add),
            },
            "conversations": {
                "in_bundle": len(conversations),
                "to_add": len(conversations_to_add),
                "skipped_existing": len(conversations) - len(conversations_to_add),
                "messages_to_add": messages_to_add,
            },
            "warnings": warnings,
        }
        if not apply:
            return result

        try:
            if replace:
                self.db.conn.execute("DELETE FROM conversations")
                self.db.conn.execute("DELETE FROM memories")
            for entry in memories_to_add:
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
            for conversation in conversations_to_add:
                for message in conversation["messages"]:
                    self.db.conn.execute(
                        """INSERT INTO conversations(
                               conversation_id, role, content, created_at, metadata_json
                           ) VALUES(?,?,?,?,?)""",
                        (
                            conversation["conversation_id"],
                            message["role"],
                            message["content"],
                            message["created_at"],
                            message["metadata_json"],
                        ),
                    )
            self.db.conn.commit()
        except Exception:
            self.db.conn.rollback()
            raise
        if replace:
            self.db.secure_vacuum()
        result["applied"] = True
        result["added"] = {
            "memories": len(memories_to_add),
            "conversations": len(conversations_to_add),
            "messages": messages_to_add,
        }
        return result

    # ------------------------------------------------------------------
    # prune / delete

    def prune(self, *, apply: bool = False) -> dict[str, Any]:
        current = datetime.now(timezone.utc)
        memories = self.memory.prune_expired(apply=False, now=current)
        days = self.conversation_retention_days
        if days > 0:
            cutoff = (current - timedelta(days=days)).isoformat(timespec="seconds")
            conversations = self.conversations.prune_before(cutoff, apply=False)
            conversations["enabled"] = True
        else:
            conversations = {
                "enabled": False,
                "cutoff": None,
                "messages": 0,
                "conversations": 0,
                "conversation_ids": [],
                "applied": False,
            }
        if apply:
            if memories["count"]:
                self.memory.prune_expired(apply=True, vacuum=False, now=current)
            if conversations["enabled"] and conversations["messages"]:
                self.conversations.prune_before(conversations["cutoff"], apply=True, vacuum=False)
            if memories["count"] or (
                conversations["enabled"] and conversations["messages"]
            ):
                self.db.secure_vacuum()
            memories["applied"] = True
            conversations["applied"] = bool(conversations["enabled"])
        return {
            "applied": bool(apply),
            "memories": memories,
            "conversations": conversations,
        }

    def delete(self, scope: str, *, apply: bool = False) -> dict[str, Any]:
        if scope not in ("memories", "conversations", "all"):
            raise DataError("scope must be memories, conversations or all")
        memories_count = int(
            self.db.conn.execute("SELECT COUNT(*) FROM memories").fetchone()[0]
        )
        conv_row = self.db.conn.execute(
            "SELECT COUNT(*), COUNT(DISTINCT conversation_id) FROM conversations"
        ).fetchone()
        messages_count = int(conv_row[0] or 0)
        conversations_count = int(conv_row[1] or 0)
        result = {
            "scope": scope,
            "applied": False,
            "memories": memories_count if scope in ("memories", "all") else 0,
            "conversations": conversations_count
            if scope in ("conversations", "all")
            else 0,
            "messages": messages_count if scope in ("conversations", "all") else 0,
        }
        if apply:
            try:
                if scope in ("memories", "all"):
                    self.db.conn.execute("DELETE FROM memories")
                if scope in ("conversations", "all"):
                    self.db.conn.execute("DELETE FROM conversations")
                self.db.conn.commit()
            except Exception:
                self.db.conn.rollback()
                raise
            if result["memories"] or result["messages"]:
                self.db.secure_vacuum()
            result["applied"] = True
        return result

    # ------------------------------------------------------------------
    # verification

    def verify_live(self) -> dict[str, Any]:
        errors: list[dict[str, str]] = []
        warnings: list[dict[str, str]] = []
        path_items: dict[str, dict[str, Any]] = {}
        candidates = [
            ("config_dir", self.paths.config_dir, True),
            ("data_dir", self.paths.data_dir, True),
            ("config_file", self.paths.config_file, False),
            ("database", self.paths.db_path, False),
            ("database_wal", Path(str(self.paths.db_path) + "-wal"), False),
            ("database_shm", Path(str(self.paths.db_path) + "-shm"), False),
        ]
        seen: set[str] = set()
        for label, raw_path, is_dir in candidates:
            path = Path(raw_path)
            key = str(path)
            if key in seen:
                continue
            seen.add(key)
            item: dict[str, Any] = {
                "path": key,
                "kind": "directory" if is_dir else "file",
                "exists": path.exists(),
                "mode": None,
                "ok": True,
            }
            if path.exists():
                try:
                    mode = stat.S_IMODE(path.stat().st_mode)
                    owner_only = is_owner_only(mode)
                    item["mode"] = mode_string(mode)
                    item["ok"] = owner_only
                    if label in ("config_dir", "data_dir"):
                        item["expected"] = "0700"
                    else:
                        item["expected"] = "0600"
                    if not owner_only:
                        errors.append(
                            {
                                "code": "storage_permissions",
                                "message": f"{label} {path} has mode {mode_string(mode)}; expected owner-only {item['expected']}",
                            }
                        )
                except OSError as exc:
                    item["ok"] = False
                    errors.append(
                        {
                            "code": "storage_unreadable",
                            "message": f"{label} {path}: {exc}",
                        }
                    )
            path_items[label] = item

        integrity_row = self.db.conn.execute("PRAGMA integrity_check").fetchone()
        integrity_value = integrity_row[0] if integrity_row else "unknown"
        integrity_ok = str(integrity_value).lower() == "ok"
        if not integrity_ok:
            errors.append(
                {
                    "code": "database_integrity",
                    "message": f"SQLite integrity_check reported {integrity_value!r}",
                }
            )
        secure_row = self.db.conn.execute("PRAGMA secure_delete").fetchone()
        secure_delete_on = bool(secure_row and int(secure_row[0]) == 1)
        if not secure_delete_on:
            errors.append(
                {
                    "code": "secure_delete_disabled",
                    "message": "SQLite secure_delete pragma is not enabled on this connection",
                }
            )
        memories_count = int(
            self.db.conn.execute("SELECT COUNT(*) FROM memories").fetchone()[0]
        )
        memories_fts = int(
            self.db.conn.execute("SELECT COUNT(*) FROM memories_fts").fetchone()[0]
        )
        conversations_messages = int(
            self.db.conn.execute("SELECT COUNT(*) FROM conversations").fetchone()[0]
        )
        conversations_fts = int(
            self.db.conn.execute("SELECT COUNT(*) FROM conversations_fts").fetchone()[0]
        )
        fts_ok = memories_count == memories_fts and conversations_messages == conversations_fts
        if not fts_ok:
            errors.append(
                {
                    "code": "fts_inconsistent",
                    "message": "FTS row counts do not match their source tables",
                }
            )
        audit_chain = self.audit.verify_chain()
        if not audit_chain.get("ok"):
            errors.append(
                {
                    "code": "audit_chain",
                    "message": "audit hash chain verification failed",
                }
            )
        active_memories = self.memory.count()
        sensitive_memories = int(
            self.db.conn.execute(
                "SELECT COUNT(*) FROM memories WHERE sensitivity = 'sensitive'"
            ).fetchone()[0]
        )
        report = {
            "ok": not errors,
            "checks": {
                "paths": {"ok": all(item["ok"] for item in path_items.values()), "items": path_items},
                "database": {
                    "ok": integrity_ok and secure_delete_on,
                    "integrity": str(integrity_value),
                    "secure_delete": secure_delete_on,
                },
                "fts": {
                    "ok": fts_ok,
                    "memories": {"table": memories_count, "fts": memories_fts},
                    "conversations": {
                        "table": conversations_messages,
                        "fts": conversations_fts,
                    },
                },
                "audit_chain": audit_chain,
            },
            "errors": errors,
            "warnings": warnings,
            "summary": {
                "memories_total": memories_count,
                "memories_active": active_memories,
                "memories_expired": memories_count - active_memories,
                "memories_sensitive": sensitive_memories,
                "messages": conversations_messages,
                "conversations": int(
                    self.db.conn.execute(
                        "SELECT COUNT(DISTINCT conversation_id) FROM conversations"
                    ).fetchone()[0]
                ),
            },
        }
        return report

    def verify_file(self, path: str | Path) -> dict[str, Any]:
        p = Path(path).expanduser()
        errors: list[dict[str, str]] = []
        warnings: list[dict[str, str]] = []
        checks: dict[str, Any] = {
            "permissions": {"ok": False, "mode": None, "expected": "0600"},
            "schema": {"ok": False},
            "integrity": {"ok": False, "algorithm": "sha256"},
            "entries": {"ok": False},
        }
        summary: dict[str, Any] = {}
        payload: Any = None
        try:
            mode = file_mode(p)
            checks["permissions"]["mode"] = mode_string(mode)
            checks["permissions"]["ok"] = is_owner_only(mode)
            if not is_owner_only(mode):
                errors.append(
                    {
                        "code": "backup_permissions",
                        "message": f"backup {p} has mode {mode_string(mode)}; expected owner-only 0600",
                    }
                )
        except OSError as exc:
            errors.append(
                {"code": "backup_unreadable", "message": f"could not stat backup {p}: {exc}"}
            )
            return {
                "ok": False,
                "file": str(p),
                "checks": checks,
                "errors": errors,
                "warnings": warnings,
                "summary": summary,
            }
        try:
            payload = json.loads(p.read_text(encoding="utf-8"))
        except OSError as exc:
            errors.append(
                {"code": "backup_unreadable", "message": f"could not read backup {p}: {exc}"}
            )
            return {
                "ok": False,
                "file": str(p),
                "checks": checks,
                "errors": errors,
                "warnings": warnings,
                "summary": summary,
            }
        except json.JSONDecodeError as exc:
            errors.append(
                {"code": "backup_invalid_json", "message": f"backup {p} is not valid JSON: {exc}"}
            )
            return {
                "ok": False,
                "file": str(p),
                "checks": checks,
                "errors": errors,
                "warnings": warnings,
                "summary": summary,
            }
        if isinstance(payload, dict) and payload.get("schema_version") == DATA_EXPORT_SCHEMA:
            checks["schema"]["ok"] = True
        try:
            validated = self._validate_bundle(payload)
        except DataError as exc:
            if exc.code == "backup_checksum":
                checks["schema"]["ok"] = True
            if exc.code == "backup_invalid_entry":
                checks["schema"]["ok"] = True
                checks["integrity"]["ok"] = True
            errors.append({"code": exc.code, "message": str(exc)})
        else:
            checks["schema"]["ok"] = True
            checks["integrity"]["ok"] = True
            checks["entries"]["ok"] = True
            summary = {
                "memories": len(validated["memories"]),
                "sensitive_memories": sum(
                    1
                    for item in validated["memories"]
                    if item.get("sensitivity") == "sensitive"
                ),
                "conversations": len(validated["conversations"]),
                "messages": sum(
                    len(conv["messages"]) for conv in validated["conversations"]
                ),
                "include_sensitive": validated["include_sensitive"],
                "omitted_sensitive_memories": validated["omitted_sensitive_memories"],
                "omitted_expired_memories": validated["omitted_expired_memories"],
            }
        return {
            "ok": not errors,
            "file": str(p),
            "checks": checks,
            "errors": errors,
            "warnings": warnings,
            "summary": summary,
        }
