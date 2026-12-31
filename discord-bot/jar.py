"""The jar of good moments: everybody drops one in, and on a grey day she reads one out. One jar for each server."""

import random
import re
from typing import Any

from brain import Kept

MOST, A_DAY, LONGEST = 80, 3, 200  # moments in a jar, of one person in a day, letters in one
STAYS = 366 * 86400  # seconds
PUT = re.compile(r"\W*(?:please )?(?:(?:(?:put|drop) (?:this|that|it|one) (?:in|into)|(?:this|one|something) (?:is |goes )?(?:for|into|in)|for|into|in) (?:the |our |your )(?:jar(?: of good moments)?)|(?:(?:a|my|our|another|one) )?good moment(?: (?:of|from) (?:today|the day|yesterday))?(?: for the jar)?)\s*:\s*(?P<text>.+)", re.I | re.S)
OPEN = re.compile(r"\W*(?:please )?(?:(?:open|shake|show(?: me| us)?|read(?: me| us)?(?: something| one)?(?: from| out of)?|what is in|what'?s in|(?:give me |we need |i need )?(?:something|one|a good moment) (?:from|out of)) (?:the |our |your )jar(?: of good moments)?|(?:the |our )jar(?: of good moments)?|(?:the |our )?jar of good moments)(?: please)?\W*", re.I)
GREY = re.compile(r"\W*(?:(?:it is|it'?s|today is|today'?s|what|such|this is) )?(?:just )?(?:such )?a (?:very |really |rather )?gr[ea]y day(?: today)?\W*", re.I)
OUT = re.compile(r"\W*(?:please )?(?:take|get|throw) (?:that|this|it|that one|this one|the last one|my last (?:one|moment)) (?:out of|from) (?:the |our |your )jar(?: again)?(?: please)?\W*", re.I)
EMPTY = "🫙 The jar is clean, open and very hopeful. Say \"Sakura, for the jar: …\" with something good that happened, however small."
DROPPED = ("🫙 *Plink.* That one landed softly.", "🫙 In it goes. The jar is warmer now, I am holding it.", "🫙 Kept. I looked at it for longer than I had to.", "🫙 It is in, and the lid is on. Nobody takes that away again.", "🫙 In it goes, right beside the light.", "🫙 Thank you. It is a small one, and those keep the longest.")
READS = ("🫙 I shook it, and this one wanted out:", "🫙 Hold still, I am unfolding it:", "🫙 From the jar, still warm:", "🫙 I closed my eyes and took this one:", "🫙 This one was sitting right at the top, waving:", "🫙 One good moment, unfolded with clean hands:")
ON_GREY = ("🫙 Grey, is it? Then this one is for today:", "🫙 For days like this we have a jar:", "🫙 I cannot do anything about the sky, but I have this:", "🫙 The grey may stay outside. In here it looks like this:", "🫙 One spoonful from the jar, against the weather:")
FULL = "Three good moments in one day! Keep the next one in your pocket until tomorrow. 🌸"
NOT_IN_HERE = "Not into this jar: nothing about looks, origin or faith, and nobody is laughed at in it. Have you got another one?"
SOFT = "That sounds more like something to hold than to put into a jar, {who}. I am here, if you want to tell me. 🌸"


def sound(place: str, one: dict[str, Any]) -> bool:
    return bool(int(place)) and all(isinstance(each["who"], int) and each["at"] >= 0 and each["read"] >= 0 and isinstance(each["name"], str) and each["text"] and isinstance(each["text"], str) for each in one["moments"])


class Jar(Kept):
    good = staticmethod(sound)

    def __init__(self, path: Any):
        super().__init__(path)
        self.last: dict[int, dict[str, Any]] = {}  # what was put in or read last in each server, for "take that out of the jar"

    def moments(self, place: int, now: float) -> list[dict[str, Any]]:
        return [each for each in self.kept.get(str(place), {}).get("moments", ()) if now - each["at"] < STAYS]

    def _keep(self, place: int, moments: list[dict[str, Any]]) -> None:
        new = {each: one for each, one in self.kept.items() if each != str(place)}
        self.write({**new, str(place): {"moments": moments}} if moments else new)

    def tidy(self, now: float) -> None:
        for place, one in list(self.kept.items()):
            if len(left := self.moments(int(place), now)) < len(one["moments"]):
                self._keep(int(place), left)

    def is_full_of(self, place: int, who: int, now: float) -> bool:
        return sum(each["who"] == who and now - each["at"] < 86400 for each in self.moments(place, now)) >= A_DAY

    def drop(self, place: int, who: int, name: str, text: str, now: float) -> int:
        """How many are in it now."""
        self.last[place] = {"who": who, "name": name[:40] or "?", "text": " ".join(text.split())[:LONGEST], "at": now, "read": 0}
        self._keep(place, [*self.moments(place, now), self.last[place]][-MOST:])
        return len(self.moments(place, now))

    def take(self, place: int, now: float) -> dict[str, Any] | None:
        """One to read out: of those that were read the longest ago, or never, any one. An old one before one of today, which everybody still knows."""
        there = self.moments(place, now)
        if not there:
            return None
        aged = [each for each in there if now - each["at"] > 86400] or there
        rested = sorted(aged, key=lambda each: each["read"])[: max(1, (len(aged) + 1) // 2)]
        one = random.choice(rested)
        new = {**one, "read": now}
        self._keep(place, [new if each is one else each for each in there])
        self.last[place] = new
        return new

    def out(self, place: int, who: int, name: str, owner: int) -> bool | None:
        """Takes the last one out again. That may do who put it in, whoever is named in it, and the owner. None when nobody knows which one is meant."""
        one = self.last.get(place)
        there = self.kept.get(str(place), {}).get("moments", [])
        if one is None or one not in there:
            return None
        named = len(name) > 1 and re.search(rf"(?<!\w){re.escape(name)}(?!\w)|<@!?{who}>", one["text"], re.I)
        if who not in (one["who"], owner) and not named:
            return False
        self._keep(place, [each for each in there if each != one])
        self.last.pop(place)
        return True

    def leave(self, who: int) -> None:
        for place, one in list(self.kept.items()):
            if len(left := [each for each in one["moments"] if each["who"] != who]) < len(one["moments"]):
                self._keep(int(place), left)
        self.last = {place: one for place, one in self.last.items() if one["who"] != who}
