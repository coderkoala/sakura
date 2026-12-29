"""Deterministic capability executor: validate -> policy -> approval -> run -> verify -> audit."""

import json
import os
import time
import uuid
from contextlib import suppress
from dataclasses import dataclass, field, replace
from typing import Any, Callable

from .approvals import ApprovalError, ApprovalStore
from .audit import AuditLog
from .capabilities import (
    CapabilityContext,
    CapabilityError,
    CapabilityRegistry,
    VerificationError,
)
from .db import utc_now
from .policy import Policy, canonical_args_json, request_digest
from .proc import CancelToken
from .session import MUTATING_RISKS, SessionError, SessionLimitError
from .verify import VerificationResult


@dataclass
class ExecutionResult:
    request_id: str
    capability_id: str
    status: str
    actor: str
    source: str
    args: dict[str, Any] = field(default_factory=dict)
    args_digest: str = ""
    output: dict[str, Any] | None = None
    verification: dict[str, Any] | None = None
    policy: dict[str, Any] | None = None
    approval_id: str | None = None
    preview: dict[str, Any] | None = None
    error: str | None = None
    exit_code: int | None = None
    audit_id: int | None = None
    started_at: str = ""
    finished_at: str | None = None
    duration_ms: int = 0

    @property
    def ok(self) -> bool:
        return self.status == "succeeded"

    def for_model(self) -> dict[str, Any]:
        """What a model needs, the outcome first: a long result loses its end. Ids and digests are for the records, and so
        are the fields of an output that start with `_`."""
        facts = {
            "status": self.status,
            "error": self.error,
            "exit_code": self.exit_code,
            "verification": self.verification,
            "output": {name: value for name, value in self.output.items() if not name.startswith("_")} if self.output else self.output,
        }
        return {name: value for name, value in facts.items() if value is not None}

    def to_dict(self) -> dict[str, Any]:
        return {
            "request_id": self.request_id,
            "capability_id": self.capability_id,
            "status": self.status,
            "ok": self.ok,
            "actor": self.actor,
            "source": self.source,
            "args": self.args,
            "args_digest": self.args_digest,
            "output": self.output,
            "verification": self.verification,
            "policy": self.policy,
            "approval_id": self.approval_id,
            "preview": self.preview,
            "error": self.error,
            "exit_code": self.exit_code,
            "audit_id": self.audit_id,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "duration_ms": self.duration_ms,
        }


