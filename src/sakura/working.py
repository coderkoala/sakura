"""The clock for work, by voice: "start a 25 minute focus session", "I'm starting to work on the report", "I'm done working".

It is the timer of `sakura focus`: one runs at a time, the minutes are noted for what they were spent on, and with an end Sakura keeps quiet until then."""

import re
from datetime import datetime, timezone
from typing import Any

from .capabilities import ArgSpec, Capability, CapabilityContext, CapabilityError
from .focus import FocusError, State, span, start_timer, stop_timer
from .jobs import JobError
from .verify import VerificationResult

_SPAN = r"(?:(?P<{0}>\d{{1,3}})[ -](?P<{0}u>minute|hour)s?|(?P<{0}h>half an hour|an hour))"
_ON = r"(?: (?:on|to work on|for) (?:the |my )?(?P<what>[a-z][\w' -]*?))?"
_START = tuple(re.compile(rf"(?:please |can you |could you )?(?:{each})(?: now)?(?: please)?") for each in (
    rf"(?:start|begin|do|set)(?: up)?(?: a| an| my| the| another)?(?: {_SPAN.format('a')})? (?:focus|work|working|(?P<pomodoro>pomodoro))(?: session| block| time| timer)?(?: (?:for|of) {_SPAN.format('b')})?{_ON}(?: for {_SPAN.format('c')})?",
    rf"(?:i(?:'m| am) (?:now )?(?:starting|going) to work|i(?:'m| am) starting(?: work)?|start (?:working|work)|let me work|track my time|clock me in) (?:on|for) (?:the |my )?(?P<what>[a-z][\w' -]*?)(?: for {_SPAN.format('b')})?",
    rf"(?:let me|i want to|i need to|i will|i'll) focus for {_SPAN.format('b')}{_ON}",
))
_STOP = re.compile(r"(?:please )?(?:(?:stop|end|finish|cancel) (?:the |my |this )?(?:(?:focus|work|pomodoro)(?: session| block| time| timer)?|session)|i(?:'m| am) (?:done|finished)(?: with)? (?:working|focusing)(?: on [\w' -]+)?|stop (?:working|focusing|tracking(?: my time)?)|clock me out)(?: now| for now| for today| please)*")
_HOW_LONG = re.compile(r"how long have i (?:been working|worked|been focusing|been at it|been on this)(?: on (?:this|it))?(?: now| so far| already)*")
FOCUS = "Focus"


def _minutes(match: re.Match[str]) -> int | None:
    found = match.groupdict()
    for name in ("a", "b", "c"):
        if found.get(f"{name}h"):
            return 30 if found[f"{name}h"].startswith("half") else 60
        if found.get(name):
            return int(found[name]) * (60 if found[f"{name}u"] == "hour" else 1)
    return 25 if found.get("pomodoro") else None


def meant(plain: str) -> tuple[str, dict[str, Any]] | None:
    """The tool and its values. `plain` is what was said, in small letters and with numbers as figures."""
    if _STOP.fullmatch(plain):
        return "focus.stop", {}
    for says in _START:
        if match := says.fullmatch(plain):
            what, minutes = (match["what"] or "").strip(), _minutes(match)
            if re.match(r"(?:it|that|this|me|us|\d)\b", what) or minutes is not None and not 1 <= minutes <= 480:
                return None
            return "focus.start", {**({"what": what[:1].upper() + what[1:]} if what else {}), **({"minutes": minutes} if minutes else {})}
    return None


def running(app: Any, plain: str = "how long have i worked") -> str | None:
    """How long the work has gone on, when that was asked and some goes on."""
    if not _HOW_LONG.fullmatch(plain) or not (timer := State(app.db).get("timer")):
        return None
    return f"{_ran(timer)} on {_named(timer)}."


def left(app: Any) -> str | None:
    timer = State(app.db).get("timer")
    if not timer or not timer.get("minutes"):
        return None
    seconds = timer["minutes"] * 60 - (datetime.now(timezone.utc) - datetime.fromisoformat(timer["started_at"])).total_seconds()
    return f"{_words(seconds / 60)} left for {_named(timer)}." if seconds > 0 else f"The time for {_named(timer)} is up."


