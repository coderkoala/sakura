"""An island that a server discovers together: one field a day for each of them. Whoever sets foot on it gives it its name, and she says what is odd about it. Nobody wins, and with two people it takes some weeks."""

import random
import re
from datetime import date
from typing import Any

from brain import Kept

WIDE, HIGH, LONGEST = 6, 6, 32  # fields, and letters of a name
START = "2,3"
ASKED = re.compile(r"\W*(?:please )?(?:(?:show(?: me| us)?|open|explore|visit|discover|let'?s (?:explore|discover|see|visit)|where is|how is|can (?:i|we) (?:see|explore)) )?(?:(?:the |our )?map of (?:the|our) island|(?:the|our) island(?: map)?)(?: doing)?(?: please| today| again)*\W*", re.I)
FORGET = re.compile(r"\W*(?:please )?(?:forget|delete|remove|take away) the name (?P<name>.+?)(?: (?:on|from) (?:the|our) (?:island|map))?(?: please)?\W*", re.I)
FOUND = {  # what stands on a field: its sign, what it is, and what is odd about it. Each comes once on an island
    "🌲": ("a forest", "The trees lean a little towards whoever tells the truth."), "⛰️": ("a mountain", "It is higher on Mondays."), "🏖️": ("a beach", "The footprints here were here before you."), "🌋": ("a small volcano", "It only smokes after dinner."),
    "🪨": ("a ring of stones", "They stop talking when you come."), "🌵": ("a very small desert", "It has exactly one cactus, and it is proud."), "🏚️": ("an empty house", "The kettle is still warm."), "🌾": ("a field of tall grass", "Something in it hums, slightly out of tune."),
    "🕳️": ("a hole", "If you call into it, it answers a different question."), "🐚": ("a bay full of shells", "In every one you hear another sea."), "🍄": ("a mushroom circle", "Somebody has swept it this morning."), "🌉": ("a bridge", "There is no river. The bridge says it is early."),
    "🐐": ("a meadow with a goat", "The goat has seen better maps."), "🗿": ("a stone face", "It looks away when it is looked at."), "🌻": ("a field of sunflowers", "They turn to whoever laughs last."), "🚪": ("a door without a wall", "It is polite to knock."),
    "🧭": ("a crossroads", "All the signs point to lunch."), "⛲": ("a fountain", "Coins fly out of it."), "🛶": ("a landing place with a boat", "The boat has a name, but it is shy about it."), "🦉": ("a wood full of owls", "They ask who. They mean it."),
    "🍯": ("a hillside of beehives", "The bees work four days a week, and the honey is better for it."), "🌫️": ("a misty valley", "The mist takes its shoes off at the entrance."), "🎪": ("an old circus tent", "The show began before you came, and it was about you coming."), "🪵": ("a clearing with one tree stump", "It is the best seat on the island, and it knows."),
    "📚": ("a library under a roof of leaves", "Every book ends one page too early."), "🐌": ("a road for snails", "There is a speed limit."), "🫖": ("a hot spring that smells of tea", "Milk is found further south."), "🌈": ("the foot of a rainbow", "No gold. An apology, signed."),
    "⚓": ("a harbour", "It waits for a ship that is only fashionably late."), "🎐": ("a hill of wind chimes", "They play what you were humming yesterday."), "🌕": ("a moonlit hollow", "It is always evening here, also at noon."), "🥕": ("a vegetable garden", "The carrots have opinions."),
    "🪜": ("a ladder into the clouds", "The third step creaks, to say hello."), "🧦": ("a valley of lost socks", "So this is where they go. They look happy."), "📮": ("a postbox in the middle of nowhere", "It is emptied daily. Nobody knows by whom."),
}
SHORE = "🏕️"
SETS_OUT = "Which way? You go one field today. What is there, nobody knows yet."
WENT = "You have walked far enough for one day. Put your feet up: tomorrow there is more island. 🥾"
WHOLE = "🎉 **That was the last white spot.** The island is whole: {many} places, found by {people} of you, and not one of them would have a name without you. From tomorrow on somebody may see another island on the horizon."
WAITS = "The map is finished. Another island shows itself tomorrow at the earliest."
TAKEN = "Somebody was there a moment before you. Look at the map again, there is more to find."
NOT_A_NAME = "That will not go onto a map. A name has 2 to 32 letters, no address, and nothing about looks, origin or faith."


def spot(field: str) -> tuple[int, int]:
    column, row = (int(each) for each in field.split(","))
    if not (0 <= column < WIDE and 0 <= row < HIGH):
        raise ValueError("not on the map")
    return column, row


def sound(place: str, one: dict[str, Any]) -> bool:
    return bool(int(place)) and one["number"] >= 1 and (not one["whole"] or bool(date.fromisoformat(one["whole"]))) and all(int(who) and date.fromisoformat(day) for who, day in one["went"].items()) \
        and all(spot(field) and isinstance(each["who"], int) and isinstance(each["name"], str) and each["sign"] in (*FOUND, SHORE) for field, each in one["fields"].items()) and START in one["fields"]


def a_name(text: str) -> str:
    """A name for a map, or nothing."""
    said = " ".join(text.split()).strip(" .,:;\"“”'*_`|~")
    return said if 2 <= len(said) <= LONGEST and re.search(r"[^\W\d_]{2}", said) and not re.search(r"https?:|www\.|[<>@`|\n]", said) else ""


