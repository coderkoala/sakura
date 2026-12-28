"""Model-independent policy evaluation for typed capability requests."""

import hashlib
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .browser import BROWSER_IDS
from .capabilities import Capability, CapabilityContext, is_sensitive_path, resolve_path
from .feeds import FEED_OF, is_on
from .mcp import not_typed, origin
from .web import LOOKUP_IDS, SEARCH_ID, WebAccess

PATH_ARG_KEYS = frozenset({"input", "inputs", "output", "root", "path"})
# What needs approval whoever asks, and why.
APPROVAL_RISKS = {
    "destructive": "it can destroy data",
    "external": "it acts outside this computer",
    "irreversible": "it cannot be undone",
    "privileged": "it needs special rights",
}
ALLOWED_ACTORS = frozenset({"user", "model"})
ALLOWED_SOURCES = frozenset({"cli", "deterministic", "model", "job", "task", "code"})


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


def canonical_digest(capability_id: str, args: dict[str, Any], *binding: str) -> str:
    payload = "\n".join([capability_id, canonical_args_json(args), *binding])
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def request_digest(capability: Capability, args: dict[str, Any], ctx: CapabilityContext) -> str:
    """What an approval is bound to: the exact arguments, what the capability itself adds, and every step of a plan."""
    binding = [capability.binding_fn(args, ctx)] if capability.binding_fn else []
    binding += [request_digest(step, values, ctx) for step, values in capability.steps(args, ctx)]
    return canonical_digest(capability.id, args, *binding)


class Policy:
    """Only authority for allow / approval_required / deny decisions."""

    def __init__(self, web: WebAccess | None = None):
        self.web = web  # the owner's setting for looking things up

    def _allowed_beforehand(self, capability: Capability, args: dict[str, Any], ctx: CapabilityContext, risks: set[str], source: str) -> tuple[bool, str]:
        """Whether something the user agreed to earlier covers this request, and the reason for the records.

        There are four such permissions. `[web] mode` is for the two capabilities that look things up, and `looks` in `mcp.toml` for the tools
        that it names. They never cover words that the user did not type and that are from here. The third is an approval to look at pages in
        the browser window for the rest of a conversation. The fourth is a feed that the owner switched on: its address is
        fixed in the code, and no argument changes it. All of them waive the approval that `external` needs, and nothing else.
        """
        plain = f"external ({APPROVAL_RISKS['external'] if not origin(capability.id) else 'another program does it, and Sakura cannot see what that sends elsewhere'})"
        if capability.only_looks and risks == {"external"}:
            if source == "model" and ctx.web is None:
                return False, "external (Sakura cannot tell whose words these are)"
            private = not_typed(capability, args, ctx)
            if private:
                return False, f"external (you did not type these words, they are from your notes, files or computer: {', '.join(private[:20])})"
            return True, "allowed beforehand: you declared that this tool only looks"
        if capability.id in BROWSER_IDS:
            looks = risks == {"external"} and ctx.web is not None and ctx.web.window_allowed
            return looks, "allowed beforehand: looking in the browser window was approved for this conversation" if looks else plain
        if capability.id in FEED_OF and risks == {"read", "external"}:
            on = ctx.records is not None and is_on(ctx.records.db, FEED_OF[capability.id])
            return on, f"allowed beforehand: you switched the feed {FEED_OF[capability.id]!r} on" if on else plain
        if self.web is None or not self.web.enabled or capability.id not in LOOKUP_IDS:
            return False, plain
        private = ctx.web.private_words(args["query"]) if capability.id == SEARCH_ID and ctx.web is not None else []
        if private:
            return False, f"external (you did not type these words, they are from your notes, files or computer: {', '.join(private)})"
        if self.web.mode == "on":
            return True, "allowed beforehand: looking things up is on"
        if ctx.web is not None and ctx.web.allowed:
            return True, "allowed beforehand: approved for this conversation"
        return False, plain

    def evaluate(
        self,
        capability: Capability,
        args: dict[str, Any],
        ctx: CapabilityContext,
        *,
        actor: str,
        source: str,
        digest: str | None = None,
    ) -> PolicyDecision:
        if capability.alone and source in ("job", "task"):  # before anything asks the browser what the request is about
            return PolicyDecision("deny", [f"{capability.id} only runs while you look on, not in a job or a task"], sorted(capability.risk), canonical_digest(capability.id, args))
        digest = digest or request_digest(capability, args, ctx)
        if actor not in ALLOWED_ACTORS:
            return PolicyDecision("deny", [f"unknown actor: {actor!r}"], [], digest)
        if source not in ALLOWED_SOURCES:
            return PolicyDecision("deny", [f"unknown source: {source!r}"], [], digest)
        if (actor == "model" or source in ("model", "job", "task")) and (kept := [each.id for each in (capability, *(step for step, _values in capability.steps(args, ctx))) if each.owner_only]):
            return PolicyDecision("deny", [f"{kept[0]} only runs on the owner's own words, never for a model, a job or a task. Do not try another way: tell the owner to say it as a request of its own"], sorted(capability.risk), digest)
        risks = set(capability.dynamic_risk(args, ctx))
        reasons: list[str] = []
        path_denials = [
            reason
            for target, values in [(capability, args), *capability.steps(args, ctx)]
            for reason in (self._check_paths(target.id, values, ctx, actor, target.path_args) if target.paths else ())
        ]
        if path_denials:
            return PolicyDecision(
                "deny",
                path_denials,
                sorted(risks),
                digest,
                requires_approval=False,
            )

        required_risks: set[str] = set()
        for risk in sorted(risks & APPROVAL_RISKS.keys()):
            if risk == "external":
                allowed, reason = self._allowed_beforehand(capability, args, ctx, risks, source)
                reasons.append(reason)
                if not allowed:
                    required_risks.add(risk)
                continue
            required_risks.add(risk)
            reasons.append(f"{risk} ({APPROVAL_RISKS[risk]})")
        if actor == "model" and "modify" in risks:
            required_risks.add("modify")
            reasons.append("modify (a model asked for the change)")
        if actor == "model" and "read" in risks and not required_risks:
            reasons.append("read-only capability allowed for model with registered typed args")
        always = bool(getattr(capability, "always_approval", False)) or any(
            bool(getattr(step, "always_approval", False))
            for step, _values in capability.steps(args, ctx)
        )
        if always:
            reasons.append("requires the user's approval before it runs")

        if required_risks or always:
            return PolicyDecision(
                "approval_required",
                reasons,
                sorted(risks | required_risks),
                digest,
                requires_approval=True,
            )
        return PolicyDecision("allow", reasons or ["read-only/typed action allowed"], sorted(risks), digest)

    def _check_paths(
        self, capability_id: str, args: dict[str, Any], ctx: CapabilityContext, actor: str,
        extra_keys: tuple[str, ...] = (),
    ) -> list[str]:
        denials: list[str] = []
        cwd = Path(ctx.cwd).resolve(strict=False)
        keys = PATH_ARG_KEYS | set(extra_keys)
        for key, value in args.items():
            if key not in keys:
                continue
            values = [value] if isinstance(value, str) else value if isinstance(value, (list, tuple)) else []
            if not values:
                continue
            for raw in values:
                if not isinstance(raw, str):
                    denials.append(f"invalid path argument {key!r}: entries must be strings")
                    continue
                try:
                    resolved = resolve_path(raw, ctx.cwd)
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
                            f"model-proposed path argument {key!r} is outside the current workspace, {cwd}. Only the user can choose "
                            "another one, by opening Sakura there"
                        )
        return denials
