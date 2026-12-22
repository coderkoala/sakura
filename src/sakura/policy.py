"""Model-independent policy evaluation for typed capability requests."""

import hashlib
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .capabilities import Capability, CapabilityContext, is_sensitive_path, resolve_path

PATH_ARG_KEYS = frozenset({"input", "output", "root", "path"})
APPROVAL_RISKS = frozenset({"destructive", "privileged", "external", "irreversible"})
ALLOWED_ACTORS = frozenset({"user", "model"})
ALLOWED_SOURCES = frozenset({"cli", "deterministic", "model", "job", "task"})


@dataclass
class PolicyDecision:
    decision: str  # allow | approval_required | deny
    reasons: list[str] = field(default_factory=list)
    risks: list[str] = field(default_factory=list)
    digest: str = ""
    requires_approval: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "decision": self.decision,
            "reasons": list(self.reasons),
            "risks": list(self.risks),
            "digest": self.digest,
            "requires_approval": self.requires_approval,
        }


def canonical_args_json(args: dict[str, Any]) -> str:
    return json.dumps(args, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def canonical_digest(capability_id: str, args: dict[str, Any]) -> str:
    payload = capability_id + "\n" + canonical_args_json(args)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


class Policy:
    """Only authority for allow / approval_required / deny decisions."""

    def evaluate(
        self,
        capability: Capability,
        args: dict[str, Any],
        ctx: CapabilityContext,
        *,
        actor: str,
        source: str,
    ) -> PolicyDecision:
        digest = canonical_digest(capability.id, args)
        if actor not in ALLOWED_ACTORS:
            return PolicyDecision("deny", [f"unknown actor: {actor!r}"], [], digest)
        if source not in ALLOWED_SOURCES:
            return PolicyDecision("deny", [f"unknown source: {source!r}"], [], digest)
        risks = set(capability.dynamic_risk(args, ctx))
        reasons: list[str] = []

        path_denials = self._check_paths(capability.id, args, ctx, actor)
        if path_denials:
            return PolicyDecision(
                "deny",
                path_denials,
                sorted(risks),
                digest,
                requires_approval=False,
            )

        required_risks: set[str] = set()
        for risk in sorted(risks & APPROVAL_RISKS):
            required_risks.add(risk)
            reasons.append(f"risk '{risk}' requires approval bound to exact arguments")
        if actor == "model" and "modify" in risks:
            required_risks.add("modify")
            reasons.append("model-proposed filesystem modification requires approval")
        if actor == "model" and "read" in risks and not required_risks:
            reasons.append("read-only capability allowed for model with registered typed args")

        if required_risks:
            return PolicyDecision(
                "approval_required",
                reasons,
                sorted(risks | required_risks),
                digest,
                requires_approval=True,
            )
        return PolicyDecision("allow", reasons or ["read-only/typed action allowed"], sorted(risks), digest)

    def _check_paths(
        self, capability_id: str, args: dict[str, Any], ctx: CapabilityContext, actor: str
    ) -> list[str]:
        denials: list[str] = []
        cwd = Path(ctx.cwd).resolve(strict=False)
        for key, value in args.items():
            if key not in PATH_ARG_KEYS or not isinstance(value, str):
                continue
            try:
                resolved = resolve_path(value, ctx.cwd)
            except Exception as exc:
                denials.append(f"invalid path argument {key!r}: {exc}")
                continue
            if is_sensitive_path(resolved):
                denials.append(f"path argument {key!r} targets a sensitive location")
                continue
            if actor == "model":
                try:
                    resolved.relative_to(cwd)
                except ValueError:
                    denials.append(
                        f"model-proposed path argument {key!r} is outside the current workspace"
                    )
        return denials
