"""The box under the tree. Its lock has four signs, and nobody gets to know more than two of them: friends have to talk to each other to open it."""

import random
import re
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from brain import Kept

SIGNS = {"🦊": "fox", "🐢": "turtle", "🌙": "moon", "⭐": "star", "🍄": "mushroom", "🔔": "bell", "🫖": "teapot", "🗝️": "key"}
PLACES = ("first", "second", "third", "fourth")
KNOWS = 2  # signs that one person can find out
RESTS = timedelta(days=4)  # after one is open, until the next one comes
YOUNG = 3  # waterings before something would stand under a tree
FINDS = {  # what is inside. Each comes once, until all have been there
    "🔭": "a telescope, very small. Through it, everybody here looks a little closer", "🪁": "a kite with a note: “For the first windy day. Bring the others.”", "🧦": "one sock. The other one is in a box under somebody else's tree",
    "🗺️": "a map of this place. Somebody has drawn a cross where you are sitting", "🎻": "a violin for a hedgehog. It hums when two people laugh at the same time", "🕯️": "a candle that only burns when nobody is alone",
    "🧭": "a compass. It does not point north, it points to whoever tells the best stories", "🥄": "a silver spoon, engraved: “For soup, and for trouble.”", "🪶": "a feather, and a receipt for one pigeon, returned", "🎩": "a hat for the tree. It says that it is flattered",
}


def sound(place: str, one: dict[str, Any]) -> bool:
    return bool(int(place)) and all(each in SIGNS for each in one["signs"]) and len(one["signs"]) in (0, 4) and all(int(who) and set(known) <= set(range(4)) for who, known in one["known"].items()) and all(isinstance(one[each], dict) for each in ("looked", "tried")) \
        and all(each in FINDS for each in one["found"]) and (not one["opened"] or bool(date.fromisoformat(one["opened"])))


class Boxes(Kept):
    """One at a time under each tree. Nothing bad happens to one that is left alone."""

    def __init__(self, path: Path):
        super().__init__(path, sound)

    def at(self, place: int) -> dict[str, Any]:
        return self.kept.get(str(place), {"signs": [], "known": {}, "looked": {}, "tried": {}, "found": [], "opened": ""})

    def leave(self, who: int) -> None:
        me = str(who)
        new = {place: {**one, **{part: {each: it for each, it in one[part].items() if each != me} for part in ("known", "looked", "tried")}} for place, one in self.kept.items()}
        if new != self.kept:
            self.write(new)

    def there(self, place: int) -> bool:
        return bool(self.at(place)["signs"])

    def comes(self, place: int, waterings: int, gardeners: int, today: date) -> bool:
        """Puts one there, when the tree is old enough, two people care for it, and the last box is some days ago."""
        one = self.at(place)
        if one["signs"] or waterings < YOUNG or gardeners < 2 or one["opened"] and today < date.fromisoformat(one["opened"]) + RESTS:
            return False
        self.change(place, signs=random.sample(list(SIGNS), 4), known={}, looked={}, tried={})
        return True

    def look(self, place: int, who: int, today: date) -> tuple[list[int], bool]:
        """Which places of the lock this person knows, and whether one was new. One a day, first those that the fewest know."""
        one, me = self.at(place), str(who)
        mine = one["known"].get(me, [])
        if len(mine) >= KNOWS or one["looked"].get(me) == today.isoformat():
            return mine, False
        many = [sum(number in known for known in one["known"].values()) for number in range(4)]
        free = [number for number in range(4) if number not in mine]
        new = random.choice([number for number in free if many[number] == min(many[each] for each in free)])
        self.change(place, known={**one["known"], me: [*mine, new]}, looked={**one["looked"], me: today.isoformat()})
        return [*mine, new], True

    def told(self, place: int, who: int, today: date) -> str:
        """What one person sees, and nobody else."""
        known, new = self.look(place, who, today)
        signs = self.at(place)["signs"]
        lines = [f"The **{PLACES[number]}** sign is {signs[number]} {SIGNS[signs[number]]}." for number in sorted(known)]
        more = "I will not tell you more than these two. The others know the rest." if len(known) >= KNOWS else "Tomorrow I show you one more." if new else "One a day. Come back tomorrow."
        return "\n".join(["📦 **The box under the tree** has a lock with four different signs.", *lines, more, f"-# Only you see this: tell the others. The signs: {' '.join(SIGNS)}"])

    def attempt(self, place: int, who: int, signs: list[str], today: date) -> int | None:
        """How many are at their place. None when this person has tried today."""
        one, me = self.at(place), str(who)
        if one["tried"].get(me) == today.isoformat():
            return None
        self.change(place, tried={**one["tried"], me: today.isoformat()})
        return sum(each == right for each, right in zip(signs, one["signs"]))

    def open(self, place: int, today: date) -> tuple[str, list[int]]:
        """What was in it, and who helped."""
        one = self.at(place)
        left = [each for each in FINDS if each not in one["found"]] or list(FINDS)
        find = random.choice(left)
        self.change(place, signs=[], known={}, looked={}, tried={}, opened=today.isoformat(), found=[*(one["found"] if len(left) < len(FINDS) else []), find])
        return find, [int(who) for who in one["known"]]


def read(text: str) -> list[str]:
    """The signs of "fox, moon, bell, key", or of the pictures themselves. Empty when they are not four different ones."""
    names = {name: sign for sign, name in SIGNS.items()} | {sign.rstrip("\ufe0f"): sign for sign in SIGNS}
    found = [names[each] for each in re.findall("|".join(names), text.lower())]
    return found if len(found) == 4 == len(set(found)) else []
