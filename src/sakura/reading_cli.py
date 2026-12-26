"""`sakura paper`, `sakura try` and `sakura palette`."""

import subprocess
import sys
from pathlib import Path
from typing import Any

from .app import SakuraApp
from .cli_common import _add_json, _emit_json
from .reading import ask_paper, run_and_explain
from .records import RecordError


def add_parser(sub: Any) -> None:
    sp = sub.add_parser("paper", help="a question to a contract or policy, answered with the passages: sakura paper lease.pdf 'how much notice'")
    sp.add_argument("file")
    sp.add_argument("question", nargs="+")
    _add_json(sp)
    sp.set_defaults(func=_cmd_paper)
    sp = sub.add_parser("try", help="run a command; when it fails, say why and what to try: sakura try make test")
    sp.add_argument("argv", nargs="...", metavar="COMMAND")
    sp.set_defaults(func=_cmd_try)
    sp = sub.add_parser("palette", help="one window over all that is kept here and all commands")
    sp.add_argument("words", nargs="*")
    commands = sub.choices
    about = {each.dest: each.help or "" for each in sub._choices_actions}
    sp.set_defaults(func=lambda app, args: _cmd_palette(app, args, {name: about.get(name, "") for name in commands}))


def quote_lines(found: dict[str, Any]) -> list[str]:
    lines = [f"  \"{each['text']}\"" + (f"  ({each['place']})" if each["place"] else "") for each in found["quotes"]]
    if found["silent"]:
        return []
    if not lines:
        return ["Not proven: the model named no passage that stands in the text. Read it yourself before you rely on it."]
    return ["It rests on:", *lines, *([f"{found['wrong_quotes']} more passages were named that are not in the text; I left them out."] if found["wrong_quotes"] else [])]


def _cmd_paper(app: SakuraApp, args: Any) -> int:
    try:
        found = ask_paper(app, Path(args.file).expanduser().absolute(), " ".join(args.question))
    except RecordError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    if args.json:
        _emit_json(found)
        return 0
    print("\n".join([found["answer"], *quote_lines(found)]))
    if found["read"] < found["places"]:
        print(f"I read the {found['read']} of {found['places']} parts that fit the question best.")
    return 0


def _cmd_try(app: SakuraApp, args: Any) -> int:
    argv = args.argv[1:] if args.argv[:1] == ["--"] else args.argv
    if not argv:
        print("error: say which command: sakura try make test", file=sys.stderr)
        return 2
    try:
        found = run_and_explain(app, argv)
    except RecordError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 127
    if found["code"]:
        print(f"\n{found['command']} ended with code {found['code']}.")
        for each in found["known"][:2]:
            print(f"Solved before, {each['title']}: {each['fix']}  [fix #{each['id']}]")
        if found["answer"]:
            print("\n".join([found["answer"], *(f"  \"{each['text']}\"" for each in found["quotes"])]))
        elif found.get("problem"):
            print(f"I cannot say more: {found['problem']}")
        print("When it is solved: sakura records add fix 'A NAME' error='...' fix='...'")
    return found["code"] if 0 <= found["code"] < 256 else 1


def _cmd_palette(app: SakuraApp, args: Any, commands: dict[str, str]) -> int:
    from .palette import choose, entries

    if not sys.stdout.isatty():
        print("error: this needs a terminal. In a script: sakura everywhere WORDS --json", file=sys.stderr)
        return 1
    try:
        item = choose(entries(app.executor.context(), commands), " ".join(args.words))
    except RecordError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    if item is None:
        return 0
    if item["kind"] == "command":
        return subprocess.run([sys.executable, "-m", "sakura", item["ref"].split()[1], "--help"]).returncode
    if item["kind"] == "file":
        subprocess.Popen(["xdg-open", item["ref"]], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        return 0
    print("\n".join(each for each in (f"{item['text']}  [{item['ref']}]", item["more"]) if each))
    return 0
