"""`sakura dash`, `sakura keep` and `sakura bookmarks`."""

import sys
from pathlib import Path
from typing import Any

from .app import SakuraApp
from .cli_common import _add_json, _emit_json
from .focus_cli import _run
from .records import RecordError
from .upkeep import bookmarks, take_bookmarks


def add_parser(sub: Any) -> None:
    sp = sub.add_parser("dash", help="one small screen: today, next, due")
    _add_json(sp)
    sp.set_defaults(func=lambda app, args: _run(app, args, "brief.dash", {}))

    keep = sub.add_parser("keep", help="look after what you keep: stale things, notes, papers, old files, what is stored, why something was done")
    commands = keep.add_subparsers(dest="keep_command", required=True)

    def make(name: str, about: str, capability: str, *arguments: tuple[str, dict[str, Any]]) -> None:
        sp = commands.add_parser(name, help=about)
        for argument, options in arguments:
            sp.add_argument(argument, **options)
        _add_json(sp)
        names = [argument.lstrip("-") for argument, _ in arguments]
        sp.set_defaults(func=lambda app, args: _run(app, args, capability, {each: getattr(args, each) for each in names}))

    folder = ("folder", {"nargs": "?", "help": "else Documents"})
    make("stale", "open things without a sign of life", "todo.stale")
    make("notes", "double notes, notes that end, notes of a lost project", "review.memory")
    make("papers", "papers whose file name says when they end", "renewals.sweep", folder)
    make("old", "files nobody changed for years; moves nothing", "tidy.old", folder, ("--years", {"type": int}))
    make("map", "what Sakura keeps about you, and where", "privacy.map")
    make("why", "why Sakura did something, by its number or the last action", "trust.why", ("action", {"nargs": "?", "type": int}))
    make("together", "times that suit you and people in other time zones", "calendar.together", ("people", {"nargs": "+"}), ("--minutes", {"type": int}), ("--days", {"type": int}))

    sp = sub.add_parser("bookmarks", help="put bookmarks of Firefox on this computer into the reading queue")
    sp.add_argument("--folder", default="", help="only this bookmark folder")
    sp.add_argument("--take", action="store_true", help="do it; else only show how many there are")
    _add_json(sp)
    sp.set_defaults(func=_cmd_bookmarks)


def _cmd_bookmarks(app: SakuraApp, args: Any) -> int:
    try:
        found = bookmarks(Path.home())
        if args.take:
            done = take_bookmarks(app, found, args.folder)
            _emit_json(done) if args.json else print(f"{done['added']} put into the reading queue, {done['left_out']} were there already.")
            return 0
    except RecordError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    groups: dict[str, int] = {}
    for each in found:
        groups[each["folder"]] = groups.get(each["folder"], 0) + 1
    if args.json:
        _emit_json(groups)
    else:
        print("\n".join([*(f"- {name or '(no folder)'}: {count}" for name, count in sorted(groups.items())), "To take a folder: sakura bookmarks --folder NAME --take"]))
    return 0
