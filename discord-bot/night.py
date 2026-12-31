"""The night watch: whoever goes to bed asks her to keep watch, and in the morning she tells what the night was like. All of it is made up, without the model, and the same night for everybody in a server."""

import random
import re
from datetime import datetime, timedelta
from typing import Any

import post

from brain import Kept

DAWN, NOON = 5, 14  # hours: when a night is over, and until when she tells of it by herself
_END = r"(?: (?:please|tonight|again|too|also|as well|over (?:me|us)|for (?:me|us)|this night|while (?:i|we) (?:sleep|am asleep|are asleep)|sakura))*\W*"
ASKED = re.compile(r"\W*(?:good night\W+)?(?:(?:and |ok |so )*(?:please |will you |can you |could you |would you |do you )*(?:keep (?:the )?(?:night ?)?watch|take the (?:night )?watch|stand guard|watch over (?:me|us|my (?:sleep|dreams?)|our (?:sleep|dreams?))|guard (?:me|us|my (?:sleep|dreams?|night)|our (?:sleep|dreams?|night)))|(?:the )?night ?watch)" + _END, re.I)
REPORT = re.compile(r"\W*(?:good morning\W+)?(?:please )?(?:(?:(?:read|give|tell|show)(?: me| us)? )?(?:the|your|our|my) (?:night|watch) ?(?:report|log)|(?:and |so )?how was (?:the|your|our) (?:night(?: ?watch)?|watch)|(?:did|has) (?:anything|something) (?:happen(?:ed)?|come by) (?:in the night|last night|tonight|while (?:i|we) (?:slept|was asleep|were asleep))|what (?:happened|did you see) (?:in the night|last night|tonight|while (?:i|we) (?:slept|was asleep|were asleep)))" + _END, re.I)
STARTS = ("Lantern lit, slippers on. I take the watch, {who}, and you take the pillow. 🏮", "I have the stairs, the window and a biscuit. Sleep, {who}, I tell you everything in the morning. 🏮", "Good. I sit down outside your door, {who}, and count what goes by. In the morning you get my report. 🏮")
FOR_OWNER = ("For you I would have kept watch anyway, {who}. Now it is official. Sleep, and I tell you in the morning who came by. 🏮", "Lantern lit. Nobody gets past me to you, {who}, and that includes Monday. My report comes with the morning. 🏮")
ALREADY = "I am on the stairs already, {who}, lantern in one hand, biscuit in the other. Eyes shut now. 🏮"
ONLY_DREAMS = "-# I guard dreams, not doors, and I am no alarm clock."
SONGS = (  # what she says softly when she is asked with her voice. Four lines, and no hurry in them
    "The kettle is quiet, the stairs are too. The moon has a window, and looks in on you. The day has gone home with its shoes in its hand. Tomorrow can wait where the umbrellas stand.",
    "One petal for the pillow, one petal for the light. One for all the little things that did not go quite right. One petal for the morning, I put it by the door. And now there is no petal left, so do not count any more.",
    "Hush says the staircase, and hush says the snow. The clock takes its socks off, and lets the hours go. The gnome turns his lamp down, the tree folds its shade. You need not be anything now, the bed is already made.",
    "The boats are all in, and the harbour is still. A cloud has lain down on the top of the hill. I hold the lantern, you hold the night. We change over again when it starts to get light.",
)
EARLY = (
    "A moth asked for the way to the moon. I gave it two answers, and it liked both.", "The fridge hummed a tune. It only knows the one.", "Somebody's left sock went for a walk, and came back alone.", "The gnome practised looking innocent in front of the window.",
    "A cloud stopped, looked in, and tiptoed on.", "The stairs creaked. I creaked back. We have an understanding now.", "An owl wanted to know who. I said that this is confidential.", "The last car of the day went by, humming.",
)
DEEP = (
    "Nothing happened, very beautifully.", "A dream knocked, slightly lost. I looked at its papers, and sent it on to you.", "Tomorrow came by, much too early. I made it wait outside.", "A nightmare turned up without an appointment. We do not take those here.",
    "The moon leaned on the roof for a while. It has a long shift, too.", "A star fell. I wrote down where, in case anybody asks.", "The biscuit was attacked. By me. It is over now.", "A hedgehog crossed the garden with the air of somebody who pays rent.",
)
LATE = (
    "The first bird sang, and was told by the second that it is too early.", "The light tried the door handle. I counted to a hundred, and then I let it in.", "The kettle woke up, and pretended that it had not slept.", "The tree stretched, and dropped one petal on my report.",
    "The night gave me its keys back, and said that it was a pleasure.", "Dew. Everywhere. I have not signed for that.", "The dark packed its things, quietly, so as not to wake anybody.", "A baker walked by and smelled of all of us being happy later.",
)
ENDS = ("All dreams accounted for, {who}. I yawn now.", "Nothing got past me, {who}, apart from the morning.", "I hand the day over to you, {who}, hardly used.")
OWNER_ENDS = ("I looked in on you twice, {who}. Once was duty.", "You smiled at some point, {who}. I have decided that it was about me.", "I hand the day over to you, {who}, and I would like you back in the evening.")
SHORT = "The night was almost over when you asked, so I only waved it goodbye."
NOT_YET = "The night is still at work, {who}, and so am I. So far: one moth, no trouble. Close your eyes, the report comes in the morning. 🏮"
NONE = "Nobody asked me to keep watch, so I have slept like a flower pot. Say \"Sakura, keep watch tonight\" before you go to bed, and I tell you in the morning who came by. 🏮"


