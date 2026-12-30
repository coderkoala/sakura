"""`sakura parts`, `sakura build` and `sakura filament`."""

import sys
from typing import Any

from .app import SakuraApp
from .capabilities import CapabilityError
from .cli_common import _add_json, _emit_json
from .contacts import city_today
from .focus_cli import _run
from .pictures_cli import _run as change
from .records import RecordError
from .workshop import MATERIALS, build_of, lacking, lacking_lines


def add_parser(sub: Any) -> None:
    sp = sub.add_parser("parts", help="your parts and material: how many, in which drawer, what is used up")
    what = sp.add_subparsers(dest="parts_command")
    one = what.add_parser("find", help="how many there are and where")
    one.add_argument("words", nargs="*")
    _add_json(one)
    one = what.add_parser("add", help="sakura parts add \"12 ESP32 boards\" \"40 10k resistors\" --in \"blue drawer\"")
    one.add_argument("what", nargs="+")
    one.add_argument("--in", dest="place", help="the drawer or box")
    _add_json(one)
    one = what.add_parser("use", help="sakura parts use \"3 10k resistors\" --for \"plant waterer\"")
    one.add_argument("what", nargs="+")
    one.add_argument("--for", dest="build", help="the project")
    _add_json(one)
    sp.set_defaults(func=_cmd_parts, json=False)

    sp = sub.add_parser("build", help="projects you make with your hands: parts they need, what is missing, a diary")
    what = sp.add_subparsers(dest="build_command")
    one = what.add_parser("new", help="sakura build new \"plant waterer\" --about \"waters the basil\" --needs \"1 ESP32\" \"2 10k resistors\"")
    one.add_argument("name")
    one.add_argument("--about", default="")
    one.add_argument("--needs", nargs="+", default=[])
    one = what.add_parser("needs", help="write down more parts for one")
    one.add_argument("name")
    one.add_argument("parts", nargs="+")
    one = what.add_parser("log", help="a line for the diary: what worked, what smoked")
    one.add_argument("name")
    one.add_argument("text", nargs="+")
    one = what.add_parser("show", help="parts and diary")
    one.add_argument("name")
    one = what.add_parser("done", help="it is finished")
    one.add_argument("name")
    _add_json(what.add_parser("list", help="all that are going on"))
    sp.set_defaults(func=_cmd_build, json=False)

    sp = sub.add_parser("filament", help="how much filament an STL or 3MF file takes, before slicing")
    sp.add_argument("path")
    sp.add_argument("--material", choices=tuple(MATERIALS), default="pla")
    sp.add_argument("--infill", type=int, default=15, help="percent")
    sp.add_argument("--copies", type=int, default=1)
    sp.add_argument("--price", help="of one kilogram, for the cost")
    _add_json(sp)
    sp.set_defaults(func=lambda app, args: _run(app, args, "files.filament", {name: getattr(args, name) for name in ("path", "material", "infill", "copies", "price") if getattr(args, name) is not None}))


def _cmd_parts(app: SakuraApp, args: Any) -> int:
    if args.parts_command in ("add", "use"):
        more = {"place": args.place} if args.parts_command == "add" else {"build": args.build}
        given = {"what": args.what, **{name: value for name, value in more.items() if value}}
        tool = "records.stock_in" if args.parts_command == "add" else "records.stock_out"
        return change(app, args, tool, given)
    return _run(app, args, "records.stock", {"words": " ".join(getattr(args, "words", []))})


def _show(app: SakuraApp, item: dict[str, Any]) -> str:
    lines = [item["title"] + (f": {item['fields']['about']}" if item["fields"].get("about") else "")]
    if item["fields"].get("needs"):
        lines += ["", *lacking_lines(lacking(app.records, item["title"]))]
    diary = app.records.log_of(item["id"])
    lines += ["", *(f"{each['on_date']}  {each['note']}" for each in reversed(diary) if each["note"])] if diary else ["", f"The diary is empty: sakura build log {item['title']!r} \"soldered the driver\""]
    return "\n".join(lines)


def _cmd_build(app: SakuraApp, args: Any) -> int:
    command, store = args.build_command or "list", app.records
    try:
        if command == "list":
            found = store.list("build")
            if args.json:
                _emit_json(found)
                return 0
            for each in found:
                last = each["last"]
                print(f"{each['title']}: " + (f"{last['on_date']} {last['note']}" if last else "nothing in the diary yet"))
            if not found:
                print("No project yet. For example: sakura build new \"plant waterer\" --needs \"1 ESP32\" \"2 10k resistors\"")
        elif command == "new":
            fields = {name: value for name, value in (("about", args.about), ("needs", args.needs)) if value}
            print(_show(app, store.add("build", args.name, fields=fields)))
        else:
            item = build_of(store, args.name)
            if command == "needs":
                item = store.edit(item["id"], fields={"needs": [*item["fields"].get("needs", []), *args.parts]})
            elif command == "log":
                item = store.log(item["id"], note=" ".join(args.text))
            elif command == "done":
                store.close(item["id"])
                days, entries = (city_today() - city_today().fromisoformat(item["created_on"])).days + 1, item["entries"]
                print(f"{item['title']} is finished, after {days} day{'s' if days != 1 else ''} and {entries} diary entr{'ies' if entries != 1 else 'y'}. Well done.")
                return 0
            print(_show(app, item))
        return 0
    except (RecordError, CapabilityError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
