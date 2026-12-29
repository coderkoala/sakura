"""`sakura reference`: manuals and documentation on this computer."""

import argparse
import sys
from typing import Any, Callable

from .books import OFFERED, BookProblem
from .cli_common import _add_json, _emit_json
from .reference import MAN, USUAL, Reference, ReferenceProblem
from .zim import ZimError


def _tell(name: str) -> Callable[[str], None]:
    """One line that changes, on a screen. A log gets nothing of it."""
    return lambda said: print(f"\r\x1b[K{name}: {said}", end="", flush=True) if sys.stdout.isatty() else None


def _add(reference: Reference, wanted: list[str], again: bool) -> int:
    wanted = list(dict.fromkeys(each for name in wanted for each in ((MAN, *USUAL) if name == "usual" else (name,))))
    failed = 0
    offered = reference.offered() if any(each != MAN and each not in OFFERED for each in wanted) else []
    have = {each["slug"]: each for each in reference.sets()}
    for name in wanted:
        try:
            if name == MAN:
                print("man: reading the manual pages of this computer ...", flush=True)
                print(f"man: {reference.add_manual()} passages")
                continue
            if name in OFFERED:
                print(f"{name}: {OFFERED[name][1]}, about {OFFERED[name][2]} MB from kiwix.org, and then the index ...", flush=True)
                count = reference.books.add(name, _tell(name))
                print(("\r\x1b[K" if sys.stdout.isatty() else "") + (f"{name}: {count} articles" if count else f"{name}: is here already, and the newest"))
                continue
            about = reference.pick(offered, name)
            slug, size = about["slug"], (about.get("db_size") or 0) / 1e6
            if slug in have and have[slug]["mtime"] >= (about.get("mtime") or 0) and not again:
                print(f"{slug}: is here already, and the newest")
                continue
            print(f"{slug}: {size:.0f} MB from devdocs.io ...", flush=True)
            print(f"{slug}: {reference.add(about)} passages")
        except (ReferenceProblem, BookProblem, ZimError, OSError) as exc:
            print(f"error: {name}: {exc}", file=sys.stderr)
            failed = 1
    return failed


def _reference(app: Any, args: argparse.Namespace) -> int:
    reference, command = app.reference, args.reference_command
    try:
        if command == "add":
            return _add(reference, args.sets, False)
        if command == "update":
            slugs = [each["slug"] for each in reference.sets()]
            if not slugs:
                print("Nothing is kept yet. To begin: sakura reference add usual")
                return 0
            return _add(reference, slugs, False)
        if command == "remove":
            missing = [slug for slug in args.sets if not reference.remove(slug)]
            print("\n".join([*(f"{slug}: removed" for slug in args.sets if slug not in missing), *(f"{slug}: was not here" for slug in missing)]))
            return int(bool(missing))
        if command == "offered":
            for name, (_file, title, size) in OFFERED.items():
                if args.word.lower() in f"{name} {title}".lower():
                    print(f"{name:<28} {size:7.1f} MB  {title}")
            for each in reference.offered():
                if args.word.lower() in f"{each['slug']} {each.get('name', '')}".lower():
                    print(f"{each['slug']:<28} {(each.get('db_size') or 0) / 1e6:7.1f} MB  {each.get('name', '')} {each.get('release') or ''}")
            return 0
        if command == "find":
            if args.set and not reference.which(args.set):
                raise ReferenceProblem(f"{args.set!r} is not kept here. To add it: sakura reference add {args.set}")
            found = reference.search(" ".join(args.words), args.set or "")
            if args.json:
                _emit_json(found)
                return int(not found)
            for each in found:
                heading = f", {each['heading']}" if each["heading"] not in ("", each["title"]) else ""
                print(f"[{each['id']}] {each['set']}: {each['title']}{heading}\n" + "\n".join("    " + line for line in each["text"][:600].splitlines()) + "\n")
            print("To read on: sakura reference read NUMBER" if found else "Nothing found. What is here: sakura reference")
            return int(not found)
        if command == "read":
            page = reference.page(args.id)
            if args.json:
                _emit_json(page)
            else:
                print(f"{page['set']}: {page['title']}\n\n{page['text']}" + (f"\n\nMore: sakura reference read {page['next']}" if page["next"] else ""))
            return 0
        rows = reference.sets()
        if args.json:
            _emit_json(rows)
        elif not rows:
            print(f"No documentation is kept yet. To begin: sakura reference add usual\nThat is: man, {', '.join(USUAL)}. About 100 MB to download, once.")
        else:
            for each in rows:
                print(f"{each['slug']:<20} {each['passages']:>7} {'articles' if 'bytes' in each else 'passages'}  {each['name']} {each['release']}, from {each['added_at'][:10]}" + (f"\n    {each['credit'][:200]}" if args.credits and each["credit"] else ""))
            size = sum(each.get("bytes", 0) for each in rows) + (reference.path.stat().st_size if reference.path.exists() else 0)
            print(f"{size / 1e6:.0f} MB in {reference.path.parent}")
        return 0
    except (ReferenceProblem, BookProblem, ZimError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


def add_parser(sub: Any) -> None:
    parser = sub.add_parser(
        "reference", help="manuals and programming documentation, kept here and searched without internet",
        description="`sakura reference add usual` downloads what most people need and reads in the manual pages. After that, "
                    "nothing here uses the network until you add or update something. The documentation comes from devdocs.io. Whole "
                    f"libraries come from kiwix.org and are larger: {', '.join(OFFERED)}.")
    parser.add_argument("--credits", action="store_true", help="also who wrote each set, and under which licence")
    _add_json(parser)
    commands = parser.add_subparsers(dest="reference_command")
    for name, about in (("add", "download sets by name: python, git, react ...; man: the manual pages; usual: a good start; medicine, travel ...: a whole library"), ("remove", "delete sets")):
        sp = commands.add_parser(name, help=about)
        sp.add_argument("sets", nargs="+", metavar="SET")
    commands.add_parser("update", help="download again what has changed")
    sp = commands.add_parser("offered", help="which sets there are to add")
    sp.add_argument("word", nargs="?", default="")
    sp = commands.add_parser("find", help="search, without a model")
    sp.add_argument("words", nargs="+")
    sp.add_argument("--in", dest="set", metavar="SET", help="only in this set")
    _add_json(sp)
    sp = commands.add_parser("read", help="read on from a passage")
    sp.add_argument("id", type=int)
    _add_json(sp)
    parser.set_defaults(func=_reference)
