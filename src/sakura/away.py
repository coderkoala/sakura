"""Shut down, sleep, and do not disturb.

A shutdown comes a minute later, so that it can be called off, and systemd says whether it is planned. Do not disturb is KDE's own, where there is
KDE, and Sakura's own messages wait as well.
"""

import shutil
import time
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable

from .capabilities import ArgSpec, Capability, CapabilityContext, CapabilityError
from .db import local_day
from .focus import State, be_quiet, quiet_until, span
from .proc import run_process
from .verify import VerificationResult

LOGIN = ("org.freedesktop.login1", "/org/freedesktop/login1", "org.freedesktop.login1.Manager")
NOTES = ("org.freedesktop.Notifications", "/org/freedesktop/Notifications", "org.freedesktop.Notifications")
SLEPT = Path("/sys/power/suspend_stats/success")
KINDS = {"shut_down": ("--poweroff", "poweroff", "shuts down"), "restart": ("--reboot", "reboot", "restarts")}


def _run(ctx: CapabilityContext, *argv: str, may_fail: bool = False) -> str:
    if not shutil.which(argv[0], path=ctx.env.get("PATH")):
        raise CapabilityError(f"this needs {argv[0]}")
    done = run_process(list(argv), timeout_s=10.0, env=ctx.env)
    if done.returncode and not may_fail:
        raise CapabilityError(f"{argv[0]} did not do it: {(done.stderr or done.stdout).strip()[:200]}")
    return done.stdout.strip()


def planned(ctx: CapabilityContext) -> tuple[str, datetime | None]:
    """`poweroff` or `reboot` and when, or nothing."""
    said = _run(ctx, "busctl", "get-property", *LOGIN, "ScheduledShutdown").split()  # (st) "poweroff" 1798123456000000
    kind, at = (said[1].strip('"'), int(said[2])) if len(said) == 3 and said[2].isdigit() else ("", 0)
    return (kind, datetime.fromtimestamp(at / 1e6, timezone.utc)) if at and kind in ("poweroff", "reboot") else ("", None)


