"""`sakura watch`: pages to look at again and again. `sakura take`: entries from a CSV file. `sakura dearer`."""

import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .amounts import plain
from .app import SakuraApp
from .cli_common import _add_json, _emit_json
from .contacts import city_today
from .onpages import KIND, add, again, dearer, look, pages, take_csv
from .records import RecordError
from .webpage import WebError, site_of


def add_parser(sub: Any) -> None:
    watch = sub.add_parser("watch", help="look at a page every day: a price, an index, a release; says when it changed")
    commands = watch.add_subparsers(dest="watch_command")
    sp = commands.add_parser("add", help="sakura watch add NEPSE ADDRESS --find 'NEPSE Index' --below 2500")
    sp.add_argument("name")
    sp.add_argument("address")
    sp.add_argument("--find", default="", help="look only at passages with these words")
    sp.add_argument("--number", action="store_true", help="take the first number after those words")
    sp.add_argument("--above", type=float, help="tell only when the number rises above this")
    sp.add_argument("--below", type=float, help="tell only when the number falls below this")
    sp.add_argument("--hours", type=int, default=24, help="how often: every so many hours, else 24")
    _add_json(sp)
    for name, about in (("list", "all pages and what they said last"), ("now", "look at one now"), ("again", "look again at one that stopped"), ("drop", "stop for good")):
        sp = commands.add_parser(name, help=about)
        if name != "list":
            sp.add_argument("name")
        _add_json(sp)
    _add_json(watch)
    watch.set_defaults(func=_cmd_watch)
    sp = sub.add_parser("take", help="entries of a weight, a run or a habit from a CSV file; shows first, --yes keeps them")
    sp.add_argument("record")
    sp.add_argument("file")
    for name in ("day", "value", "note"):
        sp.add_argument(f"--{name}", default="", help=f"the column with the {name}")
    sp.add_argument("--yes", action="store_true")
    _add_json(sp)
    sp.set_defaults(func=_cmd_take)
    sp = sub.add_parser("dearer", help="subscriptions that cost more than the time before")
    _add_json(sp)
    sp.set_defaults(func=_cmd_dearer)


def _say(args: Any, output: Any, text: str) -> int:
    _emit_json(output) if args.json else print(text)
    return 0


def _page(app: SakuraApp, name: str) -> dict[str, Any]:
    item = next((each for each in app.records.list(KIND) if each["title"].lower() == name.lower() or str(each["id"]) == name.removeprefix("#")), None)
    if item is None:
        raise RecordError(f"no page is called {name}. To see them: sakura watch")
    return item


def _shown(found: dict[str, Any]) -> str:
    if found["problem"]:
        return f"{found['title']}: {found['problem']}"
    return f"{found['title']}: " + (found["told"] or (f"{plain(found['value'])}" if found["value"] is not None else "nothing new" if not found["first"] else f"kept {len(found['text'].split())} words or more to compare with"))


def _cmd_watch(app: SakuraApp, args: Any) -> int:
    now = datetime.now(timezone.utc)
    try:
        if args.watch_command == "add":
            item = add(app, args.name, args.address, find=args.find, number=args.number, above=args.above, below=args.below, hours=args.hours)
            found = look(app, item, now)
            return _say(args, found, f"{_shown(found)}\nI look at {site_of(item['fields']['link'])} every {args.hours} hours and send nothing but that address. To end it: sakura watch drop {item['id']}")
        if args.watch_command in ("now", "again", "drop"):
            item = _page(app, args.name)
            if args.watch_command == "drop":
                app.records.close(item["id"])
                return _say(args, {"id": item["id"]}, f"{item['title']}: I do not look at it any more.")
            again(app, item)
            found = look(app, item, now)
            return _say(args, found, _shown(found))
    except (RecordError, WebError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    rows = [{key: value for key, value in each.items() if key != "item"} for each in pages(app)]
    lines = [f"- #{each['id']} {each['title']}: " + (f"stopped: {each['problem']}" if each["stopped"] else each["problem"] or (f"{plain(each['value'])}" if each["value"] is not None else f"every {each['hours']} hours"))
             + (f", looked {each['at'][:16].replace('T', ' ')} UTC" if each["at"] else "") for each in rows]
    return _say(args, rows, "\n".join(lines) or "No page is watched. To watch one: sakura watch add NAME ADDRESS")


def _cmd_take(app: SakuraApp, args: Any) -> int:
    path = Path(args.file).expanduser()
    try:
        if not path.is_file():
            raise RecordError(f"there is no file {path}")
        found = take_csv(app, app.records.find(args.record), path, city_today(), day=args.day, value=args.value, note=args.note, yes=args.yes)
    except (RecordError, UnicodeDecodeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    rest = "".join(f", {found[key]} {words}" for key, words in (("known", "known already or in the future"), ("unreadable", "unreadable")) if found[key])
    first = "".join(f"\n- {day}: {value:g}" for day, value, _note in found["first"])
    return _say(args, found, f"{found['title']}: {found['new']} new entries from {found['columns']['day']} and {found['columns']['value']}{rest}." + (" Kept." if found["saved"] else f"{first}\nTo keep them: --yes"))


def _cmd_dearer(app: SakuraApp, args: Any) -> int:
    rows = dearer(app.records)
    return _say(args, rows, "\n".join(f"- {each['title']}: {plain(each['now'])}, before {plain(each['before'])} (+{each['more']:g}%)" for each in rows) or "No subscription cost more than the time before.")
