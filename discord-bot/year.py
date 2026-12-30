"""The turn of the year, for whoever calls her on the last day or the first: something is burned, a wish is hung in the tree, and a year later she shows it again."""

from datetime import date, datetime
from pathlib import Path
from typing import Any

from brain import read_games, write_json

MOST_WISHES, LONGEST = 10, 120
ASHES = ("Gone. It burned with a very small, very satisfying pop. 🔥", "Ash. The new year will not recognise it. 🔥", "That one crackled. It knew. 🔥", "Burned, and I swept the floor after it. 🧹")


def sound(place: str, one: dict[str, Any]) -> bool:
    return bool(int(place)) and all(int(year) and many > 0 for year, many in one["burned"].items()) and all(int(year) and all(int(who) and each["name"] and each["text"] for who, each in wishes.items()) for year, wishes in one["wishes"].items())


def phase(today: date) -> str:
    return "last" if (today.month, today.day) == (12, 31) else "first" if (today.month, today.day) == (1, 1) else ""


class Turns:
    """Of what is burned only the number is kept. Wishes stay for a year."""

    def __init__(self, path: Path):
        self.path = path
        self.kept: dict[str, dict[str, Any]] = read_games(path, sound)

    def at(self, place: int) -> dict[str, Any]:
        return self.kept.get(str(place), {"burned": {}, "wishes": {}})

    def keep(self, place: int, one: dict[str, Any], today: date) -> None:
        fresh = {name: {year: each for year, each in one[name].items() if int(year) >= today.year - 1} for name in ("burned", "wishes")}
        new = {**self.kept, str(place): fresh}
        write_json(self.path, new)
        self.kept = new

    def burn(self, place: int, today: date) -> None:
        one, year = self.at(place), str(today.year)
        self.keep(place, {**one, "burned": {**one["burned"], year: one["burned"].get(year, 0) + 1}}, today)

    def wish(self, place: int, today: date, who: int, name: str, text: str) -> bool:
        """False when the branches are full. A second wish takes the place of the first."""
        one, year = self.at(place), str(today.year)
        wishes = one["wishes"].get(year, {})
        if str(who) not in wishes and len(wishes) >= MOST_WISHES:
            return False
        self.keep(place, {**one, "wishes": {**one["wishes"], year: {**wishes, str(who): {"name": name[:40] or "?", "text": " ".join(text.split())[:LONGEST]}}}}, today)
        return True

    def show(self, place: int, today: date, tree: dict[str, Any]) -> str:
        """The page of today, or nothing on any other day."""
        one, when = self.at(place), phase(today)
        hung = "".join(f"\n🎐 <@{who}>: {each['text']}" for who, each in one["wishes"].get(str(today.year), {}).items())
        if when == "last":
            midnight = int(datetime(today.year + 1, 1, 1).timestamp())
            grown = f"\n🌸 Our tree has {tree['water']} watering{'' if tree['water'] == 1 else 's'}" + (f" and has bloomed {tree['bloomed']} time{'' if tree['bloomed'] == 1 else 's'}." if tree["bloomed"] else ".") if tree["water"] else ""
            many = one["burned"].get(str(today.year), 0)
            fire = f"\n{'🔥' * min(many, 10)} {many} thing{'' if many == 1 else 's'} will not come along." if many else ""
            wished = f"\n**On the first of January you hung these in the tree:**{hung}\nWell?" if hung else ""
            return f"🎆 **The last day of {today.year}.** The new year comes <t:{midnight}:R>.{grown}{wished}\n\nIs there something that shall stay in the old year? Write it down, and I burn it. I show it to nobody and keep nothing of it.{fire}"
        if when == "first":
            many = one["burned"].get(str(today.year - 1), 0)
            left = f" {many} thing{'' if many == 1 else 's'} stayed behind in the fire. I checked, nothing followed us." if many else ""
            return f"🌅 **Happy {today.year}!**{left}\n\nWhat do you wish for? One line. I hang it in the tree where everybody here can read it, and on 31 December I show it to you again.{hung}"
        return ""
