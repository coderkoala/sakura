"""Persistent named sessions: capability ceilings, call budgets and rate limits.

All limits are opt-in/unlimited by default. Enforcement is external to models and narrows
(never expands) global policy/approval/verification. Named sessions, cumulative usage and
sliding-window rate events live in SQLite so ceilings/budgets survive restarts; durable
tasks store a policy snapshot at creation so their ceiling and task budget cannot be
bypassed later.
"""

from __future__ import annotations

import json
import os
import re
import time
from typing import Any

from .db import Database, utc_now

SESSION_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$")
MUTATING_RISKS = frozenset(
    {"modify", "destructive", "privileged", "external", "irreversible"}
)


class SessionError(ValueError):
    pass


class SessionLimitError(SessionError):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def _nonneg_int(name: str, value: Any) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise SessionError(f"{name} must be a non-negative integer")
    return int(value)


def _normalize_allowed(allowed_capabilities: Any) -> list[str] | None:
    if allowed_capabilities is None:
        return None
    if not isinstance(allowed_capabilities, (list, tuple, set)):
        raise SessionError("allowed_capabilities must be a list of capability ids")
    values: list[str] = []
    for item in allowed_capabilities:
        if not isinstance(item, str) or not item.strip():
            raise SessionError("allowed capability ids must be non-empty strings")
        if item.strip() not in values:
            values.append(item.strip())
    return sorted(values)  # an empty list allows nothing; only None means no limit


