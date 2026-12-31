"""The box of lost property, for the days after the party: three odd things a day, and whoever says how they lost one gets it back. In memory only, until the day is over."""

import random
import re
from typing import Any

import bingo
import feelings
import guard
import january
import play

ASKED = re.compile(r"\W*(?:please )?(?:(?:open|show(?: me| us)?|where(?: i|')?s|what(?: i|')?s in|is there|do you have) )?(?:(?:the|a|your|our) )?(?:(?:box of )?lost (?:property|things|stuff)|lost (?:and|n|&|'n'?) found|lost property (?:box|office))(?: (?:box|office|today|please|here))*\W*", re.I)
QUIET = re.compile(r"\W*(?:(?:wow|hm+|ok|so|well|man|god) )?(?:why is (?:it|everybody|everyone) so (?:quiet|silent|calm)|(?:it is|it'?s|this (?:is|place is|server is|chat is)|here it is|everybody is|everyone is) (?:so |very |too |really |awfully |pretty |a bit |kinda )*(?:quiet|silent|dead)(?: (?:in )?here)?(?: (?:today|tonight|now|again|lately))?"
                   r"|(?:so |very |too |really |awfully |pretty )+(?:quiet|silent)(?: (?:in )?here)?(?: (?:today|tonight|now|again|lately))?|(?:dead|quiet) (?:chat|server|channel)|(?:(?:hello|hey|hi),? )?(?P<who>(?:is )?(?:anybody|anyone|somebody|someone)) (?:still )?(?:here|there|awake|alive|home|around|online)|where (?:is|are|did) (?:everybody|everyone|you all)(?: go)?|hello,? is this thing on)\W*", re.I)
THINGS = (
    ("🧤", "a left glove that waves"), ("🧦", "one sock, still dancing"), ("🎩", "a hat that is too big for its opinions"), ("🌂", "an umbrella that is afraid of rain"),
    ("🔑", "a key that opens nothing, and is proud of it"), ("🥄", "a spoon with a secret"), ("🎈", "half a balloon, and it is the upper half"), ("🧣", "a scarf that has no end"),
    ("🕶️", "sunglasses for the night"), ("📎", "a paper clip with big plans"), ("🥁", "a small drum that only knows one beat"), ("🍪", "a biscuit with somebody's initials"),
    ("🎫", "a ticket to last Tuesday"), ("🔔", "a bell that rings only when nobody listens"), ("🧸", "a bear who says that he came alone"), ("🪁", "a kite that would like to sit down"),
    ("🧵", "a thread, lost in the middle of a talk"), ("⏰", "an alarm clock that sleeps well"), ("🪞", "a mirror that is always a little late"), ("🎺", "a trumpet that whispers"),
    ("🧊", "an ice cube in a coat"), ("🥨", "a pretzel that has given up on straight lines"), ("🪀", "a yo-yo that never came back up"), ("📏", "a ruler that is wrong about most things"),
    ("🎭", "a good excuse, hardly used"), ("🧴", "a bottle of last summer"), ("🪶", "a feather that somebody was tickled with"), ("🎲", "a dice that only knows four"),
)
VERDICTS = ("I believe every word.", "That is what they all say, and it is still true.", "It nodded when it heard you.", "Signed, stamped, and smelling of pine.", "I had a different suspicion, and I like yours better.", "It has missed you, in its own way.", "Please hold on to it this time.", "The gnome swears that it was exactly like that.")
NOTES = (
    "Whoever empties this box looks after things. Then somebody looks after you, too. I checked: it is me.", "Nothing is really lost as long as somebody makes up a story for it.",
    "I put this here on New Year's Eve, to see who still comes by when the music is over. Hello, you.", "The best guests are those who help to clean up. Take the last biscuit.",
    "The year is long, and you have already found something. That is a good beginning.", "If you read this, it was quiet, and you were here all the same. I noticed.",
)
SOUNDS = (
    "The tree drops a petal, and says sorry.", "Somewhere a teaspoon is still going round in a cup.", "The gnome hums. He thinks that nobody hears it.", "A last firework is asleep under the sofa, and snores a little.",
    "The new year tries on its shoes. They pinch.", "The snow is practising how to fall without a sound, and it is getting good at it.", "Three dots, somebody was typing, and then thought better of it.", "The island creaks when the tide turns over in bed.",
    "A calendar takes a deep breath.", "I can hear my own flowers. They gossip.",
)
NOT_YOURS_ALONE = "That sounds like more than a lost thing, so I leave it out of the box. I am here, if you want to tell me about it. 🌸"
NO_OTHERS = "Leave the others out of it, they may have lost something themselves. How did *you* lose it? 🌸"
LONG = 140


def today(place: int, day: str) -> list[int]:
    """Which three lie there. The same for everybody in this server until midnight, also after a restart."""
    return random.Random(f"{place}:{day}").sample(range(len(THINGS)), 3)


def refused(text: str, names: Any = ()) -> str:
    """Why a story cannot stand beside the thing, or nothing. `names`: the others who are here."""
    if why := play.not_here(text):
        return why
    if feelings.is_sad(text) or feelings.is_real(text) or january.is_tender(text) or re.search(r"\bi (?:\w+ ){0,6}(?:cried|cry|crying)\b", text, re.I):
        return NOT_YOURS_ALONE
    if guard.is_rude(text) or play.TOUCHY.search(text) or guard.NOT_FUNNY.search(text):
        return guard.NOT_HERE
    if "<@" in text or re.search(r"https?:|www\.|\.(?:com|net|org|gg)\b", text, re.I) or bingo.KIN.search(text) or guard.names_one(text, names):
        return NO_OTHERS
    return "" if len(text) <= LONG else f"Shorter, please, {LONG} letters at most: the label is small. 🏷️"


def page(place: int, day: str, back: dict[int, tuple[int, str, str]]) -> str:
    """The box as everybody sees it. `back`: which of the three went to whom, with their story. At the bottom of the empty box lies a note."""
    lines = ["📦 **Lost and found.** I have swept up, and this is what nobody has asked for:"]
    for number, which in enumerate(today(place, day)):
        sign, what = THINGS[which]
        lines.append(f"{sign} ~~{what}~~ went back to **{back[number][1]}**: “{back[number][2]}” {VERDICTS[(which + number) % len(VERDICTS)]}" if number in back else f"{sign} {what}")
    if len(back) < 3:
        return "\n".join([*lines, "-# Is one of them yours? Press it, and tell me how you lost it. Tomorrow other things lie here."])
    return "\n".join([*lines, "", f"The box is empty. No, wait: at the very bottom lies a folded note, and it is in my own writing.\n> *{random.Random(f'{day}:{place}').choice(NOTES)}*"])
