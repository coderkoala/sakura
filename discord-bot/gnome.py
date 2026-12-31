"""Bertil, a garden gnome. One friend hides him, the others look for him, one look a day: a game for people who are rarely there at the same time. With every find his name grows, and so does his story."""

import re
from datetime import date
from typing import Any

from brain import Kept

DAY = 86400
FIRST, HOME = 2 * DAY, 14 * DAY  # how long only the finder may hide him; when he comes home by himself
LONGEST = 120  # letters of a note
SPOTS = (  # three by three, as the buttons stand: emoji, where that is, and the office that he takes from there
    ("🫖", "in the teapot", "Admiral of the Teapot"), ("📚", "between two atlases", "Doctor of Misfiled Books"), ("🕰️", "in the clock", "Keeper of Ten Past Three"),
    ("☂️", "in the umbrella stand", "Survivor of the Umbrella Stand"), ("🌳", "behind our tree", "Shadow Behind the Tree"), ("📮", "in the mailbox", "Registered Mail"),
    ("🥾", "in the left boot", "Veteran of the Left Boot"), ("🧺", "in the laundry basket", "Protector of Lost Socks"), ("🥕", "among the carrots", "Rival of the Carrots"),
)
ASKED = re.compile(r"\W*(?:(?:please|ok(?:ay)?|so|and|hey) )*(?:(?:where(?:'?s| is| did you put)|how(?:'?s| is)|who is|who (?:has )?(?:found|hid|hides|is hiding)|what about|find|look for|search(?: for)?|hide|show(?: me| us)?|(?:let'?s|can (?:i|we)|i want to) (?:hide|find|look for|play(?: with)?)) )?(?:is )?(?:(?:the|our|your) (?:garden )?gnome|bertil(?: the gnome)?)(?: (?:happy|ok(?:ay)?|well|back|home|there|still|hidden|lost|gone|now|today|hiding|doing|please|again))*\W*", re.I)
STORY = (  # one chapter for each find
    "He says that he was not hiding. He was on a secret mission, and will say no more. (The mission was a biscuit.)",
    "He has news: next door there lives a plastic {bird}, and it looked at him. He did not care for its tone.",
    "He has written the {bird} a stiff letter. He read it to me. It begins with “Sir or Bird”.",
    "The {bird} has not answered. He calls this an admission.",
    "He has built a moat against the {bird}. It is a saucer. Everybody is asked to use the bridge, which is a spoon.",
    "Somebody has left a flower in the moat. He suspects the {bird}. He has put the flower in water, to question it.",
    "There was a trial. The {bird} did not appear. He was the judge, the jury and, for want of staff, the {bird}.",
    "The {bird} fell over in the wind. Somebody stood it up again at night. He knows nothing about it, and has mud on both shoes.",
    "He is writing a second letter to the {bird}. So far it says “Nice weather”. This is the eleventh version.",
    "It rained. The {bird} is wearing his hat. He says that the hat was going that way anyway.",
    "He and the {bird} now stand beside each other and say nothing. He calls it negotiations.",
    "Peace with the {bird}! The treaty is a biscuit, broken in two. He is very happy, and there is somebody new across the road.",
)
BIRDS = ("heron", "flamingo", "owl", "pelican", "swan")
NUMBERS = {1: "", 2: " (twice)"}
HIDDEN = ("Somebody is whistling and walking away, as if nothing had happened.", "I looked at the ceiling the whole time.", "There was giggling. I will not say whose.")
SIGHS = ("I have to say all of it. It is in his contract.", "I am short of breath, and he is short.", "He corrects me when I leave something out.")

AWAY = 7  # days after which a friend finds a postcard
POSTCARDS = (
    "I set out to look for you, and I have come as far as the letterbox. The view is excellent.",
    "I am on holiday behind the watering can. The sea is smaller than in the brochure, and has a handle.",
    "The snail and I are sharing a taxi. She is the taxi. We expect to be with you in April.",
    "I told everybody that you are on a secret mission. If somebody asks: it was a success, and there was cheese.",
    "I have kept your place in the grass warm. Then it rained, and I have kept it wet. With devotion.",
    "I wanted to send you a stone. The stone did not want to go. We are both here now, waving.",
    "A frog has asked for your autograph. I signed for you. You now own a third of a pond.",
    "I practised saying hello to you in front of a mirror. It was a puddle. A duck answered. It went well.",
    "The weather is grass. The food is also grass. I miss you, and biscuits.",
    "I counted the days without you on my fingers, and then on my boots. After that I asked a hedgehog.",
)

def sound(place: str, one: dict[str, Any]) -> bool:
    return bool(int(place)) and all(isinstance(one[each], int) and one[each] >= 0 for each in ("round", "finds", "hider", "finder")) and one["at"] >= 0 and (one["spot"] is None or 0 <= one["spot"] < len(SPOTS)) and isinstance(one["note"], str) \
        and all(int(who) and date.fromisoformat(day) and many > 0 for who, (day, many) in one["looked"].items()) and all(int(who) and 0 <= spot < len(SPOTS) for who, spot in one["tried"]) and all(0 <= int(spot) < len(SPOTS) and many > 0 for spot, many in one["been"].items()) and all(int(who) for who in one["tell"])


