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
ALSO = {"cry": "tears?", "sing": "songs?|birdsong", "leaves": "leaf", "planes": "air(?:planes?|craft)", "twinkle": "scintillation"}  # what an article calls it


def _like(word: str) -> str:
    """The word in its other forms: cats, purring."""
    root = re.sub(r"(?<=\w{3})(?:(?<=[sxz])es|(?<=[sc]h)es|(?<!s)s|ing|ed|y)$", "", word)
    ends = r"\w{0,4}" if len(root) > 4 else rf"(?:{root[-1]}?(?:s|es|ing|ings|ed|er|ers|y))?"  # sing, singing, but not single
    return rf"\b(?:{re.escape(root)}{ends}\b{'|' + ALSO[word] if word in ALSO else ''})"


PICTURES = Path.home() / "Pictures" / "Sakura"


class Library:
    """Wikipedia, manuals and what else `sakura reference add` has fetched. Nothing of the owner's own is in there."""

    def __init__(self, reference: Any, from_reference: Callable[[str, Any], list[dict[str, Any]]]):
        self.reference, self.from_reference = reference, from_reference

    def look(self, question: str) -> list[str]:
        """Passages that speak of it, each with where it is from. Empty when nothing does."""
        sure = self.from_reference(question, self.reference)
        found = [f"[{each['set']}: {each['title']}]\n{each['snippet']}" for each in sure]
        if WHY.match(question) and (deep := self.deeper(question)):
            return [deep, *(each for each in found[:1] if each.partition("\n")[0] != deep.partition("\n")[0])]
        if sure:
            return [*found, *self.beginning(sure[0])]
        if not re.search(r"\w{3}", question):
            return []
        return [f"[{each['set']}: {each['title']}]\n{each['text'][:1200]}" for each in self.reference.search(question, "", PASSAGES) if each.get("named")]

    def deeper(self, question: str) -> str:
        """The section that speaks most of what is asked. The search prefers the beginning of an article, and there "why do cats purr" finds the cat, but not the purring, which has its own section further down."""
        asked = [word for word in dict.fromkeys(re.findall(r"[^\W\d_]+", question.lower())) if word not in EMPTY]
        best: tuple[Any, str] = ((), "")
        for each in self.reference.search(question, "", 6) if len(asked) > 1 else ():
            if not each.get("named") or each["id"] < NUMBERED or each["set"] == "travel":  # manuals are not made of articles, and a guide knows where, not why
                continue
            title = str(each["title"]).lower()
            rest = [word for word in asked if not re.search(_like(word), title)]
            try:
                text = self.reference.page(each["id"] - each["id"] % 1000, 200_000)["text"] if rest else ""
            except Exception:  # not every library numbers them like this
                continue
            for part in re.split(r"\n(?=## )", text):
                spoken = [len(re.findall(_like(word), part, re.I)) for word in rest]
                heading = part.partition("\n")[0]
                score = sum(map(bool, spoken)), sum(min(many, 4) for many in spoken) + 3 * sum(bool(re.search(_like(word), heading, re.I)) for word in rest)
                if score[0] and score[1] > 1 and (not best[0] or score > best[0]):
                    first = min(found.start() for word in rest if (found := re.search(_like(word), part, re.I)))
                    begin = max(0, part.rfind("\n", 0, max(0, first - 300)))  # a long section is cut where it gets to the point
                    best = score, f"[{each['set']}: {each['title']}, {heading.strip('# ')}]\n{part[begin:begin + 1500].strip()}"
        return best[1]

    def beginning(self, one: dict[str, Any]) -> list[str]:
        """How the article of a passage begins. The best passage about "how old is the universe" may be one on hadrons, and the first lines of the article say it."""
        first = one["id"] - one["id"] % 1000  # the passages of an article are numbered from here
        if one["id"] == first:
            return []
        try:
            page = self.reference.page(first, 1500)
        except Exception:  # not every library numbers them like this
            return []
        return [f"[{page['set']}: {page['title']}]\n{page['text'][:1500]}"] if page["set"] == one["set"] and str(one["title"]).startswith(str(page["title"])) else []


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
    from sakura.app import SakuraApp
    from sakura.config import load_config
    from sakura.knowledge import from_reference
    from sakura.reference import Reference
    from sakura.proc import CancelToken
    from sakura.runtime import RuntimePaths
    from sakura.web import Lookups, WebAccess

    access = WebAccess(load_config())
    return Assistant(SakuraApp.create, persona), Library(Reference(RuntimePaths.from_env().data_dir / "reference.db"), from_reference), Web(lambda: Lookups(access), CancelToken)
