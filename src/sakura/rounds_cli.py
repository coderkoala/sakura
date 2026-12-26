"""`sakura rounds`, `sakura whatif`, `sakura tuning` and `sakura taxdates`."""

import sys
from datetime import datetime, time
from typing import Any

from .app import SakuraApp
from .calendar import CalendarError
from .cli_common import _add_json, _emit_json
from .contacts import city_today
from .focus import FocusError, State, parse_minutes, span
from .records import RecordError, parse_day
from .rounds import TAX_NOTE, start_rounds, stop_rounds, tax_dates, tuning, what_if, what_if_lines, worked_in


def add_parser(sub: Any) -> None:
    sp = sub.add_parser("rounds", help="focus in rounds with pauses: sakura rounds start WHAT, then stop to log the time")
    sp.add_argument("command", nargs="?", choices=("status", "start", "stop"), default="status")
    sp.add_argument("what", nargs="*", help="what you work on; with stop, a line on how it went")
    sp.add_argument("--rounds", type=int, default=4)
    sp.add_argument("--work", default="25m")
    sp.add_argument("--rest", default="5m")
    sp.add_argument("--check", action="store_true", help="ask in each pause what got done")
    _add_json(sp)
    sp.set_defaults(func=_cmd_rounds)
    sp = sub.add_parser("whatif", help="what one more event, or a day off, would do: sakura whatif 2027-01-08 10:00 2h, sakura whatif tomorrow off")
    sp.add_argument("day")
    sp.add_argument("time", help="such as 10:00, or off")
    sp.add_argument("how_long", nargs="?", default="1h")
    _add_json(sp)
    sp.set_defaults(func=_cmd_whatif)
    sp = sub.add_parser("tuning", help="which reminders you act on, and which to drop or move")
    _add_json(sp)
    sp.set_defaults(func=_cmd_tuning)
    sp = sub.add_parser("taxdates", help="the next usual tax dates of Nepal")
    sp.add_argument("--days", type=int, default=120)
    sp.add_argument("--keep", action="store_true", help="put them into what is due, as bills")
    _add_json(sp)
    sp.set_defaults(func=_cmd_tax)


def _say(args: Any, output: Any, lines: list[str]) -> int:
    _emit_json(output) if args.json else print("\n".join(lines))
    return 0


def _cmd_rounds(app: SakuraApp, args: Any) -> int:
    try:
        if args.command == "start":
            made = start_rounds(app, " ".join(args.what), rounds=args.rounds, work=parse_minutes(args.work), rest=parse_minutes(args.rest), check=args.check)
            return _say(args, made, [f"{made['title']}: {made['rounds']} rounds, until {datetime.fromisoformat(made['ends']).astimezone():%H:%M}."])
        if args.command == "stop":
            done = stop_rounds(app, " ".join(args.what))
            return _say(args, done, [f"{done['title']}: {done['done']} of {done['rounds']} rounds, {span(done['minutes'])} logged."])
        plan = State(app.db).get("rounds")
        if not plan:
            return _say(args, None, ["No rounds run. To start: sakura rounds start WHAT"])
        minutes, done = worked_in(plan, datetime.now().astimezone())
        return _say(args, {**plan, "minutes": minutes, "done": done}, [f"{plan['title']}: {done} of {plan['rounds']} rounds done, {span(minutes)} worked."])
    except (FocusError, RecordError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


def _cmd_whatif(app: SakuraApp, args: Any) -> int:
    today = city_today()
    try:
        off = args.time == "off"
        start = None if off else time.fromisoformat(args.time if len(args.time) == 5 else f"0{args.time}")
        output = what_if(app.executor.context(), parse_day(args.day, today), today, start=start, minutes=parse_minutes(args.how_long), off=off)
    except (RecordError, FocusError, CalendarError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    return _say(args, output, what_if_lines(output))


def _cmd_tuning(app: SakuraApp, args: Any) -> int:
    rows = tuning(app.db)
    return _say(args, rows, [f"- {each['text']}: {each['times']} times, done {each['done']}, put off {each['later']}, closed {each['closed']}" + (f". {each['idea'].capitalize()}" if each["idea"] else "") for each in rows]
                or ["There is too little to say yet: a reminder has to come three times."])


def _cmd_tax(app: SakuraApp, args: Any) -> int:
    today = city_today()
    rows = tax_dates(today, max(1, min(args.days, 400)))
    if args.keep:
        known = {(each["title"], each["due_on"]) for each in app.records.list("bill")}
        for each in rows:
            if (each["what"], each["day"]) not in known:
                app.records.add("bill", each["what"], due=each["day"])
    return _say(args, {"dates": rows, "note": TAX_NOTE}, [*(f"- {each['day']}, {each['bs']}: {each['what']}" for each in rows), TAX_NOTE, *(["They are in what is due now."] if args.keep else [])])
