"""`sakura todo`, `sakura focus` and `sakura quiet`."""

import sys
from datetime import datetime, timezone
from typing import Any

from .plural import many
from .app import SakuraApp
from .calendar import CalendarError
from .cli_common import _add_json, _emit_json, _interactive_approver
from .contacts import city_today
from .focus import FocusError, State, be_quiet, held_since, parse_minutes, quiet_until, span, start_timer, stop_timer
from .records import RecordError, line, parse_day


def add_parser(sub: Any) -> None:
    todo = sub.add_parser("todo", help="tasks: what to do now, a plan for the day, done, not today")
    commands = todo.add_subparsers(dest="todo_command")
    sp = commands.add_parser("add", help="add a task: sakura todo add 'Call the bank' --context phone --minutes 10 --due tomorrow")
    sp.add_argument("title")
    for name, about in (("due", "a date, tomorrow or +3d"), ("minutes", "how long it may take: 15, 1h"), ("context", "computer, phone, errands, home"),
                        ("project", "which project"), ("waiting", "who or what it waits for; a mail from them brings it back"), ("only", "a network or computer: hidden until you are there")):
        sp.add_argument(f"--{name}", help=about)
    _add_json(sp)
    sp = commands.add_parser("next", help="what can be done now")
    sp.add_argument("--minutes", help="the time at hand")
    sp.add_argument("--context")
    _add_json(sp)
    sp = commands.add_parser("plan", help="put the tasks into the free time of a day")
    sp.add_argument("day", nargs="?", choices=("today", "tomorrow"), default="today")
    _add_json(sp)
    sp = commands.add_parser("done", help="finish a task")
    sp.add_argument("task", help="title or number")
    _add_json(sp)
    sp = commands.add_parser("later", help="not today: sakura todo later TASK [+3d|2027-01-05|someday]")
    sp.add_argument("task", help="title or number")
    sp.add_argument("until", nargs="?", default="tomorrow")
    _add_json(sp)
    sp = commands.add_parser("all", help="every open task, also those that wait or are put off")
    _add_json(sp)
    todo.set_defaults(func=_cmd_todo)

    focus = sub.add_parser("focus", help="a timer for what you work on, and where the time went")
    commands = focus.add_subparsers(dest="focus_command")
    sp = commands.add_parser("start", help="sakura focus start 'Tax form' --for 25m. With an end, nothing pops up until then")
    sp.add_argument("what")
    sp.add_argument("--for", dest="minutes", help="25m, 1h")
    _add_json(sp)
    sp = commands.add_parser("stop", help="end the timer and keep the time")
    sp.add_argument("--note", default="")
    sp.add_argument("--worked", help="the time to keep, when the timer ran on without you")
    sp.add_argument("--drop", action="store_true", help="keep nothing")
    _add_json(sp)
    _add_json(commands.add_parser("status", help="what runs now"))
    sp = commands.add_parser("spent", help="where the time went")
    sp.add_argument("--days", type=int, default=7)
    _add_json(sp)
    focus.set_defaults(func=_cmd_focus)

    quiet = sub.add_parser("quiet", help="keep notifications off the screen for a while: sakura quiet 2h, sakura quiet off")
    quiet.add_argument("how_long", nargs="?", help="25m, 2h, or off")
    _add_json(quiet)
    quiet.set_defaults(func=_cmd_quiet)


def _run(app: SakuraApp, args: Any, name: str, given: dict[str, Any]) -> int:
    capability = app.registry.get(name)
    result = app.executor.execute(name, {key: value for key, value in given.items() if value is not None}, actor="user", source="cli",
                                  interactive_approver=_interactive_approver(getattr(args, "json", False)))
    if getattr(args, "json", False):
        _emit_json(result.to_dict())
    elif result.status == "succeeded":
        said = capability.answer_fn(app.executor.context(), result.args, result.output)
        print(said if isinstance(said, str) else "\n".join(said))
    else:
        print(f"error: {result.error or result.status}" + (". Type this command at a terminal to be asked" if result.status == "approval_required" else ""), file=sys.stderr)
    return 0 if result.status == "succeeded" else 1


def _show(args: Any, item: dict[str, Any]) -> int:
    if getattr(args, "json", False):
        _emit_json(item)
    else:
        print(line(item, city_today()))
    return 0


