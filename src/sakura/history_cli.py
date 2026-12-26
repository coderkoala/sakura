"""`sakura history`, `sakura about`, `sakura journal` and `sakura evening`."""

import sys
from typing import Any

from .app import SakuraApp
from .cli_common import _add_json, _emit_json
from .contacts import city_today
from .focus_cli import _run
from .closing import journal_page
from .history import QUESTIONS, evening, write_journal
from .records import RecordError, parse_day


def add_parser(sub: Any) -> None:
    history = sub.add_parser("history", help="search everything you keep, or look back on a day, a month or a year")
    commands = history.add_subparsers(dest="history_command")
    sp = commands.add_parser("search", help="sakura history search WORDS")
    sp.add_argument("words", nargs="+")
    _add_json(sp)
    sp = commands.add_parser("day", help="what happened on a day")
    sp.add_argument("day", nargs="?", default="today")
    _add_json(sp)
    _add_json(commands.add_parser("years", help="around this day in other years"))
    sp = commands.add_parser("review", help="month, year, 'last month', 'last year', 2026-11 or 2025")
    sp.add_argument("period", nargs="*", default=["month"])
    _add_json(sp)
    history.set_defaults(func=_cmd_history)

    sp = sub.add_parser("about", help="all you keep about a person, project or topic, what is open first")
    sp.add_argument("name", nargs="+")
    _add_json(sp)
    sp.set_defaults(func=lambda app, args: _run(app, args, "history.about", {"name": " ".join(args.name)}))

    sp = sub.add_parser("journal", help="add a few words to your journal")
    sp.add_argument("text", nargs="*")
    sp.add_argument("--on", help="the day, when it was not today")
    sp.add_argument("--draft", action="store_true", help="show a page made from what the day left behind; with --yes it is written down, with your words first")
    sp.add_argument("--yes", action="store_true")
    _add_json(sp)
    sp.set_defaults(func=_cmd_journal)

    sp = sub.add_parser("evening", help="close the day: what is done, what is left, and three questions for the journal")
    sp.set_defaults(func=_cmd_evening)


def _cmd_history(app: SakuraApp, args: Any) -> int:
    command = args.history_command or "day"
    if command == "search":
        return _run(app, args, "history.search", {"words": " ".join(args.words)})
    if command == "day":
        return _run(app, args, "history.day", {"day": getattr(args, "day", "today")})
    if command == "years":
        return _run(app, args, "history.years", {})
    return _run(app, args, "history.review", {"period": " ".join(args.period)})


def _cmd_journal(app: SakuraApp, args: Any) -> int:
    try:
        day, text = parse_day(args.on, city_today()) if args.on else city_today(), " ".join(args.text)
        if args.draft:
            page = journal_page(app.executor.context(), day)
            text = "\n".join(each for each in (text, page) if each)
            if not page or not args.yes:
                print(text or "The day left nothing behind that is written down here.")
                if page:
                    print("To write it down: --draft --yes, and your own words before it", file=sys.stderr)
                return 0
        entry = write_journal(app, text, day)
    except RecordError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    if getattr(args, "json", False):
        _emit_json(entry)
    else:
        print(f"Written down for {entry['day']}.")
    return 0


def _cmd_evening(app: SakuraApp, args: Any) -> int:
    print("\n".join(evening(app, city_today())))
    if not sys.stdin.isatty():
        return 0
    print("Three questions for your journal. Enter alone skips one.")
    answers = []
    try:
        for question in QUESTIONS:
            if answer := input(f"{question} ").strip():
                answers.append(f"{question} {answer}")
    except (EOFError, KeyboardInterrupt):
        print()
    if answers:
        write_journal(app, "\n".join(answers))
        print("Written down.")
    return 0
