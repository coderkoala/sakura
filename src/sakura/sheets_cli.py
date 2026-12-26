"""`sakura sheet`, `sakura template` and `sakura money`."""

import sys
from typing import Any

from .app import SakuraApp
from .cli_common import _add_json, _emit_json
from .contacts import city_today
from .focus_cli import _run
from .records import RecordError, line
from .sheets import SHEETS, TEMPLATES, from_template, make_sheet, save_sheet


def add_parser(sub: Any) -> None:
    sp = sub.add_parser("sheet", help="a sheet to print or hand over: " + ", ".join(SHEETS))
    sp.add_argument("name", choices=tuple(SHEETS), help="; ".join(f"{name}: {about}" for name, (_, about, _) in SHEETS.items()))
    sp.add_argument("--days", type=int, help="how many days it covers")
    sp.add_argument("--out", help="write it to a file that only you can read")
    sp.set_defaults(func=_cmd_sheet)

    sp = sub.add_parser("template", help="start a checklist from a ready one: " + ", ".join(TEMPLATES))
    sp.add_argument("name", nargs="?")
    sp.add_argument("title", nargs="?", default="")
    _add_json(sp)
    sp.set_defaults(func=_cmd_template)

    money = sub.add_parser("money", help="budgets, what the next weeks cost, and charges that look odd")
    commands = money.add_subparsers(dest="money_command")
    _add_json(commands.add_parser("budget", help="this month against your budgets"))
    for name, about in (("outlook", "bills, subscriptions and debts ahead"), ("unusual", "charges that came twice or are much larger than usual")):
        sp = commands.add_parser(name, help=about)
        sp.add_argument("--days", type=int)
        _add_json(sp)
    money.set_defaults(func=lambda app, args: _run(app, args, f"money.{args.money_command or 'budget'}", {"days": getattr(args, "days", None)}))


def _cmd_sheet(app: SakuraApp, args: Any) -> int:
    try:
        if args.days is not None and not 1 <= args.days <= 3660:
            raise RecordError("days goes from 1 to 3660")
        text = make_sheet(app, args.name, city_today(), args.days)
        if args.out:
            print(f"Written to {save_sheet(text, args.out)}. Only you can read it.")
        else:
            print(text, end="")
        return 0
    except (RecordError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


def _cmd_template(app: SakuraApp, args: Any) -> int:
    if not args.name:
        for name, steps in TEMPLATES.items():
            print(f"{name}: {', '.join(steps)}")
        return 0
    try:
        item = from_template(app.records, args.name, args.title)
    except RecordError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    if getattr(args, "json", False):
        _emit_json(item)
    else:
        print(line(item, city_today()))
        print("\n".join(f"  {each}" for each in item.get("steps_left", item["fields"]["steps"])))
        print(f"To tick one off: sakura log {item['id']} NUMBER")
    return 0
