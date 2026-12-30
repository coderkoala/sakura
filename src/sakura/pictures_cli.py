"""`sakura scan`, `sakura receipt`, `sakura media` and `sakura paint`."""

import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .app import SakuraApp
from .captures import CaptureError
from .cli_common import _add_json, _emit_json
from .contacts import city_today
from .filing import FilingError
from .checkups import _human_bytes
from .paint import SHAPES, SIZES
from .pictures import media, receipt, scan
from .records import RecordError
from .shelving import FROM
from .focus_cli import _run


def add_parser(sub: Any) -> None:
    sp = sub.add_parser("scan", help="keep the text of a photo of a whiteboard, form or paper, so that searches find it")
    sp.add_argument("files", nargs="+")
    sp.add_argument("--name", default="")
    _add_json(sp)
    sp.set_defaults(func=_cmd_scan)
    sp = sub.add_parser("receipt", help="amount, day and shop of a receipt or payment screenshot; --yes makes it an expense")
    sp.add_argument("file")
    for name in ("amount", "currency", "day", "who"):
        sp.add_argument(f"--{name}")
    sp.add_argument("--yes", action="store_true")
    _add_json(sp)
    sp.set_defaults(func=_cmd_receipt)
    sp = sub.add_parser("media", help="photos by month, copies, videos without subtitles, unfinished downloads; changes nothing")
    sp.add_argument("folder", nargs="?", default="~/Pictures")
    _add_json(sp)
    sp.set_defaults(func=_cmd_media)
    sp = sub.add_parser("photos", help="your photos by day, place and person: `sakura photos Pokhara --since 2026-03`; --album NAME makes a page of them")
    sp.add_argument("place", nargs="*", help="a town, or the name of a trip or folder")
    for name, says in (("since", "the first day, month or year"), ("until", "the last one"), ("person", "who is in them, after `sakura faces look`"), ("folder", "where to look, else Pictures"), ("album", "make an album with this name")):
        sp.add_argument(f"--{name}", help=says)
    _add_json(sp)
    sp.set_defaults(func=_cmd_photos)

    sp = sub.add_parser("shelve", help="finished downloads into Pictures by month, Videos and Music, after you said yes; ?undo takes it back")
    sp.add_argument("source", nargs="?", default="Downloads", choices=FROM)
    _add_json(sp)
    sp.set_defaults(func=lambda app, args: _run(app, args, "media.shelve", {"source": args.source}))
    sp = sub.add_parser("paint", help="draw a new picture from words, on this computer, into Pictures/Sakura")
    sp.add_argument("words", help="what is to be seen, and the style: \"a tea house on a green hill, watercolour\"")
    sp.add_argument("--shape", choices=tuple(SHAPES), default="square")
    sp.add_argument("--size", choices=tuple(SIZES), default="medium")
    sp.add_argument("--name", help="a short name for the file")
    sp.add_argument("--like", metavar="PICTURE", help="an earlier picture, by its name, or last: draws it again with these words, and the rest stays much the same")
    sp.add_argument("--number", type=int, help="the number of an earlier picture, to draw nearly the same one with other words (--json shows it)")
    _add_json(sp)
    sp.add_argument("--portrait", default=None, help="draw this trained portrait: sakura portrait list")
    sp.set_defaults(func=lambda app, args: _run(app, args, "pictures.make", {name: getattr(args, name) for name in ("words", "shape", "size", "name", "like", "number", "portrait")}))


def _cmd_scan(app: SakuraApp, args: Any) -> int:
    out, bad = [], 0
    for each in args.files:
        try:
            out.append(scan(app, each, args.name if len(args.files) == 1 else ""))
        except (FilingError, RecordError) as exc:
            bad = 1
            print(f"error: {exc}", file=sys.stderr)
    if args.json:
        _emit_json(out)
    else:
        for each in out:
            print(f"#{each['id']} {each['title']}: {each['words']} words {'read again' if each['again'] else 'kept'}. To see them: sakura records show {each['id']}")
    return bad


def _cmd_receipt(app: SakuraApp, args: Any) -> int:
    try:
        found = receipt(app, args.file, city_today(), amount=args.amount, currency=args.currency, day=args.day, who=args.who, yes=args.yes)
    except (FilingError, CaptureError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    if args.json:
        _emit_json(found)
        return 0
    print(f"{found['amount'] or 'amount unknown'} {found['currency']}, {found['day'] or 'day unknown'}, {found['who'] or 'shop unknown'}" + (f", through {found['through']}" if found["through"] else "") + (f", no. {found['number']}" if found["number"] else ""))
    print(f"It is expense #{found['known']} already." if found["known"] else f"Kept as expense #{found['saved']}." if found["saved"] else "Text recognition makes mistakes: check it. To keep it: --yes, with --amount, --day or --who for what is wrong.")
    return 0


def _cmd_media(app: SakuraApp, args: Any) -> int:
    try:
        found = media(Path(args.folder).expanduser().absolute(), datetime.now(timezone.utc))
    except FilingError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    if args.json:
        _emit_json(found)
        return 0
    print(f"{found['folder']}: {found['photos']} photos and {found['videos']} videos, {_human_bytes(found['bytes'])}.")
    if found["months"]:
        print("Photos by month: " + ", ".join(f"{month}: {number}" for month, number in found["months"].items()))
    if found["copies"]:
        print(f"{found['copies_all']} files are there more than once; the copies take {_human_bytes(found['copies_bytes'])}:")
        print("\n".join(f"- {' = '.join(group)}" for group in found["copies"][:10]))
    for title, rows in (("Videos without subtitles", found["no_subtitles"]), ("Downloads that did not end", found["unfinished"]), ("Big and older than half a year", [f"{each['file']} ({_human_bytes(each['bytes'])})" for each in found["big_and_old"]])):
        if rows:
            print("\n".join([f"{title}:", *(f"- {each}" for each in rows[:10]), *([f"and {len(rows) - 10} more"] if len(rows) > 10 else [])]))
    return 0


def _cmd_photos(app: SakuraApp, args: Any) -> int:
    which = {name: value for name in ("since", "until", "person", "folder") if (value := getattr(args, name))} | ({"place": " ".join(args.place)} if args.place else {})
    return _run(app, args, "media.album", {"title": args.album, **which}) if args.album else _run(app, args, "media.photos", which)
