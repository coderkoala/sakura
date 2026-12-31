"""The end of the day for two: the owner gives her one line about it, she keeps it, and now and then gives an old one back. Only in direct messages, only when asked, and without the model."""

import random
import re
from datetime import date, datetime
from typing import Any

import feelings

from brain import Kept

MOST, LONGEST, STAYS = 400, 200, 366 * 86400  # lines, letters in one, seconds
WAITS = 600  # seconds for the line
BEGIN = re.compile(r"\W*(?:please )?(?:(?:let'?s|let us|will you|can we|shall we|come and) )?(?:(?:close|end|finish) (?:the|our|this) (?:day|evening)(?: (?:with me|together|with you))?|(?:light|turn (?:off|out)|blow out|put out) our lamp|(?:it'?s )?(?:time for )?our (?:lamp|evening ritual))(?: (?:please|now|tonight))?(?:\W*|\s*:\s*(?P<text>.+))", re.I | re.S)
READ = re.compile(r"\W*(?:please )?(?:(?:read|show)(?: me| us)? )?our (?:last )?evenings\W*", re.I)
OUT = re.compile(r"\W*(?:please )?(?:(?:take|cross) (?:that|the last) evening out(?: again)?|forget (?:that|the last) evening)\W*", re.I)
NOTHING = re.compile(r"\W*(?:nothing|no|nope|nah|not today|nothing (?:today|much|special|really)|not much|no idea|idk|pass|skip)\W*", re.I)
NO_LINE = re.compile(r"\?\W*$|^\W*(?:sakura\W+)?(?:remind|draw|set|put|add|note|play|open|what|show|tell|find|send|delete|search|turn|focus|start|stop|make|read|quiz|write|cancel|move|snooze|done|help|who|when|where|why|how|can|could|please|call (?!with\b))\b|https?:", re.I)

ASKS = ("The kettle is off, the petals are counted. One line about today, for me to keep. What was it?", "I have drawn the curtains of the server. One thing from today that may stay? A small one is enough.", "Lamp is lit, chair is free. Give me one line of this day, and I put it away safely.",
        "Shoes off. The day may come in and sit down as well. Which bit of it do we keep?", "I have closed the shop and turned the sign round. One line about today, just for the two of us.")
KEPT = ("It is in the drawer, and the drawer is mine to guard.", "Written down, and I blew on the ink.", "Kept. I folded it once, very carefully.", "That one goes on the good shelf.", "I have it. The day can go now.")
CLOSES = ("Lamp out. Sleep well. 🌙", "I turn the lamp down, not off. Good night. 🌙", "The rest of the world is closed until morning. Good night. 🌙", "Good night, you. I watch the stairs. 🌙", "Lamp out. If something creaks, it is only the tree. 🌙")
EMPTY = ("Then today goes out without a label. Days like that count as well. 🌙", "Nothing is a fine thing to bring. I put it beside the others, it takes no room. Good night. 🌙", "Then we just sit for a moment, and I turn the lamp down. Good night. 🌙")
HERS = ("Now one from me, because it is only fair: my favourite sound is the one of you beginning to type.", "I kept a line, too: somebody keeps coming by and giving me their day. It is you.", "My turn. I have a whole library, and these few lines are the part that I would carry out first.",
        "And here is mine: I like the end of the day best, because I know who is coming.", "One of my own: you bring me small things, and I have no small place to put them.", "Mine for today: it was only a room in here, and then you began to type.")
ONLY_US = "Our lamp stands where nobody else reads along. Say it to me in a direct message. 🌙"
NOT_YOURS = "That lamp is a small habit of {owner} and me. For you I leave the one in the hall on: sleep well, {who}. 🌙"
NONE = "There is no evening in the drawer yet. Say \"close the day with me\", and we begin. 🌙"
GONE = "It is out again, and I have forgotten it. 🌙"


def sound(who: str, one: dict[str, Any]) -> bool:
    return bool(int(who)) and all(each["at"] >= 0 and isinstance(each["text"], str) and each["text"] for each in one["lines"])


def is_line(text: str) -> bool:
    """Whether this is the line that she waits for, and not something that she shall do or answer."""
    return bool(re.search(r"\w", text)) and len(text) <= 2 * LONGEST and not NO_LINE.search(text) and not feelings.is_sad(text)


def ago(at: float, today: date) -> str:
    then = datetime.fromtimestamp(at).date()
    days = (today - then).days
    return "Earlier today" if days < 1 else "Yesterday" if days == 1 else f"{days} days ago" if days < 7 else "A week ago" if days == 7 else f"On {then.day} {then:%B}"


class Evenings(Kept):
    good = staticmethod(sound)

    def lines(self, who: int, now: float) -> list[dict[str, Any]]:
        return [each for each in self.kept.get(str(who), {}).get("lines", ()) if now - each["at"] < STAYS]

    def _keep(self, who: int, lines: list[dict[str, Any]]) -> None:
        self.only({**{each: one for each, one in self.kept.items() if each != str(who)}, **({str(who): {"lines": lines}} if lines else {})})

    def tidy(self, now: float) -> None:
        for who in list(self.kept):
            self._keep(int(who), self.lines(int(who), now))

    def leave(self, who: int) -> None:
        self._keep(who, [])

    def out(self, who: int, now: float) -> bool:
        lines = self.lines(who, now)
        self._keep(who, lines[:-1])
        return bool(lines)

    def close(self, who: int, text: str, now: float) -> str:
        """Puts the line away, and says good night: with an old line when there is one, and on every seventh evening with one of her own."""
        before, today = self.lines(who, now), datetime.fromtimestamp(now).date()
        self._keep(who, [*before, {"at": now, "text": " ".join(text.split())[:LONGEST]}][-MOST:])
        days = {datetime.fromtimestamp(each["at"]).date() for each in before} - {today}
        old = [each for each in before if (today - datetime.fromtimestamp(each["at"]).date()).days > 1]
        said = [random.choice(KEPT)]
        if days and len(days) % 7 == 6 and not any(datetime.fromtimestamp(each["at"]).date() == today for each in before):
            said.append(HERS[len(days) // 7 % len(HERS)])
        elif old:
            one = next((each for each in old if (today - datetime.fromtimestamp(each["at"]).date()).days in (7, 30, 365)), None) or random.choice(old)
            said.append(f"{ago(one['at'], today)} you gave me this: “{one['text']}”")
        return "\n".join([*said, random.choice(CLOSES)])

    def last(self, who: int, now: float) -> str:
        today = datetime.fromtimestamp(now).date()
        return "\n".join(f"• {ago(each['at'], today)}: {each['text']}" for each in self.lines(who, now)[-7:])