def _named(timer: dict[str, Any]) -> str:
    return "your focus session" if timer["title"] == FOCUS else timer["title"][:1].lower() + timer["title"][1:]


def _words(minutes: float) -> str:
    whole = round(minutes)
    if whole < 1:
        return "Less than a minute"
    hours, rest = divmod(whole, 60)
    return " and ".join(f"{count} {name}{'s' if count != 1 else ''}" for count, name in ((hours, "hour"), (rest, "minute")) if count)


def _ran(timer: dict[str, Any]) -> str:
    return _words((datetime.now(timezone.utc) - datetime.fromisoformat(timer["started_at"])).total_seconds() / 60)


def _start(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
    if timer := State(ctx.app.db).get("timer"):
        raise CapabilityError(f"the clock already runs for {_named(timer)}. To end that, say: I'm done working")
    try:
        return start_timer(ctx.app, args["what"], args.get("minutes"))
    except (FocusError, JobError) as exc:
        raise CapabilityError(str(exc)) from exc


def _stop(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
    if not State(ctx.app.db).get("timer"):
        raise CapabilityError("no focus session runs")
    try:
        return stop_timer(ctx.app, drop=bool(args.get("drop")), minutes=args.get("worked"))
    except FocusError as exc:
        raise CapabilityError(str(exc).split(":")[0].replace("Say how long you worked", "Say how many minutes you worked")) from exc


def _begun(ctx: Any, args: dict[str, Any], output: dict[str, Any]) -> str:
    if output.get("minutes"):
        return f"{_words(output['minutes'])} for {_named(output)}, from now. I keep quiet until then."
    return f"The clock runs for {_named(output)}. Say when you are done working."


def _ended(ctx: Any, args: dict[str, Any], output: dict[str, Any]) -> str:
    if not output["saved"]:
        return "It has ended, and nothing is noted." if output["worked"] < 1 or args.get("drop") else "It has ended."
    held = f" {output['held']} {'message' if output['held'] == 1 else 'messages'} came meanwhile." if output.get("held") else ""
    return f"Noted: {_words(output['worked'])} on {_named(output)}.{held}"


def working_capabilities() -> list[Capability]:
    shared: dict[str, Any] = {"risk": frozenset({"modify"}), "permission": "change your work timer", "idempotency": "not safe to repeat", "timeout_s": 10.0, "on_shelf": True}
    return [
        Capability(id="focus.start", description="Start the clock for a focus session or for work on something. With minutes it ends by itself, and Sakura keeps quiet until then.",
                   args={"what": ArgSpec("str", "what is worked on", max_length=200, default=FOCUS), "minutes": ArgSpec("int", "how long, else until focus.stop", min_value=1, max_value=480)},
                   preview_fn=lambda args, ctx: {"mutates": True, "effect": f"start the clock for {args['what']}" + (f", for {span(args['minutes'])}" if args.get("minutes") else "")}, run_fn=_start,
                   verify_fn=lambda ctx, args, output: VerificationResult((State(ctx.app.db).get("timer") or {}).get("started_at") == output["started_at"], "the clock runs"), answer_fn=_begun, rollback="focus.stop",
                   phrases=("focus session", "start working on", "pomodoro", "track my time"), **shared),
        Capability(id="focus.stop", description="End the running focus session or work, and note the minutes.",
                   args={"drop": ArgSpec("bool", "note nothing", default=False), "worked": ArgSpec("int", "the minutes really worked, when the clock ran on by mistake", min_value=1, max_value=960)},
                   preview_fn=lambda args, ctx: {"mutates": True, "effect": "end the running work" + (" and note nothing" if args.get("drop") else " and note its time")}, run_fn=_stop,
                   verify_fn=lambda ctx, args, output: VerificationResult(State(ctx.app.db).get("timer") is None, "no clock runs"), answer_fn=_ended, rollback="start it again with focus.start",
                   phrases=("done working", "end the focus session", "stop working"), **shared),
    ]
