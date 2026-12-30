"""`sakura repos` and `sakura seen`."""

import os
import sys
from typing import Any

from .app import SakuraApp
from .capabilities import CapabilityError
from .cli_common import _add_json, _emit_json, _interactive_approver, _print_execution
from .focus_cli import _run
from .records import RecordError, line
from .contacts import city_today


def add_parser(sub: Any) -> None:
    repos = sub.add_parser("repos", help="your git repositories: how they stand, their tests, your week, release notes, review, handover, finished branches")
    commands = repos.add_subparsers(dest="repos_command")
    _add_json(commands.add_parser("overview", help="how all named repositories stand"))
    sp = commands.add_parser("add", help="name a repository: sakura repos add [FOLDER] [--name NAME]")
    sp.add_argument("folder", nargs="?", default=".")
    sp.add_argument("--name")
    sp.add_argument("--main", help="its main branch, when it is not main or master")
    _add_json(sp)
    sp = commands.add_parser("week", help="your own commits")
    sp.add_argument("--days", type=int, default=7)
    _add_json(sp)
    for name, about in (("test", "run its tests on a copy, in a sandbox, and say what fails"), ("broke", "the commit since which a test fails"), ("release", "what changed since the last tag"), ("review", "this branch before a review"), ("handover", "a page for somebody who goes on with it"),
                        ("tidy", "delete branches whose commits are all in the main branch, after you said yes")):
        sp = commands.add_parser(name, help=about)
        sp.add_argument("repo", nargs="?", help="name or folder, else the one you are in")
        if name == "broke":
            sp.add_argument("--test", help="a part of the name of the test, else the first that fails")
        _add_json(sp)
    sp = commands.add_parser("tag", help="make a release here: version, commit and tag; pushed only with --push. sakura repos tag minor")
    sp.add_argument("version", help="1.2.0, or major, minor, patch")
    sp.add_argument("repo", nargs="?")
    sp.add_argument("--yes", action="store_true")
    sp.add_argument("--push", action="store_true", help="also push the branch and the tag to their server")
    _add_json(sp)
    repos.set_defaults(func=_cmd_repos)

    sp = sub.add_parser("advisories", help="known security problems of a project's packages. Their names and versions go to osv.dev")
    sp.add_argument("repo", nargs="?", help="name or folder, else the one you are in; `on` and `off` switch the weekly look")
    sp.add_argument("--tasks", action="store_true", help="a task for each package that has a fix")
    _add_json(sp)
    sp.set_defaults(func=_cmd_advisories)

    sp = sub.add_parser("seen", help="whether an error was solved before: sakura seen 'ModuleNotFoundError: ...'")
    sp.add_argument("error", nargs="+")
    _add_json(sp)
    sp.set_defaults(func=lambda app, args: _run(app, args, "repos.fixes", {"error": " ".join(args.error)}))


def _cmd_advisories(app: SakuraApp, args: Any) -> int:
    from .advice import lines, look, queue, switch
    from .webpage import WebError

    if args.repo in ("on", "off"):
        switch(app.db, args.repo == "on")
        print("Once a week I look at each repository of `sakura repos`. Names and versions of its public packages go to osv.dev." if args.repo == "on" else "I look only when you ask.")
        return 0
    try:
        found = look(app.executor.context(), args.repo)
        made = queue(app, found) if args.tasks else []
    except (RecordError, WebError, CapabilityError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    if args.json:
        _emit_json({**found, "tasks": [each["title"] for each in made]})
    else:
        print("\n".join([*lines(found), *([f"{len(made)} tasks: sakura records list task"] if made else [])]))
    return 0


def _cmd_repos(app: SakuraApp, args: Any) -> int:
    command, as_json = args.repos_command or "overview", bool(getattr(args, "json", False))
    if command == "tag":
        from .comeback import release
        from .repos import notes_lines
        try:
            made = release(app.executor.context(), args.repo, args.version, yes=args.yes, push=args.push)
        except (RecordError, UnicodeDecodeError) as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 1
        if as_json:
            _emit_json(made)
            return 0
        print("\n".join(notes_lines(made["notes"])))
        print(f"{made['old'] or 'no version'} -> {made['new']}, tag {made['tag']}" + (f", in {', '.join(made['files'])}" if made["files"] else ""))
        if made["to"]:
            print(f"{'Pushed' if made['pushed'] else 'Would push'} to {made['to']}")
        print("Done, and the server has it." if made["pushed"] else "Done here. Nothing was pushed: --push does it next time." if made["made"] else f"Not yet: {'; '.join(made['problems'])}" if made["problems"] else "To make it: --yes")
        return 0
    if command == "add":
        from .repos import find_repo, main_branch
        ctx = app.executor.context()
        try:
            root, _ = find_repo(ctx, os.path.abspath(os.path.expanduser(args.folder)))
            fields = {"path": str(root), **({"main": args.main} if args.main else {})}
            main_branch(ctx, root, {"fields": fields})
            print(line(app.records.add("repo", args.name or root.name, fields=fields), city_today()))
            return 0
        except (RecordError, ValueError, RuntimeError) as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 1
    if command == "week":
        return _run(app, args, "repos.week", {"days": args.days})
    if command == "tidy":
        given = {"repo": args.repo} if args.repo else {}
        return _print_execution(app.executor.execute("repos.tidy", given, actor="user", source="cli", interactive_approver=_interactive_approver(as_json)), as_json)
    given = {"repo": getattr(args, "repo", None), **({"test": args.test} if command == "broke" else {})}
    return _run(app, args, f"repos.{command}", {name: value for name, value in given.items() if value})
