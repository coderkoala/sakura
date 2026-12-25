"""Exact-arguments approval store (single-use, expiring, digest-bound)."""

import json
import shlex
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from .db import Database, utc_now


class ApprovalError(RuntimeError):
    pass


def _expired(expires_at: str, now: datetime | None = None) -> bool:
    now = now or datetime.now(timezone.utc)
    try:
        exp = datetime.fromisoformat(expires_at)
    except ValueError:
        return True
    if exp.tzinfo is None:
        exp = exp.replace(tzinfo=timezone.utc)
    return now >= exp


def approve_command(approval_id: str, digest: str, preview: dict[str, Any] | None) -> str:
    """What to type in a shell to approve a request."""
    confirm = (preview or {}).get("confirm")
    return f"sakura approvals approve {approval_id} --digest {digest}" + (f" --confirm {shlex.quote(confirm)}" if confirm else "")


class ApprovalStore:
    def __init__(self, db: Database):
        self.db = db

    def _row(self, approval_id: str) -> dict[str, Any] | None:
        row = self.db.conn.execute(
            "SELECT * FROM approvals WHERE id = ?", (approval_id,)
        ).fetchone()
        return dict(row) if row else None

    def expire_stale(self) -> int:
        rows = self.db.conn.execute(
            "SELECT id, expires_at FROM approvals WHERE status IN ('pending','approved')"
        ).fetchall()
        now = datetime.now(timezone.utc)
        count = 0
        for row in rows:
            if _expired(row["expires_at"], now):
                cur = self.db.conn.execute(
                    "UPDATE approvals SET status='expired' WHERE id=? AND status IN ('pending','approved')",
                    (row["id"],),
                )
                count += cur.rowcount
        if count:
            self.db.conn.commit()
        return count

    def create_request(
        self,
        *,
        capability_id: str,
        args: dict[str, Any],
        digest: str,
        actor: str,
        source: str,
        preview: dict[str, Any],
        ttl_seconds: int = 600,
    ) -> dict[str, Any]:
        now = datetime.now(timezone.utc)
        approval_id = "apr_" + uuid.uuid4().hex[:16]
        created = now.isoformat(timespec="seconds")
        expires = (now + timedelta(seconds=ttl_seconds)).isoformat(timespec="seconds")
        self.db.conn.execute(
            """INSERT INTO approvals(id, capability_id, args_json, args_digest, actor, source,
                   preview_json, status, created_at, expires_at)
               VALUES(?,?,?,?,?,?,?,'pending',?,?)""",
            (
                approval_id,
                capability_id,
                json.dumps(args, sort_keys=True, ensure_ascii=False),
                digest,
                actor,
                source,
                json.dumps(preview, sort_keys=True, ensure_ascii=False),
                created,
                expires,
            ),
        )
        self.db.conn.commit()
        return self.get(approval_id)

    def get(self, approval_id: str) -> dict[str, Any]:
        row = self._row(approval_id)
        if row is None:
            raise ApprovalError(f"unknown approval request: {approval_id}")
        return self._decode(row)

    def _decode(self, row: dict[str, Any]) -> dict[str, Any]:
        out = dict(row)
        for key in ("args_json", "preview_json"):
            try:
                out[key.replace("_json", "")] = json.loads(out.pop(key))
            except (KeyError, json.JSONDecodeError):
                out[key.replace("_json", "")] = None
        return out

    def list(self, status: str | None = None) -> list[dict[str, Any]]:
        self.expire_stale()
        if status:
            rows = self.db.conn.execute(
                "SELECT * FROM approvals WHERE status = ? ORDER BY created_at, id", (status,)
            ).fetchall()
        else:
            rows = self.db.conn.execute(
                "SELECT * FROM approvals ORDER BY created_at, id"
            ).fetchall()
        return [self._decode(dict(r)) for r in rows]

    def approve(
        self, approval_id: str, digest: str, *, confirm: str = "", reason: str | None = None
    ) -> dict[str, Any]:
        """`confirm` is what the user typed when the preview asks for more than a yes, such as a host's name."""
        row = self._row(approval_id)
        if row is None:
            raise ApprovalError(f"unknown approval request: {approval_id}")
        if row["status"] != "pending":
            raise ApprovalError(f"approval {approval_id} is {row['status']}, not pending")
        if _expired(row["expires_at"]):
            self.db.conn.execute(
                "UPDATE approvals SET status='expired' WHERE id=?", (approval_id,)
            )
            self.db.conn.commit()
            raise ApprovalError(f"approval {approval_id} expired")
        if digest != row["args_digest"]:
            raise ApprovalError(
                f"approval digest mismatch: supplied {digest} does not match exact arguments digest {row['args_digest']}"
            )
        wanted = (json.loads(row["preview_json"]) or {}).get("confirm")
        if wanted and confirm != wanted:
            raise ApprovalError(f"this changes production: approving it takes typing {wanted!r}")
        now = utc_now()
        cur = self.db.conn.execute(
            """UPDATE approvals SET status='approved', decided_at=?, reason=?
               WHERE id=? AND status='pending' AND args_digest=?""",
            (now, reason, approval_id, digest),
        )
        self.db.conn.commit()
        if cur.rowcount != 1:
            raise ApprovalError(f"approval {approval_id} could not be approved")
        return self.get(approval_id)

    def deny(self, approval_id: str, digest: str) -> dict[str, Any]:
        row = self._row(approval_id)
        if row is None:
            raise ApprovalError(f"unknown approval request: {approval_id}")
        if row["status"] != "pending":
            raise ApprovalError(f"approval {approval_id} is {row['status']}, not pending")
        if digest != row["args_digest"]:
            raise ApprovalError("approval digest mismatch")
        now = utc_now()
        self.db.conn.execute(
            "UPDATE approvals SET status='denied', decided_at=? WHERE id=? AND status='pending'",
            (now, approval_id),
        )
        self.db.conn.commit()
        return self.get(approval_id)

    def withdraw(self, approval_id: str, reason: str) -> None:
        """Take back an approval that was not used."""
        self.db.conn.execute(
            "UPDATE approvals SET status='expired', reason=? WHERE id=? AND status IN ('pending','approved')",
            (reason, approval_id),
        )
        self.db.conn.commit()

    def consume(
        self, approval_id: str, capability_id: str, digest: str, *,
        job_id: str | None = None, reuse_job: bool = False,
    ) -> dict[str, Any]:
        row = self._row(approval_id)
        if row is None:
            raise ApprovalError(f"unknown approval request: {approval_id}")
        if (
            reuse_job
            and job_id
            and row["status"] == "used"
            and row.get("used_by_job") == job_id
        ):
            if row["capability_id"] != capability_id:
                raise ApprovalError(
                    f"approval {approval_id} is for capability {row['capability_id']!r}, not {capability_id!r}"
                )
            if row["args_digest"] != digest:
                raise ApprovalError(
                    f"approval {approval_id} digest does not match these exact arguments"
                )
            if _expired(row["expires_at"]):
                raise ApprovalError(f"approval {approval_id} expired")
            return row
        if row["status"] != "approved":
            raise ApprovalError(
                f"approval {approval_id} is not approved (status={row['status']})"
            )
        if row["capability_id"] != capability_id:
            raise ApprovalError(
                f"approval {approval_id} is for capability {row['capability_id']!r}, not {capability_id!r}"
            )
        if row["args_digest"] != digest:
            raise ApprovalError(
                f"approval {approval_id} digest does not match these exact arguments"
            )
        if _expired(row["expires_at"]):
            self.db.conn.execute(
                "UPDATE approvals SET status='expired' WHERE id=? AND status='approved'",
                (approval_id,),
            )
            self.db.conn.commit()
            raise ApprovalError(f"approval {approval_id} expired")
        now = utc_now()
        cur = self.db.conn.execute(
            """UPDATE approvals SET status='used', used_at=?, used_by_job=?
               WHERE id=? AND status='approved' AND capability_id=? AND args_digest=?""",
            (now, job_id, approval_id, capability_id, digest),
        )
        self.db.conn.commit()
        if cur.rowcount != 1:
            raise ApprovalError(f"approval {approval_id} was already used or changed")
        return self.get(approval_id)
