"""`sakura faces` and `sakura logs`."""

import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .app import SakuraApp
from .cli_common import _add_json, _emit_json
from .faces import FacesError, database, forget, groups, look, name, photos_of, ready
from .keeping import KeepingError, keep, says


def add_parser(sub: Any) -> None:
    faces = sub.add_parser("faces", help="who is in which photo, on this computer only; nothing is looked at until you say so")
    commands = faces.add_subparsers(dest="faces_command")
    sp = commands.add_parser("look", help="look at the photos of a folder that are new")
    sp.add_argument("folder", nargs="?", default="~/Pictures")
    _add_json(sp)
    sp = commands.add_parser("groups", help="faces without a name that are seen most, with photos to name them from")
    _add_json(sp)
    sp = commands.add_parser("name", help="say who somebody in a photo is")
    sp.add_argument("name")
    sp.add_argument("photo")
    sp.add_argument("--face", type=int, help="which face, counted from the left")
    _add_json(sp)
    sp = commands.add_parser("find", help="the photos of a person")
    sp.add_argument("name")
    _add_json(sp)
    sp = commands.add_parser("forget", help="forget a name, or with --all everything about faces")
    sp.add_argument("name", nargs="?")
    sp.add_argument("--all", action="store_true")
    _add_json(sp)
    _add_json(faces)
    faces.set_defaults(func=_cmd_faces)

    logs = sub.add_parser("logs", help="how long technical logs are kept; for good unless you say otherwise")
    commands = logs.add_subparsers(dest="logs_command")
    sp = commands.add_parser("keep", help="a number of days, or off")
    sp.add_argument("days")
    logs.set_defaults(func=_cmd_logs)


def _cmd_faces(app: SakuraApp, args: Any) -> int:
    where, what = database(app), args.faces_command
    try:
        if what == "look":
            def tell(done: int, total: int) -> None:
                if not args.json and sys.stderr.isatty():
                    print(f"\r{done} of {total} photos", end="", file=sys.stderr, flush=True)

            found: Any = look(where, Path(args.folder), tell)
            lines = [f"{found['looked_at']} photos looked at. In all {found['faces']} faces in {found['photos']} photos." + (f" {found['not_readable']} could not be read." if found["not_readable"] else ""), "Next: sakura faces groups"]
        elif what == "groups":
            found = groups(where)
            lines = []
            for each in found:
                lines += [f"Somebody in {each['photos']} photos:", *(f"  sakura faces name NAME '{one['photo']}' --face {one['face']}" for one in each["examples"])]
            lines = lines or ["Nobody without a name is seen more than once."]
        elif what == "name":
            found = name(where, args.name, Path(args.photo), args.face)
            lines = [f"{found['name']}: {found['examples']} example" + ("s" if found["examples"] > 1 else "") + ". Three or more make finding better.", *([f"This face also looks like {found['looks_like']}. Is it the right one?"] if found["looks_like"] else [])]
        elif what == "find":
            found = photos_of(where, args.name)
            lines = [f"{found['count']} photos that seem to show {found['name']}, the newest first. A likeness can be wrong.", *found["photos"]] if found["count"] else [f"No photo of {found['name']} was found."]
        elif what == "forget":
            if bool(args.name) == args.all:
                raise FacesError("say a name, or --all")
            found = forget(where, None if args.all else args.name)
            lines = [f"Forgotten: {found['forgotten']}."]
        else:
            found = {"installed": ready(), "looked": where.exists()}
            lines = ["Installed." if found["installed"] else "Not installed: bash scripts/install-faces.sh in Sakura's folder.", f"Kept in {where}, on this computer only." if found["looked"] else "No photo has been looked at. To start: sakura faces look"]
    except FacesError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    _emit_json(found) if args.json else print("\n".join(lines))
    return 0


def _cmd_logs(app: SakuraApp, args: Any) -> int:
    try:
        if args.logs_command == "keep":
            if args.days != "off" and not args.days.isdigit():
                raise KeepingError("a number of days, or off")
            keep(app.db, 0 if args.days == "off" else int(args.days))
    except KeepingError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    print("\n".join(says(app.db, datetime.now(timezone.utc))))
    return 0
