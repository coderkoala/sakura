"""The parcel without a sender: five layers of paper, one a day for all of them together. Under each lies a clue, everybody puts one guess into the hat, and with the last layer all of it comes out. Without the model."""

import random
import re
from datetime import date
from typing import Any

import feelings
import guard
import play
import post

from brain import Kept

LAYERS, LONGEST, RESTS, MOST = 5, 40, 21, 40  # layers of paper, letters of a guess, days after which a parcel that nobody touches goes back, guesses in a hat
FULL = "The hat is full to the brim. Keep your guess in your pocket until the last layer is off. 🎩"
_MORE = r"(?: (?:please|now|today|then|again|for (?:us|today)))*\W*"
ASKED = re.compile(r"\W*(?:please |so |and |ok )*(?:(?:pass|show(?: me| us)?|look at|bring(?: me| us)?|get|fetch|see|how is|how'?s|where is|where'?s|what about|do we have|is there|let'?s (?:look at|see)) )?(?:the|our|your|a) (?:secret |mystery )?parcel(?: (?:without (?:a )?sender|game))?" + _MORE, re.I)
OPEN = re.compile(r"\W*(?:please |let'?s |let us |can we |can i |we |i )*(?:(?:want to )?(?:open|unwrap|unpack|tear open)|(?:take|tear|pull) (?:off )?(?:a|one|another|the next) layer (?:off|of|from)(?: of)?) (?:the|our) parcel(?: of paper)?" + _MORE, re.I)
SHAKE = re.compile(r"\W*(?:please |let'?s |let us |can you |can i |i |now )*(?:(?:shake|rattle|knock on|listen to|tickle|sniff) (?:the|our) parcel|what (?:does|do) (?:the|our) parcel sound like)" + _MORE, re.I)
GUESS = re.compile(r"\W*(?:for the parcel|(?:my )?guess (?:for|about) the parcel|(?:i (?:think|guess|bet) )?(?:in the parcel (?:there )?is|there is|the parcel is|it is|it'?s)(?= .{1,60}\bin the parcel\b))\W+(?P<text>.+?)(?: in the parcel)?\W*", re.I | re.S)
_A = r"(?:an?|the|some|my|your|one|it is|it'?s|its|maybe|perhaps|probably|i (?:think|guess|bet|say)|is it|little|small|big|old|tiny)"
_WHAT = r"what(?:(?: i|')?s|ever is)? (?:really |hidden )?(?:in|inside)(?: of)?"
QUESTIONS = (  # what somebody asks about it, how that is known when "the parcel" is in it, and how when it was only spoken of a moment ago
    ("spoils", re.compile(rf"\b(?:{_WHAT} (?:the|this|our|that) parcel|(?:clue|hint)s? (?:for|about|to) the parcel|(?:anything|something) (?:new )?(?:in|on) the parcel)\b", re.I),
     re.compile(rf"\W*(?:please |ok |so )*(?:(?:do you |you )?know |tell (?:me|us) |can you tell (?:me|us) )?(?:{_WHAT} (?:it|there)|(?:give (?:me|us) )?(?:a|another|one more) (?:little )?(?:clue|hint))" + _MORE, re.I)),
    ("who", re.compile(r"\bwho (?:has |have )?(?:sent|send|brought|made) (?:us )?(?:the|this|our|that) parcel\b|\b(?:who|where) (?:is|does) (?:the|this|our|that) parcel (?:come )?from\b", re.I), re.compile(r"\W*(?:who (?:has )?(?:sent|brought) it|(?:who|where) is it from|where does it come from)" + _MORE, re.I)),
    ("score", re.compile(r"\bwho (?:is|'s|has|will)\b.{0,20}\b(?:winning|win|guess(?:ed)?|right|won)\b.{0,20}\bparcel\b", re.I), re.compile(r"\W*(?:who(?: i|')?s (?:winning|right|ahead)|(?:am i|was i|is that|was that) (?:right|close|warm))" + _MORE, re.I)),
    ("how", re.compile(r"\b(?:how (?:does|do)\b.{0,20}\bparcel\b.{0,12}\b(?:work|go|play\w*)|(?:what (?:is|are|'s)|what'?s|explain) (?:up with )?(?:the|this|that|our) parcel(?! (?:tape|service))\b(?: (?:thing|game|about))?)", re.I), re.compile(r"\W*how does (?:it|that|this) work" + _MORE, re.I)),
)
AGAIN = re.compile(r"\W*(?:please |can i |can we |let'?s |let me |may i |ok )*(?:(?:open|unwrap|unpack) it(?: up)?|(?:(?:open|unwrap|take off|tear off) )?(?:another|one more|the next|a|the last)(?: one)? layer(?: off)?)" + _MORE, re.I)
ANOTHER = re.compile(r"\W*(?:(?:can we|let'?s|please|ok|i want|we want) )*(?:(?:have|do|open|get) )?(?:another|a new|the next|one more)(?: one| parcel)?" + _MORE, re.I)
BET = re.compile(r"\W*(?:i (?:guess|bet|think)|my guess(?: is)?|maybe) (?:it is |it'?s |there'?s |there is )?(?P<text>(?:an?|some) [\w' -]{2,40}?)(?: in it| in there)?\W*", re.I)
SAYS = {
    "spoils": ("I know it, and I say nothing. I only shake it a little:", "Nice try. My lips are petals, and they are closed. But listen:", "Not even for a biscuit. All right, once, and very quietly:"),
    "who": ("No sender. The stamp shows a duck, and the duck is looking away. I have asked it.", "Nobody knows. I have asked the gnome, and he said \"no comment\" much too quickly."),
    "score": ("Only the hat knows, and the hat is loyal. We find out when the last layer is off. 🎩", "I read all guesses out at the end, and not one minute earlier. 🎩"),
    "how": ("It has five layers of paper, and one a day comes off for all of us: \"unwrap the parcel\". Under each lies a clue. Put one guess into the hat, \"for the parcel: a cat\", and with the last layer I read them all out. 📦",),
}
LASTS = 600  # seconds in which "open it" means the parcel
THINGS = (  # sign, what it is, the words that are right, four clues from dark to bright, how it sounds, and what she says when it is out
    ("❄️", "a snow globe", r"snow ?(?:globe|ball|dome)s?", ("It has weather, and no sky.", "Somebody lives in it, and never comes out.", "It is quiet until you upset it.", "Turn it round, and it is winter."), "Swish. And then, very slowly, nothing at all.", "It has started already, look. Whoever lives in there has just put on a hat."),
    ("⏰", "an alarm clock", r"(?:alarm )?clocks?|alarms?", ("It has a face, and it never smiles.", "It works at night, and complains in the morning.", "Many have hit it. It holds no grudge.", "It knows exactly when you do not want it."), "Tick. Tick. Tick. It has noticed us.", "It says that we are late. For what, it does not say."),
    ("☂️", "an umbrella", r"umbrellas?|parasols?|brolly", ("It is thin at home and wide outside.", "It is most often left where it was last needed.", "It has ribs, and no heart.", "It only goes out in bad weather."), "Flap. Click. Something has tried to stand up, and could not.", "Indoors that is bad luck, so we all look away while I close it."),
    ("🫖", "a teapot", r"tea ?pots?|(?:tea ?)?kettles?", ("It has a nose, and smells nothing.", "It is only good company when it is warm.", "It wears a hat that must not fall off.", "It has leaves, and is no tree."), "Clink. And a small, dignified gurgle.", "It is still warm. I do not ask how, and neither do you."),
    ("🧲", "a magnet", r"magnets?", ("It is more attractive than it looks.", "It has two sides, and they do not get along with their own kind.", "Give it a spoon, and it does not give it back.", "It holds your shopping list."), "Clack. Now it is stuck to the other side of the parcel.", "My spoons have moved a little. All of them. In one direction."),
    ("🪞", "a mirror", r"(?:looking ?glass|mirror)(?:e?s)?", ("It agrees with everybody.", "It has never seen the inside of a dark room.", "It mixes up left and right, and is proud of it.", "You are in it whenever you ask who is in it."), "Shhh. And, from the inside, somebody shaking a parcel.", "There is somebody in it, and they look like very good company."),
    ("🧭", "a compass", r"compass(?:es)?", ("It trembles, and it is not afraid.", "It always has the same opinion.", "It never moves, and shows you how to.", "It is in love with the north."), "Trrrr. Something turns round, and makes up its mind.", "It points at the biscuits. It says that they are in the north."),
    ("🎈", "a balloon", r"(?:hot[- ]air |air )?balloons?", ("Most of it is not there.", "It is afraid of cactuses.", "The better it feels, the thinner its skin.", "Hold on to it, or it goes to see the ceiling."), "Squeak. Then a silence that is holding its breath.", "Do not let go of the string. I am the string."),
    ("🌵", "a cactus", r"cact(?:us(?:es)?|i)|succulents?", ("It does not like to be hugged, and forgives you if you try.", "It drinks once a month, and tells nobody.", "It is always dressed for a fight, and never begins one.", "It is green, and it has a point. Many points."), "Nothing. And then I say ow.", "It is called Gerald now. He has already forgiven all of us."),
    ("🪁", "a kite", r"(?:paper |toy )?kites?", ("It is only free as long as somebody holds it.", "It is friends with the weather that steals hats.", "It has a tail, and no legs.", "It goes up on a string."), "Rustle, rustle. It pulls at the paper, towards the window.", "It has seen the wind outside, and they know each other."),
    ("🧩", "a jigsaw puzzle", r"(?:jig ?saw )?puzzles?(?: pieces?)?|jig ?saws?", ("You get it broken, and that is right.", "It has corners, and you look for them first.", "Under the sofa there is a part of it.", "A thousand of them are one picture."), "Rattle, rattle, rattle, a thousand times. No. Nine hundred and ninety-nine.", "One piece is missing. It has been in my pocket all the time. Sorry."),
    ("🕯️", "a candle", r"candles?(?: ?sticks?)?", ("The longer it is awake, the shorter it gets.", "It cries, and it is not sad.", "It is the star of the evening when the power is out.", "One breath is enough, and it is gone."), "Thud. It has rolled over, and smells of vanilla.", "I light it, and we all look a little better at once."),
    ("🔔", "a bell", r"(?:door |sleigh |jingle )?bells?", ("It has a tongue, and only one word.", "It does not say anything until it is pushed.", "It is hollow, and everybody listens to it.", "Cats hate to wear it."), "Ding. Well. I have said nothing.", "Now everybody knows where we are. That is what it is for."),
    ("🧼", "soap bubbles", r"(?:soap )?bubbles?(?: blower| wand)?|soap", ("You make them with nothing but breath and patience.", "They are round, whoever makes them.", "They carry a whole rainbow, and no luggage.", "You must not touch them, and you will."), "Blub. Something has just stopped being there.", "One has landed on the gnome's nose. Nobody move."),
)
HEADS = ("Nobody knows who has sent it.", "It has no sender, only a stain that looks like a duck.", "On it stands: *This side up*, on all six sides.", "It has been in the corner for a while, and hums when nobody looks.")
IN_THE_HAT = ("Folded, and into the hat with it. My face says nothing.", "It is in the hat. I raised one eyebrow, and that means nothing at all.", "In the hat. I do not say warm, I do not say cold, I say thank you.")
IN_A_SERVER = "The parcel is addressed to all of you together, so it waits in a server. Ask me there. 📦"
TOMORROW = "Today's layer is off already, and the next one sticks until tomorrow. Shake it, or put a guess into the hat. 📦"
GONE = "That was another parcel. Say \"Sakura, the parcel\", and look which one is here now. 📦"
NEXT = "The last parcel is unpacked, and the post does not come twice a day. Look again tomorrow. 📦"
NOBODY = "Nobody had it right, so it stays here, on the shelf beside the gnome. He is very pleased."
NOT_IN_THE_HAT = "Only things go into the hat, and none of us. What could be *in* the parcel? 📦"


