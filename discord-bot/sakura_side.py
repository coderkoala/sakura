"""The two things the bot takes from Sakura: the assistant, for the owner alone, and the libraries, for everybody who is approved."""

import contextlib
import json
import re
import shlex
import sys
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

import guard

SRC = Path(__file__).resolve().parents[1] / "src"
PASSAGES = 4
WHY = re.compile(r"\W*(?:why|how come|how (?:do|does|did|can)|what makes)\b", re.I)
EMPTY = frozenset("a an the why how come what makes make made do does did can could is are was were be it its of in on to for from and or so when if we i you us me they them their our your my people always sometimes really get gets like work works have has need there that this not".split())
WORKS = re.compile(r"how .* works?|.*\bprinciples?\b.*|fundamentals|.*\bmechanisms?\b.*|(?:theory of )?operation|modell?ing\b.*|blood flow", re.I)  # what a section is called that says how something works


CHANGES = re.compile(r"\bwho(?:'?s| is| are| leads| runs| rules) (?:the |now )?(?:\w+ ){0,3}(?:president|prime minister|king|queen|mayor|minister|chancellor|pope|ceo|boss|coach|champions?|richest \w+)\b|\b(?:latest|newest|current(?:ly)?|right now)\b", re.I)  # what a book of last year may have wrong
MAY_BE_OLD = "-# My books are not from today, and this one changes. Look it up before you bet on it."
SINGLE = re.compile(r"(?<=\d)\s*([*+x])\s*(?=\d)", re.I)  # 12*7
ONE_SIGN = re.compile(r"\d (?:plus|minus|times|multiplied by|divided by|[*+x/-]) \d", re.I)
LEAD = 200  # letters of the first line of a plan; all of it stands below
USUAL = re.compile(r"modify [(]a model asked|requires the user's approval")  # true of every card
_PEOPLE, _MONEY = r"(?P<people>\d{1,2}) (?:people|persons|friends|of us)", r"(?:rs\.? ?|npr ?|[$€£])?(?P<sum>\d[\d,]*(?:\.\d+)?)"
EVENLY = tuple(re.compile(each, re.I | re.S) for each in (rf"\D*\b{_PEOPLE}\b\D*{_MONEY}\b\D*\b(?:each|per (?:person|head)|everybody pay|everyone pay)\b\D*", rf"\D*{_MONEY}\b\D*\b{_PEOPLE}\b\D*\b(?:each|per (?:person|head)|everybody pay|everyone pay)\b\D*"))
NOT_EVENLY = re.compile(r"\b(?:each (?:paid|costs?|ate|had|ordered)|costs? \S+ each|except|without|nothing|discount|tips?|already|only|another|more|percent)\b|%", re.I)


def pronoun_hint(text: str, before: str, known: list[str]) -> str:
    """A line for the model when somebody is named and nobody has said "he" or "she". Sakura finds names in her own way, and the bot knows who is here, also as "mina got a job". Empty without Sakura."""
    try:
        from sakura.said import pronoun_unsaid
    except ImportError:
        return ""
    here = [name for name in dict.fromkeys(known) if re.search(guard.whole(name, True), text, re.I)]
    here += [name for name in re.findall(r"(?<!\w )\b([A-Z][a-z]{2,}) (?:says|sends|greets|waves|thinks|misses)\b", text) if name not in here]  # "Mina says hi"
    about = "\n".join(line for line in before.splitlines() if any(re.search(guard.whole(name, True), line, re.I) for name in here)) if here else before
    said = f"{text}\n{''.join(f'tell {name.capitalize()}. ' for name in here)}"
    return str(pronoun_unsaid(said, about))


def evenly(question: str) -> tuple[int, str] | None:
    """How many people share how much: "we are 7 people and it cost 2450, how much each?" """
    found = None if NOT_EVENLY.search(question) else next((said for each in EVENLY if (said := each.fullmatch(question))), None)
    return (int(found["people"]), found["sum"].replace(",", "")) if found and int(found["people"]) > 1 else None


PICTURES = Path.home() / "Pictures" / "Sakura"


