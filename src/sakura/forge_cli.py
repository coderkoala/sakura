"""`sakura ci`, `sakura prs` and `sakura incident`."""

import re
import sys
from pathlib import Path
from typing import Any

from .app import SakuraApp
from .capabilities import CapabilityError
from .cli_common import _add_json, _emit_json
from .contacts import city_today
from .forge import ForgeError, check_lines, checks, incident, pull_lines, pulls
from .jobs import JobError, parse_duration_seconds
from .records import RecordError
from .repos import find_repo


def add_parser(sub: Any) -> None:
    sp = sub.add_parser("ci", help="why the checks on GitHub are red: the first error, since which commits, whether it wavers")
    sp.add_argument("repo", nargs="?", help="name or folder, else the one you are in")
    sp.add_argument("--branch")
    _add_json(sp)
    sp.set_defaults(func=_cmd_ci)
    sp = sub.add_parser("prs", help="open pull requests by what they wait for, in your named repositories or one folder")
    sp.add_argument("repo", nargs="?")
    _add_json(sp)
    sp.set_defaults(func=_cmd_prs)
    sp = sub.add_parser("incident", help="a page with the errors, commits and alerts of the last hours in order, and the questions of a report")
    sp.add_argument("title")
    sp.add_argument("--since", default="2h", help="how far back, such as 30m or 6h")
    sp.add_argument("--unit", action="append", default=[], help="only this service, more than once if you like")
    sp.add_argument("--out", help="the file, else incident-DATE-TITLE.md here")
    _add_json(sp)
    sp.set_defaults(func=_cmd_incident)


def _say(args: Any, output: Any, lines: list[str]) -> int:
    _emit_json(output) if args.json else print("\n".join(lines))
    return 0


def _cmd_ci(app: SakuraApp, args: Any) -> int:
    ctx = app.executor.context()
    try:
        output = checks(ctx, find_repo(ctx, args.repo)[0], args.branch)
    except (ForgeError, RecordError, CapabilityError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    return _say(args, output, check_lines(output))


def _cmd_prs(app: SakuraApp, args: Any) -> int:
    ctx = app.executor.context()
    try:
        named = [each["title"] for each in ctx.records.list("repo")] if not args.repo else []
        output = pulls(ctx, [find_repo(ctx, each)[0] for each in named] or [find_repo(ctx, args.repo)[0]], city_today())
    except (ForgeError, RecordError, CapabilityError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    return _say(args, output, pull_lines(output)) or int(bool(output["problems"]) and not output["groups"])


def _cmd_incident(app: SakuraApp, args: Any) -> int:
    try:
        name = re.sub(r"[^\w]+", "-", args.title.lower()).strip("-")[:50] or "incident"
        target = Path(args.out).expanduser() if args.out else Path.cwd() / f"incident-{city_today().isoformat()}-{name}.md"
        output = incident(app, args.title, target.absolute(), hours=parse_duration_seconds(args.since) / 3600, units=args.unit)
    except (ForgeError, JobError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    return _say(args, output, [f"{output['file']} has {output['entries']} entries. Look through it before you share it: logs can hold names and addresses."])
