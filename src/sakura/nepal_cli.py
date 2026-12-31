"""CLI for the Nepal layer: BS date conversion, festival calendar and lead-up reminders."""

import sys
from typing import Any

from .plural import many
from .app import SakuraApp
from .render import print_proof  # noqa: I001
from .cli_common import _add_json, _emit_json, provenance_execution
from .contacts import city_today
from .jobs import JobError
from .nepal import (
    NepalError,
    bs_to_ad,
    calendar_lines,
    date_payload,
    parse_ad,
    parse_bs,
    plan_festival_reminder,
)


def add_parser(sub: Any) -> None:
    parser = sub.add_parser(
        "nepal",
        help="Nepal layer: Bikram Sambat dates, festival/holiday calendar and lead-up reminders",
    )
    ns = parser.add_subparsers(dest="nepal_command")

    sp = ns.add_parser(
        "date",
        aliases=["convert"],
        help="convert and format a Gregorian or Bikram Sambat date (default today)",
    )
    sp.add_argument("date", nargs="?", default="today", help="date YYYY-MM-DD or today (default today)")
    sp.add_argument("--bs", action="store_true", help="treat the input date as Bikram Sambat (YYYY-MM-DD)")
    sp.add_argument("--locale", choices=("en", "ne"), default="en", help="human output language")
    _add_json(sp)

    sp = ns.add_parser(
        "calendar",
        help="list upcoming Nepal festivals/holidays with lead-up windows (read-only, verified)",
    )
    sp.add_argument("--within-days", type=int, help="look ahead N days (default 90; 0 = today only)")
    sp.add_argument("--query", help="festival/holiday name or keyword such as dashain, tihar, holi")
    sp.add_argument("--today-only", action="store_true", help="only report today's festival/holiday status")
    _add_json(sp)

    sp = ns.add_parser(
        "remind",
        help="schedule a local jobs reminder ahead of the next matching festival",
    )
    sp.add_argument("event", help="festival/holiday name or keyword (dashain, tihar, holi, ...)")
    sp.add_argument("--days-before", type=int, help="days before the festival (default: the festival's lead time)")
    sp.add_argument("--time", default="09:00", help="local time HH:MM (default 09:00)")
    _add_json(sp)

    parser.set_defaults(func=_cmd_nepal)


def _date_command(args: Any) -> int:
    raw = str(getattr(args, "date", "today") or "today").strip()
    as_bs = bool(getattr(args, "bs", False))
    if as_bs:
        if raw.lower() in ("today", "now"):
            raise NepalError("with --bs give a BS date as YYYY-MM-DD")
        ad = bs_to_ad(*parse_bs(raw))
        input_kind = "bs"
    elif raw.lower() in ("today", "now"):
        ad = city_today()
        input_kind = "today"
    else:
        ad = parse_ad(raw)
        input_kind = "ad"
    payload = date_payload(ad, input_kind=input_kind)
    if getattr(args, "json", False):
        _emit_json(payload)
    elif getattr(args, "locale", "en") == "ne":
        line = f"{payload['bs_nepali']} ({payload['weekday_np']}) = {payload['bs']} BS = {payload['ad']}"
        if payload["bs_provisional"]:
            line += " [BS 2084+ provisional calendar]"
        print(line)
    else:
        line = (
            f"{payload['ad']} ({payload['weekday']}) = {payload['bs']} BS = "
            f"{payload['bs_formatted']} = {payload['bs_nepali']}"
        )
        if payload["bs_provisional"]:
            line += " [BS 2084+ provisional calendar]"
        print(line)
    return 0


def _calendar_command(app: SakuraApp, args: Any) -> int:
    payload: dict[str, Any] = {}
    if args.within_days is not None:
        payload["within_days"] = args.within_days
    if args.query:
        payload["query"] = args.query
    if args.today_only:
        payload["today_only"] = True
    result = app.executor.execute("nepal.calendar", payload, actor="user", source="cli")
    if args.json:
        _emit_json(result.to_dict())
    else:
        print_proof(provenance_execution(result))
        if result.status == "succeeded" and result.output:
            for line in calendar_lines(result.output):
                print(line)
            if result.verification:
                state = "passed" if result.verification.get("passed") else "failed"
                print_proof(f"verification: {state} — {result.verification.get('message')}", always=state == "failed")
        elif result.error:
            print(f"error: {result.error}")
    return 0 if result.status in ("succeeded", "preview") else 1


def _remind_command(app: SakuraApp, args: Any) -> int:
    plan = plan_festival_reminder(
        args.event, days_before=args.days_before, time_text=args.time
    )
    job = app.jobs.submit_reminder(plan["message"], due_at=plan["due_at"])
    payload = {
        "job": job,
        "event": plan["event"],
        "days_before": plan["days_before"],
        "time": plan["time"],
        "reminder_date": plan["reminder_date"],
        "due_local": plan["due_local"],
        "message": plan["message"],
    }
    if args.json:
        _emit_json(payload)
    else:
        print(f"Scheduled reminder {job['id']} for {plan['event']['name']}.")
        print(
            f"due: {plan['due_local']} local ({plan['due_at']} UTC) — "
            f"{many(plan['days_before'], 'day')} before {plan['event']['date']}"
        )
        print(f"message: {plan['message']}")
    return 0


def _cmd_nepal(app: SakuraApp, args: Any) -> int:
    try:
        sub = getattr(args, "nepal_command", None)
        if sub in (None, "date", "convert"):
            return _date_command(args)
        if sub == "calendar":
            return _calendar_command(app, args)
        if sub == "remind":
            return _remind_command(app, args)
        return 2
    except (NepalError, JobError, ValueError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