def sound(place: str, one: dict[str, Any]) -> bool:
    return bool(int(place)) and 0 <= one["what"] < len(THINGS) and isinstance(one["done"], bool) and one["number"] >= 0 and len(one["days"]) <= LAYERS and all(date.fromisoformat(each) for each in (one["came"], *one["days"])) and all(
        0 <= each < len(THINGS) for each in one["had"]) and all(int(who) and each["name"] and each["text"] and isinstance(each["name"] + each["text"], str) and each["at"] >= 0 for who, each in one["hat"].items())


def is_right(what: int, text: str) -> bool:
    """ "A snow globe!", "maybe an old clock?" The whole guess has to be it, so that nobody wins with a list."""
    plain = " ".join(re.sub(r"[^\w' -]+", " ", text.lower().replace("’", "'")).split())
    return bool(re.fullmatch(rf"(?:{_A} )*(?:{THINGS[what][2]})", plain))


def refused(text: str, names: Any = ()) -> str:
    """Why a guess cannot be read out to everybody, or nothing."""
    if why := play.not_here(text):
        return why
    if guard.is_rude(text) or play.TOUCHY.search(text) or guard.NOT_FUNNY.search(text) or feelings.is_sad(text) or "<@" in text or re.search(r"https?:|www\.|\.(?:com|net|org|gg)\b", text, re.I) or guard.names_one(text, names):
        return NOT_IN_THE_HAT
    return "" if len(text) <= LONGEST else f"One thing, please, {LONGEST} letters at most: the hat is small. 🎩"