class Library:
    """Wikipedia, manuals and what else `sakura reference add` has fetched. Nothing of the owner's own is in there."""

    def __init__(self, reference: Any, from_reference: Callable[[str, Any], list[dict[str, Any]]], counting: Any = None):
        self.reference, self.from_reference, self.counting = reference, from_reference, counting

    def look(self, question: str) -> list[str]:
        """Passages that speak of it, each with where it is from. Empty when nothing does."""
        from sakura.deeper import another, like

        why = WHY.match(question)
        found = self.from_reference(question, self.reference)
        if not found and re.search(r"\w{3}", question):
            from sakura.reference import around

            found = [{**each, "snippet": around(each["text"], question, 1200)[:1200]} for each in self.reference.search(question, "", PASSAGES) if each.get("named")]
        found = [each for each in found if not another(each["title"].partition(", ")[0], question)]
        if found and found[0]["set"] == "repair" and len(found[0]["snippet"]) < 200:  # only the names of guides that come near, and a friend cannot open them
            near = self.reference.page(found[0]["id"], 3000)["text"][:3000]
            found = [{**found[0], "snippet": f"This guide only comes near what was asked. Say so, and tell what may help.\n{near}"}]
        said = [f"[{each['set']}: {each['title']}]\n{each['snippet']}" for each in found if not (why and each["set"] == "travel")]  # a guide knows where, not why
        if not why:
            return self.closer(question, said, found)
        asked = [word for word in dict.fromkeys(re.findall(r"[^\W\d_]+", question.lower())) if word not in EMPTY]
        if best := self.section(question, asked):
            said = [best, *(each for each in said[:1] if each.partition("\n")[0] != best.partition("\n")[0])]
        everything = "\n".join(said)
        return said if sum(not re.search(like(word), everything, re.I) for word in asked) <= len(asked) // 3 else []  # cats, but no word of boxes: no need to ask the model

    def closer(self, question: str, said: list[str], found: list[dict[str, Any]]) -> list[str]:
        """The passages, and before them the sentences of the same articles that look like the answer: a date, a number, a name."""
        from sakura.deeper import closer

        return [*(f"[{each['set']}: {each['title']}]\n{each['snippet']}" for each in closer(self.reference, question, found, "\n".join(said))), *said][:PASSAGES]

    def counted(self, question: str) -> str:
        """What only has to be counted: "half of 750", who owes whom, a sunset in a town that is named. No model, and nothing of the owner's."""
        if self.counting is None or len(question) > 160:
            return ""
        question = re.sub(r"^\W*whats\b", "what's", question, flags=re.I)
        if shared := evenly(question):
            question = f"split {shared[1]} between {shared[0]} people"
        today, single = datetime.now().date(), SINGLE.sub(r" \1 ", question.replace("×", "x"))
        try:
            said = self.counting.settled(question) or self.counting.reckoned(question, today) or self.counting.measured(question) or (self.counting.reckoned(f"{single.strip(' ?=.!')} plus 0", today) if ONE_SIGN.search(single) else "")
            sunset = "" if said else self.counting.sunset(question, today) or ""
        except Exception:  # then the books have a look
            return ""
        town = re.search(r" in ([A-Z]\w+)", sunset)
        return said or ("The sun has no single bedtime. In which town? For example: when is sunset in Pokhara?" if town and town[1].lower() not in question.lower() else sunset) or ""

    def guide(self, question: str) -> list[str]:
        """The repair guide whose title says all of it, with the beginning of its steps. The wrong guide would be worse than none."""
        meant = next((each for each in self.reference.search(question, "repair", 3) if each.get("full")), None)
        return [f"[repair: {meant['title']}]\n{meant['text'][:3400]}"] if meant else []

    def section(self, question: str, asked: list[str]) -> str:
        """The part of an article that speaks most of what is asked: of "why is the sky blue", what the article on blue says about the sky."""
        from sakura.deeper import NUMBERED, like

        best: tuple[int, str] = (1, "")
        for each in self.reference.search(question, "", 6):
            rest = [word for word in asked if not re.search(like(word), each["title"], re.I)]
            if not each.get("named") or each["id"] < NUMBERED or each["set"] == "travel":
                continue
            parts = re.split(r"\n(?=## )", self.reference.page(each["id"] - each["id"] % 1000, 200_000)["text"].strip())
            if not rest:  # "how do magnets work": the beginning, and the section on that
                works = next((part for part in parts[1:] if WORKS.fullmatch(part.partition("\n")[0].strip("# "))), "")
                return f"[{each['set']}: {each['title']}]\n{parts[0][:900]}\n{works[:1100]}".strip()
            for part in parts:
                heading, places = part.partition("\n")[0].strip("# "), [[found.start() for found in re.finditer(like(word), part, re.I)] for word in rest]
                score = 100 * sum(map(bool, places)) + sum(min(len(each), 4) for each in places) + 3 * sum(bool(re.search(like(word), heading, re.I)) for word in rest) if any(places) else 0
                if score > max(best[0], 101):  # said more than once
                    begin = max(0, part.rfind("\n", 0, max(0, min(each[0] for each in places if each) - 300)))  # a long one is cut where it gets to the point
                    best = score, f"[{each['set']}: {each['title']}, {heading}]\n{part[begin:begin + 1500].strip()}"
        return best[1]


