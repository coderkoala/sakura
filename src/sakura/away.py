"""Shut down, sleep, and do not disturb.

A shutdown comes a minute later, so that it can be called off, and systemd says whether it is planned. Do not disturb is KDE's own, where there is
KDE, and Sakura's own messages wait as well.
"""

import shutil
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable

from .capabilities import ArgSpec, Capability, CapabilityContext, CapabilityError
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
    _run(ctx, "shutdown", KINDS[args["how"]][0], "--no-wall", "+1")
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


def away_capabilities() -> list[Capability]:
    def make(name: str, says: str, args: dict[str, ArgSpec], effect: Callable[..., str], run: Any, verify: Any, answer: Any, undo: str, phrases: tuple[str, ...], examples: Any = (), timeout: float = 30.0) -> Capability:
        return Capability(id=name, description=says, args=args, risk=frozenset({"modify"}), permission="change what this computer does", idempotency="look first whether it is still needed", rollback=undo,
                          preview_fn=lambda given, ctx: {"mutates": True, "effect": effect(given)}, run_fn=run, verify_fn=verify, answer_fn=answer, timeout_s=timeout, on_shelf=True, phrases=phrases, examples=examples)

    return [
        make("power.off", "Shut this computer down or restart it, a minute from now.", {"how": ArgSpec("str", "which", choices=tuple(KINDS), default="shut_down")},
             lambda args: f"{'restart' if args['how'] == 'restart' else 'shut down'} this computer in one minute. What is not saved in open programs is lost", _off, _off_checked,
             lambda ctx, args, output: f"The computer {KINDS[args['how']][2]} in one minute. To stop it, say: cancel the shutdown.", "none for what was not saved; power.stay stops it within the minute",
             ("shut down", "turn off the computer", "power off", "restart", "reboot"),
             (("shut down the computer", {"how": "shut_down"}), ("turn off the computer", {"how": "shut_down"}), ("restart the computer", {"how": "restart"}), ("reboot the computer", {"how": "restart"}))),
        make("power.stay", "Cancel a shutdown or restart that is planned.", {}, lambda args: "cancel the planned shutdown", _stay, lambda ctx, args, output: VerificationResult(not planned(ctx)[0], "looked again"),
             lambda ctx, args, output: "The computer stays on.", "shut it down again", ("cancel the shutdown", "stop the shutdown", "do not restart"),
             (("cancel the shutdown", {}), ("stop the shutdown", {}), ("cancel the restart", {}))),
        make("power.sleep", "Put this computer to sleep.", {}, lambda args: "put this computer to sleep. No alarm and no reminder comes while it sleeps", _sleep, _slept_checked, lambda ctx, args, output: "It slept, and is awake again.", "press a key to wake it",
             ("go to sleep", "suspend", "sleep mode", "standby"), (("put the computer to sleep", {}), ("suspend the computer", {}), ("send the computer to sleep", {})), timeout=7 * 86400.0),
        make("focus.quiet", "Do not disturb: no message pops up for a while.", {"minutes": ArgSpec("int", "how long", min_value=1, max_value=1440, default=60)}, lambda args: f"do not disturb for {span(args['minutes'])}", _quiet,
             lambda ctx, args, output: VerificationResult(_as_wished(ctx, True, output["desktop"]), "looked at the desktop and at Sakura"), _quiet_said, "focus.loud", ("do not disturb", "silence notifications", "mute notifications", "leave me alone", "focus mode"),
             (("turn on do not disturb", {}), ("do not disturb", {}), ("turn on do not disturb for 45 minutes", {"minutes": 45}), ("silence notifications for 30 minutes", {"minutes": 30}), ("silence notifications", {}))),
        make("focus.loud", "End do not disturb: messages pop up again.", {}, lambda args: "end do not disturb", _loud, lambda ctx, args, output: VerificationResult(_as_wished(ctx, False, output["desktop"]), "looked at the desktop and at Sakura"),
             lambda ctx, args, output: "Messages come through again.", "focus.quiet", ("turn off do not disturb", "notifications again"), (("turn off do not disturb", {}), ("end do not disturb", {}), ("turn notifications back on", {}))),
    ]
