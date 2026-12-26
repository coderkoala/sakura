"""`sakura file`, `sakura claim` and `sakura forms`."""

import os
import sys
from pathlib import Path
from typing import Any

from .app import SakuraApp
from .cli_common import _add_json, _emit_json
from .contacts import city_today
from .filing import FOLDERS, FilingError, carry_out, claim, details, plan, save_attachments
from .mail import MailError
from .records import RecordError


def add_parser(sub: Any) -> None:
    sp = sub.add_parser("file", help="put papers where they belong: shows a plan, --yes does it, `sakura undo` takes it back")
    sp.add_argument("place", nargs="*", help="files, or folders whose files to look at")
    sp.add_argument("--mail", type=int, metavar="NUMBER", help="save the attachments of this mail instead")
    sp.add_argument("--to", default="~/Documents", metavar="FOLDER", help="where the folders for papers are")
    sp.add_argument("--as", dest="folder", metavar="NAME", help=f"which folder: {', '.join(name for name, _ in FOLDERS)} or your own")
    sp.add_argument("--yes", action="store_true")
    _add_json(sp)
    sp.set_defaults(func=_cmd_file)
    sp = sub.add_parser("claim", help="a folder for a warranty or insurance claim: papers, what is missing, a letter")
    sp.add_argument("what", help="the warranty, item or vehicle")
    sp.add_argument("--reason", default="", help="what happened, and when")
    sp.add_argument("--with", dest="extra", action="append", default=[], metavar="FILE", help="a photo or paper to add, more than once if you like")
    sp.add_argument("--to", default="~/Documents", metavar="FOLDER")
    _add_json(sp)
    sp.set_defaults(func=_cmd_claim)
    sp = sub.add_parser("forms", help="your details for forms, and what is missing. To add: sakura records add detail \"passport number\" value=…")
    sp.add_argument("--show", action="store_true", help="show the numbers of papers in full")
    _add_json(sp)
    sp.set_defaults(func=_cmd_forms)


def _root(raw: str) -> Path:
    root = Path(raw).expanduser().absolute()
    if not root.is_dir():
        raise FilingError(f"there is no folder {root}")
    return root


def _cmd_file(app: SakuraApp, args: Any) -> int:
    try:
        root, today = _root(args.to), city_today()
        if args.mail is not None:
            rows = save_attachments(app, args.mail, root, today, folder=args.folder, yes=args.yes)
            count = sum(bool(each["to"]) for each in rows)
        elif args.place:
            rows = plan(args.place, root, today, args.folder)
            count = carry_out(app, rows, dict(os.environ)) if args.yes else sum(bool(each["to"]) for each in rows)
        else:
            raise FilingError("say which files or which folder, or --mail NUMBER")
    except (FilingError, MailError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    if args.json:
        _emit_json({"done": args.yes, "files": rows})
        return 0
    for each in rows:
        print(f"- {Path(each['from']).name}: " + (each["to"] + (f"  ({each['amount']})" if each["amount"] else "") if each["to"] else each["why"]))
    if not rows:
        print("There is nothing attached." if args.mail is not None else "There are no files.")
    elif args.yes and count:
        print(f"{count} filed. To take it back: sakura undo")
    elif count:
        print(f"Nothing was {'saved' if args.mail is not None else 'moved'} yet. To do it, add --yes")
    return 0


def _cmd_claim(app: SakuraApp, args: Any) -> int:
    try:
        done = claim(app, args.what, _root(args.to), city_today(), extra=args.extra, reason=args.reason, env=dict(os.environ))
    except (FilingError, RecordError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    if args.json:
        _emit_json(done)
        return 0
    print(f"{done['folder']} with {done['copied']} papers and claim.md, which has a letter.")
    if done["ended"]:
        print("The warranty is over. Some shops help all the same.")
    if done["missing"]:
        print("\n".join(["Still missing:", *(f"- {each}" for each in done["missing"])]))
    return 0


def _cmd_forms(app: SakuraApp, args: Any) -> int:
    found = details(app, args.show)
    if args.json:
        _emit_json(found)
        return 0
    print("\n".join([*(f"{each['name']}: {each['value']}" for each in found["have"]), *([f"Missing: {', '.join(found['missing'])}"] if found["missing"] else []),
                     *([] if args.show or not found["have"] else ["To see hidden numbers: sakura forms --show"])]))
    return 0