class Web:
    """Read only: words go to the owner's own search service, and the best pages are read. A friend never names an address."""

    def __init__(self, make: Callable[[], Any], cancel: Callable[[], Any]):
        self.make, self.cancel = make, cancel

    def look(self, question: str) -> list[str]:
        found = self.make().search(" ".join(question.split())[:200], "", self.cancel())
        return [f"[{each.get('title') or each.get('url')}: {each.get('url')}]\n{str(each.get('text') or each.get('snippet') or '')[:1500]}" for each in found["pages"][:PASSAGES]]


@dataclass
class Said:
    text: str
    pictures: list[Path] = field(default_factory=list)
    did: str = ""  # the tool that did the one thing the owner said yes to, when its own words are the answer and no model has spoken
    plain: bool = False  # only talk: the model has spoken, and no tool was called, nothing looked up and nobody asked


def _sentence(text: str) -> str:
    text = " ".join(clean_text(text).split()).rstrip(".")
    return text[:1].upper() + text[1:]


def clean_text(text: str) -> str:
    from sakura.terminal import clean

    return clean(text)


def _plain(text: str) -> bool:
    """Whether a text can stand without quotes and be taken for nothing else."""
    return bool(text) and text == text.strip() and len(text.splitlines()) == 1 and not re.fullmatch(r"true|false|null|-?[\d.]+", text)


def _exactly(args: dict[str, Any], indent: str = "") -> list[str]:
    """Every argument, one to a line. What could be taken for something else, such as a second line, is indented or in quotes."""
    out = []
    for name, value in args.items():
        if isinstance(value, str) and len(value.splitlines()) > 1:
            out += [f"{indent}{name}:", *(f"{indent}  | {line}" for line in value.splitlines())]
        elif isinstance(value, str) and _plain(value):
            out.append(f"{indent}{name}: {value}")
        elif isinstance(value, list) and len(value) > 1 and all(isinstance(each, str) for each in value) and len(json.dumps(value, ensure_ascii=False)) > 80:
            out += [f"{indent}{name} ({len(value)}):", *(f"{indent}  {number}. {each if _plain(each) else json.dumps(each, ensure_ascii=False)}" for number, each in enumerate(value, 1))]
        else:
            out.append(f"{indent}{name}: {json.dumps(value, ensure_ascii=False, default=str)}")
    return [clean_text(line) for line in out]


def _parts(step: str) -> dict[str, Any]:
    """The arguments of one step of a plan, as they stand in it."""
    words = shlex.split(step)[1:]
    if not all("=" in word for word in words):
        raise ValueError(step)
    return dict(word.split("=", 1) for word in words)


def _once(does: str, args: dict[str, Any]) -> str:
    """What will happen, without a long text at its end that stands below in full: on a phone a note was there three times."""
    head, colon, tail = does.partition(": ")
    long = len(tail) >= 40 and any(isinstance(each, str) and " ".join(clean_text(each).split()).startswith(tail) for each in args.values())
    return head if colon and long else does


