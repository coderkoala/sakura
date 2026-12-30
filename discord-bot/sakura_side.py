"""The two things the bot takes from Sakura: the assistant, for the owner alone, and the libraries, for everybody who is approved."""

import re
import sys
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

SRC = Path(__file__).resolve().parents[1] / "src"
PASSAGES = 4
NUMBERED = 1_000_000_000  # from here on a number is that of an article: its passages have the last three digits
WHY = re.compile(r"\W*(?:why|how come|how (?:do|does|did|can)|what makes)\b", re.I)
EMPTY = frozenset("a an the why how come what makes make made do does did can could is are was were be it its of in on to for from and or so when if we i you us me they them their our your my people always sometimes really get gets like work works have has need there that this not".split())
WORKS = re.compile(r"how .* works?|.*\bprinciples?\b.*|fundamentals|.*\bmechanisms?\b.*|(?:theory of )?operation|modell?ing\b.*|blood flow", re.I)  # what a section is called that says how something works
ALSO = {"cry": "tears?", "sing": "songs?", "leaves": "leaf", "planes": "air(?:planes?|craft)"}  # what an article calls it


def _like(word: str) -> str:
    """The word in its other forms: cats, purring."""
    root = re.sub(r"(?<=\w{3})(?:(?<=[sxz])es|(?<=[sc]h)es|(?<!s)s|ing|ed|y)$", "", word)
    ends = r"\w{0,4}" if len(root) > 4 else rf"(?:{root[-1]}?(?:s|es|ing|ings|ed|er|ers|y))?"  # sing, singing, but not single
    return rf"\b(?:{re.escape(root)}{ends}\b{'|' + ALSO[word] if word in ALSO else ''})"


SINGLE = re.compile(r"(?<=\d)\s*([*+x])\s*(?=\d)", re.I)  # 12*7
ONE_SIGN = re.compile(r"\d (?:plus|minus|times|multiplied by|divided by|[*+x/-]) \d", re.I)
PICTURES = Path.home() / "Pictures" / "Sakura"


class Library:
    """Wikipedia, manuals and what else `sakura reference add` has fetched. Nothing of the owner's own is in there."""

    def __init__(self, reference: Any, from_reference: Callable[[str, Any], list[dict[str, Any]]], counting: Any = None):
        self.reference, self.from_reference, self.counting = reference, from_reference, counting

    def look(self, question: str) -> list[str]:
        """Passages that speak of it, each with where it is from. Empty when nothing does."""
        why = WHY.match(question)
        found = self.from_reference(question, self.reference)
        if not found and re.search(r"\w{3}", question):
            found = [{**each, "snippet": each["text"][:1200]} for each in self.reference.search(question, "", PASSAGES) if each.get("named")]
        if found and found[0]["set"] == "repair" and len(found[0]["snippet"]) < 200:  # only the names of guides that come near, and a friend cannot open them
            near = self.reference.page(found[0]["id"], 3000)["text"][:3000]
            found = [{**found[0], "snippet": f"This guide only comes near what was asked. Say so, and tell what may help.\n{near}"}]
        said = [f"[{each['set']}: {each['title']}]\n{each['snippet']}" for each in found if not (why and each["set"] == "travel")]  # a guide knows where, not why
        if not why:
            return said
        asked = [word for word in dict.fromkeys(re.findall(r"[^\W\d_]+", question.lower())) if word not in EMPTY]
        if best := self.section(question, asked):
            said = [best, *(each for each in said[:1] if each.partition("\n")[0] != best.partition("\n")[0])]
        everything = "\n".join(said)
        return said if sum(not re.search(_like(word), everything, re.I) for word in asked) <= len(asked) // 3 else []  # cats, but no word of boxes: no need to ask the model

    def counted(self, question: str) -> str:
        """What only has to be counted: "half of 750", who owes whom, a sunset in a town that is named. No model, and nothing of the owner's."""
        if self.counting is None or len(question) > 160:
            return ""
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
        best: tuple[int, str] = (1, "")
        for each in self.reference.search(question, "", 6):
            rest = [word for word in asked if not re.search(_like(word), each["title"], re.I)]
            if not each.get("named") or each["id"] < NUMBERED or each["set"] == "travel":
                continue
            parts = re.split(r"\n(?=## )", self.reference.page(each["id"] - each["id"] % 1000, 200_000)["text"].strip())
            if not rest:  # "how do magnets work": the beginning, and the section on that
                works = next((part for part in parts[1:] if WORKS.fullmatch(part.partition("\n")[0].strip("# "))), "")
                return f"[{each['set']}: {each['title']}]\n{parts[0][:900]}\n{works[:1100]}".strip()
            for part in parts:
                heading, places = part.partition("\n")[0].strip("# "), [[found.start() for found in re.finditer(_like(word), part, re.I)] for word in rest]
                score = 100 * sum(map(bool, places)) + sum(min(len(each), 4) for each in places) + 3 * sum(bool(re.search(_like(word), heading, re.I)) for word in rest) if any(places) else 0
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


