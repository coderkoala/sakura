"""`sakura study`: learn with cards."""

import shutil
import sys
import textwrap
from datetime import date
from pathlib import Path
from typing import Any

from .app import SakuraApp
from .cli_common import _add_json, _emit_json
from .contacts import city_today
from .exams import exam_lines, exams, explained
from .records import RecordError, parse_day
from .study import AT_ONCE, add, answered, cards, decks, due, from_file, given_out, plan, take_in

WHAT = ("make", "explain", "add", "decks", "plan", "import", "export")


def add_parser(sub: Any) -> None:
    sp = sub.add_parser("study", help="learn with cards: alone, what is due; `study make notes.pdf` drafts cards from your notes; `study explain notes.pdf` finds what you leave out; add, decks, plan, import, export")
    sp.add_argument("what", nargs="?", help="a deck to learn, or make, explain, add, decks, plan, import, export")
    sp.add_argument("rest", nargs="*", help="make FILE; explain FILE; add QUESTION ANSWER; plan, or plan DECK DAY; import FILE; export FILE")
    sp.add_argument("--deck", default="", help="which deck, such as biology")
    sp.add_argument("--number", type=int, default=0, help="how many cards")
    sp.add_argument("--yes", action="store_true", help="for make: keep all drafts without asking")
    _add_json(sp)
    sp.set_defaults(func=_cmd_study)


def _shown(text: str, indent: str = "  ") -> str:
    width = max(40, min(100, shutil.get_terminal_size().columns)) - len(indent)
    return "\n".join(textwrap.fill(line, width, initial_indent=indent, subsequent_indent=indent) for line in text.splitlines() or [""])


def _day(when: date | None, today: date) -> str:
    left = (when - today).days if when else 0
    return "tomorrow" if left == 1 else f"in {left} days"


def learn(app: SakuraApp, deck: str, number: int) -> int:
    today, everything = city_today(), due(app.records, deck)
    if not everything:
        mine = cards(app.records, deck)
        coming = [each["days_left"] for each in mine if each["days_left"] is not None and each["days_left"] > 0]
        print(f"Nothing is due{f' in {deck}' if deck else ''}. The next one comes {_day(date.fromordinal(today.toordinal() + min(coming)), today)}." if coming
              else "There are no cards yet. From your notes: sakura study make notes.pdf --deck biology\nBy hand: sakura study add \"Capital of Bhutan?\" Thimphu")
        return 0
    todo = everything[: number or AT_ONCE]
    print(f"{len(todo)} of {len(everything)} due cards. Think first, then press Enter. Then y: I knew it, n: not yet, d: delete the card, q: stop.")
    again, knew, seen = [], 0, set()
    queue = list(todo)
    while queue:
        card = queue.pop(0)
        print(f"\n{_shown(card['title'], '? ')}")
        if input("").strip().lower() == "q":
            break
        print(_shown(str(card["fields"]["answer"]), "= "))
        while (key := input("y / n / d / q: ").strip().lower()[:1]) not in ("y", "n", "d", "q"):
            pass
        if key == "q":
            break
        if key == "d":
            app.records.delete(card["id"])
            continue
        if card["id"] not in seen:  # only the first try of a day says how well it is known
            seen.add(card["id"])
            back = answered(app.records, card, key == "y")
            knew += key == "y"
            print(f"  Again {_day(back, today)}.")
        if key == "n":
            again.append(card)
        if not queue and again:
            print(f"\nOnce more, the {len(again)} that you did not know.")
            queue, again = again, []
    if seen:
        left = len(due(app.records, deck))
        print(f"\n{knew} of {len(seen)} known." + (f" {left} still wait: sakura study{f' {deck!r}' if deck else ''}" if left else " That was all for today. 🌸"))
    return 0


def make(app: SakuraApp, args: Any) -> int:
    path = Path(args.rest[0]).expanduser()
    deck = args.deck or path.stem.replace("_", " ").replace("-", " ")[:60]
    found = from_file(app, path, max(1, min(60, args.number or 12)), lambda said: print(said, file=sys.stderr))
    if args.json and not args.yes:
        _emit_json(found)
        return 0
    if not found["cards"]:
        print("I found nothing in it that makes a good card.")
        return 1
    for at, each in enumerate(found["cards"], 1):
        print(f"\n{_shown(each['question'], f'{at:>2}. ')}\n{_shown(each['answer'], '    = ')}\n{_shown('“' + each['quote'] + '”', '      ')}")
    print("\nEvery card rests on the passage below it." + (f" I dropped {found['dropped']} without one." if found["dropped"] else "") + (f" I read the first {found['read']} percent." if found["read"] < 100 else ""))
    out = "" if args.yes else input(f"Keep them in {deck!r}? Enter: all. Numbers: all but those. n: none. ").strip().lower()
    if out in ("n", "no", "none"):
        print("Nothing kept.")
        return 0
    without = {int(each) for each in out.replace(",", " ").split() if each.isdigit()}
    kept = [each for at, each in enumerate(found["cards"], 1) if at not in without]
    for each in kept:
        add(app.records, each["question"], each["answer"], deck, path.name)
    print(f"{len(kept)} cards in {deck!r}. To learn them: sakura study {deck!r}")
    return 0


