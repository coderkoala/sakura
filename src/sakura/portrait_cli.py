"""`sakura portrait`: teach the picture program your looks, from your own photos."""

import sys
from datetime import date
from pathlib import Path
from typing import Any

from . import portrait as p
from .app import SakuraApp
from .cli_common import _add_json, _emit_json

PROMISE = "These photos show me, or an adult who agreed to this"


def add_parser(sub: Any) -> None:
    sp = sub.add_parser("portrait", help="teach the picture program your looks from your own photos: check, new, train, try, use, list, forget")
    what = sp.add_subparsers(dest="portrait_command")
    one = what.add_parser("check", help="which photos of a folder are good enough; keeps nothing")
    one.add_argument("folder")
    _add_json(one)
    one = what.add_parser("new", help="begin one: copies the usable photos, without their data about place and camera")
    one.add_argument("name", help="the name you will use in pictures")
    one.add_argument("folder")
    one.add_argument("--looks", default="", help="in English and constant: hair, beard, glasses, build. No clothes and no place")
    one.add_argument("--kind", default="person", choices=("person", "man", "woman"))
    one = what.add_parser("train", help="learn for a while. The language model rests meanwhile. Do it again to go on")
    one.add_argument("name")
    one.add_argument("--steps", type=int, default=600, help="1500 to 3000 in all are usual")
    one.add_argument("--minutes", type=int, default=0, help="the longest it may take")
    one = what.add_parser("try", help="nine pictures: three scenes at three strengths, to choose by eye")
    one.add_argument("name")
    one.add_argument("--version", type=int, default=0, help="the step count, else the newest")
    one = what.add_parser("use", help="which version and strength pictures of it take; --off for none")
    one.add_argument("name")
    one.add_argument("--version", type=int, default=0)
    one.add_argument("--strength", type=float, default=0.0)
    one.add_argument("--off", action="store_true")
    _add_json(what.add_parser("list", help="what there is"))
    one = what.add_parser("forget", help="delete one for good, with its copies of the photos")
    one.add_argument("name")
    sp.set_defaults(func=_cmd_portrait, json=False)


def _yes(question: str, wanted: str = "yes") -> bool:
    if not sys.stdin.isatty():
        raise p.PortraitError("this asks you something, so it needs a terminal")
    return input(f"{question} ").strip().lower() == wanted.lower()


def _table(found: list[dict[str, Any]]) -> str:
    return "\n".join(f"  {'ok ' if each['kept'] and not each['about'] else '?  ' if each['kept'] else 'no '} {each['name']}" + (f": {', '.join(each['about'])}" if each["about"] else "") for each in found)


def _line(each: dict[str, Any]) -> str:
    made = p.versions(each)
    state = f"{each['steps']} steps in all" if each["steps"] else "not trained yet"
    return f"{each['name']}: {each['photos']} photos, {state}" + (f", versions {', '.join(map(str, made))}" if made else "") + (f"; pictures take {each['use']} at strength {each['strength']}" if each["use"] else "; not used in pictures" if made else "")


def _new(args: Any) -> int:
    print(f"The photos stay on this computer, in {p.folder()}, and no program that sees them has a network.")
    if not _yes(f"{PROMISE}. Is that so? (yes / no)"):
        print("Then I leave it.")
        return 1
    made, found = p.create(args.name, Path(args.folder), args.looks, args.kind, date.today())
    print(f"{_table(found)}\n{p.verdict(found)}")
    place = p.folder() / made["slug"] / "set"
    print(f"\nEvery photo has a line of text beside it in {place}. Now: {p.caption(made)}\n"
          "It gets better when each line also says what is NOT you: \", wearing a red jacket, on a beach, seen from the side\". What is not named is learned as part of you.")
    if not args.looks:
        print("You gave no --looks. A short description helped more in my trials than training alone: put it into the lines too.")
    print(f"\nNext: sakura portrait train {made['slug']}")
    return 0


