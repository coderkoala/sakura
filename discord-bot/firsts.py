"""The firsts of the new year: the first laugh, the first complaint, the first good night. One list for each server. Kept are only the kind, the name and the day, never what was said."""

import re
from datetime import date
from typing import Any

import play
from brain import Kept

MONTHS = (1,)  # she notices them in January. Later "the first laugh of the year" would hardly be true
FIRSTS = {  # by what she knows it, and what she calls it. The first that fits counts
    "night": (r"\W*(?:good ?night|gn|nighty night|sleep well|sweet dreams)\b.{0,40}", "🌙 first good night"),
    "thanks": (r"\W*(?:many |a thousand )?(?:thanks|thank you|thx)\b.{0,60}", "💐 first thank you"),
    "joke": (r"\W*(?:please )?(?:(?:can|could) you )?(?:tell|give|do you know|say|make|got)(?: me| us)?(?: \w+){0,3} jokes?\b.{0,60}", "🃏 first joke asked for"),
    "tree": (r"\W*(?:please )?water (?:the|our|my|your) (?:cherry )?tree(?: please)?\W*", "🌱 first water for the tree"),
    "excuse": (r"\W*my excuse(?: is)?\s*:.+", "🖼️ first excuse"),
    "laugh": (r".*(?:\b(?:lo+l|lmf?ao|rofl|(?:ha){2,}h?|(?:he){2,})\b|[😂🤣]).*", "😂 first laugh"),
    "kind": (r"\W*(?:i (?:really )?(?:love|like|adore) you|you(?: are|'?re) (?:so |very |really |the )?(?:cute|sweet|funny|great|awesome|lovely|amazing|best|nice|kind|wonderful)|good (?:bot|girl))\b.{0,40}", "💗 first kind word for me"),
    "complaint": (r"\W*(?:ugh+|argh+|i hate (?:mondays?|mornings?|winter|this weather|homework|traffic|meetings|the cold|waiting)|(?:it is|it'?s|this is) (?:so |too |way too |really )?(?:cold|hot|early|late|loud|boring|annoying|unfair)|(?:that|this)(?: is|'?s) (?:so )?(?:unfair|annoying)|so annoying|not fair)\b.{0,80}", "😤 first complaint"),
    "hello": (r"\W*(?:hi+|he+y+|hello|good morning|namaste|happy new year|happy \d{4}|hny)\b.{0,40}", "👋 first hello"),
    "question": (r"[^?]{8,300}\?\W*", "❓ first question"),
}
_KNOWN = {each: re.compile(words, re.I | re.S) for each, (words, _) in FIRSTS.items()}
ASKED = re.compile(r"\W*(?:please )?(?:(?:show|read|tell)(?: me| us)? |what (?:are|were) |who (?:has|got|had|took) )?(?:(?:the|our|your|all) )*(?:(?:list|book) of (?:the |our )?)?firsts(?: (?:of|for|in) (?:the |this )?(?:new )?(?:year|\d{4}))?(?: so far)?(?: please)?\W*", re.I)
A_DAY = 2  # so many of them she mentions in a day. The others only stand in the list
NOTED = ("-# 📜 The {what} of {year} is from {who}. \"The firsts\" shows them all", "-# 📜 Write this down, history: the {what} of {year}, by {who}. \"The firsts\" has the others", "-# 📜 And that was the {what} of {year}. {who} may bow. \"The firsts\" shows them all",
         "-# 📜 {who} has just had the {what} of {year}. Nobody can take it away. All of them: \"the firsts\"", "-# 📜 I have been waiting for the {what} of {year}, and here it is, from {who}. All of them: \"the firsts\"")
EMPTY = "📜 No firsts yet: I collect them in January, when somebody calls me. The first laugh, the first complaint, the first good night …"


def sound(place: str, one: dict[str, Any]) -> bool:
    return bool(int(place)) and isinstance(one["year"], int) and all(each in FIRSTS and isinstance(it["who"], int) and isinstance(it["name"], str) and date.fromisoformat(it["day"]) for each, it in one["seen"].items())


class Firsts(Kept):
    def __init__(self, path: Any):
        super().__init__(path, sound)

    def seen(self, place: int, today: date) -> dict[str, dict[str, Any]]:
        one = self.kept.get(str(place), {})
        return one["seen"] if one.get("year") == today.year else {}

    def fits(self, place: int, text: str, talk: bool, today: date) -> str:
        """Which first this would be, if any. `talk`: a question inside a game is not one."""
        if today.month not in MONTHS or len(text) > 400:
            return ""
        kind = next((each for each, words in _KNOWN.items() if words.fullmatch(text) and (talk or each != "question")), "")
        return "" if kind in self.seen(place, today) else kind

    def note(self, place: int, kind: str, who: int, name: str, today: date) -> str:
        """Writes it down. The line about it, or nothing when there were enough today."""
        new = {"who": who, "name": name[:40], "day": today.isoformat()}
        self.write({**self.kept, str(place): {"year": today.year, "seen": {**self.seen(place, today), kind: new}}})
        many = sum(each["day"] == today.isoformat() for each in self.seen(place, today).values())
        return "" if many > A_DAY else play.pick(NOTED).format(what=FIRSTS[kind][1].split(" ", 1)[1], year=today.year, who=name)

    def show(self, place: int, today: date, clean: Any = str) -> str:
        seen = self.seen(place, today)
        if not seen:
            return EMPTY
        lines = [f"{FIRSTS[each][1]}: **{clean(one['name']) or 'somebody'}**, {date.fromisoformat(one['day']).day} January" for each, one in sorted(seen.items(), key=lambda pair: pair[1]["day"])]
        free = [words.split(" ", 1)[1] for each, (_, words) in FIRSTS.items() if each not in seen]
        more = f"\n-# Still to be had: {', '.join(free)}" if free and today.month in MONTHS else ""
        return f"📜 **The firsts of {today.year}**, as far as I heard them\n" + "\n".join(lines) + more

    def leave(self, who: int) -> None:
        """The name goes. That it has happened stays, or the next one would be called the first."""
        new = {place: {**one, "seen": {each: {**it, "who": 0, "name": ""} if it["who"] == who else it for each, it in one["seen"].items()}} for place, one in self.kept.items()}
        if new != self.kept:
            self.write(new)

    def tidy(self, today: date) -> None:
        if len(left := {place: one for place, one in self.kept.items() if one["year"] >= today.year}) < len(self.kept):
            self.write(left)