class Executor:
    def __init__(
        self,
        registry: CapabilityRegistry,
        policy: Policy,
        approvals: ApprovalStore,
        audit: AuditLog,
        *,
        approval_ttl_seconds: int = 600,
        memory_store: Any = None,
        document_store: Any = None,
        contact_store: Any = None,
        draft_store: Any = None,
        calendar_store: Any = None,
        waiting_store: Any = None,
        commitment_store: Any = None,
        renewal_store: Any = None,
        mail_store: Any = None,
        capture_store: Any = None,
        watcher_store: Any = None,
        goal_store: Any = None,
        wellbeing_store: Any = None,
        record_store: Any = None,
        voice_store: Any = None,
        session_manager: Any = None,
        undo_store: Any = None,
    ):
        self.registry = registry
        self.policy = policy
        self.approvals = approvals
        self.audit = audit
        self.approval_ttl_seconds = approval_ttl_seconds
        self.memory_store = memory_store
        self.document_store = document_store
        self.contact_store = contact_store
        self.draft_store = draft_store
        self.calendar_store = calendar_store
        self.waiting_store = waiting_store
        self.commitment_store = commitment_store
        self.renewal_store = renewal_store
        self.mail_store = mail_store
        self.capture_store = capture_store
        self.watcher_store = watcher_store
        self.goal_store = goal_store
        self.wellbeing_store = wellbeing_store
        self.record_store = record_store
        self.voice_store = voice_store
        self.session_manager = session_manager
        self.undo_store = undo_store
        self.app = None

    def _context(self, ctx: CapabilityContext | None) -> CapabilityContext:
        return ctx if ctx is not None else self.context()

    def context(self, cancel_token: CancelToken | None = None, web: Any = None, ask_user: Any = None) -> CapabilityContext:
        """The default context, optionally stopped by the caller's token. `web` is for a question that is being answered."""
        return CapabilityContext(
            cwd=os.getcwd(),
            memory=self.memory_store,
            documents=self.document_store,
            contacts=self.contact_store,
            drafts=self.draft_store,
            calendar=self.calendar_store,
            waiting=self.waiting_store,
            commitments=self.commitment_store,
            renewals=self.renewal_store,
            mail=self.mail_store,
            captures=self.capture_store,
            watchers=self.watcher_store,
            goals=self.goal_store,
            wellbeing=self.wellbeing_store,
            records=self.record_store,
            voice=self.voice_store,
            web=web,
            undo_store=self.undo_store,
            ask_user=ask_user,
            cancel_token=cancel_token or CancelToken(),
            app=self.app,
        )

    def _record(
        self,
        *,
        request_id: str,
        capability_id: str,
        args: dict[str, Any] | None,
        args_digest: str,
        actor: str,
        source: str,
        policy_decision: str,
        approval_id: str | None,
        started_at: str,
        status: str,
        error: str | None = None,
        output: dict[str, Any] | None = None,
        verification: VerificationResult | None = None,
        details: dict[str, Any] | None = None,
        exit_code: int | None = None,
        audit_context: dict[str, Any] | None = None,
    ) -> int:
        finished = utc_now()
        details_payload = dict(details or {})
        if error:
            details_payload["error"] = error
        log_fn = self.registry.get(capability_id).log_fn if self.registry.has(capability_id) else None
        if log_fn is not None:
            args, output, details_payload = (log_fn(value) for value in (args, output, details_payload))
        output_summary = None
        if output is not None:
            try:
                text = json.dumps(output, ensure_ascii=False, default=str)
            except TypeError:
                text = str(output)
            output_summary = text[:8000]
        if audit_context:
            details_payload.setdefault("model_package", dict(audit_context))
        record_id, _ = self.audit.append(
            audit_context=audit_context,
            request_id=request_id,
            capability_id=capability_id,
            args_digest=args_digest,
            args_json=canonical_args_json(args) if args is not None else None,
            actor=actor,
            source=source,
            policy_decision=policy_decision,
            approval_id=approval_id,
            started_at=started_at,
            finished_at=finished,
            status=status,
            exit_code=exit_code,
            verification_json=json.dumps(verification.to_dict()) if verification else None,
            output_summary=output_summary,
            details_json=json.dumps(details_payload, ensure_ascii=False, default=str),
        )
        return record_id

    def _session_denied(
        self,
        *,
        base: dict[str, Any],
        request_id: str,
        capability_id: str,
        normalized: dict[str, Any] | None,
        digest: str,
        actor: str,
        source: str,
        started_at: str,
        started_mono: float,
        decision: Any,
        preview: Any,
        approval_id: str | None,
        runtime: Any,
        code: str,
        message: str,
        mutating: bool = False,
        audit_context: dict[str, Any] | None = None,
    ) -> ExecutionResult:
        audit_id = self._record(
            audit_context=audit_context,
            request_id=request_id,
            capability_id=capability_id,
            args=normalized,
            args_digest=digest,
            actor=actor,
            source=source,
            policy_decision="deny",
            approval_id=approval_id,
            started_at=started_at,
            status=code,
            error=message,
            details={
                "stage": "session",
                "code": code,
                "session": getattr(runtime, "session_name", None),
                "mutating": mutating,
            },
        )
        return ExecutionResult(
            **base,
            status=code,
            args=normalized or {},
            args_digest=digest,
            policy=decision.to_dict() if decision is not None else None,
            preview=preview,
            approval_id=approval_id,
            error=message,
            audit_id=audit_id,
            finished_at=utc_now(),
            duration_ms=int((time.monotonic() - started_mono) * 1000),
        )

    def execute(
        self,
        capability_id: str,
        args: Any = None,
        *,
        actor: str = "user",
        source: str = "cli",
        ctx: CapabilityContext | None = None,
        dry_run: bool = False,
        approval_id: str | None = None,
        interactive_approver: Callable[[dict[str, Any]], bool | str] | None = None,
        ask_user: Callable[[dict[str, Any]], Any] | None = None,
        session: Any = None,
        audit_context: dict[str, Any] | None = None,
        job_id: str | None = None,
    ) -> ExecutionResult:
        """Run one capability. `interactive_approver` answers True, or what the user typed when the preview has a
        `confirm` text that must be typed. It is never asked about a model's request.

        `job_id` is set only by the jobs worker: a job's own retry attempts may reuse the exact approval that job
        consumed, while normal calls and other jobs still see it as used.
        """
        ctx = self._context(ctx)
        started_at = utc_now()
        started_mono = time.monotonic()
        request_id = "req_" + uuid.uuid4().hex[:16]
        base = dict(
            request_id=request_id,
            capability_id=str(capability_id),
            actor=actor,
            source=source,
            started_at=started_at,
        )

        try:
            capability = self.registry.get(capability_id)
        except CapabilityError as exc:
            audit_id = self._record(
                audit_context=audit_context,
                request_id=request_id,
                capability_id=str(capability_id),
                args=args if isinstance(args, dict) else None,
                args_digest="",
                actor=actor,
                source=source,
                policy_decision="deny",
                approval_id=None,
                started_at=started_at,
                status="unknown_capability",
                error=str(exc),
                details={"stage": "registry"},
            )
            return ExecutionResult(
                **base,
                status="unknown_capability",
                error=str(exc),
                audit_id=audit_id,
                finished_at=utc_now(),
                duration_ms=int((time.monotonic() - started_mono) * 1000),
            )

        runtime = session
        if runtime is None and self.session_manager is not None:
            try:
                runtime = self.session_manager.runtime_for_single()
            except SessionError as exc:
                audit_id = self._record(
                    audit_context=audit_context,
                    request_id=request_id,
                    capability_id=str(capability_id),
                    args=args if isinstance(args, dict) else None,
                    args_digest="",
                    actor=actor,
                    source=source,
                    policy_decision="deny",
                    approval_id=None,
                    started_at=started_at,
                    status="session_invalid",
                    error=str(exc),
                    details={"stage": "session"},
                )
                return ExecutionResult(
                    **base,
                    status="session_invalid",
                    error=str(exc),
                    audit_id=audit_id,
                    finished_at=utc_now(),
                    duration_ms=int((time.monotonic() - started_mono) * 1000),
                )

        try:
            normalized = capability.prepare(args, ctx.cwd)
            planned = capability.steps(normalized, ctx)
            digest = request_digest(capability, normalized, ctx)
        except CapabilityError as exc:
            audit_id = self._record(
                audit_context=audit_context,
                request_id=request_id,
                capability_id=capability_id,
                args=args if isinstance(args, dict) else None,
                args_digest="",
                actor=actor,
                source=source,
                policy_decision="deny",
                approval_id=None,
                started_at=started_at,
                status="invalid_arguments",
                error=str(exc),
                details={"stage": "validation"},
            )
            return ExecutionResult(
                **base,
                status="invalid_arguments",
                args=args if isinstance(args, dict) else {},
                error=str(exc),
                audit_id=audit_id,
                finished_at=utc_now(),
                duration_ms=int((time.monotonic() - started_mono) * 1000),
            )

        mutating = bool(set(capability.dynamic_risk(normalized, ctx)) & MUTATING_RISKS)
        if runtime is not None:
            try:
                for needed in (capability_id, *(step.id for step, _values in planned)):
                    runtime.check_capability_allowed(needed)
            except SessionLimitError as exc:
                return self._session_denied(
                    base=base,
                    audit_context=audit_context,
                    request_id=request_id,
                    capability_id=capability_id,
                    normalized=normalized,
                    digest=digest,
                    actor=actor,
                    source=source,
                    started_at=started_at,
                    started_mono=started_mono,
                    decision=None,
                    preview=None,
                    approval_id=approval_id,
                    runtime=runtime,
                    code=exc.code,
                    message=str(exc),
                    mutating=mutating,
                )
        decision = self.policy.evaluate(capability, normalized, ctx, actor=actor, source=source, digest=digest)
        try:
            preview = capability.preview(normalized, replace(ctx, actor=actor))
        except Exception as exc:
            preview = None
            if decision.decision != "deny":
                decision.decision = "deny"
                decision.reasons = [str(exc) if isinstance(exc, CapabilityError) else f"preview failed: {type(exc).__name__}: {exc}"]

        if dry_run:
            return ExecutionResult(
                **base,
                status="preview",
                args=normalized,
                args_digest=digest,
                policy=decision.to_dict(),
                preview=preview,
                finished_at=utc_now(),
                duration_ms=int((time.monotonic() - started_mono) * 1000),
            )

        if decision.decision == "deny":
            audit_id = self._record(
                audit_context=audit_context,
                request_id=request_id,
                capability_id=capability_id,
                args=normalized,
                args_digest=digest,
                actor=actor,
                source=source,
                policy_decision="deny",
                approval_id=approval_id,
                started_at=started_at,
                status="denied",
                error="; ".join(decision.reasons),
                details={"stage": "policy", "reasons": decision.reasons},
            )
            return ExecutionResult(
                **base,
                status="denied",
                args=normalized,
                args_digest=digest,
                policy=decision.to_dict(),
                preview=preview,
                error="; ".join(decision.reasons),
                audit_id=audit_id,
                finished_at=utc_now(),
                duration_ms=int((time.monotonic() - started_mono) * 1000),
            )

        if runtime is not None:
            try:
                runtime.check_capability_available(capability_id, mutating=mutating)
            except SessionLimitError as exc:
                return self._session_denied(
                    base=base,
                    audit_context=audit_context,
                    request_id=request_id,
                    capability_id=capability_id,
                    normalized=normalized,
                    digest=digest,
                    actor=actor,
                    source=source,
                    started_at=started_at,
                    started_mono=started_mono,
                    decision=decision,
                    preview=preview,
                    approval_id=approval_id,
                    runtime=runtime,
                    code=exc.code,
                    message=str(exc),
                    mutating=mutating,
                )

        approval_record = None
        if decision.requires_approval:
            approval_payload = {
                "capability_id": capability_id,
                "args": normalized,
                "args_digest": digest,
                "preview": preview,
                "risk": decision.risks,
                "reasons": decision.reasons,
                "policy": decision.to_dict(),
            }
            if approval_id is not None:
                try:
                    approval_record = self.approvals.consume(
                        approval_id, capability_id, digest,
                        job_id=job_id, reuse_job=job_id is not None,
                    )
                    # The record names whoever asked for this, not whoever brings the approval.
                    actor, source = approval_record["actor"], approval_record["source"]
                    base.update(actor=actor, source=source)
                except ApprovalError as exc:
                    audit_id = self._record(
                        audit_context=audit_context,
                        request_id=request_id,
                        capability_id=capability_id,
                        args=normalized,
                        args_digest=digest,
                        actor=actor,
                        source=source,
                        policy_decision="approval_required",
                        approval_id=approval_id,
                        started_at=started_at,
                        status="approval_invalid",
                        error=str(exc),
                        details={"stage": "approval", "reasons": decision.reasons},
                    )
                    return ExecutionResult(
                        **base,
                        status="approval_invalid",
                        args=normalized,
                        args_digest=digest,
                        policy=decision.to_dict(),
                        preview=preview,
                        approval_id=approval_id,
                        error=str(exc),
                        audit_id=audit_id,
                        finished_at=utc_now(),
                        duration_ms=int((time.monotonic() - started_mono) * 1000),
                    )
            elif actor == "user" and interactive_approver is not None:
                pending = self.approvals.create_request(
                    capability_id=capability_id,
                    args=normalized,
                    digest=digest,
                    actor=actor,
                    source=source,
                    preview=preview,
                    ttl_seconds=self.approval_ttl_seconds,
                )
                approval_payload["approval_id"] = pending["id"]
                approval_payload["actor"] = actor
                approval_payload["source"] = source
                try:
                    approved = interactive_approver(approval_payload)
                except Exception as exc:
                    approved = False
                    approval_payload["approver_error"] = str(exc)
                if approved:
                    try:
                        self.approvals.approve(
                            pending["id"], digest, confirm=approved if isinstance(approved, str) else ""
                        )
                        approval_record = self.approvals.consume(
                            pending["id"], capability_id, digest
                        )
                    except ApprovalError as exc:
                        audit_id = self._record(
                            audit_context=audit_context,
                            request_id=request_id,
                            capability_id=capability_id,
                            args=normalized,
                            args_digest=digest,
                            actor=actor,
                            source=source,
                            policy_decision="approval_required",
                            approval_id=pending["id"],
                            started_at=started_at,
                            status="approval_invalid",
                            error=str(exc),
                            details={"stage": "approval", "reasons": decision.reasons},
                        )
                        return ExecutionResult(
                            **base,
                            status="approval_invalid",
                            args=normalized,
                            args_digest=digest,
                            policy=decision.to_dict(),
                            preview=preview,
                            approval_id=pending["id"],
                            error=str(exc),
                            audit_id=audit_id,
                            finished_at=utc_now(),
                            duration_ms=int((time.monotonic() - started_mono) * 1000),
                        )
                else:
                    try:
                        self.approvals.deny(pending["id"], digest)
                    except ApprovalError:
                        pass
                    audit_id = self._record(
                        audit_context=audit_context,
                        request_id=request_id,
                        capability_id=capability_id,
                        args=normalized,
                        args_digest=digest,
                        actor=actor,
                        source=source,
                        policy_decision="approval_required",
                        approval_id=pending["id"],
                        started_at=started_at,
                        status="denied",
                        error="approval declined by user",
                        details={"stage": "approval", "reasons": decision.reasons},
                    )
                    return ExecutionResult(
                        **base,
                        status="denied",
                        args=normalized,
                        args_digest=digest,
                        policy=decision.to_dict(),
                        preview=preview,
                        approval_id=pending["id"],
                        error="approval declined by user",
                        audit_id=audit_id,
                        finished_at=utc_now(),
                        duration_ms=int((time.monotonic() - started_mono) * 1000),
                    )
            else:
                pending = self.approvals.create_request(
                    capability_id=capability_id,
                    args=normalized,
                    digest=digest,
                    actor=actor,
                    source=source,
                    preview=preview,
                    ttl_seconds=self.approval_ttl_seconds,
                )
                audit_id = self._record(
                    audit_context=audit_context,
                    request_id=request_id,
                    capability_id=capability_id,
                    args=normalized,
                    args_digest=digest,
                    actor=actor,
                    source=source,
                    policy_decision="approval_required",
                    approval_id=pending["id"],
                    started_at=started_at,
                    status="approval_required",
                    error="approval required; approve with exact digest",
                    details={
                        "stage": "approval",
                        "reasons": decision.reasons,
                        "approval_id": pending["id"],
                        "args_digest": digest,
                    },
                )
                return ExecutionResult(
                    **base,
                    status="approval_required",
                    args=normalized,
                    args_digest=digest,
                    policy=decision.to_dict(),
                    preview=preview,
                    approval_id=pending["id"],
                    error="approval required; approve with exact digest",
                    audit_id=audit_id,
                    finished_at=utc_now(),
                    duration_ms=int((time.monotonic() - started_mono) * 1000),
                )

        if runtime is not None:
            try:
                runtime.consume_capability_call(capability_id, mutating=mutating)
            except SessionLimitError as exc:
                return self._session_denied(
                    base=base,
                    audit_context=audit_context,
                    request_id=request_id,
                    capability_id=capability_id,
                    normalized=normalized,
                    digest=digest,
                    actor=actor,
                    source=source,
                    started_at=started_at,
                    started_mono=started_mono,
                    decision=decision,
                    preview=preview,
                    approval_id=(
                        approval_record["id"]
                        if isinstance(approval_record, dict) and approval_record.get("id")
                        else approval_id
                    ),
                    runtime=runtime,
                    code=exc.code,
                    message=str(exc),
                    mutating=mutating,
                )

        run_ctx = CapabilityContext(
            env=ctx.env,
            cwd=ctx.cwd,
            cancel_token=ctx.cancel_token,
            default_timeout_s=capability.timeout_s,
            memory=ctx.memory,
            documents=ctx.documents,
            contacts=ctx.contacts if ctx.contacts is not None else self.contact_store,
            drafts=ctx.drafts if ctx.drafts is not None else self.draft_store,
            calendar=ctx.calendar if ctx.calendar is not None else self.calendar_store,
            waiting=ctx.waiting if ctx.waiting is not None else self.waiting_store,
            commitments=ctx.commitments if ctx.commitments is not None else self.commitment_store,
            renewals=ctx.renewals if ctx.renewals is not None else self.renewal_store,
            mail=ctx.mail if ctx.mail is not None else self.mail_store,
            captures=ctx.captures if ctx.captures is not None else self.capture_store,
            watchers=ctx.watchers if ctx.watchers is not None else self.watcher_store,
            goals=ctx.goals if ctx.goals is not None else self.goal_store,
            wellbeing=ctx.wellbeing if ctx.wellbeing is not None else self.wellbeing_store,
            records=ctx.records if ctx.records is not None else self.record_store,
            voice=ctx.voice if ctx.voice is not None else self.voice_store,
            web=ctx.web,
            undo_store=ctx.undo_store,
            ask_user=ask_user if ask_user is not None else ctx.ask_user,
            seen=ctx.seen,
            max_output_chars=ctx.max_output_chars,
            actor=actor,
            approval_id=approval_record["id"] if approval_record else None,
            on_event=ctx.on_event,
            app=ctx.app if ctx.app is not None else self.app,
        )
        output: dict[str, Any] | None = None
        verification: VerificationResult | None = None
        error: str | None = None
        status = "failed"
        watch = self.undo_store.watch() if mutating and self.undo_store is not None and capability_id not in ("undo.last", "focus.start", "focus.stop") else None  # the clock is no row, and half of it back is worse than nothing
        try:
            output = capability.run(run_ctx, normalized)
            if not isinstance(output, dict):
                raise CapabilityError("capability returned non-object output")
        except VerificationError as exc:
            status = "verification_failed"
            error = str(exc)
            verification = exc.result if isinstance(exc.result, VerificationResult) else VerificationResult(False, error)
        except CapabilityError as exc:
            status = "cancelled" if run_ctx.cancel_token.is_cancelled() else "failed"
            error = str(exc)
            output = exc.output
        except Exception as exc:
            status = "failed"
            error = f"{type(exc).__name__}: {exc}"
        else:
            if run_ctx.cancel_token.is_cancelled():
                status = "cancelled"
                error = "cancelled"
            else:
                try:
                    verification = capability.verify(run_ctx, normalized, output)
                    if not isinstance(verification, VerificationResult):
                        verification = VerificationResult(
                            False, "capability verifier returned invalid result"
                        )
                except Exception as exc:
                    verification = VerificationResult(
                        False, f"verification error: {type(exc).__name__}: {exc}"
                    )
                if run_ctx.cancel_token.is_cancelled():
                    status = "cancelled"
                    error = "cancelled"
                elif verification.passed:
                    status = "succeeded"
                else:
                    status = "verification_failed"
                    error = verification.message

        exit_code = None
        row_actions, whole = watch.stop() if watch is not None else ([], True)
        undo_actions = None
        undo_summary = ""
        if isinstance(output, dict):
            raw_exit = output.get("returncode", output.get("restart_returncode"))
            if isinstance(raw_exit, int) and not isinstance(raw_exit, bool):
                exit_code = raw_exit
            raw_actions = output.pop("_undo", None)
            undo_summary = str(output.pop("_undo_summary", "") or "")
            if isinstance(raw_actions, list) and raw_actions:
                undo_actions = raw_actions
        if whole and row_actions:
            undo_actions = [*(undo_actions or []), *row_actions]
            undo_summary = undo_summary or str((preview or {}).get("effect") or "")
        elif not whole:
            undo_actions = None
        audit_id = self._record(
            audit_context=audit_context,
            request_id=request_id,
            capability_id=capability_id,
            args=normalized,
            args_digest=digest,
            actor=actor,
            source=source,
            policy_decision=decision.decision,
            approval_id=approval_record["id"] if approval_record else None,
            started_at=started_at,
            status=status,
            error=error,
            output=output,
            verification=verification,
            details={
                "stage": "execution",
                "reasons": decision.reasons,
                "preview": preview,
                **({"approved_by": "user"} if approval_record else {}),
            },
            exit_code=exit_code,
        )
        if status == "succeeded" and undo_actions and self.undo_store is not None:
            try:
                self.undo_store.record(
                    audit_id=audit_id,
                    capability_id=capability_id,
                    summary=undo_summary or capability_id,
                    actions=undo_actions,
                )
            except Exception as exc:
                if isinstance(output, dict):
                    output["undo_record_error"] = f"{type(exc).__name__}: {exc}"
                with suppress(Exception):
                    self.undo_store.cannot(capability_id)  # or "undo that" would take back the change before it
        elif status == "succeeded" and mutating and self.undo_store is not None and capability_id not in ("undo.last", "plan.run"):
            self.undo_store.cannot(capability_id)
        return ExecutionResult(
            **base,
            status=status,
            args=normalized,
            args_digest=digest,
            output=output,
            verification=verification.to_dict() if verification else None,
            policy=decision.to_dict(),
            approval_id=approval_record["id"] if approval_record else None,
            preview=preview,
            error=error,
            exit_code=exit_code,
            audit_id=audit_id,
            finished_at=utc_now(),
            duration_ms=int((time.monotonic() - started_mono) * 1000),
        )