def _task(app: SakuraApp, what: str) -> dict[str, Any]:
    """A title that a task shares with another record means the task here."""
    text = what.removeprefix("#")
    named = [] if text.isdigit() else [item for item in app.records.list("task") if item["title"].lower() == " ".join(text.lower().split())]
    item = named[0] if named else app.records.find(what)
    if item["kind"] != "task":
        raise RecordError(f"#{item['id']} {item['title']} is a {item['kind']}, not a task")
    return item


def _cmd_todo(app: SakuraApp, args: Any) -> int:
    command, today = args.todo_command or "next", city_today()
    try:
        if command == "add":
            fields = {name: getattr(args, name) for name in ("context", "project", "waiting", "only") if getattr(args, name)}
            if args.minutes:
                fields["minutes"] = parse_minutes(args.minutes)
            return _show(args, app.records.add("task", args.title, fields=fields, due=args.due))
        if command == "next":
            minutes = getattr(args, "minutes", None)
            return _run(app, args, "todo.next", {"minutes": parse_minutes(minutes) if minutes else None, "context": getattr(args, "context", None)})
        if command == "plan":
            return _run(app, args, "todo.plan", {"day": args.day})
        if command == "all":
            items = app.records.list("task", today=today)
            if getattr(args, "json", False):
                _emit_json(items)
            else:
                print("\n".join(line(item, today) for item in items) or "There are no tasks.")
            return 0
        item = _task(app, args.task)
        if command == "done":
            return _show(args, app.records.log(item["id"]))
        until = args.until.lower()
        fields = {"someday": "yes", "from": ""} if until == "someday" else {"someday": "", "from": parse_day(until, today).isoformat()}
        return _show(args, app.records.edit(item["id"], fields=fields))
    except (RecordError, FocusError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


def _timer_line(app: SakuraApp) -> str:
    timer = State(app.db).get("timer")
    if not timer:
        return "No timer runs."
    ran = (datetime.now(timezone.utc) - datetime.fromisoformat(timer["started_at"])).total_seconds() / 60
    of = f" of {span(timer['minutes'])}" if timer.get("minutes") else ""
    return f"{timer['title']}: {span(ran)}{of}" + (". The time is up" if timer.get("minutes") and ran >= timer["minutes"] else "")


def _cmd_focus(app: SakuraApp, args: Any) -> int:
    command, as_json = args.focus_command or "status", getattr(args, "json", False)
    try:
        if command == "spent":
            return _run(app, args, "focus.spent", {"days": args.days})
        if command == "status":
            if as_json:
                _emit_json(State(app.db).get("timer"))
            else:
                print(_timer_line(app))
            return 0
        if command == "start":
            timer = start_timer(app, args.what, parse_minutes(args.minutes) if args.minutes else None)
            if as_json:
                _emit_json(timer)
            else:
                print(f"{timer['title']}: started" + (f", {span(timer['minutes'])}. Nothing pops up until then" if timer["minutes"] else ""))
            return 0
        done = stop_timer(app, note=args.note, minutes=parse_minutes(args.worked) if args.worked else None, drop=args.drop)
        if as_json:
            _emit_json(done)
        else:
            print(f"{done['title']}: " + (f"{span(done['worked'])} logged" if done["saved"] else "nothing logged"))
            if done["held"]:
                print(f"{many(done['held'], 'notification')} came meanwhile: sakura jobs notifications")
        return 0
    except (RecordError, FocusError, CalendarError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


def _cmd_quiet(app: SakuraApp, args: Any) -> int:
    state, held = State(app.db), None
    try:
        if args.how_long == "off":
            before = state.get("quiet")
            state.set("quiet", None)
            held = held_since(app.db, before["since"]) if before else 0
        elif args.how_long:
            be_quiet(app.db, parse_minutes(args.how_long))
        until = quiet_until(app.db)
        if getattr(args, "json", False):
            _emit_json({"quiet_until": until.isoformat() if until else None, "held": held})
            return 0
        print(f"Quiet until {until.astimezone():%A %H:%M}. Reminders still run and are kept in: sakura jobs notifications" if until else "Notifications are on.")
        if held:
            print(f"{held} came meanwhile: sakura jobs notifications")
        return 0
    except FocusError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