def explain(app: SakuraApp, args: Any) -> int:
    path = Path(args.rest[0]).expanduser()
    if sys.stdin.isatty():
        print("Explain it from memory, as if to a friend. An empty line ends it.")
    said = []
    while line := _next_line():
        said.append(line)
    print("Comparing it with your notes ...", file=sys.stderr)
    found = explained(app, path, "\n".join(said))
    if args.json:
        _emit_json(found)
        return 0
    if not found:
        print("I could not find the points of your notes for this. Is it the right file?")
        return 1
    for wanted, title in (("yes", "You had this:"), ("wrong", "Your notes say this differently:"), ("no", "You left this out:")):
        if points := [each for each in found if each["said"] == wanted]:
            print(f"\n{title}")
            for each in points:
                print(_shown(each["point"], "- ") + ("" if wanted == "yes" else f"\n{_shown('“' + each['quote'] + '”', '  ')}"))
    good = sum(each["said"] == "yes" for each in found)
    print(f"\n{good} of {len(found)} points." + (" You could teach this. 🌸" if good == len(found) else " Read those passages, then explain it once more."))
    return 0


def _next_line() -> str:
    try:
        return input().strip()
    except EOFError:
        return ""


def _cmd_study(app: SakuraApp, args: Any) -> int:
    try:
        what, rest, today = args.what, args.rest, city_today()
        if what in ("make", "explain", "import", "export") and len(rest) != 1:
            raise RecordError(f"which file? sakura study {what} FILE")
        if what == "make":
            return make(app, args)
        if what == "add":
            if len(rest) != 2:
                raise RecordError("a card has two sides: sakura study add \"Capital of Bhutan?\" Thimphu")
            made = add(app.records, rest[0], rest[1], args.deck)
            print(f"Card #{made['id']}: {made['title']}")
            return 0
        if what == "decks":
            found = decks(app.records)
            if args.json:
                _emit_json(found)
            else:
                print("\n".join(f"{each['deck']}: {each['cards']} cards, {each['due']} due, {each['new']} new, {each['safe']} known for good" for each in found) or "No cards yet. sakura study make notes.pdf")
            return 0
        if what == "explain":
            return explain(app, args)
        if what == "plan" and len(rest) < 2:
            found = {"exams": exams(app.records, today, " ".join(rest))}
            _emit_json(found) if args.json else print("\n".join(exam_lines(found)))
            return 0
        if what == "plan":
            found = plan(app.records, " ".join(rest[:-1]), parse_day(rest[-1], today))
            if args.json:
                _emit_json(found)
            else:
                print(f"{found['days']} days until the exam. {found['cards']} cards: {found['new']} new, {found['shaky']} not safe yet.")
                print(f"Take {found['new_a_day']} new one{'s' if found['new_a_day'] != 1 else ''} a day until {found['last_new']}, and every day what is due. After that only what comes back." if found["new"] else "No new ones are left: every day what is due is enough.")
            return 0
        if what == "import":
            path = Path(rest[0]).expanduser()
            if path.stat().st_size > 20_000_000:
                raise RecordError("that file is too large")
            found = take_in(app.records, path.read_text(encoding="utf-8", errors="replace"), args.deck or path.stem, path.name)
            print(f"{found['kept']} cards taken in" + (f", {found['skipped']} left out: known already, or too long" if found["skipped"] else "") + ".")
            return 0
        if what == "export":
            path = Path(rest[0]).expanduser()
            with open(path, "x", encoding="utf-8") as out:
                out.write(given_out(app.records, args.deck))
            print(f"{path}: in Anki, File, Import.")
            return 0
        if args.json:
            _emit_json(due(app.records, what or args.deck))
            return 0
        deck = " ".join([what, *rest]) if what else args.deck
        if deck and not cards(app.records, deck):
            raise RecordError(f"there is no deck {deck!r}. Your decks: {', '.join(each['deck'] for each in decks(app.records)) or 'none yet'}")
        return learn(app, deck, max(0, args.number))
    except FileExistsError:
        print(f"error: {args.rest[0]} is there already", file=sys.stderr)
    except (RecordError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
    except EOFError:
        print()
        return 0
    return 1
