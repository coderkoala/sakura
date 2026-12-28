"""A stopwatch: when it was started, and how long that is ago. It is kept in the database, so it runs on when Sakura is closed."""

import re
import time
from typing import Any

from .capabilities import ArgSpec, Capability, CapabilityContext, CapabilityError
from .focus import State
from .verify import VerificationResult

KEY = "stopwatch"
ID = "time.stopwatch"
_THE = r"(?:the |a |my )?stop ?watch"
SAID = (
    ("start", re.compile(rf"(?:please )?(?:start|begin|run|restart|reset)(?: up)? {_THE}(?: again| now)?(?: please)?|(?:please )?time (?:me|this)(?: please)?")),
    ("stop", re.compile(rf"(?:please )?(?:stop|end|finish|halt) {_THE}(?: now)?(?: please)?")),
    ("read", re.compile(rf"how long (?:has|is) {_THE}(?: been)?(?: running| on)?(?: now)?|(?:check|read|show(?: me)?|what(?:'s| is| does)(?: on)?) {_THE}(?: at| say| now)?")),
)


def meant(plain: str) -> str | None:
    """What somebody wants of the stopwatch, from words in small letters without a full stop."""
    return next((do for do, each in SAID if each.fullmatch(plain)), None)


def lasted(seconds: float) -> str:
    whole = max(0, round(seconds))
    parts = ((whole // 3600, "hour"), (whole % 3600 // 60, "minute"), (whole % 60, "second"))
    return " ".join(f"{count} {name}{'' if count == 1 else 's'}" for count, name in parts if count) or "0 seconds"


def _run(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
    state, now = State(ctx.app.db), time.time()
    began = (state.get(KEY) or {}).get("began")
    if args["do"] == "start":
        state.set(KEY, {"began": now})
        return {"do": "start", "seconds": 0, "before": round(now - began, 1) if began else None}
    if not began:
        raise CapabilityError("no stopwatch is running")
    if args["do"] == "stop":
        state.set(KEY, None)
    return {"do": args["do"], "seconds": round(now - began, 1), "before": None}


def told(output: dict[str, Any]) -> str:
    if output["do"] == "start":
        return "The stopwatch is running." + (f" The one before was at {lasted(output['before'])}." if output["before"] else "")
    return f"{lasted(output['seconds'])}." if output["do"] == "stop" else f"{lasted(output['seconds'])} so far."


def _checked(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> VerificationResult:
    good = bool(State(ctx.app.db).get(KEY)) == (args["do"] != "stop")
    return VerificationResult(good, "looked again" if good else "the stopwatch is not as it should be")


def stopwatch_capabilities() -> list[Capability]:
    return [
        Capability(
            id=ID, description="A stopwatch: start it, read it, or stop it and hear how long it ran.",
            args={"do": ArgSpec("str", "which", choices=("start", "read", "stop"), required=True)},
            risk=frozenset({"modify"}), permission="keep when the stopwatch was started", idempotency="starting again begins at zero", rollback="none: the time runs on",
            preview_fn=lambda args, ctx: {"mutates": args["do"] != "read", "effect": f"{args['do']} the stopwatch"},
            run_fn=_run, verify_fn=_checked, answer_fn=lambda ctx, args, output: told(output), timeout_s=5.0, on_shelf=True, phrases=("stopwatch", "stop watch"),
            examples=(("start a stopwatch", {"do": "start"}), ("start the stopwatch", {"do": "start"}), ("stop the stopwatch", {"do": "stop"}), ("how long has the stopwatch been running", {"do": "read"})),
        )
    ]
