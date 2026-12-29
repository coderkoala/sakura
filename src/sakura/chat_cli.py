"""CLI entry for `sakura chat`."""

import argparse
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

from . import chat


def _setup(app: Any) -> int:
    package = app.paths.repo_root / "chat"
    npm = shutil.which("npm")
    if not npm:
        print("error: npm is not installed", file=sys.stderr)
        return 1
    print("This downloads pi (about 170 MB) from the npm registry, at the exact versions Sakura was tested with.")
    # No package may run a script of its own during the installation.
    code = subprocess.call([npm, "ci", "--ignore-scripts", "--no-fund", "--no-audit"], cwd=package)
    problem = chat.missing(package)
    print(f"error: {problem}" if problem else "ready: sakura chat", file=sys.stderr if problem else sys.stdout)
    return code or int(bool(problem))


def open_chat(app: Any, *, folder: Path, pi_args: list[str]) -> int:
    """The conversation in pi. When it cannot be opened, the built-in one, which needs neither pi nor a model to begin."""
    from .cli_common import _open_gateway

    paths, config = app.paths, app.config

    def make_app() -> Any:  # SQLite connections belong to one thread
        return type(app).create(paths=paths, config=config)

    try:
        return chat.run(app, make_app, folder=folder, pi_args=pi_args)
    except chat.ChatError as exc:
        alone = not pi_args and sys.stdin.isatty() and sys.stdout.isatty()
        print(f"{'note' if alone else 'error'}: {exc}" + (". This is the built-in conversation instead." if alone else ""), file=sys.stderr)
        return _open_gateway(app, interactive=True) if alone else 1


def _chat(app: Any, args: argparse.Namespace) -> int:
    words = list(args.pi_args)
    if words[:1] == ["--"]:
        words = words[1:]
    if words == ["setup"]:
        return _setup(app)
    if words == ["status"]:
        problem = chat.missing(app.paths.repo_root / "chat")
        print(f"chat: {problem or 'ready'}\n  model: {app.config.role_model(app.config.default_role).model}\n  tools: {len(app.registry.list())}")
        return int(bool(problem))
    return open_chat(app, folder=Path(args.folder), pi_args=words)


def add_parser(sub: Any) -> None:
    parser = sub.add_parser(
        "chat", help="the conversation with Sakura in pi's interface: every tool, and q w e to approve, deny or steer",
        description="Looking at this computer needs no yes. A change is shown first: q approves, w denies, e says what to do instead. "
                    "`sakura chat setup` installs it, `sakura chat status` says whether it is ready. When it cannot be opened, the "
                    "built-in conversation comes instead. Anything else goes to pi, for example: sakura chat -- --continue")
    parser.add_argument("--in", dest="folder", default=".", metavar="FOLDER", help="the folder that is meant (default: this one)")
    parser.add_argument("pi_args", nargs="*", help="setup, status, or the first message")
    parser.set_defaults(func=_chat)