def short(payload: dict[str, Any]) -> str:
    """The card for a small screen. The first line says what will happen, and then comes every argument; numbers and checksums stay on the computer."""
    preview, args = payload.get("preview") or {}, payload.get("args") or {}
    tool, steps = str(payload.get("capability_id") or preview.get("capability") or "?"), preview.get("steps") or []
    whole = _sentence(str(preview.get("effect") or ""))
    lead, body = _once(whole, args) or f"Use {tool}", _exactly(args)
    if steps and len(steps) == len(args.get("steps") or []) and all(isinstance(each, dict) for each in steps):
        does, body = [_sentence(str(each.get("effect") or "")) or str(text).partition(" ")[0] for each, text in zip(steps, args["steps"])], []
        exact = []
        for at, text in enumerate(args["steps"]):
            try:
                given = _parts(str(text))
                does[at] = _once(does[at], given)
                exact.append(_exactly(given, "   " if len(does) > 1 else ""))
            except ValueError:
                exact.append([f"   {clean_text(str(text))}"])
        lead = f"{len(does)} steps: {'; '.join(does)}" if len(does) > 1 else does[0]
        lead = lead if len(lead) <= LEAD else f"{lead[:LEAD].rstrip()} ..."
        for number, (what, lines) in enumerate(zip(does, exact), 1):
            body += [f"{number}. {what}", *lines] if len(does) > 1 or len(does[0]) > LEAD else lines  # a single step stands above already
        if len(does) > 1:
            body.append("It stops at the first step that fails.")
    elif words := [each for each in args.values() if isinstance(each, str) and each.strip()]:
        if lead == (whole or lead) and not any(each.replace("_", " ").lower() in lead.lower() for each in words):  # "run a shell command", but which?
            lead = _sentence(f"{re.sub(r' [(]exact approval[^)]*[)]', '', lead)}: {words[0]}")
    reasons = [clean_text(str(each)) for each in payload.get("reasons") or [] if not USUAL.match(str(each))]
    return "\n".join([lead + ("" if lead.endswith("...") else "."), *(["Why I ask: " + "; ".join(reasons)] if reasons else []), "", *body]).strip()


LEFT = "All right, I leave it."
LONG_LIST, SHOWN, REST_WAITS = 25, 20, 900  # lines that are shown whole; lines of a longer one; seconds that the end of it is kept
REST = re.compile(r"\W*(?:please )?(?:(?:show|send|give|tell)(?: me)? )?(?:(?:and )?(?:all )?the (?:rest|others|other ones)|more|the whole list|all of them)(?: of (?:it|them|the list))?(?:,? please)?\W*", re.I)
_REF = re.compile(r"  \[[a-z_ -]+ #\d+\]$", re.M)  # the number of an entry, which is of use at the computer only
_PATH = re.compile(r"(?<=: )(/[^`\n]+?)(?=[.]?(?: \d+ could not be read[.])?$)", re.M)


def for_a_phone(text: str, dry: bool) -> str:
    """What a tool says, for a small screen: no inner numbers, and a path that can be copied. `dry`: no model has spoken, so a star or a line in a title is no sign of Discord's."""
    if "```" in text:
        return text
    if dry:
        text = re.sub(r"(?m)^( *- )(.*)$", lambda each: each[1] + re.sub(r"(?=[\\*_~|`])", lambda _: chr(92), each[2]) if "/" not in each[2] else each[0], text)
    home = str(Path.home())
    return _PATH.sub(lambda each: "`" + ("~" + each[1][len(home):] if each[1].startswith(home + "/") else each[1]) + "`", _REF.sub("", text))


def cut(text: str) -> tuple[str, str]:
    """The beginning of a list that is too long for a phone, and the rest of it."""
    lines = text.split("\n")
    listed = [number for number, line in enumerate(lines) if line.startswith("- ")]
    if "```" in text or len(listed) <= LONG_LIST:
        return text, ""
    end = listed[SHOWN]
    left = len(listed) - SHOWN
    return "\n".join([*lines[:end], f"-# {left} more lines are waiting. Say \"the rest\", and they come."]), "\n".join(lines[end:])


