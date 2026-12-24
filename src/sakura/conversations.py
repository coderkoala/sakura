"""Local conversation store, separate from explicit memory.

Conversations are retained until explicit delete/prune (or an opt-in retention command).
Deletes use SQLite secure_delete + VACUUM so removed content is not left in free pages.
"""

import json
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .db import Database, utc_now
from .privacy import write_private_json

CONVERSATION_EXPORT_SCHEMA = "sakura.conversations-export/v1"
ROLES = ("user", "assistant", "tool", "system")


class ConversationError(ValueError):
    pass


def _normalize_timestamp(value: Any, field: str = "timestamp") -> str:
    if not isinstance(value, str) or not value.strip():
        raise ConversationError(f"conversation {field} must be an ISO-8601 timestamp")
    text = value.strip()
    candidate = text[:-1] + "+00:00" if text.endswith("Z") else text
    try:
        parsed = datetime.fromisoformat(candidate)
    except ValueError as exc:
        raise ConversationError(
            f"conversation {field} is not a valid ISO-8601 timestamp"
        ) from exc
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc).isoformat(timespec="seconds")


class ConversationStore:
    def __init__(self, db: Database):
        self.db = db

    @staticmethod
    def new_id() -> str:
        return "conv_" + uuid.uuid4().hex[:16]

    def append(
        self,
        conversation_id: str,
        role: str,
        content: str,
        metadata: dict[str, Any] | None = None,
        *,
        created_at: str | None = None,
    ) -> int:
        if not conversation_id or not isinstance(conversation_id, str):
            raise ValueError("conversation_id is required")
        if role not in ROLES:
            raise ValueError(f"invalid conversation role: {role!r}")
        if not isinstance(content, str):
            content = json.dumps(content, ensure_ascii=False)
        timestamp = _normalize_timestamp(created_at) if created_at else utc_now()
        cur = self.db.conn.execute(
            "INSERT INTO conversations(conversation_id, role, content, created_at, metadata_json) VALUES(?,?,?,?,?)",
            (
                conversation_id,
                role,
                content,
                timestamp,
                json.dumps(metadata, ensure_ascii=False) if metadata else None,
            ),
        )
        self.db.conn.commit()
        return int(cur.lastrowid)

    def list_conversations(self, limit: int = 50) -> list[dict[str, Any]]:
        rows = self.db.conn.execute(
            """SELECT conversation_id, COUNT(*) AS messages, MIN(created_at) AS started_at,
                      MAX(created_at) AS last_at
               FROM conversations GROUP BY conversation_id ORDER BY last_at DESC LIMIT ?""",
            (int(limit),),
        ).fetchall()
        return [dict(row) for row in rows]

    def recent_questions(self, limit: int = 200) -> list[str]:
        """What the user asked lately, oldest first."""
        rows = self.db.conn.execute(
            "SELECT content FROM conversations WHERE role = 'user' ORDER BY id DESC LIMIT ?", (int(limit),)
        ).fetchall()
        return [row["content"] for row in reversed(rows)]

    def get_messages(self, conversation_id: str) -> list[dict[str, Any]]:
        rows = self.db.conn.execute(
            "SELECT id, conversation_id, role, content, created_at, metadata_json FROM conversations WHERE conversation_id = ? ORDER BY id",
            (conversation_id,),
        ).fetchall()
        messages = []
        for row in rows:
            item = dict(row)
            if item.get("metadata_json"):
                try:
                    item["metadata"] = json.loads(item["metadata_json"])
                except json.JSONDecodeError:
                    item["metadata"] = None
            messages.append(item)
        return messages

    def delete(self, conversation_id: str, *, vacuum: bool = True) -> int:
        cur = self.db.conn.execute(
            "DELETE FROM conversations WHERE conversation_id = ?", (conversation_id,)
        )
        self.db.conn.commit()
        count = int(cur.rowcount)
        if count and vacuum:
            self.db.secure_vacuum()
        return count

    def prune_before(
        self,
        cutoff: str,
        *,
        apply: bool = False,
        vacuum: bool = True,
    ) -> dict[str, Any]:
        cutoff_iso = _normalize_timestamp(cutoff, "cutoff")
        rows = self.db.conn.execute(
            """SELECT conversation_id, COUNT(*) AS messages
               FROM conversations WHERE created_at < ? GROUP BY conversation_id""",
            (cutoff_iso,),
        ).fetchall()
        messages = sum(int(row["messages"]) for row in rows)
        conversation_ids = [row["conversation_id"] for row in rows]
        if apply and messages:
            self.db.conn.execute(
                "DELETE FROM conversations WHERE created_at < ?", (cutoff_iso,)
            )
            self.db.conn.commit()
            if vacuum:
                self.db.secure_vacuum()
        return {
            "cutoff": cutoff_iso,
            "messages": messages,
            "conversations": len(conversation_ids),
            "conversation_ids": conversation_ids,
            "applied": bool(apply),
        }

    def normalize_conversation_entry(self, raw: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(raw, dict):
            raise ConversationError("invalid conversation entry")
        conversation_id = raw.get("conversation_id")
        if not isinstance(conversation_id, str) or not conversation_id.strip():
            raise ConversationError("conversation entry requires conversation_id")
        messages_raw = raw.get("messages")
        if not isinstance(messages_raw, list):
            raise ConversationError("conversation entry requires a messages list")
        messages: list[dict[str, Any]] = []
        for idx, raw_message in enumerate(messages_raw):
            if not isinstance(raw_message, dict):
                raise ConversationError(f"invalid message {idx} in conversation {conversation_id}")
            role = raw_message.get("role")
            if role not in ROLES:
                raise ConversationError(f"invalid role for message {idx} in conversation {conversation_id}")
            content = raw_message.get("content")
            if not isinstance(content, str):
                raise ConversationError(f"invalid content for message {idx} in conversation {conversation_id}")
            created_raw = raw_message.get("created_at")
            if created_raw is None:
                if raw_message.get("created_at") == "":
                    raise ConversationError("invalid created_at for conversation message")
                created_at = utc_now()
            else:
                created_at = _normalize_timestamp(created_raw, "message created_at")
            metadata_json = raw_message.get("metadata_json")
            metadata = raw_message.get("metadata")
            if metadata_json is None and isinstance(metadata, dict):
                metadata_json = json.dumps(metadata, ensure_ascii=False)
            if metadata_json is not None:
                if not isinstance(metadata_json, str):
                    raise ConversationError("message metadata_json must be a JSON string")
                try:
                    decoded_meta = json.loads(metadata_json)
                except json.JSONDecodeError as exc:
                    raise ConversationError("message metadata_json is not valid JSON") from exc
                if not isinstance(decoded_meta, dict):
                    raise ConversationError("message metadata_json must encode an object")
            messages.append(
                {
                    "role": role,
                    "content": content,
                    "created_at": created_at,
                    "metadata_json": metadata_json,
                }
            )
        return {"conversation_id": conversation_id.strip(), "messages": messages}

    def export_data(self, conversation_id: str | None = None) -> dict[str, Any]:
        if conversation_id:
            ids = [conversation_id]
        else:
            ids = [item["conversation_id"] for item in self.list_conversations(limit=100000)]
        return {
            "schema_version": CONVERSATION_EXPORT_SCHEMA,
            "exported_at": utc_now(),
            "conversations": [
                {"conversation_id": cid, "messages": self.get_messages(cid)} for cid in ids
            ],
        }

    def export_to(self, path: str | Path, conversation_id: str | None = None) -> Path:
        return write_private_json(path, self.export_data(conversation_id))


class MemoryConversationStore:
    """A conversation kept only in this process, for one live session; nothing is written to disk."""

    def __init__(self) -> None:
        self._messages: dict[str, list[dict[str, Any]]] = {}
        self._next_id = 1

    @staticmethod
    def new_id() -> str:
        return ConversationStore.new_id()

    def seed(self, conversation_id: str, messages: list[dict[str, Any]]) -> None:
        """Load an earlier saved conversation into memory so it can be continued for this process only."""
        self._messages[conversation_id] = [dict(message) for message in messages]
        for message in self._messages[conversation_id]:
            try:
                self._next_id = max(self._next_id, int(message.get("id") or 0) + 1)
            except (TypeError, ValueError):
                pass

    def append(
        self,
        conversation_id: str,
        role: str,
        content: str,
        metadata: dict[str, Any] | None = None,
        *,
        created_at: str | None = None,
    ) -> int:
        if not conversation_id or not isinstance(conversation_id, str):
            raise ValueError("conversation_id is required")
        if role not in ROLES:
            raise ValueError(f"invalid conversation role: {role!r}")
        if not isinstance(content, str):
            content = json.dumps(content, ensure_ascii=False)
        timestamp = _normalize_timestamp(created_at) if created_at else utc_now()
        metadata_json = json.dumps(metadata, ensure_ascii=False) if metadata else None
        row: dict[str, Any] = {
            "id": self._next_id,
            "conversation_id": conversation_id,
            "role": role,
            "content": content,
            "created_at": timestamp,
        }
        if metadata_json is not None:
            row["metadata_json"] = metadata_json
            row["metadata"] = metadata
        self._messages.setdefault(conversation_id, []).append(row)
        self._next_id += 1
        return int(row["id"])

    def get_messages(self, conversation_id: str) -> list[dict[str, Any]]:
        return [dict(row) for row in self._messages.get(conversation_id, [])]

    def list_conversations(self, limit: int = 50) -> list[dict[str, Any]]:
        items = []
        for conversation_id, rows in self._messages.items():
            if not rows:
                continue
            items.append(
                {
                    "conversation_id": conversation_id,
                    "messages": len(rows),
                    "started_at": min(row["created_at"] for row in rows),
                    "last_at": max(row["created_at"] for row in rows),
                }
            )
        items.sort(key=lambda item: item["last_at"], reverse=True)
        return items[: int(limit)]

    def recent_questions(self, limit: int = 200) -> list[str]:
        rows = [row for rows in self._messages.values() for row in rows if row["role"] == "user"]
        rows.sort(key=lambda row: row["id"])
        return [row["content"] for row in rows[-int(limit):]]

    def delete(self, conversation_id: str, *, vacuum: bool = True) -> int:
        return len(self._messages.pop(conversation_id, []))
