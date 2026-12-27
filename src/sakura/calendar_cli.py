"""CLI for local ICS calendar listing, availability, and event writes with undo."""

import sys
from typing import Any

from .app import SakuraApp
from .calendar import CalendarError, PERIODS, availability_lines, format_event
from .render import print_proof  # noqa: I001
from .cli_common import _add_json, _emit_json, _print_execution, provenance_execution


def add_parser(sub: Any) -> None:
    parser = sub.add_parser("calendar", help="local ICS calendar: list, free slots, add/edit/delete events")
    cs = parser.add_subparsers(dest="calendar_command")

    sp = cs.add_parser("list", help="list local calendar events")
    sp.add_argument("--from", dest="from_date")
    sp.add_argument("--to", dest="to_date")
    sp.add_argument("--tz")
    _add_json(sp)

    sp = cs.add_parser("show", help="show one calendar event by UID")
    sp.add_argument("uid")
    sp.add_argument("--tz")
    _add_json(sp)

    sp = cs.add_parser("free", help="find free slots in working hours respecting events and buffer")
    sp.add_argument("--duration", type=int, default=60)
    sp.add_argument("--period", choices=PERIODS, default="this_week")
    sp.add_argument("--from", dest="from_date")
    sp.add_argument("--to", dest="to_date")
    sp.add_argument("--tz")
    sp.add_argument("--work-start", default="09:00")
    sp.add_argument("--work-end", default="17:00")
    sp.add_argument("--buffer", type=int, default=15)
    sp.add_argument("--limit", type=int, default=5)
    sp.add_argument("--weekends", action="store_true")
    _add_json(sp)

    sp = cs.add_parser("add", help="add an event to the local ICS calendar (preview with --dry-run; undoable)")
    sp.add_argument("summary")
    sp.add_argument("--start", required=True)
    sp.add_argument("--end", required=True)
    sp.add_argument("--description")
    sp.add_argument("--location")
    sp.add_argument("--tz")
    sp.add_argument("--dry-run", action="store_true")
    _add_json(sp)

    sp = cs.add_parser("edit", help="edit an event by UID (preview with --dry-run; undoable)")
    sp.add_argument("uid")
    sp.add_argument("--summary")
    sp.add_argument("--start")
    sp.add_argument("--end")
    sp.add_argument("--description")
    sp.add_argument("--location")
    sp.add_argument("--tz")
    sp.add_argument("--dry-run", action="store_true")
    _add_json(sp)

    sp = cs.add_parser("delete", help="delete an event by UID (preview with --dry-run; undoable)")
    sp.add_argument("uid")
    sp.add_argument("--dry-run", action="store_true")
    _add_json(sp)

    sp = cs.add_parser("check", help="what is wrong or old in the calendar file; changes nothing")
    _add_json(sp)
    parser.set_defaults(func=_cmd_calendar)


def _free_args(args: Any) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "duration_minutes": args.duration,
        "period": args.period,
        "work_start": args.work_start,
        "work_end": args.work_end,
        "buffer_minutes": args.buffer,
        "max_results": args.limit,
        "include_weekends": bool(args.weekends),
    }
    if args.from_date:
        payload["from_date"] = args.from_date
    if args.to_date:
        payload["to_date"] = args.to_date
    if args.tz:
        payload["timezone"] = args.tz
    return payload


def _cmd_calendar(app: SakuraApp, args) -> int:
    try:
        sub = args.calendar_command
        if sub == "list":
            events = app.calendar.list_events(
                from_date=args.from_date, to_date=args.to_date, timezone=args.tz
            )
            if args.json:
                _emit_json(events)
            else:
                for event in events:
                    print("\n".join(format_event(event)))
                if not events:
                    print("No calendar events. To begin: sakura calendar add \"Dentist\" --start 2027-01-05T10:00 --end 2027-01-05T11:00")
            return 0
        if sub == "check":
            from .threads import lint, utc_now

            found = lint(app.calendar, utc_now())
            if args.json:
                _emit_json(found)
            else:
                print("\n".join(f"- {each['event']}: {each['wrong']}" + (f"  [{each['uid']}]" if each["uid"] else "") for each in found) or "The calendar is in order.")
            return int(bool(found))
        if sub == "show":
            event = app.calendar.get_event(args.uid, timezone=args.tz)
            if args.json:
                _emit_json(event)
            else:
                print("\n".join(format_event(event)))
            return 0
        if sub == "free":
            result = app.executor.execute(
                "calendar.available", _free_args(args), actor="user", source="cli"
            )
            if args.json:
                _emit_json(result.to_dict())
            else:
                print_proof(provenance_execution(result))
                if result.status == "succeeded" and result.output:
                    for line in availability_lines(result.output):
                        print(line)
                    if result.verification:
                        state = "passed" if result.verification.get("passed") else "failed"
                        print_proof(f"verification: {state} — {result.verification.get('message')}", always=state == "failed")
                else:
                    if result.error:
                        print(f"error: {result.error}")
            return 0 if result.status in ("succeeded", "preview") else 1
        if sub == "add":
            payload: dict[str, Any] = {
                "summary": args.summary,
                "start": args.start,
                "end": args.end,
            }
            if args.description is not None:
                payload["description"] = args.description
            if args.location is not None:
                payload["location"] = args.location
            if args.tz:
                payload["timezone"] = args.tz
            result = app.executor.execute(
                "calendar.add_event", payload, actor="user", source="cli",
                dry_run=bool(args.dry_run),
            )
            return _print_execution(result, bool(args.json))
        if sub == "edit":
            payload = {"uid": args.uid}
            for field in ("summary", "start", "end", "description", "location"):
                value = getattr(args, field)
                if value is not None:
                    payload[field] = value
            if args.tz:
                payload["timezone"] = args.tz
            result = app.executor.execute(
                "calendar.edit_event", payload, actor="user", source="cli",
                dry_run=bool(args.dry_run),
            )
            return _print_execution(result, bool(args.json))
        if sub == "delete":
            result = app.executor.execute(
                "calendar.delete_event", {"uid": args.uid}, actor="user", source="cli",
                dry_run=bool(args.dry_run),
            )
            return _print_execution(result, bool(args.json))
        return 2
    except (CalendarError, ValueError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
