"""`sakura ahead`, `sakura after`, `sakura again`, `sakura links`, `sakura everywhere` and `sakura top`."""

import sys
from datetime import timedelta
from typing import Any

from .app import SakuraApp
from .calendar import CalendarError
from .cli_common import _add_json, _emit_json
from .contacts import city_today
from .focus_cli import _task
from .history import search_lines
from .memory import MemoryError
from .records import RecordError
from .threads import again, ahead, ahead_lines, everywhere, last_meeting, links, set_top, top, utc_now, write_down


def add_parser(sub: Any) -> None:
    sp = sub.add_parser("ahead", help="the days ahead: events, what is due, holidays, what is too tight")
    sp.add_argument("--days", type=int, default=7)
    sp = _with(sp, _cmd_ahead)
    sp = sub.add_parser("after", help="write down what a meeting brought: sakura after [MEETING] --note --decided --todo")
    sp.add_argument("meeting", nargs="*", help="words of its name; without them the one that ended last")
    sp.add_argument("--note", default="")
    sp.add_argument("--decided", action="append", default=[])
    sp.add_argument("--todo", action="append", default=[])
    _with(sp, _cmd_after)
    sp = sub.add_parser("again", help="old lessons, decisions and notes that fit some words, or your tasks")
    sp.add_argument("about", nargs="*")
    _with(sp, _cmd_again)
    _with(sub.add_parser("links", help="people, projects and places, and what names them"), _cmd_links)
    sp = sub.add_parser("everywhere", help="search all of it, saved pages and past conversations too")
    sp.add_argument("words", nargs="+")
    _with(sp, _cmd_everywhere)
    sp = sub.add_parser("top", help="the one to three tasks that matter tomorrow: sakura top 4 9 12")
    sp.add_argument("tasks", nargs="*")
    sp.add_argument("--today", action="store_true", help="for today instead")
    _with(sp, _cmd_top)


def _with(sp: Any, func: Any) -> Any:
    def safely(app: SakuraApp, args: Any) -> int:
        try:
            output, lines = func(app, args)
        except (RecordError, CalendarError, MemoryError) as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 1
        _emit_json(output) if args.json else print("\n".join(lines))
        return 0

    _add_json(sp)
    sp.set_defaults(func=safely)
    return sp


def _cmd_ahead(app: SakuraApp, args: Any) -> tuple[Any, list[str]]:
    days = ahead(app.executor.context(), city_today(), max(1, min(args.days, 31)))
    return days, ahead_lines(days)


def _cmd_after(app: SakuraApp, args: Any) -> tuple[Any, list[str]]:
    ctx = app.executor.context()
    event = last_meeting(ctx, utc_now(), " ".join(args.meeting))
    if not (args.note or args.decided or args.todo) and sys.stdin.isatty():
        args.note = input(f"{event['summary']}. What was it about? ")
        args.decided = [input("What was decided? ")]
        args.todo = [input("What do you have to do? ")]
    made = write_down(ctx, event, note=args.note, decided=args.decided, todo=args.todo, today=city_today())
    return {"meeting": event["summary"], "made": made}, [f"{event['summary']}: kept as {', '.join(made)}."]


def _cmd_again(app: SakuraApp, args: Any) -> tuple[Any, list[str]]:
    found = again(app.executor.context(), " ".join(args.about), city_today())
    return found, [f"- {each['day'] or ''} {each['text']}  [{each['ref']}]" for each in found] or ["Nothing old fits."]


def _cmd_links(app: SakuraApp, args: Any) -> tuple[Any, list[str]]:
    found = links(app.executor.context())
    return found, [f"- {each['name']} ({each['kind']}): {', '.join(each['refs'])}" + (f" and {each['count'] - len(each['refs'])} more" if each["count"] > len(each["refs"]) else "") for each in found] or ["Nothing names a person, project or place that I know."]


def _cmd_everywhere(app: SakuraApp, args: Any) -> tuple[Any, list[str]]:
    found = everywhere(app.executor.context(), app.conversations, " ".join(args.words))
    lines = search_lines(found) if found["count"] or found["documents"] else []
    lines += ["Saved pages:", *(f"- {each['title']}: {each['text']}  [reading #{each['id']}]" for each in found["pages"])] if found["pages"] else []
    lines += ["Conversations:", *(f"- {each['day']} {each['who']}: {each['text']}  [{each['id']}]" for each in found["conversations"])] if found["conversations"] else []
    return found, lines or ["Nothing found."]


def _cmd_top(app: SakuraApp, args: Any) -> tuple[Any, list[str]]:
    today = city_today()
    if args.tasks:
        set_top(app, [_task(app, each) for each in args.tasks], today if args.today else today + timedelta(days=1))
    now = top(app.db, app.records, today)
    return now, [f"For {'today' if now[0]['day'] == today.isoformat() else 'tomorrow'}:", *(f"- #{each['id']} {each['title']}" for each in now)] if now else ["Nothing is chosen. To choose: sakura top TASK [TASK] [TASK]"]
