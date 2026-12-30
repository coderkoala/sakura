"""Repair guides: which of them is meant, and the whole of it.

The library of iFixit has 300,000 pages, and most are spare parts, tools and members. An encyclopedia is searched for the passage that fits. Of a
guide the title says what it is for, and all of its steps are needed, in their order.
"""

import re
import sqlite3
from itertools import combinations
from typing import Any

from .zim import Zim

PIECE, LEAST_CHARS = 3200, 350  # what is shown of a guide at a time, and what a page must say to be one
MOST_READ = 10
BY_A_MEMBER = "This guide was not made by iFixit staff"
NOT_ASKED = re.compile(r"^\s*(?:please )?(?:remind|add|buy|order|call|book|note|put|schedule|log|when|who|did|i (?:have )?(?:just )?(?:replaced|fixed|repaired|swapped))\b", re.I)
HOW_IT_IS = frozenset("stuck jammed leaking leaks leak loose squeaky squeaks squeaking noisy noise dirty clogged blocked drains fast slow slowly dead".split())  # few titles say it: "my zipper is stuck" is about a zipper
INTRODUCTION = 1300  # letters of it that come before the steps. Lines that warn stay
WARNS = re.compile(r"\b(?:warning|caution|danger\w*|fire|explo\w+|shock|unplug|disconnect|power (?:off|down)|discharge|swollen|injur\w+|toxic|never|do not|don.t)\b", re.I)
SMALL = frozenset("a an and are do for from how i in is it its my of on or the this to up what when why with your you".split())
PEOPLE = re.compile(r"\b(?:friends?|boyfriend|girlfriend|wife|husband|mother|father|mum|mom|dad|sister|brother|son|daughter|boss|marriage|relationship|heart|life|he|she|we|they)(?:'s)? (?:is|are|was|feels?|seems?)\b", re.I)  # "my friend is stuck"
ASKED = re.compile(
    r"\b(?:repair\w*|fix(?:es|ed|ing)?|replac\w+|swap|broken|broke|cracked|stuck|jammed|leak\w*|swollen|loose|drift\w*|squeak\w*|disassembl\w+|screwdriver|teardown|unclog|bleed|overheat\w*|take apart"
    r"|won'?t|(?:does|do|is|are)(?: not|n'?t) (?:start|turn|work|drain|charg|spin|cool|heat|open|clos|print|boot|connect)\w*|no longer \w+|stopped \w+ing|not (?:draining|charging|working|turning|spinning|cooling|heating|starting))\b", re.I)
# Said in every such question, so they do not tell one guide from another.
COMMON = frozenset("repair repairs repairing fix fixes fixed fixing replace replaces replacing replaced replacement change changing swap broken broke cracked crack guide need needs won wont doesn doesnt don dont not isn no longer stopped help old new new take apart open have has got phone laptop its s t please best way "
                   "properly myself home again anymore problem which screwdriver screwdrivers tool tools without just work working works start remove removing".split())
SAID = {"zip": "zipper", "zips": "zipper", "display": "screen", "thumbstick": "joystick", "bike": "bicycle", "washer": "washing", "fridge": "refrigerator", "tap": "faucet", "loo": "toilet", "headphone": "headphones", "puffy": "swollen", "bulging": "swollen"}
ALSO = {"joystick": ("stick",), "bicycle": ("bike",), "refrigerator": ("fridge",), "screen": ("display",), "faucet": ("tap",)}
DOES = re.compile(r"\b(?:replacement|how to|how do|not \w+|won't|troubleshoot\w*|fix\w*|repair\w*|replace|what to do|diagnosis|removal|cleaning|bleed\w*|stuck|disassembly)\b", re.I)
END = re.compile(r"^(?:Take your e-waste|Repair didn’t go as planned|\d+ comments?$|Member since|© )", re.M)
OTHER_LANGUAGE = re.compile(r"^(?:- )?(?:DE|FR|ES|IT|NL|PT|JA|ZH|KO|RU|TR|PL|CS): ")
SKIPPED = re.compile(r"(?:related pages|table of contents|\d+ comments?|guide references.*|replacement guides|parts)$", re.I)


def asked(text: str) -> bool:
    return bool(ASKED.search(text)) and not PEOPLE.search(text)


def _root(word: str) -> str:
    for ending in ("ing", "ies", "ed", "es", "s"):
        if word.endswith(ending) and len(word) - len(ending) >= 4 and not any(each.isdigit() for each in word):
            return word[: -len(ending)].rstrip("e")
    return word.rstrip("e") if len(word) > 4 else word


def telling(words: list[str]) -> list[str]:
    """The words that say which thing and which part. "The zip on my jacket is stuck": zipper, jacket, stuck."""
    return list(dict.fromkeys(SAID.get(word, word) for word in words if word not in COMMON))


