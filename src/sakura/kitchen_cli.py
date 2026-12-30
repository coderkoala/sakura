"""`sakura cook`: recipes for the number of people who come, and cooking step by step."""

import re
import sys
import time
from typing import Any

from .app import SakuraApp
from .cli_common import _add_json
from .contacts import city_today
from .focus_cli import _run
from .kitchen import for_table, table_lines
from .records import RecordError

LASTS = re.compile(r"(?<![\d-])(\d+)(?:\s*(?:-|–|to)\s*(\d+))?\s*(minutes?|mins?|seconds?|secs?|hours?)\b", re.I)


def add_parser(sub: Any) -> None:
    sp = sub.add_parser("cook", help="what to cook, or one of your recipes for as many as come: `sakura cook dal --for 6 --guest Asha`; --go leads through it step by step")
    sp.add_argument("name", nargs="*", help="which recipe; without one, what you could cook")
    sp.add_argument("--for", dest="people", type=int, metavar="N", help="for how many people")
    sp.add_argument("--guest", action="append", default=[], metavar="NAME", help="who eats; shows what they cannot eat")
    sp.add_argument("--have", default="", help="what is there: \"eggs, spinach, rice\"")
    sp.add_argument("--minutes", type=int, help="the time there is")
    sp.add_argument("--go", action="store_true", help="one step after the other, with a timer")
    _add_json(sp)
    sp.set_defaults(func=_cmd_cook)


def _cmd_cook(app: SakuraApp, args: Any) -> int:
    if not args.name:
        have = [each.strip() for each in args.have.split(",") if each.strip()]
        return _run(app, args, "records.cook", {**({"have": have} if have else {}), **({"minutes": args.minutes} if args.minutes else {})})
    name = " ".join(args.name)
    if not args.go:
        return _run(app, args, "records.recipe", {"name": name, **({"people": args.people} if args.people else {}), **({"guests": args.guest} if args.guest else {})})
    try:
        return _go(app, for_table(app, name, args.people, args.guest))
    except RecordError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    except (EOFError, KeyboardInterrupt):
        print("\nStopped.")
        return 0


def seconds_of(step: str) -> int:
    """How long a step takes when it says so. Of "8 to 10 minutes" the 8: looking too early burns nothing."""
    match = LASTS.search(step)
    return int(match[1]) * {"m": 60, "s": 1, "h": 3600}[match[3][0].lower()] if match else 0


def _go(app: SakuraApp, recipe: dict[str, Any]) -> int:
    if not recipe["steps"]:
        raise RecordError(f"{recipe['title']} has no steps written down")
    print("\n".join(table_lines({**recipe, "steps": []})))
    input("\nAll of it there? Enter begins. ")
    for number, step in enumerate(recipe["steps"], 1):
        print(f"\n{number} of {len(recipe['steps'])}. {step}")
        lasts = seconds_of(step)
        while input("Enter: next" + (f". t: timer, {lasts // 60} min {lasts % 60:02} s" if lasts else "") + " ").strip().lower() == "t" and lasts:
            _wait(lasts)
    if input(f"\nEnjoy your meal. 🌸 Write down that you cooked {recipe['title']} today? y / n: ").strip().lower() in ("y", "yes"):
        app.records.log(recipe["id"], today=city_today())
        print("Written down.")
    return 0


def _wait(seconds: int) -> None:
    """A countdown in this window; Ctrl+C ends only the countdown."""
    end = time.monotonic() + seconds
    try:
        while (left := round(end - time.monotonic())) > 0:
            print(f"\r  {left // 60}:{left % 60:02} ", end="", flush=True)
            time.sleep(min(1, left))
        print("\r  Time is up!\a")
    except KeyboardInterrupt:
        print("\r  Timer stopped.")