def short(card: str) -> str:
    """The card for a small screen: what will happen, why she asks, and every argument. Numbers and checksums stay on the computer."""
    lead, _mark, rest = card.partition("\n\nPreview:")[0].partition("In full:\n")
    facts, _mark, arguments = rest.partition("\nArguments:\n")
    if not arguments:
        return card
    return "\n".join([lead.strip(), *(line for line in facts.splitlines() if line.startswith("Reasons: ")), "", "Exactly:", arguments]).strip()


class Assistant:
    """Sakura as in `sakura talk`, but typed. All of it runs in one thread, which its database wants."""

    def __init__(self, make_app: Callable[[], Any], persona: dict[str, str]):
        self.make_app, self.persona = make_app, persona
        self.thread = ThreadPoolExecutor(max_workers=1, thread_name_prefix="sakura")
        self.app: Any = None
        self.web = True
        self.sessions: dict[int, Any] = {}

    def ask(self, conversation: int, text: str, aloud: bool, approve: Callable[[str], bool], refuse: Callable[[str], None]) -> Said:
        """Call it in `self.thread`. `approve` gets the exact words of what would be done, and waits for the owner."""
        from sakura.hotkey import HotkeySession, approval_text
        from sakura.talk import by_voice
        from sakura.web import LOOKUP_IDS

        app, began, drawing = self.ready(), time.time(), [False]
        if app.web.enabled != self.web:
            app.set_web("on" if self.web else "off")  # in this process only

        def decide(payload: dict[str, Any]) -> bool:
            card = short(approval_text(payload))
            # The same rule as for a spoken yes: it can be undone. A search only reads, and its words are on the card.
            if by_voice(app, payload)[0] or payload.get("capability_id") in LOOKUP_IDS:
                said_yes = approve(card)
                drawing[0] |= said_yes and "pictures.make" in str(payload)  # alone, or as a step of a plan
                return said_yes
            refuse(card)
            return False

        session = self.sessions.setdefault(conversation, HotkeySession(app))
        session.approval_callback, session.aloud = decide, aloud
        result = session.ask(text)
        if result.error == "approval declined by user":
            return Said("All right, I leave it.")
        new = [each for each in PICTURES.glob("*.png") if not each.is_symlink() and each.stat().st_mtime >= began] if drawing[0] else []
        return Said((result.answer or result.error or "").strip(), sorted(new)[:4])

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
        return any(re.search(rf"\b{re.escape(each['title'].strip())}\b", words, re.I) for each in self.ready().records.list("figure") if each["title"].strip())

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
        self.sessions.clear() if conversation is None else self.sessions.pop(conversation, None)

    def close(self) -> None:
        self.thread.shutdown(wait=False, cancel_futures=True)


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

    access = WebAccess(load_config())
    return Assistant(SakuraApp.create, persona), Library(Reference(RuntimePaths.from_env().data_dir / "reference.db"), from_reference, asked), Web(lambda: Lookups(access), CancelToken)