def _fit(title: str, wanted: list[str]) -> tuple[float, int]:
    """How well a title fits, and how many of the words it has. A model number that is missing means another device."""
    there = [_root(word) for word in re.findall(r"\w+", title.lower())]
    has = [any(_root(each) in there for each in (word, *ALSO.get(word, ()))) for word in wanted]
    if any(any(char.isdigit() for char in word) and not here for word, here in zip(wanted, has)):
        return 0.0, 0
    more = [word for word in there if word not in {_root(each) for word in wanted for each in (word, *ALSO.get(word, ()))} and word not in {_root(each) for each in COMMON} and word not in SMALL]
    more += [word for word in more if any(each.isdigit() for each in word)] * 2  # the number of another device
    more += [word for word in more if word in ("cmos", "coin")] * 2  # hardly anybody means that battery
    return 3 * sum(has) / len(wanted) + 0.8 * bool(DOES.search(title)) - 0.12 * len(more), sum(has) if len(wanted) > 1 or DOES.search(title) else 0


def in_order(parts: list[tuple[str, Any, str]], title: str) -> str:
    """A guide in plain lines: what it is for, the tools, every step. Without its authors, comments and other languages."""
    out: list[str] = []
    last = ""
    for heading, _anchors, text in parts:
        if SKIPPED.match(heading) or not heading and "Table of Contents" in text:
            continue
        ended = END.search(text)
        lines = [re.sub(r"^(- )?EN: ", r"\1", line.strip()) for line in (text[: ended.start()] if ended else text).splitlines()]
        lines = [f"{BY_A_MEMBER}. Check its steps, above all those that delete something." if "not created by iFixit staff" in line else line for line in lines]
        lines = [line for line in lines if line.strip("-*|· ") and not OTHER_LANGUAGE.match(line) and not re.match(r"(?:Last updated on|Comments: |Go to step|Author: |Image Credit|A few more images|An awesome member|Conclusion$|Thank you to|.*(?:crystal clear|video overview))", line)]
        if heading == title and lines:
            lines = [line for line in lines if len(line) > 40 or line.startswith(("Time Required", "Difficulty"))]
        if heading.lower() == "introduction":
            kept, room = [], INTRODUCTION
            for line in lines:
                room -= len(line)
                if room >= 0 or WARNS.search(line) and len(line) < 500:
                    kept.append(line)
            lines = kept or [lines[0][:INTRODUCTION]] if lines else []
        if lines:
            out += ([f"{heading}:"] if heading not in (title, last) else []) + ([", ".join(dict.fromkeys(line.removeprefix("- ") for line in lines))] if heading.lower() == "tools" else lines)
            last = heading
        if ended:
            break
    return "\n".join(out)


def find(db: sqlite3.Connection, book: Zim, words: list[str], limit: int = 3) -> list[dict[str, Any]]:
    """The guides whose title says what is asked, whole. Nothing when only a part of the words fits: the wrong guide is worse than none."""
    from .books import _article

    wanted = telling(words)
    if not wanted:
        return []
    either = [f"({' OR '.join(chr(34) + each + chr(34) for each in (word, *ALSO.get(word, ())))})" for word in wanted]
    rows: dict[int, str] = {}
    matches = [" AND ".join(either), *(" AND ".join(each) for less in ((1,) if 2 < len(either) < 5 else (1, 2) if len(either) >= 5 else ()) for each in combinations(either, len(either) - less))][:40]
    if (thing := [each for word, each in zip(wanted, either) if word not in HOW_IT_IS]) and len(thing) < len(wanted):
        matches.append(" AND ".join(thing))
    for match in matches:
        rows.update(db.execute("SELECT docs.id, docs.title FROM texts JOIN docs ON docs.id = texts.rowid WHERE texts MATCH ? ORDER BY bm25(texts, 8.0, 0.0, 0.0) LIMIT 80", (f"title : ({match})",)).fetchall())
    new = any(word.startswith("replac") for word in words)  # who asks how to replace it wants that guide, and not the one on cleaning it
    fits = [(score + 0.5 * (new and "replac" in title.lower()), has, doc, title) for doc, title in rows.items() for score, has in [_fit(title, wanted)]]
    needed = 0.6 * len(wanted) if len(wanted) > 2 or not thing else len(thing)
    fits = sorted((each for each in fits if each[1] >= needed and (each[1] > 1 or DOES.search(each[3]))), key=lambda each: (-each[0], each[2]))
    out: list[dict[str, Any]] = []
    for score, has, doc, title in fits[:MOST_READ]:
        cluster, blob = db.execute("SELECT cluster, blob FROM docs WHERE id = ?", (doc,)).fetchone()
        html = book.blob(cluster, blob)
        text = in_order(_article(html), title)
        if len(text) >= LEAST_CHARS:
            out.append({"doc": doc, "title": title, "text": text, "has": has, "of": len(wanted), "score": score - 0.6 * (BY_A_MEMBER in text)})
    return sorted(out, key=lambda each: -each["score"])[:limit]  # of two that fit, what anybody wrote comes after what was checked


def pieces(text: str) -> list[str]:
    """A long guide in parts that end with a line."""
    out = [""]
    for line in text.splitlines():
        if out[-1] and len(out[-1]) + len(line) > PIECE:
            out.append("")
        out[-1] += line + "\n"
    return [each.strip() for each in out]
