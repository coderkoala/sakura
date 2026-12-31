"""Durable multi-step tasks over typed capabilities with SQLite checkpoints.

Each task is an ordered plan of statically validated capability steps. Steps execute
through the existing Executor (policy, exact-argument approval, independent verification,
audit) with actor="user", source="task". Completed steps are never re-executed on
resume/restart; a step left running by a crash becomes `interrupted` and requires
explicit retry. Tasks are separate from one-shot jobs and are user-CLI/gateway only.

Each step that needs approval asks for its own. The exception is a plan (`plans.py`): the user approved all its steps at
once, so `approve_steps` hands every step a single-use approval, and what the plan did not get to use is taken back.
"""

import json
import os
import re
import uuid
from dataclasses import replace
from pathlib import Path
from typing import Any, Callable

from .plural import many
from .approvals import ApprovalError
from .capabilities import CapabilityContext, CapabilityError
from .db import Database, utc_now
from .executor import Executor
from .proc import CancelToken
from .session import SessionError

MAX_TASK_STEPS = 50
STEP_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$")
TERMINAL_TASK_STATES = ("succeeded", "failed", "cancelled", "interrupted")
RETRYABLE_TASK_STATES = ("failed", "interrupted", "cancelled")
RETRYABLE_STEP_STATUSES = ("failed", "interrupted", "cancelled", "pending")

_TASK_FIELDS = frozenset(
    {
        "state",
        "pause_requested",
        "cancel_requested",
        "updated_at",
        "started_at",
        "finished_at",
        "error",
        "result_json",
    }
)
_STEP_FIELDS = frozenset(
    {
        "status",
        "attempts",
        "approval_id",
        "args_digest",
        "audit_id",
        "result_json",
        "verification_json",
        "error",
        "started_at",
        "updated_at",
        "finished_at",
    }
)


class TaskError(ValueError):
    pass


def _load_json(raw: Any) -> Any:
    if not raw:
        return None
    try:
        return json.loads(raw)
    except (TypeError, json.JSONDecodeError):
        return None


def _dump_json(value: Any) -> str | None:
    if value is None:
        return None
    try:
        return json.dumps(value, ensure_ascii=False, default=str)
    except (TypeError, ValueError):
        return json.dumps(str(value), ensure_ascii=False)