def steps(one: int, other: int) -> int:
    """How far two places are from each other: up, down, left and right."""
    return abs(one // 3 - other // 3) + abs(one % 3 - other % 3)


class Gnome(Kept):
    def __init__(self, path: Any):
        super().__init__(path, sound)

    def at(self, place: int) -> dict[str, Any]:
        return {"round": 0, "finds": 0, "hider": 0, "finder": 0, "at": 0, "spot": None, "note": "", "looked": {}, "tried": [], "been": {}, "tell": [], **self.kept.get(str(place), {})}

    def there(self, place: int) -> bool:
        """Whether they play with him here."""
        return self.at(place)["round"] > 0

    def tidy(self, now: float) -> None:
        """After two weeks he comes home by himself, and a note is gone, found or not."""
        for place, one in list(self.kept.items()):
            if (one["spot"] is not None or one["note"]) and now - one["at"] >= HOME:
                self.change(int(place), spot=None, note="", hider=0, finder=0, looked={}, tried=[], tell=[], at=now)

    def may_hide(self, place: int, who: int, now: float) -> str:
        """Why not, or nothing. The finder has the first turn, so that two people take turns by themselves."""
        one = self.at(place)
        if one["spot"] is not None:
            return "He is hidden already. Look for him!"
        if one["finder"] and who != one["finder"] and now - one["at"] < FIRST:
            return f"Whoever found him hides him: that is <@{one['finder']}>. From <t:{int(one['at'] + FIRST)}:f> on everybody may."
        return ""

    def hide(self, place: int, who: int, spot: int, note: str, now: float) -> str:
        """Why it did not work, or nothing."""
        if why := self.may_hide(place, who, now):
            return why
        one = self.at(place)
        self.change(place, round=one["round"] + 1, hider=who, finder=0, at=now, spot=spot, note=" ".join(note.split())[:LONGEST], looked={}, tried=[], tell=[each for each in dict.fromkeys((one["hider"], one["finder"])) if each and each != who])
        return ""

    def look(self, place: int, who: int, spot: int, today: date, now: float) -> tuple[bool, str]:
        """Whether that is where he was, or why this one may not look."""
        one = self.at(place)
        day, many = one["looked"].get(str(who), ("", 0))
        many = many if day == today.isoformat() else 0
        if one["spot"] is None:
            return False, "He is standing right here. Somebody has to hide him first."
        if who == one["hider"]:
            return False, "You know where he is. Act natural."
        if any(spot == tried for _who, tried in one["tried"]):
            return False, "Somebody has looked there already. Only dust."
        if many >= (2 if today.weekday() == 1 else 1):
            return False, "One look a day, and on dull Tuesdays two. He needs time to breathe. Come back tomorrow."
        if spot != one["spot"]:
            self.change(place, looked={**one["looked"], str(who): [today.isoformat(), many + 1]}, tried=[*one["tried"], [who, spot]])
            return False, ""
        self.change(place, finds=one["finds"] + 1, finder=who, at=now, spot=None, looked={}, tried=[], been={**{each: many for each, many in one["been"].items() if each != str(spot)}, str(spot): one["been"].get(str(spot), 0) + 1}, tell=[one["hider"]] if one["hider"] else [])
        return True, ""

    def news(self, place: int, who: int) -> str:
        """What happened with him while somebody was away. Once."""
        one = self.at(place)
        if who not in one["tell"]:
            return ""
        self.change(place, tell=[each for each in one["tell"] if each != who])
        return "Our gnome is hidden again. \"Sakura, where is the gnome?\" shows where to look." if one["spot"] is not None else "Somebody has found the gnome that you hid. \"Sakura, where is the gnome?\" shows what he says about it."

    def leave(self, who: int) -> None:
        """Nothing of one person any more, in every server. When they had hidden him, he comes home."""
        new = {}
        for place, one in self.kept.items():
            home = {"spot": None, "note": "", "looked": {}, "tried": [], "tell": []} if who == one["hider"] else {}
            new[place] = {**one, "hider": 0 if who == one["hider"] else one["hider"], "finder": 0 if who == one["finder"] else one["finder"], "looked": {each: day for each, day in one["looked"].items() if each != str(who)},
                          "tried": [each for each in one["tried"] if each[0] != who], "tell": [each for each in one["tell"] if each != who], **home}
        if new != self.kept:
            self.write(new)

    def name(self, place: int) -> str:
        """All of it. The latest office comes last."""
        return ", ".join(["Bertil", *(SPOTS[int(spot)][2] + NUMBERS.get(many, f" ({many} times)") for spot, many in self.at(place)["been"].items())])

    def show(self, place: int, clean: Any = str) -> str:
        one, name = self.at(place), self.name(place)
        sigh = f"\n-# {SIGHS[one['round'] % len(SIGHS)]}" if len(one["been"]) > 2 else ""
        if one["spot"] is not None:
            tried = [f"{SPOTS[spot][0]} <@{who}> looked {SPOTS[spot][1]}: not there, but **{many} step{'' if many == 1 else 's'}** away." for who, spot in one["tried"] for many in (steps(spot, one["spot"]),)]
            return "\n".join([f"🔎 **{name}** is gone! <@{one['hider']}> hid him <t:{int(one['at'])}:R>.{sigh}", *tried, "-# One look a day each, on Tuesdays two. If he is not there, I say how many steps away he is. One step is one button up, down, left or right."])
        if not one["finds"] or not one["finder"]:
            return f"🧙 **{name}** stands beside our tree and looks innocent.{sigh}\nHide him! The others look for him, one look a day each. Two people are enough, and you need not be here at the same time."
        spot = list(one["been"])[-1]
        note = f"\n📝 <@{one['hider']}> had left a note: “{clean(one['note'])}”" if one["note"] and one["hider"] else ""
        chapter = STORY[(one["finds"] - 1) % len(STORY)].format(bird=BIRDS[(one["finds"] - 1) // len(STORY) % len(BIRDS)])
        return f"🎉 <@{one['finder']}> found him {SPOTS[int(spot)][1]}! From now on he is called **{name}**.{sigh}{note}\n🧙 {chapter}\nNow <@{one['finder']}> hides him."