class SessionManager:
    def __init__(self, db: Database, *, override_name: str | None = None):
        self.db = db
        self.override_name = override_name

    # ---- row helpers -----------------------------------------------------

    def exists(self, name: str) -> bool:
        row = self.db.conn.execute(
            "SELECT 1 FROM sessions WHERE name = ?", (name,)
        ).fetchone()
        return row is not None

    def _decode(self, row) -> dict[str, Any]:
        item = dict(row)
        raw_allowed = item.pop("allowed_capabilities_json", None)
        try:
            item["allowed_capabilities"] = _normalize_allowed(None if raw_allowed is None else json.loads(raw_allowed))
        except (SessionError, TypeError, json.JSONDecodeError):
            item["allowed_capabilities"] = []  # a limit that cannot be read is not the absence of one
        for key in (
            "max_model_calls_per_ask",
            "max_tool_calls_per_ask",
            "max_mutating_calls_per_ask",
            "max_task_calls",
            "rate_window_seconds",
            "max_model_calls_per_window",
            "max_tool_calls_per_window",
            "max_mutating_calls_per_window",
        ):
            item[key] = int(item.get(key) or 0)
        item["usage"] = {
            "model_calls": int(item.pop("usage_model_calls", 0) or 0),
            "tool_calls": int(item.pop("usage_tool_calls", 0) or 0),
            "mutating_calls": int(item.pop("usage_mutating_calls", 0) or 0),
        }
        window = max(1, item["rate_window_seconds"])
        since = time.time() - window
        counts = {"model": 0, "tool": 0, "mutating": 0}
        for rate_row in self.db.conn.execute(
            """SELECT kind, COUNT(*) AS count FROM session_rate_events
               WHERE session_name = ? AND ts >= ? GROUP BY kind""",
            (item["name"], since),
        ).fetchall():
            counts[str(rate_row["kind"])] = int(rate_row["count"])
        item["rate_window_usage"] = counts
        return item

    def _raw(self, name: str) -> dict[str, Any]:
        row = self.db.conn.execute(
            """SELECT s.*,
                      u.model_calls AS usage_model_calls,
                      u.tool_calls AS usage_tool_calls,
                      u.mutating_calls AS usage_mutating_calls
               FROM sessions s
               LEFT JOIN session_usage u ON u.name = s.name
               WHERE s.name = ?""",
            (name,),
        ).fetchone()
        if row is None:
            raise SessionError(f"session not found: {name}")
        return self._decode(row)

    def _try_get(self, name: str | None) -> dict[str, Any] | None:
        if not name:
            return None
        try:
            return self._raw(name)
        except SessionError:
            return None

    def get(self, name: str) -> dict[str, Any]:
        return self._raw(name)

    def _pointer(self) -> str | None:
        row = self.db.conn.execute(
            "SELECT value FROM session_state WHERE key = 'current'"
        ).fetchone()
        if row is None:
            return None
        name = row["value"]
        if not self.exists(name):
            return None
        return name

    def selected_explicit(self) -> str | None:
        return self.override_name or os.environ.get("SAKURA_SESSION") or None

    def current_name(self) -> str | None:
        explicit = self.selected_explicit()
        if explicit:
            if not self.exists(explicit):
                raise SessionError(f"session not found: {explicit}")
            return explicit
        return self._pointer()

    def current(self) -> dict[str, Any] | None:
        name = self.current_name()
        return self._raw(name) if name else None

    def list(self) -> list[dict[str, Any]]:
        rows = self.db.conn.execute(
            "SELECT name FROM sessions ORDER BY name ASC"
        ).fetchall()
        try:
            selected = self.current_name()
        except SessionError:
            selected = self.selected_explicit()
        result = []
        for row in rows:
            item = self._raw(row["name"])
            item["current"] = row["name"] == selected
            result.append(item)
        return result

    # ---- mutations -------------------------------------------------------

    def create(
        self,
        name: str,
        *,
        allowed_capabilities: list[str] | tuple[str, ...] | None = None,
        max_model_calls_per_ask: int = 0,
        max_tool_calls_per_ask: int = 0,
        max_mutating_calls_per_ask: int = 0,
        max_task_calls: int = 0,
        rate_window_seconds: int = 60,
        max_model_calls_per_window: int = 0,
        max_tool_calls_per_window: int = 0,
        max_mutating_calls_per_window: int = 0,
        use: bool = True,
    ) -> dict[str, Any]:
        if not isinstance(name, str) or not SESSION_NAME_RE.fullmatch(name):
            raise SessionError(
                "session name must start alphanumeric and use letters/digits/._- (max 64)"
            )
        allowed = _normalize_allowed(allowed_capabilities)
        values = {
            "max_model_calls_per_ask": _nonneg_int(
                "max_model_calls_per_ask", max_model_calls_per_ask
            ),
            "max_tool_calls_per_ask": _nonneg_int(
                "max_tool_calls_per_ask", max_tool_calls_per_ask
            ),
            "max_mutating_calls_per_ask": _nonneg_int(
                "max_mutating_calls_per_ask", max_mutating_calls_per_ask
            ),
            "max_task_calls": _nonneg_int("max_task_calls", max_task_calls),
            "rate_window_seconds": _nonneg_int(
                "rate_window_seconds", rate_window_seconds
            ),
            "max_model_calls_per_window": _nonneg_int(
                "max_model_calls_per_window", max_model_calls_per_window
            ),
            "max_tool_calls_per_window": _nonneg_int(
                "max_tool_calls_per_window", max_tool_calls_per_window
            ),
            "max_mutating_calls_per_window": _nonneg_int(
                "max_mutating_calls_per_window", max_mutating_calls_per_window
            ),
        }
        if values["rate_window_seconds"] < 1:
            raise SessionError("rate_window_seconds must be >= 1")
        if self.exists(name):
            raise SessionError(f"session already exists: {name}")
        now = utc_now()
        try:
            self.db.conn.execute(
                """INSERT INTO sessions(
                       name, allowed_capabilities_json,
                       max_model_calls_per_ask, max_tool_calls_per_ask,
                       max_mutating_calls_per_ask, max_task_calls,
                       rate_window_seconds,
                       max_model_calls_per_window, max_tool_calls_per_window,
                       max_mutating_calls_per_window, created_at, updated_at
                   ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    name,
                    json.dumps(allowed) if allowed is not None else None,
                    values["max_model_calls_per_ask"],
                    values["max_tool_calls_per_ask"],
                    values["max_mutating_calls_per_ask"],
                    values["max_task_calls"],
                    values["rate_window_seconds"],
                    values["max_model_calls_per_window"],
                    values["max_tool_calls_per_window"],
                    values["max_mutating_calls_per_window"],
                    now,
                    now,
                ),
            )
            self.db.conn.execute(
                """INSERT INTO session_usage(name, model_calls, tool_calls, mutating_calls, updated_at)
                   VALUES(?,0,0,0,?)""",
                (name, now),
            )
            self.db.conn.commit()
        except Exception:
            self.db.conn.rollback()
            raise
        if use:
            self.set_current(name)
        return self.get(name)

    def set_current(self, name: str | None) -> dict[str, Any] | None:
        if name is None:
            self.db.conn.execute(
                "DELETE FROM session_state WHERE key = 'current'"
            )
            self.db.conn.commit()
            return None
        if not isinstance(name, str) or not name.strip():
            raise SessionError("session name must be non-empty")
        if not self.exists(name):
            raise SessionError(f"session not found: {name}")
        self.db.conn.execute(
            """INSERT INTO session_state(key, value) VALUES('current', ?)
               ON CONFLICT(key) DO UPDATE SET value = excluded.value""",
            (name,),
        )
        self.db.conn.commit()
        return self.get(name)

    def reset(self, name: str | None = None) -> dict[str, Any]:
        target = name or self.current_name()
        if not target:
            raise SessionError("no active session to reset")
        if not self.exists(target):
            raise SessionError(f"session not found: {target}")
        now = utc_now()
        try:
            self.db.conn.execute(
                "DELETE FROM session_rate_events WHERE session_name = ?", (target,)
            )
            self.db.conn.execute(
                """UPDATE session_usage
                   SET model_calls=0, tool_calls=0, mutating_calls=0, updated_at=?
                   WHERE name = ?""",
                (now, target),
            )
            self.db.conn.commit()
        except Exception:
            self.db.conn.rollback()
            raise
        return self.get(target)

    def delete(self, name: str) -> bool:
        if not self.exists(name):
            raise SessionError(f"session not found: {name}")
        pointer = self._pointer()
        try:
            self.db.conn.execute("DELETE FROM sessions WHERE name = ?", (name,))
            if pointer == name:
                self.db.conn.execute(
                    "DELETE FROM session_state WHERE key = 'current'"
                )
            self.db.conn.commit()
        except Exception:
            self.db.conn.rollback()
            raise
        return True

    # ---- snapshots / runtimes -------------------------------------------

    def has_restrictions(self, record: dict[str, Any]) -> bool:
        if record.get("allowed_capabilities") is not None:
            return True
        for key in (
            "max_model_calls_per_ask",
            "max_tool_calls_per_ask",
            "max_mutating_calls_per_ask",
            "max_task_calls",
            "max_model_calls_per_window",
            "max_tool_calls_per_window",
            "max_mutating_calls_per_window",
        ):
            if int(record.get(key) or 0) > 0:
                return True
        return False

    def snapshot_for_current(self) -> dict[str, Any] | None:
        record = self.current()
        if record is None:
            return None
        return {
            "source_session": record["name"],
            "allowed_capabilities": record["allowed_capabilities"],
            "max_task_calls": int(record["max_task_calls"]),
        }

    @staticmethod
    def _runtime_policy(record: dict[str, Any] | None) -> dict[str, Any]:
        if record is None:
            return {
                "rate_window_seconds": 60,
                "max_model_calls_per_window": 0,
                "max_tool_calls_per_window": 0,
                "max_mutating_calls_per_window": 0,
            }
        return {
            "rate_window_seconds": int(record["rate_window_seconds"]),
            "max_model_calls_per_window": int(record["max_model_calls_per_window"]),
            "max_tool_calls_per_window": int(record["max_tool_calls_per_window"]),
            "max_mutating_calls_per_window": int(
                record["max_mutating_calls_per_window"]
            ),
        }

    def runtime_for_ask(self) -> "SessionRuntime | None":
        record = self.current()
        if record is None:
            return None
        return SessionRuntime(
            self,
            session_name=record["name"],
            allowed_capabilities=record["allowed_capabilities"],
            max_model_calls_per_ask=record["max_model_calls_per_ask"],
            max_tool_calls_per_ask=record["max_tool_calls_per_ask"],
            max_mutating_calls_per_ask=record["max_mutating_calls_per_ask"],
            max_task_calls=0,
            task_id=None,
            apply_ask_budgets=True,
            **self._runtime_policy(record),
        )

    def runtime_for_single(self) -> "SessionRuntime | None":
        return self.runtime_for_ask()

    def runtime_for_task(
        self, snapshot: dict[str, Any] | None, task_id: str
    ) -> "SessionRuntime | None":
        current = self.current()
        source_name = snapshot.get("source_session") if isinstance(snapshot, dict) else None
        source_record = self._try_get(source_name)
        persist_record = current or source_record
        allowed_sets: list[set[str]] = []
        if isinstance(snapshot, dict) and snapshot.get("allowed_capabilities") is not None:
            allowed_sets.append(set(snapshot["allowed_capabilities"]))
        if current is not None and current.get("allowed_capabilities") is not None:
            allowed_sets.append(set(current["allowed_capabilities"]))
        allowed: set[str] | None = None
        if allowed_sets:
            allowed = set.intersection(*allowed_sets)
        if isinstance(snapshot, dict):
            max_task_calls = int(snapshot.get("max_task_calls") or 0)
        elif current is not None:
            max_task_calls = int(current.get("max_task_calls") or 0)
        else:
            max_task_calls = 0
        if persist_record is None and allowed is None and max_task_calls == 0:
            return None
        return SessionRuntime(
            self,
            session_name=persist_record["name"] if persist_record else None,
            allowed_capabilities=sorted(allowed) if allowed is not None else None,
            max_model_calls_per_ask=0,
            max_tool_calls_per_ask=0,
            max_mutating_calls_per_ask=0,
            max_task_calls=max_task_calls,
            task_id=task_id,
            apply_ask_budgets=False,
            **self._runtime_policy(persist_record),
        )

    def runtime_for_job(self, snapshot: dict[str, Any] | None) -> "SessionRuntime | None":
        current = self.current()
        source_name = snapshot.get("source_session") if isinstance(snapshot, dict) else None
        source_record = self._try_get(source_name)
        persist_record = current or source_record
        allowed_sets: list[set[str]] = []
        if isinstance(snapshot, dict) and snapshot.get("allowed_capabilities") is not None:
            allowed_sets.append(set(snapshot["allowed_capabilities"]))
        if current is not None and current.get("allowed_capabilities") is not None:
            allowed_sets.append(set(current["allowed_capabilities"]))
        allowed: set[str] | None = None
        if allowed_sets:
            allowed = set.intersection(*allowed_sets)
        if persist_record is None and allowed is None:
            return None
        return SessionRuntime(
            self,
            session_name=persist_record["name"] if persist_record else None,
            allowed_capabilities=sorted(allowed) if allowed is not None else None,
            max_model_calls_per_ask=0,
            max_tool_calls_per_ask=0,
            max_mutating_calls_per_ask=0,
            max_task_calls=0,
            task_id=None,
            apply_ask_budgets=False,
            **self._runtime_policy(persist_record),
        )


class SessionRuntime:
    def __init__(
        self,
        manager: SessionManager,
        *,
        session_name: str | None,
        allowed_capabilities: list[str] | set[str] | None,
        max_model_calls_per_ask: int = 0,
        max_tool_calls_per_ask: int = 0,
        max_mutating_calls_per_ask: int = 0,
        max_task_calls: int = 0,
        rate_window_seconds: int = 60,
        max_model_calls_per_window: int = 0,
        max_tool_calls_per_window: int = 0,
        max_mutating_calls_per_window: int = 0,
        task_id: str | None = None,
        apply_ask_budgets: bool = True,
    ):
        self.manager = manager
        self.db = manager.db
        self.session_name = session_name
        self.allowed_capabilities = (
            set(allowed_capabilities) if allowed_capabilities is not None else None
        )
        self.max_model_calls_per_ask = int(max_model_calls_per_ask)
        self.max_tool_calls_per_ask = int(max_tool_calls_per_ask)
        self.max_mutating_calls_per_ask = int(max_mutating_calls_per_ask)
        self.max_task_calls = int(max_task_calls)
        self.rate_window_seconds = max(1, int(rate_window_seconds))
        self.max_model_calls_per_window = int(max_model_calls_per_window)
        self.max_tool_calls_per_window = int(max_tool_calls_per_window)
        self.max_mutating_calls_per_window = int(max_mutating_calls_per_window)
        self.task_id = task_id
        self.apply_ask_budgets = bool(apply_ask_budgets)
        self.model_calls = 0
        self.tool_calls = 0
        self.mutating_calls = 0

    def allows(self, capability_id: str) -> bool:
        return (
            self.allowed_capabilities is None
            or capability_id in self.allowed_capabilities
        )

    def check_capability_allowed(self, capability_id: str) -> None:
        if not self.allows(capability_id):
            raise SessionLimitError(
                "capability_not_allowed",
                f"capability {capability_id!r} is not allowed by session ceiling"
                + (f" ({self.session_name})" if self.session_name else ""),
            )

    def _rate_count(self, kind: str) -> int:
        if not self.session_name:
            return 0
        since = time.time() - self.rate_window_seconds
        row = self.db.conn.execute(
            """SELECT COUNT(*) FROM session_rate_events
               WHERE session_name = ? AND kind = ? AND ts >= ?""",
            (self.session_name, kind, since),
        ).fetchone()
        return int(row[0] if row else 0)

    def _check_rate(self, kind: str, limit: int, label: str) -> None:
        if limit <= 0 or not self.session_name:
            return
        count = self._rate_count(kind)
        if count >= limit:
            raise SessionLimitError(
                "rate_limited",
                f"session {self.session_name!r} {label} rate limit exceeded "
                f"({count}/{limit} per {self.rate_window_seconds}s)",
            )

    def _task_used(self) -> int:
        if not self.task_id:
            return 0
        row = self.db.conn.execute(
            "SELECT calls_used FROM tasks WHERE id = ?", (self.task_id,)
        ).fetchone()
        return int(row[0] if row else 0)

    def check_capability_available(
        self, capability_id: str, *, mutating: bool = False
    ) -> None:
        self.check_capability_allowed(capability_id)
        if self.apply_ask_budgets:
            if (
                self.max_tool_calls_per_ask > 0
                and self.tool_calls >= self.max_tool_calls_per_ask
            ):
                raise SessionLimitError(
                    "budget_exceeded",
                    f"per-ask tool/capability call budget exceeded "
                    f"({self.tool_calls}/{self.max_tool_calls_per_ask})",
                )
            if (
                mutating
                and self.max_mutating_calls_per_ask > 0
                and self.mutating_calls >= self.max_mutating_calls_per_ask
            ):
                raise SessionLimitError(
                    "budget_exceeded",
                    f"per-ask mutating call budget exceeded "
                    f"({self.mutating_calls}/{self.max_mutating_calls_per_ask})",
                )
        if self.task_id and self.max_task_calls > 0:
            used = self._task_used()
            if used >= self.max_task_calls:
                raise SessionLimitError(
                    "budget_exceeded",
                    f"durable task call budget exceeded ({used}/{self.max_task_calls})",
                )
        self._check_rate("tool", self.max_tool_calls_per_window, "tool/capability call")
        if mutating:
            self._check_rate(
                "mutating", self.max_mutating_calls_per_window, "mutating call"
            )

    def _record_rate_event(self, kind: str) -> None:
        if not self.session_name:
            return
        now = time.time()
        self.db.conn.execute(
            """DELETE FROM session_rate_events
               WHERE session_name = ? AND ts < ?""",
            (self.session_name, now - self.rate_window_seconds),
        )
        self.db.conn.execute(
            "INSERT INTO session_rate_events(session_name, kind, ts) VALUES(?,?,?)",
            (self.session_name, kind, now),
        )

    def consume_capability_call(
        self, capability_id: str, *, mutating: bool = False
    ) -> None:
        self.check_capability_available(capability_id, mutating=mutating)
        now = utc_now()
        try:
            if self.task_id and self.max_task_calls > 0:
                cur = self.db.conn.execute(
                    """UPDATE tasks SET calls_used = calls_used + 1, updated_at = ?
                       WHERE id = ? AND calls_used < ?""",
                    (now, self.task_id, self.max_task_calls),
                )
                if cur.rowcount != 1:
                    raise SessionLimitError(
                        "budget_exceeded",
                        f"durable task call budget exceeded (max {self.max_task_calls})",
                    )
            if self.session_name:
                if mutating:
                    self.db.conn.execute(
                        """UPDATE session_usage
                           SET tool_calls=tool_calls+1, mutating_calls=mutating_calls+1, updated_at=?
                           WHERE name=?""",
                        (now, self.session_name),
                    )
                    self._record_rate_event("tool")
                    self._record_rate_event("mutating")
                else:
                    self.db.conn.execute(
                        """UPDATE session_usage
                           SET tool_calls=tool_calls+1, updated_at=?
                           WHERE name=?""",
                        (now, self.session_name),
                    )
                    self._record_rate_event("tool")
            self.db.conn.commit()
        except SessionLimitError:
            self.db.conn.rollback()
            raise
        except Exception as exc:
            self.db.conn.rollback()
            raise SessionLimitError(
                "budget_error", f"could not persist session budget usage: {exc}"
            ) from exc
        self.tool_calls += 1
        if mutating:
            self.mutating_calls += 1

    def consume_model_call(self) -> None:
        if self.apply_ask_budgets:
            if (
                self.max_model_calls_per_ask > 0
                and self.model_calls >= self.max_model_calls_per_ask
            ):
                raise SessionLimitError(
                    "budget_exceeded",
                    f"per-ask model call budget exceeded "
                    f"({self.model_calls}/{self.max_model_calls_per_ask})",
                )
        self._check_rate("model", self.max_model_calls_per_window, "model call")
        now = utc_now()
        try:
            if self.session_name:
                self.db.conn.execute(
                    """UPDATE session_usage
                       SET model_calls=model_calls+1, updated_at=? WHERE name=?""",
                    (now, self.session_name),
                )
                self._record_rate_event("model")
            self.db.conn.commit()
        except Exception as exc:
            self.db.conn.rollback()
            raise SessionLimitError(
                "budget_error", f"could not persist session budget usage: {exc}"
            ) from exc
        self.model_calls += 1