class Parcels(Kept):
    good = staticmethod(sound)

    def at(self, place: int) -> dict[str, Any] | None:
        return self.kept.get(str(place))

    def here(self, place: int, today: date) -> dict[str, Any] | None:
        """The parcel of this server. A new one comes when there is none, but never on the day on which the last one was opened."""
        one = self.at(place)
        if one is None or one["done"] and one["days"][-1] < today.isoformat():
            had = one["had"] if one else []
            what = random.choice([each for each in range(len(THINGS)) if each not in had])
            one = {"what": what, "number": one["number"] + 1 if one else 0, "came": today.isoformat(), "days": [], "hat": {}, "had": [*had, what][-len(THINGS) // 2 :], "done": False}
            self.write({**self.kept, str(place): one})
        return None if one["done"] else one

    def may_open(self, one: dict[str, Any], today: date) -> bool:
        return not one["days"] or one["days"][-1] < today.isoformat()

    def open(self, place: int, today: date) -> dict[str, Any]:
        """One layer less. With the last one the guesses go: they are in the answer, and nowhere else."""
        one = self.kept[str(place)]
        new = {**one, "days": [*one["days"], today.isoformat()]}
        new["done"] = len(new["days"]) == LAYERS
        self.write({**self.kept, str(place): {**new, "hat": {}} if new["done"] else new})
        return new

    def guess(self, place: int, who: int, name: str, text: str, now: float) -> bool:
        """One for each. A new one takes the place of the old one, and its time. False when the hat is full."""
        one = self.kept[str(place)]
        if str(who) not in one["hat"] and len(one["hat"]) >= MOST:
            return False
        self.write({**self.kept, str(place): {**one, "hat": {**one["hat"], str(who): {"name": name[:40] or "?", "text": text, "at": now}}}})
        return True

    def tidy(self, today: date) -> None:
        """A parcel that nobody has touched for three weeks goes back. After an open one only the number stays as long, so that the next one is another."""
        self.only({place: one for place, one in self.kept.items() if (today - date.fromisoformat(one["days"][-1] if one["days"] else one["came"])).days <= RESTS})

    def leave(self, who: int) -> None:
        self.only({place: {**one, "hat": {each: guess for each, guess in one["hat"].items() if each != str(who)}} for place, one in self.kept.items()})


def meant(text: str, just_now: bool) -> str:
    """What somebody wants to know about the parcel that is here. `just_now`: it was spoken of a moment ago, so "it" is enough."""
    return next((what for what, named, alone in QUESTIONS if len(text) < 120 and (named.search(text) or just_now and alone.fullmatch(text))), "")


def known(one: dict[str, Any]) -> str:
    """For the model, which was not there. What is in a closed one it does not learn, so it cannot let it slip."""
    if one["done"]:
        return f"In this channel all of them have just finished unpacking a parcel together, a game over days. {THINGS[one['what']][1].capitalize()} was in it."
    return f"In this channel they unpack a parcel together, a game over days: {len(one['days'])} of {LAYERS} layers are off. Nobody here knows what is in it, you do not say anything about its inside. A real parcel that somebody tells you of is another one."


def page(one: dict[str, Any], today: date) -> str:
    clues, many = THINGS[one["what"]][3][: len(one["days"])], len(one["hat"])
    left = LAYERS - len(one["days"])
    lines = [f"📦 **A parcel for all of you.** {HEADS[one['number'] % len(HEADS)]}", *(f"{'▪️' if number < len(clues) else '🔸'} {clue}" for number, clue in enumerate(clues, 1))]
    waits = "Whoever presses first takes the first layer off." if not clues else ("The next" if left > 1 else "The **last**") + " layer comes off tomorrow." if one["days"][-1] == today.isoformat() else "Today's layer is still on." if left > 1 else "Today the **last** layer comes off, and then we all see it."
    hat = f" In the hat: {many} {'guess' if many == 1 else 'guesses'}, read out at the end." if many else ""
    return "\n".join([*lines, f"-# {left} {'layer' if left == 1 else 'layers'} of paper left, one a day. {waits}{hat}"])


def shaken(one: dict[str, Any]) -> str:
    return THINGS[one["what"]][4]


def out(one: dict[str, Any], clean: Any = str) -> str:
    """The last paper is off: what it is, who knew it, and what else was in the hat."""
    sign, what, _words, _clues, _sound, says = THINGS[one["what"]]
    hat = sorted(one["hat"].values(), key=lambda each: each["at"])
    right, wrong = [each for each in hat if is_right(one["what"], each["text"])], [each for each in hat if not is_right(one["what"], each["text"])]
    names = [f"**{clean(each['name'])}**" for each in right]
    won = NOBODY if not right else f"{names[0]} knew it{' first' if len(names) > 1 else ''}, and takes it home." + (f" {post.and_all(names[1:])} knew it, too, and may visit it." if names[1:] else "")
    shown = "; ".join(f"“{clean(each['text'])}” ({clean(each['name'])})" for each in wrong[:12])
    return "\n".join([f"📦 The last paper is off, and it is … **{what}**! {sign}", says, won, *([f"Also in the hat: {shown}. I would have liked {'that' if len(wrong) == 1 else 'every one of them'}, too."] if wrong else [])])


def aloud(one: dict[str, Any]) -> str:
    """For her voice: how it sounds, and the newest clue."""
    clues = THINGS[one["what"]][3][: len(one["days"])]
    return f"Quiet, please. I am shaking it. … {shaken(one)}" + (f" … And on the paper it says: {clues[-1]}" if clues else "")
