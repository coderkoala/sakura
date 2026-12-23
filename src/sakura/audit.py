"""Independent hash-chained execution audit records."""

import hashlib
import json
from typing import Any

from .db import Database


class AuditError(RuntimeError):
    pass


AUDIT_FIELDS = [
    "request_id",
    "capability_id",
    "args_digest",
    "args_json",
    "actor",
    "source",
    "policy_decision",
    "approval_id",
    "started_at",
    "finished_at",
    "status",
    "exit_code",
    "verification_json",
    "output_summary",
    "details_json",
]


def _canonical(payload: dict[str, Any]) -> str:
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str)


class AuditLog:
    def __init__(self, db: Database):
        self.db = db

    def append(self, **fields: Any) -> tuple[int, str]:
        missing = [f for f in AUDIT_FIELDS if f not in fields]
        for name in missing:
            fields[name] = None
        conn = self.db.conn
        # The lock comes before the last record is read. Two writers that build on the same one would break the chain.
        alone = not conn.in_transaction  # a transaction that has written already holds that lock
        if alone:
            conn.execute("BEGIN IMMEDIATE")
        try:
            row = conn.execute(
                "SELECT record_hash FROM execution_records ORDER BY id DESC LIMIT 1"
            ).fetchone()
            prev_hash = row["record_hash"] if row else "0" * 64
            payload = {name: fields.get(name) for name in AUDIT_FIELDS}
            payload["prev_hash"] = prev_hash
            record_hash = hashlib.sha256(_canonical(payload).encode("utf-8")).hexdigest()
            values = [fields.get(name) for name in AUDIT_FIELDS]
            cur = conn.execute(
                f"""INSERT INTO execution_records({', '.join(AUDIT_FIELDS)}, prev_hash, record_hash)
                    VALUES({', '.join('?' for _ in AUDIT_FIELDS)}, ?, ?)""",
                values + [prev_hash, record_hash],
            )
        except BaseException:
            if alone:
                conn.rollback()
            raise
        conn.commit()
        return int(cur.lastrowid), record_hash

    def list(self, limit: int = 50) -> list[dict[str, Any]]:
        rows = self.db.conn.execute(
            "SELECT * FROM execution_records ORDER BY id DESC LIMIT ?", (int(limit),)
        ).fetchall()
        records = []
        for row in rows:
            item = dict(row)
            for key in ("verification_json", "details_json"):
                raw = item.get(key)
                try:
                    item[key.replace("_json", "")] = json.loads(raw) if raw else None
                except (TypeError, json.JSONDecodeError):
                    item[key.replace("_json", "")] = raw
            records.append(item)
        return records

    def get(self, record_id: int) -> dict[str, Any] | None:
        row = self.db.conn.execute(
            "SELECT * FROM execution_records WHERE id = ?", (int(record_id),)
        ).fetchone()
        if row is None:
            return None
        item = dict(row)
        for key in ("verification_json", "details_json"):
            raw = item.get(key)
            try:
                item[key.replace("_json", "")] = json.loads(raw) if raw else None
            except (TypeError, json.JSONDecodeError):
                item[key.replace("_json", "")] = raw
        return item

    def run_for_approval(self, approval_id: str) -> dict[str, Any] | None:
        """The run that used this approval, if there was one."""
        row = self.db.conn.execute(
            """SELECT * FROM execution_records
               WHERE approval_id = ? AND status NOT IN ('approval_required', 'approval_invalid')
               ORDER BY id DESC LIMIT 1""",
            (approval_id,),
        ).fetchone()
        return dict(row) if row else None

    def verify_chain(self) -> dict[str, Any]:
        rows = self.db.conn.execute(
            "SELECT * FROM execution_records ORDER BY id ASC"
        ).fetchall()
        expected_prev = "0" * 64
        count = 0
        for row in rows:
            item = dict(row)
            stored = item.pop("record_hash")
            prev_stored = item.get("prev_hash")
            if prev_stored != expected_prev:
                return {
                    "ok": False,
                    "records": count,
                    "first_bad_id": item.get("id"),
                    "message": "previous-hash linkage mismatch",
                }
            payload = {name: item.get(name) for name in AUDIT_FIELDS}
            payload["prev_hash"] = prev_stored
            computed = hashlib.sha256(_canonical(payload).encode("utf-8")).hexdigest()
            if computed != stored:
                return {
                    "ok": False,
                    "records": count,
                    "first_bad_id": item.get("id"),
                    "message": "record hash mismatch (tampering detected)",
                }
            expected_prev = stored
            count += 1
        return {
            "ok": True,
            "records": count,
            "first_bad_id": None,
            "message": "audit hash chain intact",
        }
