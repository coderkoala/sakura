"""`sakura kit`: write a capability for the library, check it, and see whether the local model finds it."""

import argparse
import re
import sys
from pathlib import Path
from typing import Any

from .kit_check import Report, check
from .library import FOLDER

EXAMPLES = {"look": "bluetooth.connected", "change": "theme.set"}


def folders(root: Path) -> dict[str, Path]:
    return {"tests": root / "tests/library", "support": root / "tests", "examples": root / "examples/capabilities"}


def write_new(capability_id: str, like: str, root: Path, library: Path = FOLDER) -> list[Path]:
    """Copy an example and its test under a new name. It stays switched off until the TODO line is gone."""
    if not re.fullmatch(r"[a-z][a-z0-9_]*\.[a-z][a-z0-9_]*", capability_id):
        raise ValueError(f"{capability_id!r} has to be subject.action in small letters, such as lamp.switch")
    places = folders(root)
    old_subject, old_action = EXAMPLES[like].split(".")
    subject, action = capability_id.split(".")
    copies = {
        places["examples"] / f"{old_subject}.py": library / f"{subject}.py",
        places["examples"] / f"test_{old_subject}.py": places["tests"] / f"test_{subject}.py",
    }
    for target in copies.values():
        if target.exists():
            raise ValueError(f"{target} is there already. Add {capability_id} to it, next to the others")
    for source, target in copies.items():
        text = source.read_text(encoding="utf-8").replace(EXAMPLES[like], capability_id)
        text = re.sub(rf"^(def |@){old_action}\b", rf"\g<1>{action}", text, flags=re.MULTILINE)
        text = text.replace(f"class {old_subject.title()}Tests", f"class {subject.title().replace('_', '')}Tests")
        text = re.sub(r"^    folder = .*\n\n?", "", text, flags=re.MULTILINE)
        text = re.sub(r"^from pathlib import Path\n+(?=from library_case)", "", text, flags=re.MULTILINE)
        note = f"# TODO: this is a copy of {source.name}. Make it yours, then delete this line.\n"
        target.write_text((note if target.parent == library else "") + text, encoding="utf-8")
    return list(copies.values())


def lines(reports: list[Report]) -> list[str]:
    shown = []
    for report in reports:
        runs = f", runs {', '.join(report.programs)}" if report.programs else ""
        shown.append(f"{'FAIL' if report.problems else 'ok  '} {report.file.stem}: {', '.join(report.capabilities) or 'nothing'} ({report.tests} tests{runs})")
        shown += [f"       - {problem}" for problem in report.problems]
    bad = sum(bool(report.problems) for report in reports)
    return [*shown, f"{len(reports)} files checked, {bad} with problems" if bad else f"{len(reports)} files checked, all fine"]


def _new(app: Any, args: argparse.Namespace) -> int:
    try:
        written = write_new(args.id, args.like, app.paths.repo_root)
    except (OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    for file in written:
        print(f"wrote {file}")
    print(f"Next: fill them in, delete the TODO line, then run: sakura kit check {args.id.partition('.')[0]}")
    return 0


def _check(app: Any, args: argparse.Namespace) -> int:
    places = folders(app.paths.repo_root)
    if not (places["support"] / "library_case.py").is_file():
        print(f"error: the tests are not in {places['support']}, so this has to run from Sakura's own folder", file=sys.stderr)
        return 1
    reports = [] if args.examples else check(FOLDER, places["tests"], places["support"], args.subjects)
    if args.examples or not args.subjects:
        reports += check(places["examples"], places["examples"], places["support"], args.subjects)
    if not reports:
        print("error: there is no such file in the library", file=sys.stderr)
        return 1
    print("\n".join(lines(reports)))
    return 1 if any(report.problems for report in reports) else 0


def _try(app: Any, args: argparse.Namespace) -> int:
    from .kit_try import ModelMissing, phrases_of, report, try_phrases

    asked = phrases_of(app.library, args.subjects)
    if not asked:
        print("error: there is no such file in the library", file=sys.stderr)
        return 1
    print(f"Saying {len(asked)} phrases to the local model. Nothing is run.")
    try:
        results = try_phrases(app, asked, on_result=lambda result: print(report(result), flush=True))
    except ModelMissing as exc:
        print(f"error: the model did not answer {exc}", file=sys.stderr)
        return 1
    right = sum(result.right for result in results)
    print(f"{right} of {len(results)} led to the right tool")
    return 0 if right == len(results) else 1


def add_parser(sub: Any) -> None:
    parser = sub.add_parser("kit", help="write, check and try capabilities for the library")
    commands = parser.add_subparsers(dest="kit_command", required=True)
    new = commands.add_parser("new", help="start one from an example")
    new.add_argument("id", help="subject.action, such as lamp.switch")
    new.add_argument("--like", choices=sorted(EXAMPLES), default="look", help="the example to copy: one that looks, or one that changes something")
    new.set_defaults(func=_new)
    checked = commands.add_parser("check", help="check the rules and run the tests")
    checked.add_argument("subjects", nargs="*", help="files of the library, such as sound (default: everything)")
    checked.add_argument("--examples", action="store_true", help="only the example folder")
    checked.set_defaults(func=_check)
    tried = commands.add_parser("try", help="say the phrases to the local model and see what it picks. Nothing is run")
    tried.add_argument("subjects", nargs="*", help="files of the library, such as sound (default: everything)")
    tried.set_defaults(func=_try)
