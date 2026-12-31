"""The cherry tree that everybody in a place grows together: each person waters it once a day, and nothing bad happens when nobody does."""

import random
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from brain import Kept
from play import pick

FULL = 24  # waterings until it blooms
BLOOMS = timedelta(days=3)
STAGES = (  # from how many waterings on, what it is, and how it looks: leaves, blossoms, trunk
    (0, "a cherry stone in the ground. Believe in it", (".......", ".......", ".......", ".......", ".......")),
    (1, "a sprout", (".......", ".......", ".......", ".......", "...s...")),
    (3, "a sapling with opinions", (".......", ".......", ".......", "...L...", "...T...")),
    (7, "a young tree", (".......", ".......", "..LLL..", "...T...", "...T...")),
    (13, "a proper tree", ("..LLL..", ".LLLLL.", "..LLL..", "...T...", "...T...")),
    (19, "full of buds. Nobody sneeze", ("..LBL..", ".BLLLB.", "..LBL..", "...T...", "...T...")),
    (FULL, "in full bloom", ("..BBB..", ".BBBBB.", "..BBB..", "B..T...", "...T..B")),
)
GUESTS = {  # who moves in, where they sit (row, column), and what she says about it
    "🐦": (0, 1, "A bird moved in. It pays no rent."), "🦉": (0, 5, "An owl moved in. It judges everybody equally."), "🦋": (2, 0, "A butterfly moved in. It will not say where it was before."),
    "🐝": (2, 6, "A bee moved in. She works more than all of us."), "🐈": (4, 1, "A cat sits under it now. She says she was always here."), "🐌": (4, 5, "A snail arrived. It set out in March."),
    "🐸": (4, 0, "A frog moved in. There is no pond. We do not mention it."), "🦔": (3, 6, "A hedgehog moved in. Hugs by appointment."),
}
DRAWN = {"🐦": "a small bird", "🦉": "an owl", "🦋": "a butterfly", "🐝": "a bee", "🐈": "a cat", "🐌": "a snail", "🐸": "a frog", "🦔": "a hedgehog"}
LANTERNS = ((3, 1), (3, 5), (1, 0), (1, 6))  # where the lanterns hang that two people earn together
LEAVES_OWNER = ("It drank, and then it looked at me as if I had something to learn from you.", "One more leaf, and it is pointing at your chair.", "It leaned towards you. So did I.", "It grew a little, just to impress you. I know the feeling.", "Perfect amount. You may water me next. (Please do not.)", "It whispered your name. Or that was me.")
LEAVES_OTHERS = ("It likes you. Do not let it go to your head.", "Good hands. You may come back tomorrow, under supervision.", "It said thank you. I am only translating.", "Not bad. {owner} still has the best watering can, but not bad.", "Down it went. The roots sent a small thank-you note.", "It stretched, and pretended that it had always been this tall.", "Every drop counted. I counted them.", "The worms asked who you are. I said: a professional.", "One leaf waved. It may have been the wind. It was not.")
WATERED = ("You watered it today. It is a tree, not a fish. 🐟 Come back tomorrow.", "It has had yours today, and it is still chewing. Come back tomorrow. 🌱", "Once a day from each of you, or it learns to swim. Tomorrow again! 💧", "Not twice today. The roots are holding up a small sign: tomorrow. 🪧", "Your watering can has the rest of the day off. Tomorrow it may work again. 🌱")
BLOSSOMS = ("It is in full bloom. Now you only have to look at it. 🌸", "No water now, it is busy being beautiful. 🌸", "It is in bloom, and all that it wants is an audience. 🌸", "In full bloom! Put the can down and look up. 🌸", "It blooms already. More would be flattery. 🌸")


def sound(place: str, tree: dict[str, Any]) -> bool:
    if tree.get("since") or tree.get("water", 0) >= FULL:
        date.fromisoformat(tree["since"])
    return int(place) > 0 and tree.get("water", 0) >= 0 and isinstance(tree.get("guests", []), list) and all(int(who) and many > 0 for who, many in tree.get("by", {}).items()) and isinstance(tree.get("last", {}), dict) and int(tree.get("lanterns", 0)) >= 0