def _off(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
    _run(ctx, "shutdown", KINDS[args["how"]][0], "--no-wall", f"+{args['minutes']}")
    return {"how": args["how"]}


def _off_checked(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> VerificationResult:
    kind, _at = planned(ctx)
    good = kind == KINDS[args["how"]][1]
    return VerificationResult(good, "it is planned" if good else "no shutdown is planned")


def _stay(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
    if not planned(ctx)[0]:
        raise CapabilityError("no shutdown is planned")
    _run(ctx, "shutdown", "-c", "--no-wall")
    return {"stays": True}


def _slept() -> int:
    try:
        return int(SLEPT.read_text())
    except (OSError, ValueError):
        return -1


def _sleep(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
    before = _slept()
    _run(ctx, "systemctl", "suspend")
    return {"before": before}


def _slept_checked(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any], wait: float = 20.0) -> VerificationResult:
    """This goes on once the computer is awake again."""
    end = time.monotonic() + wait
    while time.monotonic() < end:
        if _slept() > output["before"]:
            return VerificationResult(True, "it slept")
        time.sleep(0.25)
    return VerificationResult(False, "it did not go to sleep")


# do not disturb


def _kde(ctx: CapabilityContext) -> bool:
    return all(shutil.which(name, path=ctx.env.get("PATH")) for name in ("kwriteconfig6", "busctl")) and "KDE" in ctx.env.get("XDG_CURRENT_DESKTOP", "")


def _inhibited(ctx: CapabilityContext) -> bool:
    return _run(ctx, "busctl", "--user", "get-property", *NOTES, "Inhibited", may_fail=True) == "b true"


def _write(ctx: CapabilityContext, until: datetime | None) -> None:
    where = ("kwriteconfig6", "--notify", "--file", "plasmanotifyrc", "--group", "DoNotDisturb", "--key", "Until")
    _run(ctx, *where, *([f"{until.astimezone():%Y,%-m,%-d,%-H,%-M,%-S}"] if until else ["--delete", ""]))


def _quiet(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
    until = be_quiet(ctx.app.db, args["minutes"])
    if desktop := _kde(ctx):
        _write(ctx, until)
    return {"until": until.isoformat(timespec="seconds"), "desktop": desktop}


def _loud(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
    State(ctx.app.db).set("quiet", None)
    if desktop := _kde(ctx):
        _write(ctx, None)
    return {"desktop": desktop}


def _as_wished(ctx: CapabilityContext, wanted: bool, desktop: bool) -> bool:
    if desktop:
        for _try in range(12):  # Plasma reads its settings a moment later
            if _inhibited(ctx) == wanted:
                break
            time.sleep(0.25)
        else:
            return False
    until = quiet_until(ctx.app.db)
    return (until is not None and until > datetime.now(timezone.utc) + timedelta(seconds=1)) if wanted else State(ctx.app.db).get("quiet") is None


def _quiet_said(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> str:
    until = f"{datetime.fromisoformat(output['until']).astimezone():%H:%M}"
    return f"Do not disturb is on until {until}. Alarms still ring." if output["desktop"] else f"Sakura keeps quiet until {until}. Other programs do not know about it here."


# What may be done later without anybody there: harmless, seen or heard, and called off until then. A shutdown loses work, so it has its own tool.
ACTS: dict[str, tuple[str, str, dict[str, Any]]] = {
    "lock": ("lock the screen", "screen.lock", {}), "pause": ("pause the music or video", "player.control", {"action": "pause"}), "play": ("play the music or video", "player.control", {"action": "play"}),
    "mute": ("mute the sound", "sound.mute", {"muted": True}), "unmute": ("turn the sound on again", "sound.mute", {"muted": False}), "sleep": ("put this computer to sleep", "power.sleep", {}),
}
LATE = timedelta(minutes=5)  # a computer that wakes in the morning must not be sent back to sleep for last night


def planned_acts(ctx: CapabilityContext) -> list[dict[str, Any]]:
    """What `time.later` has planned, in the form of a reminder."""
    if ctx.app is None:
        return []
    return [{"id": each["id"], "message": says, "at": each["due_at"], "act": act} for each in ctx.app.jobs.list("scheduled", limit=500) if each["kind"] == "capability" and each["payload"].get("not_after")
            for act, (says, tool, args) in ACTS.items() if each["payload"]["capability_id"] == tool and each["payload"]["args"] == args]


def _clock(moment: str) -> str:
    at = datetime.fromisoformat(moment).astimezone()
    return f"at {at:%H:%M}" if local_day(moment) == local_day(datetime.now(timezone.utc).isoformat()) else f"on {at:%A %-d %B}, {at:%H:%M}"


def _moment(args: dict[str, Any]) -> str:
    from .jobs import JobError, parse_when

    try:
        due = parse_when(args["when"])
    except (JobError, ValueError) as exc:
        raise CapabilityError(str(exc)) from exc
    if datetime.fromisoformat(due) <= datetime.now(timezone.utc):
        raise CapabilityError("that time is over already")
    return due


def _later(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
    """The yes was for exactly this action at this time. It is kept with the job as an approval of its own, for the one action."""
    from .jobs import JobApprovalRequired, JobError

    says, tool, given = ACTS[args["what"]]
    due = _moment(args)
    plan = {"due_at": due, "not_after": (datetime.fromisoformat(due) + LATE).isoformat(timespec="seconds")}
    try:
        try:
            job = ctx.app.jobs.submit_capability(tool, given, **plan)
        except JobApprovalRequired as wanted:
            if not ctx.approval_id:  # nobody has said yes to it
                ctx.app.approvals.withdraw(wanted.approval_id, "not asked for by itself")
                raise CapabilityError(f"your rules ask for a yes before {tool}, so say it as a request that is asked back") from None
            ctx.app.approvals.approve(wanted.approval_id, wanted.digest, reason=f"time.later {ctx.approval_id or ''}".strip())
            job = ctx.app.jobs.submit_capability(tool, given, approval_id=wanted.approval_id, **plan)
    except JobError as exc:
        raise CapabilityError(str(exc)) from exc
    from .selfhealth import timer_is_off

    return {"id": job["id"], "message": says, "at": job["due_at"], **({"it_will_not_come_yet": why} if (why := timer_is_off(ctx.app)) else {})}


def _call_off(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
    found = _planned(ctx, args)
    for each in found:
        ctx.app.jobs.cancel(each["id"])
        if approval := ctx.app.jobs.get(each["id"])["payload"].get("approval_id"):
            ctx.app.approvals.withdraw(approval, "called off")
    return {"cancelled": found}


def _planned(ctx: CapabilityContext, args: dict[str, Any]) -> list[dict[str, Any]]:
    if not (found := [each for each in planned_acts(ctx) if args.get("what") in (None, each["act"])]):
        raise CapabilityError("nothing like that is planned")
    return found


def away_capabilities() -> list[Capability]:
    def make(name: str, says: str, args: dict[str, ArgSpec], effect: Callable[..., str], run: Any, verify: Any, answer: Any, undo: str, phrases: tuple[str, ...], examples: Any = (), timeout: float = 30.0) -> Capability:
        return Capability(id=name, description=says, args=args, risk=frozenset({"modify"}), permission="change what this computer does", idempotency="look first whether it is still needed", rollback=undo,
                          preview_fn=lambda given, ctx: {"mutates": True, "effect": effect(given)}, run_fn=run, verify_fn=verify, answer_fn=answer, timeout_s=timeout, on_shelf=True, phrases=phrases, examples=examples)

    return [
        make("power.off", "Shut this computer down or restart it, a minute from now or later.", {"how": ArgSpec("str", "which", choices=tuple(KINDS), default="shut_down"), "minutes": ArgSpec("int", "minutes from now, at least one", min_value=1, max_value=1440, default=1)},
             lambda args: f"{'restart' if args['how'] == 'restart' else 'shut down'} this computer in {span(args['minutes']) if args['minutes'] > 1 else 'one minute'}. What is not saved in open programs is lost", _off, _off_checked,
             lambda ctx, args, output: f"The computer {KINDS[args['how']][2]} in {span(args['minutes']) if args['minutes'] > 1 else 'one minute'}. To stop it, say: cancel the shutdown.", "none for what was not saved; power.stay stops it until then",
             ("shut down", "turn off the computer", "power off", "restart", "reboot"),
             (("shut down the computer", {"how": "shut_down"}), ("turn off the computer", {"how": "shut_down"}), ("restart the computer", {"how": "restart"}), ("reboot the computer", {"how": "restart"}))),
        make("power.stay", "Cancel a shutdown or restart that is planned.", {}, lambda args: "cancel the planned shutdown", _stay, lambda ctx, args, output: VerificationResult(not planned(ctx)[0], "looked again"),
             lambda ctx, args, output: "The computer stays on.", "shut it down again", ("cancel the shutdown", "stop the shutdown", "do not restart"),
             (("cancel the shutdown", {}), ("stop the shutdown", {}), ("cancel the restart", {}))),
        replace(make("time.later", "Do one of these later and not now: \"lock the screen in five minutes\", \"stop the music in half an hour\".",
             {"what": ArgSpec("str", "which", choices=tuple(ACTS), required=True), "when": ArgSpec("str", "+30m, at 23:00 or tomorrow 9am", required=True, max_length=40)}, lambda args: "", _later,
             lambda ctx, args, output: VerificationResult(any(each["id"] == output["id"] and each["at"] == output["at"] and each["act"] == args["what"] for each in planned_acts(ctx)), "looked at what is planned"),
             lambda ctx, args, output: f"I will {output['message']} {_clock(output['at'])}." + (f" But it cannot come yet: {output['it_will_not_come_yet']}." if output.get("it_will_not_come_yet") else ""), "time.not_later",
             ("later", "in half an hour", "in ten minutes", "sleep timer")), preview_fn=lambda args, ctx: {"mutates": True, "effect": f"{ACTS[args['what']][0]} {_clock(_moment(args))}"}),
        replace(make("time.not_later", "Drop what time.later has planned.", {"what": ArgSpec("str", "which, else all of it", choices=tuple(ACTS))}, lambda args: "", _call_off,
             lambda ctx, args, output: VerificationResult(not {each["id"] for each in output["cancelled"]} & {each["id"] for each in planned_acts(ctx)}, "looked again"),
             lambda ctx, args, output: "Called off: " + "; ".join(each["message"] for each in output["cancelled"]) + ".", "plan it again", ("do not lock", "cancel the sleep timer")),
             preview_fn=lambda args, ctx: {"mutates": True, "effect": "do not " + ", and do not ".join(f"{each['message']} {_clock(each['at'])}" for each in _planned(ctx, args))}),
        make("power.sleep", "Put this computer to sleep.", {}, lambda args: "put this computer to sleep. No alarm and no reminder comes while it sleeps", _sleep, _slept_checked, lambda ctx, args, output: "It slept, and is awake again.", "press a key to wake it",
             ("go to sleep", "suspend", "sleep mode", "standby"), (("put the computer to sleep", {}), ("suspend the computer", {}), ("send the computer to sleep", {})), timeout=7 * 86400.0),
        make("focus.quiet", "Do not disturb: no message pops up for a while.", {"minutes": ArgSpec("int", "how long", min_value=1, max_value=1440, default=60)}, lambda args: f"do not disturb for {span(args['minutes'])}", _quiet,
             lambda ctx, args, output: VerificationResult(_as_wished(ctx, True, output["desktop"]), "looked at the desktop and at Sakura"), _quiet_said, "focus.loud", ("do not disturb", "silence notifications", "mute notifications", "leave me alone", "focus mode"),
             (("turn on do not disturb", {}), ("do not disturb", {}), ("turn on do not disturb for 45 minutes", {"minutes": 45}), ("silence notifications for 30 minutes", {"minutes": 30}), ("silence notifications", {}))),
        make("focus.loud", "End do not disturb: messages pop up again.", {}, lambda args: "end do not disturb", _loud, lambda ctx, args, output: VerificationResult(_as_wished(ctx, False, output["desktop"]), "looked at the desktop and at Sakura"),
             lambda ctx, args, output: "Messages come through again.", "focus.quiet", ("turn off do not disturb", "notifications again"), (("turn off do not disturb", {}), ("end do not disturb", {}), ("turn notifications back on", {}))),
    ]