class Assistant:
    """Sakura as in `sakura talk`, but typed. All of it runs in one thread, which its database wants."""

    def __init__(self, make_app: Callable[[], Any], persona: dict[str, str]):
        self.make_app, self.persona = make_app, persona
        self.thread = ThreadPoolExecutor(max_workers=1, thread_name_prefix="sakura")
        self.app: Any = None
        self.web = True
        self.sessions: dict[int, Any] = {}
        self.rests: dict[int, tuple[float, str]] = {}  # the end of a long list, by conversation, in memory only

    def ask(self, conversation: int, text: str, aloud: bool, approve: Callable[[str], bool], refuse: Callable[[str], None]) -> Said:
        """Call it in `self.thread`. `approve` gets the exact words of what would be done, and waits for the owner."""
        at, rest = self.rests.pop(conversation, (0.0, ""))
        if time.time() - at < REST_WAITS and REST.fullmatch(text):
            return Said(rest)
        app, began, drawing, did, asked = self.ready(), time.time(), [False], [], []
        if app.web.enabled != self.web:
            app.set_web("on" if self.web else "off")  # in this process only

        def decide(payload: dict[str, Any]) -> bool:
            asked.append(payload)
            said_yes = self.decide(payload, approve, refuse)
            did.extend([str(payload.get("capability_id") or "")] if said_yes else [])
            drawing[0] |= said_yes and "pictures.make" in str(payload)  # alone, or as a step of a plan
            return said_yes

        session = self.session(conversation)
        session.approval_callback, session.aloud = decide, aloud
        result = session.ask(text)
        if result.error == "approval declined by user":
            return Said(LEFT)
        new = [each for each in PICTURES.glob("*.png") if not each.is_symlink() and each.stat().st_mtime >= began] if drawing[0] else []
        dry = len(did) == 1 and result.status == "succeeded" and result.answer and not (result.model or result.provider_id)
        plain = result.status == "succeeded" and bool(result.model and result.answer) and not (asked or result.steps or result.approval or result.sources or result.local_sources or result.web_handoff or result.unchecked or result.truncated)
        words = (result.answer or result.error or "").strip()
        if not aloud and not plain:
            words, rest = cut(for_a_phone(words, not (result.model or result.provider_id)))
            if rest:
                self.rests[conversation] = time.time(), rest
        return Said(words, sorted(new)[:4], did[0] if dry else "", plain)

    def session(self, conversation: int) -> Any:
        from sakura.hotkey import HotkeySession

        return self.sessions.setdefault(conversation, HotkeySession(self.ready()))

    def decide(self, payload: dict[str, Any], approve: Callable[[str], bool], refuse: Callable[[str], None]) -> bool:
        """The same rule as for a spoken yes: it can be undone. A search only reads, and its words are on the card."""
        from sakura.talk import by_voice
        from sakura.web import LOOKUP_IDS

        card = short(payload)
        if by_voice(self.ready(), payload)[0] or payload.get("capability_id") in LOOKUP_IDS:
            return approve(card)
        refuse(card)
        return False

    def cards(self, deck: str, everything: bool, most: int) -> dict[str, Any] | None:
        """The cards to ask now, and when the next one comes. Nothing when the owner has no cards of that name."""
        from sakura.contacts import city_today
        from sakura.exams import exams
        from sakura.study import cards, decks, due

        store, today = self.ready().records, city_today()
        wanted, names = set(re.findall(r"\w+", deck.lower())), [each["deck"] for each in decks(store, today)]
        named = [each for each in names if each.lower() == deck.lower()] or [each for each in names if wanted and wanted <= set(re.findall(r"\w+", each.lower()))]
        if not names or deck and len(named) != 1:
            return None
        one = named[0] if deck else ""
        mine = cards(store, one, today)
        now = due(store, one, today)
        waiting = now + [each for each in mine if each not in now and not any(log["on_date"] == today.isoformat() for log in each["log"])] if everything else now
        days = min((each["days_left"] for each in mine if each["days_left"] and each["days_left"] > 0), default=0)
        ahead = next((each for each in exams(store, today) if one and set(re.findall(r"\w+", one.lower())) <= set(re.findall(r"\w+", each["exam"].lower()))), None)
        return {"deck": one, "cards": [{"card": each["id"], "question": each["title"], "answer": str(each["fields"].get("answer") or ""), "due": each in now} for each in waiting[:most]], "left": max(0, len(waiting) - most),
                "next": f"The next card comes {'tomorrow' if days == 1 else f'in {days} days'}." if days else "", "exam": f"🗓️ {ahead['exam']}: {'today. You know what you know. Good luck!' if ahead['days'] == 0 else 'tomorrow' if ahead['days'] == 1 else 'in ' + str(ahead['days']) + ' days'}" if ahead else ""}

    def keep_quiz(self, conversation: int, knew: list[str], missed: list[str], approve: Callable[[str], bool], refuse: Callable[[str], None]) -> Said:
        from sakura.proc import CancelToken

        session, done = self.session(conversation), "Written down: each card comes back on its day. 🌸"
        session.approval_callback = lambda payload: self.decide(payload, approve, refuse)
        result = session.take_up("review.answered", {name: numbers for name, numbers in (("knew", knew), ("missed", missed)) if numbers}, CancelToken(), done)
        return Said(LEFT if result.error == "approval declined by user" else (result.answer or result.error or "It was not written down.").strip())

    def aware(self, conversation: int, note: str) -> None:
        """Something that goes on beside the talk, for her alone."""
        def tell() -> None:
            session = self.session(conversation)
            session.history.append(session.conversation_id, "assistant", note)

        self.thread.submit(tell)

    def do(self, capability: str, args: dict[str, Any]) -> dict[str, Any]:
        """One thing that the owner ordered by a command of its own, so that no model decides anything about it."""
        done = self.ready().executor.execute(capability, args, interactive_approver=lambda _payload: True)
        if done.status != "succeeded":
            raise RuntimeError(done.error or done.status)
        return done.output or {}

    def draw(self, words: str, shape: str) -> Path:
        return Path(self.do("pictures.make", {"words": words, "shape": shape})["file"])

    def names_a_figure(self, words: str) -> bool:
        """Whether the picture program would put the looks of one of the owner's own figures into these words. Those are not for a text that friends wrote."""
        return any(re.search(guard.whole(each["title"]), words, re.I) for each in self.ready().records.list("figure") if each["title"].strip())

    def without_the_known(self, words: str, portraits: bool) -> str:
        """The words with "a figure" for whoever the owner has shown her how to draw: made-up figures, and with `portraits` also who was trained. Whoever is still named then is somebody else."""
        from sakura.portrait import everything

        trained = [each["name"] for each in everything()] if portraits else []
        names = [each for each in (*(one["title"] for one in self.ready().records.list("figure")), *trained) if each.strip()]
        for name in sorted(names, key=len, reverse=True):
            words = re.sub(guard.whole(name), "a figure", words, flags=re.I)
        return re.sub(r"\b(?:me|myself)\b", "a figure", words, flags=re.I) if trained else words

    def note(self, text: str) -> None:
        self.ready().captures.add(text, source="discord")

    def ready(self) -> Any:
        if self.app is None:
            self.app = self.make_app()
            self.app.planner._persona_prompt = lambda *_args, **_more: self.persona  # for this bot alone; the owner's setting stays
        return self.app

    def reminders(self) -> list[tuple[str, float, str]]:
        """Those that are set: number, moment, words."""
        found = []
        for job in self.ready().jobs.list("scheduled", limit=500):
            if job["kind"] == "reminder" and job["due_at"]:
                found.append((job["id"], datetime.fromisoformat(job["due_at"]).timestamp(), str((job["payload"] or {}).get("message") or "Reminder")))
        return found

    def today(self) -> str:
        from sakura.instant import answer_now

        found = answer_now(self.ready(), "what do I have today")
        return found.answer if found else ""

    def heard(self, sound: Path) -> str:
        """What somebody says in a sound file, written down on this computer."""
        from sakura.speech import transcribe_audio

        return str(transcribe_audio(self.ready().config, sound)["text"]).strip()

    def forget(self, conversation: int | None = None) -> None:
        for kept in (self.sessions, self.rests):
            kept.clear() if conversation is None else kept.pop(conversation, None)

    def close(self) -> None:
        self.thread.shutdown(wait=False, cancel_futures=True)


