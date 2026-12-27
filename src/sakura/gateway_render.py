"""Gateway rendering helpers: terminal ask view, explanations, and result formatting."""

import re
import shutil
import sys
from typing import Any, Callable

from . import reasoning
from .app import SakuraApp
from .approvals import ApprovalError
from .browser import BROWSER_IDS
from .capabilities import CapabilityError
from .executor import ExecutionResult
from .planner import PlanResult
from .proc import CancelToken, sigint_cancel
from .web import LOOKUP_IDS
from .terminal import (
    AskView,
    Theme,
    call_text,
    clean,
    echo,
)


def reads_like_a_question(tokens: list[str]) -> bool:
    return len(tokens) >= 4 or tokens[-1].endswith("?")


def for_the_user(result: ExecutionResult) -> Any:
    """What a result has to say to the user. A page is in the window next to them, and names with "_" are Sakura's own notes."""
    if not isinstance(result.output, dict):
        return result.output
    return {} if result.capability_id in BROWSER_IDS else {name: value for name, value in result.output.items() if not name.startswith("_")}


ELSEWHERE = ("browser", "local", "mail", "mcp", "plan", "remote", "shell")  # what these do is not known to be undone, whatever they declare


def may_stand(app: SakuraApp, approval_id: str) -> bool:
    """Whether the owner may say yes for the rest of the conversation: what can be undone, and looking things up on the web.

    The owner chose this on 27 December 2026. Never for deletes, commands, mail, other computers or production.
    """
    try:
        return app.approvals.get(approval_id)["capability_id"] in LOOKUP_IDS or undoable(app, approval_id)
    except ApprovalError:
        return False


def undoable(app: SakuraApp, approval_id: str) -> bool:
    """A change on this computer that can be taken back. The card of anything else says so in red."""
    try:
        record = app.approvals.get(approval_id)
        capability = app.registry.get(record["capability_id"])
        return can_go_back(capability, record["args"], app.executor.context()) and not (record.get("preview") or {}).get("confirm")
    except (ApprovalError, KeyError, ValueError, CapabilityError):
        return False


def can_go_back(capability: Any, args: dict[str, Any], ctx: Any) -> bool:
    risk = capability.dynamic_risk(args, ctx)
    if capability.alone or capability.id.split(".")[0] in ELSEWHERE:
        return False
    declared = bool(capability.rollback) and not re.match(r"(?i)none\b", capability.rollback) and "no automatic rollback" not in capability.rollback
    return risk <= {"read", "modify"} and declared


def ask_on_screen(
    app: SakuraApp, ask: Callable[..., PlanResult], theme: Theme, width: int, *, decide: str = "To decide, type approve", here: bool = True
) -> PlanResult:
    """Show a whole exchange with the model at a terminal. `ask` is `Planner.ask` or `carry_on` with its request."""
    token = CancelToken()
    view = AskView(
        sys.stdout,
        theme,
        min(width, shutil.get_terminal_size().columns),
        app.registry,
        reasoning_mode=reasoning.display_name(app.db, app.config),
    )
    try:
        with echo(False), sigint_cancel(token):
            result = ask(on_text=view.on_text, on_event=view.on_event, cancel_token=token)
    finally:
        view.status.clear()
    view.finish(result)
    if here and result.status == "approval_required" and result.paused:  # the card comes next and says all of it
        if view._gap:
            print()
        return result
    said = explain(result, theme, app.registry, decide)
    for line in ["", *said] if said and view._gap else said:
        print(line)
    return result


def explain(result: PlanResult, theme: Theme, registry: Any, decide: str) -> list[str]:
    """What the user needs to know when an ask did not simply succeed."""
    error = clean(result.error or result.status.replace("_", " "))
    bad = theme("bad", "✗")
    if result.status == "succeeded":
        return []
    if result.status == "cancelled":
        return [theme("dim", f"Stopped after {(result.elapsed_ms or 0) / 1000:.1f} s.")]
    if result.status == "approval_required":
        approval = result.approval or {}
        preview = approval.get("preview") or {}
        if preview.get("steps"):
            lines = [" Sakura wants to run these steps, in this order:"]
            for number, step in enumerate(preview["steps"], start=1):
                lines.append(f"  {number}. {theme('bold', clean(step['step']))}  {theme('dim', 'on ' + clean(step['on']))}")
        else:
            args = next((step.get("args") for step in reversed(result.steps) if step.get("args")), {})
            call = call_text(approval.get("capability_id") or "", args, registry)
            lines = [f" Sakura wants to run {theme('bold', call)} on {clean(preview.get('on') or '?')}"]
        return [
            theme("warn", "?") + lines[0],
            *lines[1:],
            *(["  That would " + clean(str(preview["effect"])).replace("\n", " ")[:300]] if preview.get("effect") and not preview.get("steps") else []),
            "  Nothing has run. " + theme("accent", decide),
        ]
    if result.status == "model_unavailable":
        started = result.model_start or {}
        if started.get("ok"):
            first = f"{bad} The model was not running; Sakura started it. Ask again in a moment."
        elif started:
            first = f"{bad} The model is not answering. Could not start it: {clean(str(started.get('error') or 'unknown error'))}"
        else:
            first = f"{bad} The model is not answering. To start it: sakura models service start"
        lines = [first, theme("dim", "  " + error)]
        if result.suggestions:
            lines.append(theme("dim", "  Without the model, these work here: " + " | ".join(result.suggestions)))
        else:
            lines.append(theme("dim", "  Commands such as status, ?files, ?git, memory and jobs work without it."))
        return lines
    if result.status == "model_verification_failed":
        lines = [f"{bad} The model's files have not been verified. Run: sakura models verify", theme("dim", "  " + error)]
        if result.suggestions:
            lines.append(theme("dim", "  Without the model, these work here: " + " | ".join(result.suggestions)))
        return lines
    return [f"{bad} {error[:1].upper()}{error[1:]}"]