class Trees(Kept):
    """One tree for each server or conversation."""

    def __init__(self, path: Path):
        super().__init__(path, sound)

    def at(self, place: int) -> dict[str, Any]:
        return {"water": 0, "last": {}, "by": {}, "guests": [], "bloomed": 0, "since": "", "name": "", "lanterns": 0, **self.kept.get(str(place), {})}

    def keep(self, place: int, tree: dict[str, Any]) -> None:
        self.write({**self.kept, str(place): tree})

    def leave(self, who: int) -> None:
        """The tree keeps the water, and forgets from whom it was."""
        me = str(who)
        new = {place: {**tree, **{part: {each: it for each, it in tree[part].items() if each != me} for part in ("last", "by") if part in tree}} for place, tree in self.kept.items()}
        if new != self.kept:
            self.write(new)

    def call(self, place: int, name: str) -> None:
        self.keep(place, {**self.at(place), "name": " ".join(name.split())[:40]})

    def water(self, place: int, who: int, today: date) -> dict[str, Any]:
        """What it did: `done` or not, a new `guest`, and whether it `bloomed` just now."""
        tree, me = self.at(place), str(who)
        if tree["last"].get(me) == today.isoformat():
            return {"done": False, "why": pick(WATERED)}
        if tree["water"] >= FULL:
            if today < date.fromisoformat(tree["since"]) + BLOOMS:
                return {"done": False, "why": pick(BLOSSOMS)}
            tree |= {"water": 0, "by": {}, "guests": [], "since": "", "lanterns": 0}  # the petals fell, and a new stone lies in the ground
        tree["last"], tree["by"] = {**{each: day for each, day in tree["last"].items() if day == today.isoformat()}, me: today.isoformat()}, {**tree["by"], me: tree["by"].get(me, 0) + 1}
        tree["water"] += 1
        left = [each for each in GUESTS if each not in tree["guests"]]
        guest = random.choice(left) if left and tree["water"] >= 7 and random.random() < 0.25 else ""
        tree["guests"] = [*tree["guests"], *([guest] if guest else [])]
        if bloomed := tree["water"] >= FULL:
            tree |= {"bloomed": tree["bloomed"] + 1, "since": today.isoformat()}
        self.keep(place, tree)
        return {"done": True, "guest": guest, "bloomed": bloomed, "by": [int(each) for each in tree["by"]]}

    def today(self, place: int, today: date) -> list[int]:
        """Who has watered it today."""
        return [int(who) for who, day in self.at(place)["last"].items() if day == today.isoformat()]

    def lantern(self, place: int) -> bool:
        """Hangs one more in it, when there is a tree and room."""
        tree = self.at(place)
        if not tree["water"] or tree["lanterns"] >= len(LANTERNS):
            return False
        self.keep(place, {**tree, "lanterns": tree["lanterns"] + 1})
        return True

    def blooms(self, place: int) -> bool:
        return self.at(place)["water"] >= FULL

    def scene(self, place: int, guests: bool = True) -> str:
        """The words for a picture of the tree in bloom. Nobody wrote any of them but this program."""
        there = [DRAWN[each] for each in self.at(place)["guests"] if each in DRAWN] if guests else []
        with_them = f" In it and around it: {', '.join(there)}." if there else ""
        with_them += " Small round paper lanterns glow in its branches." if guests and self.at(place)["lanterns"] else ""
        return f"A single old cherry tree in full bloom on a small green hill, pink petals drifting down at dusk.{with_them} Empty landscape, soft light, watercolour."

    def looks(self, place: int) -> tuple[Any, ...]:
        """What somebody would see. When it is the same as before, the picture need not come again."""
        tree = self.at(place)
        return [each[0] for each in STAGES if each[0] <= tree["water"]][-1], *tree["guests"], tree["lanterns"], tree["water"] >= FULL

    def show(self, place: int, hour: int) -> str:
        """The tree as squares, with the sky of this hour, and what is to be said about it."""
        tree = self.at(place)
        _from, what, rows = [each for each in STAGES if each[0] <= tree["water"]][-1]
        sky = "🟦" if 7 <= hour < 18 else "🟪" if hour in (5, 6, 18, 19) else "⬛"
        signs = {".": sky, "L": "🟩", "B": "🌸", "T": "🟫", "s": "🌱"}
        grid = [[signs[each] for each in row] for row in rows]
        for guest in tree["guests"]:
            if guest in GUESTS:
                grid[GUESTS[guest][0]][GUESTS[guest][1]] = guest
        for row, column in LANTERNS[: tree["lanterns"]]:
            grid[row][column] = "🏮"
        ground = ["🟩"] * 7 if tree["water"] else ["🟫", "🟫", "🟫", "🌰", "🟫", "🟫", "🟫"]
        best = sorted(tree["by"].items(), key=lambda each: -each[1])[:5]
        lines = [f"**{tree['name'] or 'Our cherry tree'}**: {what}.", *("".join(row) for row in (*(grid if tree["water"] >= 7 or tree["lanterns"] > 2 else grid[2:]), ground)), f"💧 {min(tree['water'], FULL)} of {FULL}" + (f", bloomed {tree['bloomed']} times" if tree["bloomed"] > 1 else "")]
        if best:
            lines.append("Gardeners: " + ", ".join(f"<@{who}> {many}" for who, many in best))
        return "\n".join(lines)


def told(found: dict[str, Any], mine: bool, owner: str) -> str:
    """What she says when somebody watered it."""
    if not found["done"]:
        return found["why"]
    if found["bloomed"]:
        return "🌸 **It blooms!** Everybody who watered it gets a petal: " + ", ".join(f"<@{each}>" for each in found["by"]) + ". I am not crying, it is pollen."
    if found["guest"]:
        return f"{found['guest']} {GUESTS[found['guest']][2]}"
    return "💧 " + pick(LEAVES_OWNER if mine else LEAVES_OTHERS).format(owner=owner)