class TaskManager:
    def __init__(self, db: Database, executor: Executor, *, session_manager=None):
        self.db = db
        self.executor = executor
        self.session_manager = session_manager

    # ---- row helpers -----------------------------------------------------

    def _decode_step(self, row) -> dict[str, Any]:
        step = dict(row)
        step["args"] = _load_json(step.pop("args_json", None)) or {}
        step["result"] = _load_json(step.pop("result_json", None))
        step["verification"] = _load_json(step.pop("verification_json", None))
        step["attempts"] = int(step.get("attempts") or 0)
        return step

    def _steps_for(self, task_id: str) -> list[dict[str, Any]]:
        rows = self.db.conn.execute(
            "SELECT * FROM task_steps WHERE task_id = ? ORDER BY step_index ASC",
            (task_id,),
        ).fetchall()
        return [self._decode_step(row) for row in rows]

    @staticmethod
    def _progress(steps: list[dict[str, Any]]) -> dict[str, int]:
        counts: dict[str, int] = {}
        for step in steps:
            status = str(step.get("status") or "pending")
            counts[status] = counts.get(status, 0) + 1
        return {
            "total": len(steps),
            "completed": counts.get("succeeded", 0),
            "pending": counts.get("pending", 0),
            "running": counts.get("running", 0),
            "waiting_approval": counts.get("waiting_approval", 0),
            "failed": counts.get("failed", 0),
            "cancelled": counts.get("cancelled", 0),
            "interrupted": counts.get("interrupted", 0),
        }

    def _decode_task(self, row) -> dict[str, Any]:
        task = dict(row)
        task["pause_requested"] = bool(task.get("pause_requested"))
        task["cancel_requested"] = bool(task.get("cancel_requested"))
        task["calls_used"] = int(task.get("calls_used") or 0)
        task["session_snapshot"] = _load_json(task.pop("session_snapshot_json", None))
        task["result"] = _load_json(task.pop("result_json", None))
        steps = self._steps_for(task["id"])
        task["steps"] = steps
        task["progress"] = self._progress(steps)
        return task

    def _raw_task(self, task_id: str) -> dict[str, Any]:
        row = self.db.conn.execute(
            "SELECT * FROM tasks WHERE id = ?", (task_id,)
        ).fetchone()
        if row is None:
            raise TaskError(f"task not found: {task_id}")
        return dict(row)

    def get(self, task_id: str) -> dict[str, Any]:
        return self._decode_task(self._raw_task(task_id))

    def list(self, state: str | None = None, limit: int = 50) -> list[dict[str, Any]]:
        limit = max(1, min(int(limit), 500))
        if state:
            rows = self.db.conn.execute(
                "SELECT * FROM tasks WHERE state = ? ORDER BY created_at DESC, id DESC LIMIT ?",
                (state, limit),
            ).fetchall()
        else:
            rows = self.db.conn.execute(
                "SELECT * FROM tasks ORDER BY created_at DESC, id DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [self._decode_task(row) for row in rows]

    def _update_task(self, task_id: str, **fields: Any) -> None:
        unknown = set(fields) - _TASK_FIELDS
        if unknown:
            raise ValueError(f"unexpected task fields: {sorted(unknown)}")
        if not fields:
            return
        assignments = ", ".join(f"{key} = ?" for key in fields)
        self.db.conn.execute(
            f"UPDATE tasks SET {assignments} WHERE id = ?",
            [*fields.values(), task_id],
        )

    def _update_step(self, task_id: str, step_index: int, **fields: Any) -> None:
        unknown = set(fields) - _STEP_FIELDS
        if unknown:
            raise ValueError(f"unexpected task step fields: {sorted(unknown)}")
        if not fields:
            return
        assignments = ", ".join(f"{key} = ?" for key in fields)
        self.db.conn.execute(
            f"UPDATE task_steps SET {assignments} WHERE task_id = ? AND step_index = ?",
            [*fields.values(), task_id, int(step_index)],
        )

    def _task_flag(self, task_id: str, column: str) -> bool:
        conn = self.db.new_connection()
        try:
            row = conn.execute(
                f"SELECT {column} FROM tasks WHERE id = ?", (task_id,)
            ).fetchone()
            return bool(row and row[column])
        finally:
            if conn is not self.db.conn:
                conn.close()

    def _cancel_requested(self, task_id: str) -> bool:
        return self._task_flag(task_id, "cancel_requested")

    def _pause_requested(self, task_id: str) -> bool:
        return self._task_flag(task_id, "pause_requested")

    # ---- creation --------------------------------------------------------

    def create_plan(self, plan: dict[str, Any], *, cwd: str | None = None) -> dict[str, Any]:
        if not isinstance(plan, dict):
            raise TaskError("task plan must be a JSON object")
        unknown = set(plan) - {"name", "steps"}
        if unknown:
            raise TaskError(f"unknown task plan field(s): {', '.join(sorted(unknown))}")
        name_raw = plan.get("name", "task")
        if not isinstance(name_raw, str) or not name_raw.strip():
            raise TaskError("task name must be a non-empty string")
        name = name_raw.strip()
        if len(name) > 200:
            raise TaskError("task name too long (max 200 characters)")
        steps_raw = plan.get("steps")
        if not isinstance(steps_raw, list) or not steps_raw:
            raise TaskError("task plan requires a non-empty steps list")
        if len(steps_raw) > MAX_TASK_STEPS:
            raise TaskError(f"task plan exceeds {MAX_TASK_STEPS} steps")
        work_cwd = str(
            Path(cwd if cwd is not None else os.getcwd()).expanduser().resolve(strict=False)
        )
        ctx = replace(self.executor.context(), cwd=work_cwd)  # with all stores: what a yes is bound to may be read from one
        session_record = None
        session_snapshot = None
        if self.session_manager is not None:
            try:
                session_record = self.session_manager.current()
            except SessionError as exc:
                raise TaskError(str(exc)) from exc
            if session_record is not None:
                session_snapshot = self.session_manager.snapshot_for_current()
        allowed_session_caps = (
            set(session_record["allowed_capabilities"])
            if session_record is not None
            and session_record.get("allowed_capabilities") is not None
            else None
        )
        normalized_steps: list[dict[str, Any]] = []
        seen_ids: set[str] = set()
        for index, raw in enumerate(steps_raw):
            if not isinstance(raw, dict):
                raise TaskError(f"step {index + 1} must be a JSON object")
            unknown = set(raw) - {"id", "capability_id", "args"}
            if unknown:
                raise TaskError(
                    f"step {many(index + 1, 'has unknown field')}: {', '.join(sorted(unknown))}"
                )
            step_id = raw.get("id", f"step-{index + 1}")
            if not isinstance(step_id, str) or not STEP_ID_RE.fullmatch(step_id):
                raise TaskError(
                    f"invalid step id {step_id!r} (letters/digits/._-, max 64 chars)"
                )
            if step_id in seen_ids:
                raise TaskError(f"duplicate task step id: {step_id!r}")
            seen_ids.add(step_id)
            capability_id = raw.get("capability_id")
            if not isinstance(capability_id, str) or not capability_id.strip():
                raise TaskError(f"step {step_id!r} requires capability_id")
            capability_id = capability_id.strip()
            if allowed_session_caps is not None and capability_id not in allowed_session_caps:
                raise TaskError(
                    f"step {step_id!r} capability {capability_id!r} is not allowed by session ceiling"
                )
            args = raw.get("args", {})
            if not isinstance(args, dict):
                raise TaskError(f"step {step_id!r} args must be a JSON object")
            try:
                capability = self.executor.registry.get(capability_id)
                if capability.steps_fn is not None:
                    raise TaskError("a task may not contain a plan: give its steps to the task")
                normalized = capability.prepare(args, work_cwd)
            except (CapabilityError, ValueError, TypeError) as exc:
                raise TaskError(f"step {step_id!r} is invalid: {exc}") from exc
            decision = self.executor.policy.evaluate(
                capability, normalized, ctx, actor="user", source="task"
            )
            if decision.decision == "deny":
                raise TaskError(
                    f"step {step_id!r} denied by policy: {'; '.join(decision.reasons)}"
                )
            normalized_steps.append(
                {
                    "step_id": step_id,
                    "capability_id": capability_id,
                    "args": normalized,
                    "args_digest": decision.digest,
                }
            )
        task_id = "task_" + uuid.uuid4().hex[:16]
        now = utc_now()
        try:
            self.db.conn.execute(
                """INSERT INTO tasks(
                       id, name, cwd, state, pause_requested, cancel_requested,
                       created_at, updated_at, session_snapshot_json, calls_used
                   ) VALUES(?,?,?,?,0,0,?,?,?,0)""",
                (
                    task_id,
                    name,
                    work_cwd,
                    "queued",
                    now,
                    now,
                    json.dumps(session_snapshot, ensure_ascii=False)
                    if session_snapshot is not None
                    else None,
                ),
            )
            for index, entry in enumerate(normalized_steps):
                self.db.conn.execute(
                    """INSERT INTO task_steps(
                           task_id, step_index, step_id, capability_id, args_json,
                           args_digest, status, attempts, updated_at
                       ) VALUES(?,?,?,?,?,?,?,0,?)""",
                    (
                        task_id,
                        index,
                        entry["step_id"],
                        entry["capability_id"],
                        json.dumps(entry["args"], sort_keys=True, ensure_ascii=False),
                        entry["args_digest"],
                        "pending",
                        now,
                    ),
                )
            self.db.conn.commit()
        except Exception:
            self.db.conn.rollback()
            raise
        return self.get(task_id)

    # ---- approvals given with a plan ------------------------------------

    def approve_steps(self, task_id: str, plan_approval_id: str) -> None:
        """Turn the approval of a whole plan, already used up by the plan, into one single-use approval per step."""
        approvals, policy = self.executor.approvals, self.executor.policy
        if approvals.get(plan_approval_id)["status"] != "used":
            raise TaskError(f"approval {plan_approval_id} was not used for a plan")
        task = self.get(task_id)
        ctx = self._context(task)
        capabilities = [self.executor.registry.get(step["capability_id"]) for step in task["steps"]]
        # The last step may only start after all the others took as long as they may.
        ttl = self.executor.approval_ttl_seconds + int(sum(capability.timeout_s for capability in capabilities))
        for step, capability in zip(task["steps"], capabilities):
            decision = policy.evaluate(capability, step["args"], ctx, actor="user", source="task")
            if not decision.requires_approval:
                continue
            preview = capability.preview(step["args"], ctx)
            request = approvals.create_request(
                capability_id=capability.id,
                args=step["args"],
                digest=decision.digest,
                actor="user",
                source="task",
                preview=preview,
                ttl_seconds=ttl,
            )
            self._update_step(task_id, step["step_index"], approval_id=request["id"], args_digest=decision.digest)
            approvals.approve(
                request["id"], decision.digest, confirm=preview.get("confirm", ""), reason=f"part of plan {plan_approval_id}"
            )

    def _withdraw_approvals(self, task_id: str) -> None:
        """Take back what steps were given in advance, once the task has stopped before them."""
        for step in self._steps_for(task_id):
            if step["status"] == "pending" and step.get("approval_id"):
                self.executor.approvals.withdraw(step["approval_id"], "the plan stopped before this step")
                self._update_step(task_id, step["step_index"], approval_id=None)
        self.db.conn.commit()

    def _context(self, task: dict[str, Any], cancel_token: CancelToken | None = None) -> CapabilityContext:
        return replace(self.executor.context(cancel_token), cwd=task["cwd"])

    # ---- control ---------------------------------------------------------

    def pause(self, task_id: str) -> dict[str, Any]:
        task = self.get(task_id)
        state = task["state"]
        now = utc_now()
        if state in ("queued", "paused"):
            if state == "queued":
                self._update_task(
                    task_id, state="paused", pause_requested=0, updated_at=now
                )
                self.db.conn.commit()
            return self.get(task_id)
        if state == "running":
            self._update_task(task_id, pause_requested=1, updated_at=now)
            self.db.conn.commit()
            return self.get(task_id)
        raise TaskError(f"task {task_id} cannot be paused from state {state!r}")

    def resume(self, task_id: str, *, max_steps: int | None = None) -> dict[str, Any]:
        task = self.get(task_id)
        state = task["state"]
        now = utc_now()
        if state == "succeeded":
            return task
        if state in RETRYABLE_TASK_STATES:
            raise TaskError(
                f"task {task_id} is {state}; use `sakura tasks retry {task_id}`"
            )
        if state in ("paused", "running"):
            self._update_task(
                task_id, state="queued", pause_requested=0, updated_at=now
            )
            self.db.conn.commit()
        return self.run(task_id, max_steps=max_steps)

    def cancel(self, task_id: str) -> dict[str, Any]:
        task = self.get(task_id)
        state = task["state"]
        now = utc_now()
        if state == "cancelled":
            return task
        if state in ("succeeded", "failed", "interrupted"):
            raise TaskError(f"task {task_id} is already {state}")
        if state in ("queued", "paused", "waiting_approval"):
            self.db.conn.execute(
                """UPDATE task_steps
                   SET status='cancelled', error='cancelled', updated_at=?, finished_at=?
                   WHERE task_id=? AND status IN ('waiting_approval','running')""",
                (now, now, task_id),
            )
            self._update_task(
                task_id,
                state="cancelled",
                cancel_requested=1,
                pause_requested=0,
                updated_at=now,
                finished_at=now,
                error="cancelled",
            )
            self.db.conn.commit()
            self._withdraw_approvals(task_id)
            return self.get(task_id)
        if state == "running":
            self._update_task(
                task_id,
                cancel_requested=1,
                pause_requested=0,
                updated_at=now,
            )
            self.db.conn.commit()
            return self.get(task_id)
        raise TaskError(f"task {task_id} cannot be cancelled from state {state!r}")

    def retry(
        self,
        task_id: str,
        *,
        step: str | int | None = None,
        max_steps: int | None = None,
    ) -> dict[str, Any]:
        task = self.get(task_id)
        state = task["state"]
        if state not in RETRYABLE_TASK_STATES:
            raise TaskError(
                f"task {task_id} with state {state!r} cannot be retried"
            )
        steps = task["steps"]
        target_index: int | None = None
        if step is not None:
            text = str(step)
            for index, entry in enumerate(steps):
                if entry["step_id"] == text:
                    target_index = index
                    break
            if target_index is None and text.isdigit():
                candidate = int(text) - 1
                if 0 <= candidate < len(steps):
                    target_index = candidate
            if target_index is None:
                raise TaskError(f"unknown task step: {step}")
        else:
            for index, entry in enumerate(steps):
                if entry["status"] != "succeeded":
                    target_index = index
                    break
            if target_index is None:
                raise TaskError("task has no incomplete step to retry")
        target = steps[target_index]
        if target["status"] not in RETRYABLE_STEP_STATUSES:
            raise TaskError(
                f"step {target['step_id']!r} with status {target['status']!r} cannot be retried"
            )
        for index in range(target_index):
            if steps[index]["status"] != "succeeded":
                raise TaskError(
                    f"step {steps[index]['step_id']!r} is {steps[index]['status']}; retry that step first"
                )
        now = utc_now()
        try:
            self._update_step(
                task_id,
                target["step_index"],
                status="pending",
                approval_id=None,
                audit_id=None,
                result_json=None,
                verification_json=None,
                error=None,
                started_at=None,
                finished_at=None,
                updated_at=now,
            )
            self._update_task(
                task_id,
                state="queued",
                cancel_requested=0,
                pause_requested=0,
                error=None,
                result_json=None,
                finished_at=None,
                updated_at=now,
            )
            self.db.conn.commit()
        except Exception:
            self.db.conn.rollback()
            raise
        return self.run(task_id, max_steps=max_steps)

    def delete(self, task_id: str) -> bool:
        task = self.get(task_id)
        if task["state"] not in TERMINAL_TASK_STATES:
            raise TaskError(
                f"task {task_id} is {task['state']}; cancel it before deleting"
            )
        cur = self.db.conn.execute("DELETE FROM tasks WHERE id = ?", (task_id,))
        self.db.conn.commit()
        removed = cur.rowcount == 1
        if removed:
            self.db.secure_vacuum()
        return removed

    # ---- execution loop --------------------------------------------------

    def run(
        self,
        task_id: str,
        *,
        max_steps: int | None = None,
        cancel_token: CancelToken | None = None,
        on_event: Callable[[str, dict[str, Any]], None] | None = None,
    ) -> dict[str, Any]:
        """Run the steps that are left, in order. `on_event` hears "step" before each one and "step_done" after it."""
        try:
            return self._run_steps(task_id, max_steps, cancel_token, on_event or (lambda name, data: None))
        finally:
            if self._raw_task(task_id)["state"] in RETRYABLE_TASK_STATES:
                self._withdraw_approvals(task_id)

    def _run_steps(
        self,
        task_id: str,
        max_steps: int | None,
        cancel_token: CancelToken | None,
        on_event: Callable[[str, dict[str, Any]], None],
    ) -> dict[str, Any]:
        def stopped() -> bool:
            return bool(cancel_token and cancel_token.is_cancelled()) or self._cancel_requested(task_id)

        if max_steps is not None:
            if isinstance(max_steps, bool) or not isinstance(max_steps, int) or max_steps < 1:
                raise TaskError("max_steps must be a positive integer")
        task = self.get(task_id)
        state = task["state"]
        if state in RETRYABLE_TASK_STATES:
            raise TaskError(
                f"task {task_id} is {state}; use `sakura tasks retry {task_id}`"
            )
        if state == "paused":
            raise TaskError(
                f"task {task_id} is paused; use `sakura tasks resume {task_id}`"
            )
        if state == "succeeded":
            return task
        now = utc_now()
        if state != "running":
            fields: dict[str, Any] = {"state": "running", "updated_at": now}
            if not task.get("started_at"):
                fields["started_at"] = now
            self._update_task(task_id, **fields)
            self.db.conn.commit()
        session_runtime = None
        if self.session_manager is not None:
            try:
                session_runtime = self.session_manager.runtime_for_task(
                    task.get("session_snapshot"), task_id
                )
            except SessionError as exc:
                now = utc_now()
                self._update_task(
                    task_id,
                    state="failed",
                    updated_at=now,
                    finished_at=now,
                    error=str(exc),
                )
                self.db.conn.commit()
                return self.get(task_id)

        steps_run = 0
        while True:
            if stopped():
                now = utc_now()
                self.db.conn.execute(
                    """UPDATE task_steps
                       SET status='cancelled', error='cancelled', updated_at=?, finished_at=?
                       WHERE task_id=? AND status IN ('running','waiting_approval')""",
                    (now, now, task_id),
                )
                self._update_task(
                    task_id,
                    state="cancelled",
                    cancel_requested=1,
                    pause_requested=0,
                    updated_at=now,
                    finished_at=now,
                    error="cancelled",
                )
                self.db.conn.commit()
                return self.get(task_id)

            steps = self._steps_for(task_id)
            next_index: int | None = None
            for index, entry in enumerate(steps):
                if entry["status"] != "succeeded":
                    next_index = index
                    break
            if next_index is None:
                now = utc_now()
                summary = {
                    "steps_completed": len(steps),
                    "total_steps": len(steps),
                }
                self._update_task(
                    task_id,
                    state="succeeded",
                    pause_requested=0,
                    updated_at=now,
                    finished_at=now,
                    error=None,
                    result_json=json.dumps(summary, ensure_ascii=False),
                )
                self.db.conn.commit()
                return self.get(task_id)
            step = steps[next_index]
            status = step["status"]
            now = utc_now()
            if status == "running":
                self._update_step(
                    task_id,
                    step["step_index"],
                    status="interrupted",
                    error="step interrupted by process exit; retry explicitly",
                    updated_at=now,
                    finished_at=now,
                )
                self._update_task(
                    task_id,
                    state="interrupted",
                    updated_at=now,
                    finished_at=now,
                    error=f"step {step['step_id']} interrupted; use tasks retry",
                )
                self.db.conn.commit()
                return self.get(task_id)
            if status not in ("pending", "waiting_approval"):
                self._update_task(
                    task_id,
                    state="failed",
                    updated_at=now,
                    finished_at=now,
                    error=f"step {step['step_id']} is {status}; retry the task",
                )
                self.db.conn.commit()
                return self.get(task_id)
            if self._pause_requested(task_id):
                self._update_task(
                    task_id,
                    state="paused",
                    pause_requested=0,
                    updated_at=now,
                )
                self.db.conn.commit()
                return self.get(task_id)
            if max_steps is not None and steps_run >= max_steps:
                self._update_task(task_id, state="queued", updated_at=now)
                self.db.conn.commit()
                return self.get(task_id)

            approval_id: str | None = None
            if status == "waiting_approval":
                approval_id = step.get("approval_id")
                if not approval_id:
                    error = f"step {step['step_id']} is waiting for approval but has no approval id"
                    self._update_step(
                        task_id,
                        step["step_index"],
                        status="failed",
                        error=error,
                        updated_at=now,
                        finished_at=now,
                    )
                    self._update_task(
                        task_id,
                        state="failed",
                        updated_at=now,
                        finished_at=now,
                        error=error,
                    )
                    self.db.conn.commit()
                    return self.get(task_id)
                try:
                    approval = self.executor.approvals.get(approval_id)
                except ApprovalError as exc:
                    self._update_step(
                        task_id,
                        step["step_index"],
                        status="failed",
                        error=str(exc),
                        updated_at=now,
                        finished_at=now,
                    )
                    self._update_task(
                        task_id,
                        state="failed",
                        updated_at=now,
                        finished_at=now,
                        error=str(exc),
                    )
                    self.db.conn.commit()
                    return self.get(task_id)
                if approval["status"] == "pending":
                    self._update_task(
                        task_id, state="waiting_approval", updated_at=now
                    )
                    self.db.conn.commit()
                    return self.get(task_id)
                if approval["status"] != "approved":
                    error = f"approval {approval_id} is {approval['status']}"
                    self._update_step(
                        task_id,
                        step["step_index"],
                        status="failed",
                        error=error,
                        updated_at=now,
                        finished_at=now,
                    )
                    self._update_task(
                        task_id,
                        state="failed",
                        updated_at=now,
                        finished_at=now,
                        error=error,
                    )
                    self.db.conn.commit()
                    return self.get(task_id)
                self._update_step(
                    task_id,
                    step["step_index"],
                    status="running",
                    started_at=now,
                    updated_at=now,
                    error=None,
                )
                self._update_task(
                    task_id, state="running", pause_requested=0, updated_at=now
                )
                self.db.conn.commit()
            else:
                approval_id = step.get("approval_id")  # given with the whole plan
                self._update_step(
                    task_id,
                    step["step_index"],
                    status="running",
                    attempts=step["attempts"] + 1,
                    audit_id=None,
                    result_json=None,
                    verification_json=None,
                    error=None,
                    started_at=now,
                    updated_at=now,
                    finished_at=None,
                )
                self._update_task(task_id, state="running", updated_at=now)
                self.db.conn.commit()

            ctx = self._context(task, CancelToken(external_check=stopped))
            on_event("step", {**step, "number": next_index + 1, "total": len(steps)})
            try:
                result = self.executor.execute(
                    step["capability_id"],
                    step["args"],
                    actor="user",
                    source="task",
                    ctx=ctx,
                    approval_id=approval_id,
                    session=session_runtime,
                )
            except Exception as exc:  # defensive: executor normally returns results
                now = utc_now()
                error = f"{type(exc).__name__}: {exc}"
                self._update_step(
                    task_id,
                    step["step_index"],
                    status="failed",
                    error=error,
                    updated_at=now,
                    finished_at=now,
                )
                self._update_task(
                    task_id,
                    state="failed",
                    updated_at=now,
                    finished_at=now,
                    error=error,
                )
                self.db.conn.commit()
                return self.get(task_id)

            on_event("step_done", {"number": next_index + 1, "total": len(steps), "result": result})
            steps_run += 1
            now = utc_now()
            result_json = _dump_json(result.output)
            verification_json = _dump_json(result.verification)
            stored_approval = result.approval_id or step.get("approval_id")
            stored_digest = result.args_digest or step.get("args_digest")
            if result.status == "approval_required":
                self._update_step(
                    task_id,
                    step["step_index"],
                    status="waiting_approval",
                    approval_id=result.approval_id,
                    args_digest=stored_digest,
                    audit_id=result.audit_id,
                    error=result.error,
                    updated_at=now,
                )
                self._update_task(
                    task_id, state="waiting_approval", updated_at=now, error=None
                )
                self.db.conn.commit()
                return self.get(task_id)
            if result.status == "succeeded":
                self._update_step(
                    task_id,
                    step["step_index"],
                    status="succeeded",
                    approval_id=stored_approval,
                    args_digest=stored_digest,
                    audit_id=result.audit_id,
                    result_json=result_json,
                    verification_json=verification_json,
                    error=None,
                    updated_at=now,
                    finished_at=now,
                )
                self.db.conn.commit()
                continue
            if result.status == "cancelled":
                self._update_step(
                    task_id,
                    step["step_index"],
                    status="cancelled",
                    approval_id=stored_approval,
                    args_digest=stored_digest,
                    audit_id=result.audit_id,
                    result_json=result_json,
                    verification_json=verification_json,
                    error="cancelled",
                    updated_at=now,
                    finished_at=now,
                )
                self._update_task(
                    task_id,
                    state="cancelled",
                    cancel_requested=1,
                    pause_requested=0,
                    updated_at=now,
                    finished_at=now,
                    error="cancelled",
                )
                self.db.conn.commit()
                return self.get(task_id)
            error = result.error or f"capability status: {result.status}"
            self._update_step(
                task_id,
                step["step_index"],
                status="failed",
                approval_id=stored_approval,
                args_digest=stored_digest,
                audit_id=result.audit_id,
                result_json=result_json,
                verification_json=verification_json,
                error=error,
                updated_at=now,
                finished_at=now,
            )
            self._update_task(
                task_id,
                state="failed",
                updated_at=now,
                finished_at=now,
                error=error,
            )
            self.db.conn.commit()
            return self.get(task_id)
