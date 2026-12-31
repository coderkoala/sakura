"""Cards to learn from: made from the owner's own notes, asked when they are due, by decks, up to an exam.

A card is a record of the kind `fact`, so it has its dates, its history, undo and export from there. The local model only drafts cards. Each of
its cards must rest on a passage that code finds in the text; the others are dropped.
"""

import csv
import io
import re
from collections.abc import Callable, Iterator
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from .context import fence_untrusted
from .contacts import city_today
from .reading import MOST_PARTS, _plain, pages_of, pieces, room, think
from .records import LADDER, MAX_TITLE, RecordError
from .terminal import clean

NO_DECK = "other"
AT_ONCE = 20  # cards of one round: more in one go is not learned
MOST_IMPORT = 2000
TASK = """Write up to {number} cards for learning from this text, about what matters most in it. A question asks for one thing and is clear without the text. An answer has at most 15 words.
Write each card as exactly three lines and nothing else, with no line for anything that the text does not say:
Q: the question
A: the answer
QUOTE: the words of the text that say so, copied exactly, at most 25 words"""


def cards(store: Any, deck: str = "", today: date | None = None) -> list[dict[str, Any]]:
    found = [{**each, "log": store.log_of(each["id"])} for each in store.list("fact", today=today)]
    return [each for each in found if not deck or deck_of(each).lower() == deck.lower()]


def deck_of(card: dict[str, Any]) -> str:
    return str(card["fields"].get("deck") or NO_DECK)


def due(store: Any, deck: str = "", today: date | None = None) -> list[dict[str, Any]]:
    """Those to ask now, the longest waiting first. A new card is due at once, after those that were seen before."""
    day = today or city_today()
    found = [each for each in cards(store, deck, day) if not each["log"] or (each["days_left"] is not None and each["days_left"] <= 0)]
    return sorted(found, key=lambda each: (not each["log"], each["days_left"] or 0, each["id"]))


def quiz_goes_on(text: str, messages: list[dict[str, Any]], store: Any, today: date) -> str:
    """The card that was just asked with its answer, and the next one. What a tool said is not kept from one turn to the next, and the second question was made up."""
    flat = lambda said: " ".join(re.sub(r"[*_`#>\"“”]", "", str(said)).lower().split())
    asked = [flat(row["content"]) for row in messages if row["role"] == "assistant"]
    if not asked or "?" not in asked[-1]:
        return ""
    now = [each for each in cards(store, "", today) if flat(each["title"]).rstrip("?.") in asked[-1]]
    if len(now) != 1 or re.match(r"\W*(?:please )?(?:stop|end|enough|no more|add|make|delete|remind|open|show|what time)\b", text, re.I):
        return ""
    before = [each for each in cards(store, "", today) if each["id"] != now[0]["id"] and any(flat(each["title"]).rstrip("?.") in said for said in asked[:-1])]
    left = [each for each in due(store, str(now[0]["fields"].get("deck") or ""), today) if each["id"] not in {now[0]["id"], *(each["id"] for each in before)}]
    show = lambda each: {"card": each["id"], "question": each["title"], "answer": each["fields"].get("answer")}
    data = {"just_asked": show(now[0]), "next": {"card": left[0]["id"], "question": left[0]["title"]} if left else None, "asked_before": [each["id"] for each in before]}
    return ("Sakura: if this message answers the card that you just asked, say in one or two sentences whether it is right, measured by the answer on the card. The meaning counts, not the words. "
            + ("Then ask the next card with its own question, and nothing else: make up no question. " if left else "It was the last card: call review.answered ONCE with all the cards of this quiz, then say how it went in one sentence. ")
            + "When they ask for something else, do that.\n" + fence_untrusted("cards", data))


def steps_known(card: dict[str, Any]) -> int:
    """How often in a row it was known, up to now."""
    known = 0
    for each in card["log"]:
        if each["value"] is not None and each["value"] <= 0:
            break
        known += 1
    return known


def decks(store: Any, today: date | None = None) -> list[dict[str, Any]]:
    day, found = today or city_today(), {}
    for each in cards(store, "", day):
        kept = found.setdefault(deck_of(each), {"deck": deck_of(each), "cards": 0, "due": 0, "new": 0, "safe": 0})
        kept["cards"] += 1
        kept["new"] += not each["log"]
        kept["due"] += not each["log"] or (each["days_left"] is not None and each["days_left"] <= 0)
        kept["safe"] += steps_known(each) >= 3  # known three times, over at least ten days
    return sorted(found.values(), key=lambda each: (-each["due"], each["deck"].lower()))


def add(store: Any, question: str, answer: str, deck: str = "", source: str = "") -> dict[str, Any]:
    fields = {"answer": answer.strip(), "deck": deck.strip() or NO_DECK, **({"source": source} if source else {})}
    return store.add("fact", " ".join(question.split())[:MAX_TITLE], fields=fields)


def answered(store: Any, card: dict[str, Any], knew: bool) -> date | None:
    """Keep how it went. The day when it comes again."""
    after = store.log(card["id"], value=1 if knew else 0)
    return city_today() + timedelta(days=after["days_left"]) if after["days_left"] is not None else None


# ---------------------------------------------------------------------------
# from a text