def _train(app: SakuraApp, args: Any) -> int:
    each = p.load(args.name)
    if not 100 <= args.steps <= 5000:
        raise p.PortraitError("steps go from 100 to 5000")
    args.steps = -(-args.steps // p.SAVE_EVERY) * p.SAVE_EVERY
    minutes = args.minutes or max(20, round(p.minutes_for(args.steps) * 1.4))
    if not 10 <= minutes <= 720:
        raise p.PortraitError("minutes go from 10 to 720")
    print(f"{_line(each)}\n{args.steps} steps take about {p.minutes_for(args.steps)} minutes on a card with 8 GB, and at most {minutes}. Until then the language model rests: "
          "no answers from Sakura, also not on Discord or in `sakura code`. Reminders still come. Reading the photos and captions comes first and can take some minutes more.\n"
          "It is saved every 100 steps. Keep the laptop on its charger, and awake.")
    if not _yes("Begin? (yes / no)"):
        return 1
    gained = p.train(each, args.steps, minutes, print)
    total = p.load(args.name)["steps"]
    print(f"{gained} steps learned, {total} in all." + (f" {p.GOOD_STEPS[0]} to {p.GOOD_STEPS[1]} are usual, so do it again another night." if total < p.GOOD_STEPS[0] else ""))
    print(f"To see how it looks: sakura portrait try {each['slug']}")
    return 0


def _try(app: SakuraApp, args: Any) -> int:
    from .paint import _chip

    each = p.load(args.name)
    if not (made := p.versions(each)):
        raise p.PortraitError(f"it is not trained yet: sakura portrait train {each['slug']}")
    target = Path.home() / "Pictures" / "Sakura" / f"portrait-{each['slug']}"
    print("Nine small pictures, about 40 seconds each ...")
    p.try_out(each, args.version or made[-1], _chip(app.executor.context()).name, target, print)
    print(f"They are in {target}. Choose by eye, then: sakura portrait use {each['slug']} --version {args.version or made[-1]} --strength 1.1")
    return 0


def _use(args: Any) -> int:
    each = p.load(args.name)
    if args.off:
        each["use"] = 0
    else:
        version = args.version or each["use"] or max(p.versions(each), default=0)
        if version not in p.versions(each):
            raise p.PortraitError(f"there is no version {version or ''}. There are: {', '.join(map(str, p.versions(each))) or 'none yet'}")
        if args.strength and not 0.1 <= args.strength <= 4:
            raise p.PortraitError("a strength goes from 0.1 to 4; about 1 is usual")
        each["use"], each["strength"] = version, args.strength or each["strength"]
    p.save(each)
    print(_line(each) + (f"\nFor example: sakura paint \"{each['name']} on a mountain at sunrise, watercolour\" --portrait {each['slug']}" if each["use"] else ""))
    return 0


def _forget(args: Any) -> int:
    each = p.load(args.name)
    if not _yes(f"This deletes the copies of {each['photos']} photos and all training of {each['name']} for good. Your own photos stay. Type {each['slug']}:", each["slug"]):
        print("Nothing deleted.")
        return 1
    p.forget(each)
    print("Gone.")
    return 0


def _cmd_portrait(app: SakuraApp, args: Any) -> int:
    command = args.portrait_command
    try:
        if command == "check":
            found = p.look(Path(args.folder))
            if args.json:
                _emit_json(found)
            else:
                print(f"{_table(found)}\n{p.verdict(found)}\nGood ones differ: near and far, front and side, other light, clothes and places. Only one person in each.")
            return 0
        if command in ("new", "train", "try", "use", "forget"):
            return {"new": lambda: _new(args), "train": lambda: _train(app, args), "try": lambda: _try(app, args), "use": lambda: _use(args), "forget": lambda: _forget(args)}[command]()
        known = p.everything()
        if args.json:
            _emit_json(known)
            return 0
        print("\n".join(map(_line, known)) or "None yet.\n  " + (p.missing() + "\n  Then: " if p.missing() else "") + "sakura portrait check FOLDER, and: sakura portrait new NAME FOLDER --looks \"short black hair, round glasses\"")
        return 0
    except KeyboardInterrupt:
        print("\nStopped.", file=sys.stderr)
    except (p.PortraitError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
    return 1
