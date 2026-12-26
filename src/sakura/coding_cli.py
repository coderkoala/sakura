"""CLI entry for `sakura code`."""

import argparse
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

from . import coding


def _setup(app: Any) -> int:
    package = app.paths.repo_root / "coding"
    npm = shutil.which("npm")
    if not npm:
        print("error: npm is not installed", file=sys.stderr)
        return 1
    print("This downloads pi (about 165 MB) from the npm registry, at the exact versions Sakura was tested with.")
    # No package may run a script of its own during the installation.
    code = subprocess.call([npm, "ci", "--ignore-scripts", "--no-fund", "--no-audit"], cwd=package)
    problem = coding.missing(package)
    print(f"error: {problem}" if problem else "ready: open a project folder and type `sakura code`",
          file=sys.stderr if problem else sys.stdout)
    return code or int(bool(problem))


def _code(app: Any, args: argparse.Namespace) -> int:
    words = list(args.pi_args)
    if words[:1] == ["--"]:
        words = words[1:]
    if words == ["setup"]:
        return _setup(app)
    if words == ["status"]:
        problem = coding.missing(app.paths.repo_root / "coding")
        print(f"code: {problem or 'ready'}")
        print(f"  model: {app.config.role_model('coding').model}, context {app.config.role_context_length('coding')} tokens")
        return int(bool(problem))
    grants = [*(coding.Grant(Path(each), True) for each in args.allow), *(coding.Grant(Path(each), False) for each in args.allow_read)]
    paths, config = app.paths, app.config

    def make_app() -> Any:  # SQLite connections belong to one thread
        return type(app).create(paths=paths, config=config)

    try:
        return coding.run(app, make_app, project=Path(args.folder), grants=grants, net=args.net, pi_args=words)
    except coding.CodingError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


def add_parser(sub: Any) -> None:
    parser = sub.add_parser(
        "code", help="the pi coding agent on the local model, free inside this project folder",
        description="Pi works in this folder without asking. Outside it, Sakura asks you each time. "
                    "`sakura code setup` installs it, `sakura code status` says whether it is ready. "
                    "Anything else goes to pi, for example: sakura code -- --continue")
    parser.add_argument("--in", dest="folder", default=".", metavar="FOLDER", help="the project (default: this folder)")
    parser.add_argument("--allow", action="append", default=[], metavar="PATH", help="also let it change PATH, for this session")
    parser.add_argument("--allow-read", action="append", default=[], metavar="PATH", help="also let it read PATH, for this session")
    parser.add_argument("--net", action="store_true", help="give it the network for this session, such as to install packages")
    parser.add_argument("pi_args", nargs="*", help="setup, status, or what pi should do")
    parser.set_defaults(func=_code)