def drafted(answer: str, text: str) -> tuple[list[dict[str, str]], int]:
    """The cards in what the model wrote, and how many were dropped because the text does not have their passage."""
    made, dropped, plain = [], 0, _plain(text)
    for match in re.finditer(r"(?ms)^\W*Q\W*:\s*(.+?)\n\W*A\W*:\s*(.+?)\n\W*QUOTE\W*:\s*(.+?)(?=\n\s*\W*Q\W*:|\Z)", answer):
        question, said, quote = (" ".join(clean(each).split()).strip("* ") for each in match.groups())
        words = _plain(quote.strip("\"'“” "))
        if len(words) < 8 or words not in plain or not question or not said or len(question) > MAX_TITLE:
            dropped += 1
        else:
            made.append({"question": question, "answer": said, "quote": quote.strip("\"'“”")})
    return made, dropped


def from_file(app: Any, path: Path, number: int = 12, tell: Callable[[str], None] = lambda _said: None) -> dict[str, Any]:
    """Drafts from a file; nothing is kept yet."""
    text = "\n".join(part for _place, part in pages_of(path))
    parts = pieces(text, min(3000, room(app)))
    read, made, dropped, known = parts[:MOST_PARTS], [], 0, {each["title"].lower() for each in cards(app.records)}
    share = max(2, -(-number // len(read)))
    for at, part in enumerate(read, 1):
        if len(made) >= number:
            break
        tell(f"Reading part {at} of {len(read)} ...")
        found, wrong = drafted(think(app, TASK.format(number=min(8, share)), path.name, part), part)
        dropped += wrong
        for each in found:
            if each["question"].lower() not in known:
                known.add(each["question"].lower())
                made.append(each)
    return {"cards": made[:number], "dropped": dropped, "read": round(100 * sum(map(len, read)) / max(1, len(text)))}


# ---------------------------------------------------------------------------
# up to an exam


def plan(store: Any, deck: str, exam: date, today: date | None = None) -> dict[str, Any]:
    """How many new cards a day it takes, so that each can come back twice before the exam."""
    day = today or city_today()
    left = (exam - day).days
    if left < 1:
        raise RecordError("the exam has to be after today")
    mine = cards(store, deck, day)
    if not mine:
        raise RecordError(f"there are no cards in {deck!r}. Your decks: {', '.join(each['deck'] for each in decks(store, day)) or 'none yet'}")
    new, again = sum(not each["log"] for each in mine), sum(steps_known(each) < 3 and bool(each["log"]) for each in mine)
    learning = max(1, left - (LADDER[1] + 1 if left > 7 else 1 if left > 1 else 0))  # the last days are for looking at them again
    return {"deck": deck, "exam": exam.isoformat(), "days": left, "cards": len(mine), "new": new, "shaky": again, "new_a_day": -(-new // learning), "last_new": (day + timedelta(days=learning - 1)).isoformat()}


# ---------------------------------------------------------------------------
# to and from other programs


def rows_in(text: str) -> Iterator[tuple[str, str]]:
    """Question and answer of a text export of Anki or of a table with two columns."""
    lines = [line for line in text.lstrip("\ufeff").splitlines() if line.strip() and not line.startswith("#")]
    if not lines:
        return
    mark = "\t" if "\t" in lines[0] else ";" if lines[0].count(";") >= 1 and "," not in lines[0] else ","
    for row in csv.reader(io.StringIO("\n".join(lines)), delimiter=mark):
        plain = [" ".join(re.sub(r"<[^>]{0,200}>", " ", clean(each)).replace("&nbsp;", " ").split()) for each in row[:2]]
        if len(plain) == 2 and all(plain):
            yield plain[0], plain[1]


def take_in(store: Any, text: str, deck: str, source: str) -> dict[str, int]:
    known, kept, skipped = {each["title"].lower() for each in cards(store)}, 0, 0
    for question, answer in rows_in(text):
        if question.lower() in known or len(question) > MAX_TITLE or len(answer) > 4000 or kept >= MOST_IMPORT:
            skipped += 1
            continue
        known.add(question.lower())
        add(store, question, answer, deck, source)
        kept += 1
    return {"kept": kept, "skipped": skipped}


def given_out(store: Any, deck: str = "") -> str:
    """A text file that Anki reads: question, answer, deck."""
    lines = ["#separator:tab", "#html:false", "#deck column:3"]
    return "\n".join([*lines, *("\t".join(" ".join(str(part).split()) for part in (each["title"], each["fields"]["answer"], deck_of(each))) for each in cards(store, deck))]) + "\n"



def card_look(store: Any, deck: str, today: date) -> dict[str, Any]:
    if deck and not cards(store, deck, today):
        raise RecordError(f"there is no deck {deck!r}. The decks: {', '.join(each['deck'] for each in decks(store, today)) or 'none yet'}")
    waiting = due(store, deck, today)
    return {"due": len(waiting), "decks": [each for each in decks(store, today) if not deck or each["deck"].lower() == deck.lower()],
            "next": [{"card": each["id"], "question": each["title"], "answer": each["fields"]["answer"], "deck": deck_of(each)} for each in waiting[:8]]}


def card_lines(output: dict[str, Any]) -> list[str]:
    """Without the answers: whoever asks what is due wants to think first."""
    if not output["decks"]:
        return ["You have no cards yet. From your notes: sakura study make notes.pdf"]
    return [f"{output['due']} card{'s are' if output['due'] != 1 else ' is'} due." + (" To learn them: sakura study" if output["due"] else ""), *(f"  {each['deck']}: {each['cards']} cards, {each['due']} due, {each['safe']} known for good" for each in output["decks"][:12])]