def sound(place: str, one: dict[str, Any]) -> bool:
    return bool(int(place)) and all(int(who) and isinstance(each["name"], str) and each["name"] and each["at"] >= 0 and isinstance(each["told"], bool) for who, each in one["beds"].items())


def morning(at: float) -> datetime:
    """When the night is over for which somebody has asked."""
    then = datetime.fromtimestamp(at)
    first = then.replace(hour=DAWN, minute=0, second=0, microsecond=0)
    return first if first > then else first + timedelta(days=1)


class Nights(Kept):
    good = staticmethod(sound)

    def mine(self, place: int, who: int) -> dict[str, Any] | None:
        return self.kept.get(str(place), {}).get("beds", {}).get(str(who))

    def _keep(self, place: str, beds: dict[str, Any]) -> None:
        rest = {each: one for each, one in self.kept.items() if each != place}
        self.only({**rest, place: {"beds": beds}} if beds else rest)

    def watch(self, place: int, who: int, name: str, now: float) -> bool:
        """False when she is on the stairs for them already."""
        old = self.mine(place, who)
        if old and morning(old["at"]).timestamp() > now:
            return False
        self._keep(str(place), {**self.kept.get(str(place), {}).get("beds", {}), str(who): {"name": name[:40] or "?", "at": now, "told": False}})
        return True

    def is_over(self, place: int, who: int, now: float) -> bool:
        one = self.mine(place, who)
        return one is not None and morning(one["at"]).timestamp() <= now

    def is_waited_for(self, place: int, who: int, now: datetime) -> bool:
        """Whether this is the first word of somebody who has just got up."""
        one = self.mine(place, who)
        return one is not None and not one["told"] and self.is_over(place, who, now.timestamp()) and now.hour < NOON and morning(one["at"]).date() == now.date()

    def report(self, place: int, who: int, clean: Any = str) -> list[str]:
        """What went on, with the hours, and whose doors she passed. Everybody of the same night hears the same."""
        beds = self.kept[str(place)]["beds"]
        one = beds[str(who)]
        over = morning(one["at"])
        dice = random.Random(f"{place}:{over:%Y-%m-%d}")
        hours = ((1, dice.randrange(5, 55), dice.choice(EARLY)), (dice.choice((2, 3)), dice.randrange(5, 55), dice.choice(DEEP)), (DAWN - 1, dice.randrange(5, 55), dice.choice(LATE)))
        others = [clean(each["name"]) for number, each in beds.items() if number != str(who) and morning(each["at"]) == over][:6]
        doors = [f"I went past {('two', 'three', 'four', 'five', 'six', 'seven')[len(others) - 1]} doors, {post.and_all(['yours', *(f'the one of {each}' for each in others)])}. Quiet behind {'all' if len(others) > 1 else 'both'} of them."] if others else []
        self._keep(str(place), {**beds, str(who): {**one, "told": True}})
        asked = datetime.fromtimestamp(one["at"])
        heard = [f"{hour}:{minute:02}. {what}" for hour, minute, what in hours if over.replace(hour=hour, minute=minute) > asked]  # nothing from before she stood there
        return [*(heard or [SHORT]), *doors]

    def tidy(self, now: float) -> None:
        for place, one in list(self.kept.items()):
            self._keep(place, {who: each for who, each in one["beds"].items() if now < morning(each["at"]).timestamp() + 86400})

    def leave(self, who: int) -> None:
        for place, one in list(self.kept.items()):
            self._keep(place, {each: bed for each, bed in one["beds"].items() if each != str(who)})