def once_a_minute(look: Callable[..., list[dict[str, Any]]]) -> Callable[..., list[dict[str, Any]]]:
    """The same search again within a minute gets what the first one found. Not for longer: the owner may add a library."""
    found: dict[Any, tuple[float, list[dict[str, Any]]]] = {}

    def search(*asked: Any, **more: Any) -> list[dict[str, Any]]:
        now, key = time.monotonic(), (asked, tuple(sorted(more.items())))
        for old in [each for each, (at, _what) in list(found.items()) if now - at > 60]:
            found.pop(old, None)
        if key not in found:
            found[key] = now, look(*asked, **more)
        return [dict(each) for each in found[key][1]]

    return search


def warm() -> None:
    """What the first question would have waited for, a third of a second in which nobody else is heard either."""
    with contextlib.suppress(ImportError):
        import sakura.deeper
        import sakura.said  # noqa: F401


def connect(persona: dict[str, str], src: Path = SRC) -> tuple[Assistant, Library, Web]:
    """Raises ImportError when Sakura is not beside the bot."""
    if str(src) not in sys.path:
        sys.path.insert(0, str(src))
    from sakura import asked
    from sakura.app import SakuraApp
    from sakura.config import load_config
    from sakura.knowledge import from_reference
    from sakura.reference import Reference
    from sakura.proc import CancelToken
    from sakura.runtime import RuntimePaths
    from sakura.web import Lookups, WebAccess

    access, reference = WebAccess(load_config()), Reference(RuntimePaths.from_env().data_dir / "reference.db")
    reference.search = once_a_minute(reference.search)  # one "why" looks three times for the same
    return Assistant(SakuraApp.create, persona), Library(reference, from_reference, asked), Web(lambda: Lookups(access), CancelToken)