class Island(Kept):
    def __init__(self, path: Any):
        super().__init__(path, sound)

    def at(self, place: int) -> dict[str, Any]:
        return self.kept.get(str(place)) or {"number": 1, "whole": "", "went": {}, "fields": {START: {"who": 0, "name": "", "sign": SHORE}}}

    def _keep(self, place: int, **new: Any) -> None:
        self.write({**self.kept, str(place): {**self.at(place), **new}})

    def there(self, place: int) -> bool:
        return str(place) in self.kept

    def begins_again(self, place: int, today: date) -> None:
        """When the island is whole, another one comes into sight on the next day that somebody looks."""
        one = self.at(place)
        if one["whole"] and one["whole"] < today.isoformat():
            self.write({each: kept for each, kept in self.kept.items() if each != str(place)} | {str(place): {"number": one["number"] + 1, "whole": "", "went": {}, "fields": {START: {"who": 0, "name": "", "sign": SHORE}}}})

    def white(self, place: int) -> dict[str, str]:
        """The fields that can be reached today, each with where it lies: "north of Soup Bay"."""
        fields, found = self.at(place)["fields"], {}
        for field in fields:
            column, row = spot(field)
            for across, down, where in ((0, -1, "north"), (1, 0, "east"), (0, 1, "south"), (-1, 0, "west")):
                new = f"{column + across},{row + down}"
                if 0 <= column + across < WIDE and 0 <= row + down < HIGH and new not in fields and new not in found:
                    found[new] = f"{where} of {self.called(fields[field])}"
        return found

    @staticmethod
    def called(field: dict[str, Any]) -> str:
        return field["name"] or ("the camp" if field["sign"] == SHORE else f"{FOUND[field['sign']][0]} without a name")

    def sign(self, place: int, field: str) -> str:
        """What stands there. It stood there before anybody came, so nobody can look twice and choose."""
        signs, (column, row) = list(FOUND), spot(field)
        random.Random(f"{place}:{self.at(place)['number']}").shuffle(signs)
        camp = spot(START)
        return signs[(row * WIDE + column - ((column, row)[::-1] > camp[::-1])) % len(signs)]

    def may_go(self, place: int, who: int, today: date) -> str:
        """Why not, or nothing."""
        one = self.at(place)
        return WAITS if one["whole"] else WENT if one["went"].get(str(who)) == today.isoformat() else ""

    def discover(self, place: int, who: int, field: str, name: str, today: date) -> tuple[str, dict[str, Any] | None]:
        """What went wrong, or the new field."""
        one = self.at(place)
        if why := self.may_go(place, who, today):
            return why, None
        if field not in self.white(place):
            return TAKEN, None
        new = {"who": who, "name": name, "sign": self.sign(place, field)}
        fields = {**one["fields"], field: new}
        went = {**{each: day for each, day in one["went"].items() if day == today.isoformat()}, str(who): today.isoformat()}
        self._keep(place, fields=fields, went=went, whole=today.isoformat() if len(fields) == WIDE * HIGH else "")
        return "", new

    def unname(self, place: int, name: str, who: int, called: str, owner: int) -> bool | None:
        """Takes a name off the map: for who gave it, for whoever is meant by it, and for the owner. None when there is no such place."""
        one = self.at(place)
        field = next((field for field, each in one["fields"].items() if each["name"] and each["name"].lower() == name.strip(" \"“”'").lower()), None)
        if field is None:
            return None
        meant = len(called) > 1 and re.search(rf"(?<!\w){re.escape(called)}(?!\w)", one["fields"][field]["name"], re.I)
        if who not in (one["fields"][field]["who"], owner) and not meant:
            return False
        self._keep(place, fields={**one["fields"], field: {**one["fields"][field], "name": ""}})
        return True

    def leave(self, who: int) -> None:
        """The land stays, without the names that one person gave it, and without a word of who was there."""
        new = {place: {**one, "went": {each: day for each, day in one["went"].items() if each != str(who)}, "fields": {field: {**each, "who": 0, "name": ""} if each["who"] == who else each for field, each in one["fields"].items()}} for place, one in self.kept.items()}
        if new != self.kept:
            self.write(new)

    def near(self, place: int, field: str) -> str:
        """The place of somebody else that can be seen from here, so that the two belong together."""
        fields = self.at(place)["fields"]
        column, row = spot(field)
        beside = [fields[each] for each in (f"{column},{row - 1}", f"{column + 1},{row}", f"{column},{row + 1}", f"{column - 1},{row}") if each in fields]
        return next((each["name"] for each in beside if each["name"] and each["who"] != fields[field]["who"]), "")

    def show(self, place: int, clean: Any = str) -> str:
        """The map, and the newest places."""
        one = self.at(place)
        grid = "\n".join("".join(one["fields"][f"{column},{row}"]["sign"] if f"{column},{row}" in one["fields"] else "⬜" for column in range(WIDE)) for row in range(HIGH))
        many, all_of_them = len(one["fields"]) - 1, WIDE * HIGH - 1
        new = [f"{each['sign']} **{clean(self.called(each))}**" + (f", <@{each['who']}>" if each["who"] else "") for each in list(one["fields"].values())[1:][-5:][::-1]]
        head = f"🗺️ **Our island**{'' if one['number'] == 1 else ', number ' + str(one['number'])}"
        words = "The rest is white. Each of you may go one field a day, and give it its name." if not many else f"{many} of {all_of_them} fields have been seen." if many < all_of_them else "It is whole. Another one may show itself tomorrow."
        return "\n".join([head, grid, words, *(["Found last:", *new] if new else [])])

    def book(self, place: int, clean: Any = str) -> str:
        """Every place, with what is odd about it."""
        one = self.at(place)
        return "\n".join(f"{each['sign']} **{clean(self.called(each))}**. {FOUND[each['sign']][1]}" for each in list(one["fields"].values())[1:]) or "The book is empty. Somebody has to go first."
