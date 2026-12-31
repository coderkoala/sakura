"""Our picture: everybody wishes one thing into it a day, she stamps it, and the owner may have the whole painted. Kept are only words that have a stamp, never what somebody wrote."""

import random
import re
from typing import Any

from brain import Kept
from drawing import GROUNDS, SKY, STAMPS, WET

MOST, ENOUGH, WIDE = 7, 3, 9  # wishes in a picture, wishes before it can be painted, stamps in a row
DAY, STAYS = 86400, 30 * 86400
_OURS = r"(?:our|the|this) (?:shared |common |big )?(?:picture|painting|canvas)"
SHOW = re.compile(rf"\W*(?:(?:please )?(?:show(?: me| us)?|open|how is|what is (?:in|on)|let'?s see|where is) )?(?:{_OURS}|(?:let'?s (?:paint|draw|make) )?(?:a|one|another) picture (?:together|by all of us|from all of us|for all of us))(?: together| so far| now| please)*\W*", re.I)
WISH = re.compile(rf"\W*(?:please )?(?:(?:for|in|into|on) {_OURS}\W+(?P<first>.{{2,150}}?)|(?:add|put|draw|paint|stamp|i want|i wish for) (?P<then>.{{2,150}}?) (?:to|in|into|on|for) {_OURS}(?: please)?)\W*", re.I | re.S)
IN_A_SERVER = "Our picture hangs in a server, where the others can reach it. Say it to me there. 🖼️"
COMES = ("The {word} has moved in, and is already arranging the furniture.", "One {word}, stamped with great seriousness.", "The {word} is in. It has asked who else is coming.", "In it goes. The {word} looks as if it had always lived there.", "The {word} is dry already. Do not ask me how I dried it.", "Room for one {word}! There. Everybody breathe in.")
LAST = "🎉 **The picture is full.** Step back, tilt your head, and say “hm”."
TODAY = "Your wish of today is in it already. Tomorrow the pad is wet again. 🌸"
TWICE = "There is one in it already, and they would only argue. Something else? 🌸"
NAMES = {"sakura": "cherry blossoms", "yourself": "cherry blossoms", "cherry": "cherry blossoms", "love": "heart"}  # so that nobody wishes for "one yourself"
AIRS = (("night", r"night|dark|midnight|space"), ("evening", r"sunset|sunrise|dusk|dawn|evening"))
LANDS = {"sea": "🌊", "snow": "⬜", "sand": "🟨"}


def sound(place: str, one: dict[str, Any]) -> bool:
    return bool(int(place)) and one["at"] >= 0 and one["land"] in ("", *LANDS) and one["air"] in ("", "night", "evening") and all(
        each["who"] > 0 and each["at"] >= 0 and 0 <= each["spot"] < 4 * WIDE and isinstance(each["name"], str) and (each["word"] in _signs() or each["word"] in NAMES.values()) and isinstance(each["sign"], str) for each in one["wishes"])


def _signs() -> dict[str, str]:
    return {**STAMPS, **WET, **SKY}


def understood(text: str) -> tuple[str, str, int]:
    """The first thing in a wish that has a stamp: its word, its stamp, and the row where it belongs. Empty words when there is none."""
    for each in re.findall(r"[a-z]+", text.lower()):
        for word in (each, each[:-1] if each.endswith("s") else each):
            for box, row in ((SKY, 0), (STAMPS, 2), (WET, 3)):
                if word in box:
                    return NAMES.get(word, word), box[word], row
    return "", "", 0


def around(text: str) -> tuple[str, str]:
    """The ground and the light that a wish brings along: "a fox on the beach at night"."""
    signs = dict(zip(("🌊", "⬜", "🟨"), LANDS))
    land = next((signs[sign] for sign, found in GROUNDS if found and re.search(rf"\b(?:{found})\b", text, re.I)), "")
    return land, next((air for air, found in AIRS if re.search(rf"\b(?:{found})\b", text, re.I)), "")


class Canvas(Kept):
    good = staticmethod(sound)

    def at(self, place: int) -> dict[str, Any]:
        return self.kept.get(str(place)) or {"at": 0, "land": "", "air": "", "wishes": []}

    def why_not(self, place: int, who: int, word: str, now: float) -> str:
        wishes = self.at(place)["wishes"]
        if any(each["who"] == who and now - each["at"] < DAY for each in wishes):
            return TODAY
        return TWICE if len(wishes) < MOST and any(each["word"] == word for each in wishes) else ""

    def add(self, place: int, who: int, name: str, text: str, now: float) -> str:
        """Stamps a wish and gives its word. After a full picture a new one begins."""
        word, sign, row = understood(text)
        one = self.at(place)
        if len(one["wishes"]) >= MOST:
            one = {"at": 0, "land": "", "air": "", "wishes": []}
        land, air = around(text)
        taken = {each["spot"] for each in one["wishes"]}
        rows = (0, 1) if row == 0 else (3,) if row == 3 else (2,)
        free = [spot for each in rows for spot in range(each * WIDE, each * WIDE + WIDE) if spot not in taken]
        wish = {"who": who, "name": name[:40] or "?", "word": word, "sign": sign, "spot": random.choice(free), "at": now}
        self.change(place, at=now, land=land or ("sea" if row == 3 else one["land"]), air=air or one["air"], wishes=[*one["wishes"], wish])
        return word

    def is_ready(self, place: int) -> bool:
        return len(self.at(place)["wishes"]) >= ENOUGH

    def show(self, place: int, clean: Any) -> str:
        one = self.at(place)
        air = {"night": "⬛", "evening": "🟪"}.get(one["air"], "🟦")
        land = LANDS.get(one["land"], "🟩")
        cells = [air] * (3 * WIDE) + [land] * WIDE
        for each in one["wishes"]:
            cells[each["spot"]] = each["sign"]
        picture = "\n".join("".join(cells[begin:begin + WIDE]) for begin in range(0, len(cells), WIDE))
        named = " · ".join(f"{each['word']} ({clean(each['name'])})" for each in one["wishes"])
        return f"🖼️ **Our picture**, {len(one['wishes'])} of {MOST} wishes\n{picture}\n-# {named or 'Still empty. What shall live in it? One wish a day from each of you, such as “a fox at night”'}"

    def scene(self, place: int) -> str:
        """For the painter: only words of the stamp box."""
        one = self.at(place)
        about = {"sea": "by the sea", "snow": "in the snow", "sand": "on a beach", "": "on a green meadow"}[one["land"]]
        light = {"night": ", at night", "evening": ", in evening light", "": ""}[one["air"]]
        return f"A cheerful storybook painting, {about}{light}, with all of these in one scene: {', '.join(each['word'] for each in one['wishes'])}"

    def tidy(self, now: float) -> None:
        new = {place: one for place, one in self.kept.items() if now - one["at"] < STAYS}
        if len(new) < len(self.kept):
            self.write(new)

    def leave(self, who: int) -> None:
        new = {place: {**one, "wishes": [each for each in one["wishes"] if each["who"] != who]} for place, one in self.kept.items()}
        if new != self.kept:
            self.write({place: one for place, one in new.items() if one["wishes"]})
