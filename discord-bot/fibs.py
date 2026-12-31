"""The hat of fibs: a true and very odd sentence without its end. Everybody writes an end that sounds true, all go into the hat with the real one, and then you guess. One page, which is changed and never sent again.

A round lives until she is restarted. Kept is only which sentences had their turn in a server."""

import random
import re
import secrets
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import bingo
import guard
import play
from brain import Few, Kept

ASKED = re.compile(r"\W*(?:(?:please |can we |let'?s |i want to |we want to )?(?:start|play|open|begin|do|get|bring|show(?: us)?) )?(?:(?:a |the |another |your |one more )?(?:(?:round|game) of )?(?:hat of (?:fibs|lies)|fibs|fibbing|fibbers['’]? hat|fib game)|let'?s (?:all )?fib|who (?:fibs|lies) (?:the )?best)(?: (?:please|again|with us|now|together))*\W*", re.I)
FACTS = (  # the sentence, its true end, and what she puts into the hat herself
    ("A group of flamingos is called a ____.", "flamboyance", "gossip"), ("Wombats leave droppings in the shape of ____.", "cubes", "little stars"), ("The national animal of Scotland is the ____.", "unicorn", "otter"),
    ("In Switzerland you may not keep just one ____, because it would be lonely.", "guinea pig", "goldfish bowl"), ("Some sea otters fall asleep holding ____.", "each other's paws", "a flat stone"), ("The man who designed the Pringles can had some of his ashes buried in ____.", "a pringles can", "a potato field"),
    ("Bubble wrap was invented as ____.", "wallpaper", "a raincoat"), ("The first thing ever sold by its barcode was a pack of ____.", "chewing gum", "light bulbs"), ("The dot over the letter i is called a ____.", "tittle", "crumb"), ("Before there were rubber erasers, people rubbed out pencil with ____.", "bread", "candle wax"),
    ("A penguin in the zoo of Edinburgh holds the Norwegian rank of ____.", "general", "postmaster"), ("In 1932 the Australian army went out with machine guns against ____, and lost.", "emus", "a sandstorm"), ("The shortest war in history lasted about ____.", "forty minutes", "one lunch break"), ("Oxford University is older than ____.", "the aztec empire", "the word \"university\""),
    ("On Venus, a day is longer than ____.", "a year", "a human life"), ("To a botanist a banana is a berry, and a ____ is not.", "strawberry", "grape"), ("The plastic tip at the end of a shoelace is called an ____.", "aglet", "ankle pin"), ("In 1474 the city of Basel put a ____ on trial for laying an egg.", "rooster", "baker"),
    ("The Scots have more than four hundred words for ____.", "snow", "\"maybe\""), ("In summer the Eiffel Tower is up to fifteen centimetres ____.", "taller", "to the left"), ("In winter the eyes of reindeer turn ____.", "blue", "inwards"), ("Nintendo began in 1889 as a maker of ____.", "playing cards", "umbrellas"),
    ("The first computer mouse was made of ____.", "wood", "a sardine tin"), ("The first webcam watched a ____.", "coffee pot", "parking space"), ("In the 1830s ketchup was sold as ____.", "medicine", "red paint"), ("Until 1920 one of the sports at the Olympic Games was ____.", "tug of war", "hat throwing"),
    ("Until 1948 you could win an Olympic medal for ____.", "painting", "whistling"), ("Sharks are older than ____.", "trees", "the moon"), ("Some penguins win the heart of another with a ____.", "pebble", "slow bow"), ("In their necks giraffes have as many bones as ____.", "humans", "a snake has teeth"),
    ("The Japanese island Okunoshima is full of wild ____.", "rabbits", "peacocks"), ("The longest flight of a chicken on record lasted ____.", "thirteen seconds", "one whole afternoon"), ("Bees can learn to recognise human ____.", "faces", "voices"), ("For almost twenty years the honorary mayor of Talkeetna in Alaska was a ____.", "cat", "snowman"),
    ("The sign # is also called an ____.", "octothorpe", "eightling"), ("The smell of rain on dry ground is called ____.", "petrichor", "terravine"), ("The word \"muscle\" comes from the Latin for ____.", "little mouse", "wet rope"), ("Butterflies taste with their ____.", "feet", "wings"),
    ("The blood of an octopus is ____.", "blue", "sweet"), ("Cats cannot taste ____.", "sweet things", "their own fur"), ("The pupils of a goat are ____.", "rectangular", "never both open"), ("Tiny animals called tardigrades are also known as water ____.", "bears", "librarians"),
)
LONG = 60  # letters of an ending
PEOPLE = 8  # endings in one hat
GONE = "That hat is empty by now. Say \"Sakura, the hat of fibs\", and I fill a new one. 🎩"
TRUE = "Psst. That is the true one! It is in the hat already. Tell nobody, and give me a fib. 🤫"
SAME = "Somebody had that thought already. Another one? 🎩"
SHORTER = f"Shorter, please: a good fib has at most {LONG} letters. 🎩"
NO_PEOPLE = "No real people, please. An invented goose is always welcome. 🪿"
OWN = "That one is yours. I admire the confidence. Pick another. 😌"
TOO_FEW = "Two of you have to put something in first, or everybody knows whose it is. 🎩"
NO_VOTES = "Two of you should guess first. 🎩"
FULL = "The hat is full. Guess instead! 🎩"
HER = 0  # who wrote her own ending


def told_sound(place: str, one: dict[str, Any]) -> bool:
    return bool(int(place)) and isinstance(one["told"], list) and all(isinstance(each, int) for each in one["told"])


def plain(text: str) -> str:
    return " ".join(re.findall(r"\w+", re.sub(r"^\W*(?:an?|the)\s+", "", text.lower())))


def tidied(text: str, sentence: str) -> str:
    """All endings look alike, so that no capital letter gives one away. An "a" that stands in the sentence already goes."""
    text = " ".join(text.split()).strip(" .!?…_").lower()
    return re.sub(r"^(?:an?|the)\s+", "", text) if re.search(r"\b(?:an?|the) ____", sentence) else text


@dataclass
class Round:
    fact: int
    ends: dict[int, tuple[str, str]] = field(default_factory=dict)  # by person: their name, and what they wrote
    order: list[int] = field(default_factory=list)  # whose ending has which number, once it is read out. TRUTH is the real one
    guesses: dict[int, tuple[str, int]] = field(default_factory=dict)  # by person: their name, and whose ending they took
    points: dict[int, tuple[str, int]] = field(default_factory=dict)  # goes on to the next sentence
    over: bool = False
    before: str = ""  # the last sentence with its true end, for whoever looks up too late
    id: str = field(default_factory=lambda: secrets.token_hex(4))


TRUTH = -1


class Fibs(Kept):
    good = staticmethod(told_sound)

    def __init__(self, path: Path):
        super().__init__(path)
        self.rounds: dict[int, Round] = Few()  # by channel

    def begin(self, place: int, channel: int, points: dict[int, tuple[str, int]] | None = None) -> Round:
        """A sentence that this server has not had yet, or all of them once more."""
        told = self.kept.get(str(place), {}).get("told", [])
        fresh = [number for number in range(len(FACTS)) if number not in told]
        fact = random.choice(fresh or range(len(FACTS)))
        self.write({**self.kept, str(place): {"told": [*(told if fresh else []), fact]}})
        last = self.rounds.get(channel)
        before = FACTS[last.fact][0].replace("____", FACTS[last.fact][1]) if last is not None and last.over else ""
        self.rounds[channel] = one = Round(fact, {HER: ("Sakura", FACTS[fact][2])}, points=dict(points or {}), before=before)
        return one

    def at(self, channel: int, which: str) -> Round | None:
        one = self.rounds.get(channel)
        return one if one is not None and one.id == which else None

    @staticmethod
    def refused(one: Round, who: int, text: str, names: set[str]) -> str:
        """Why an ending cannot go into the hat, or nothing."""
        if one.order:
            return FULL
        sentence, true, _hers = FACTS[one.fact]
        ending = tidied(text, sentence)
        if plain(ending) == plain(true) or len(plain(true)) > 3 and re.search(rf"\b{re.escape(plain(true))}\b", plain(ending)):
            return TRUE  # before the insults: a guinea pig is one, and so is a tug of war
        if why := play.not_here(text) or (guard.NOT_HERE if guard.BAD.search(text) or play.TOUCHY.search(text) or bingo.SORE.search(text) else ""):
            return why
        if "<@" in text or re.search(r"https?:|www\.|\.(?:com|net|org|gg)\b", text, re.I) or any(re.search(rf"(?<!\w){re.escape(each)}(?!\w)", text, re.I) for each in names if len(each) > 1):
            return NO_PEOPLE
        if not 0 < len(ending) <= LONG:
            return SHORTER
        if any(plain(ending) == plain(each) for whose, (_name, each) in one.ends.items() if whose != who):
            return SAME
        return FULL if who not in one.ends and len(one.ends) > PEOPLE else ""

    @staticmethod
    def put(one: Round, who: int, name: str, text: str) -> None:
        one.ends[who] = (name, tidied(text, FACTS[one.fact][0]))

    @staticmethod
    def read(one: Round) -> bool:
        """Mixes the hat. Two of them must have put something in."""
        if len(one.ends) < 3:
            return False
        if not one.order:
            one.order = random.sample([*one.ends, TRUTH], len(one.ends) + 1)
        return True

    @staticmethod
    def guess(one: Round, who: int, name: str, number: int) -> str:
        """Empty when it counts. They may change their mind until the truth is out."""
        if one.over or not 0 <= number < len(one.order):
            return GONE
        if one.order[number] == who:
            return OWN
        one.guesses[who] = (name, one.order[number])
        return ""

    @staticmethod
    def all_in(one: Round) -> bool:
        """Whether everybody who wrote something has guessed."""
        return len(one.guesses) > 1 and all(who in one.guesses for who in one.ends if who != HER)

    @staticmethod
    def tell(one: Round) -> bool:
        """The truth, and a point for whoever knew it, and one for each who fell for a fib."""
        if one.over or len(one.guesses) < 2:
            return one.over
        one.over = True
        for who, (name, whose) in one.guesses.items():
            winner, called = (who, name) if whose == TRUTH else (whose, one.ends[whose][0])
            one.points[winner] = (called, one.points.get(winner, ("", 0))[1] + 1)
        return True

    def leave(self, who: int) -> None:
        """What they wrote stays in a running hat, or the numbers would no longer fit, but without a name."""
        for one in self.rounds.values():
            if who in one.ends:
                one.ends[who] = ("somebody", one.ends[who][1])
            one.guesses.pop(who, None)
            one.points.pop(who, None)


def page(one: Round, clean: Any = str) -> str:
    """The hat as it is now. One message from the first ending to the last point."""
    sentence, true, _hers = FACTS[one.fact]
    head = f"🎩 **The hat of fibs**\n> {sentence}"
    if not one.order:
        writers = ", ".join(clean(name) for who, (name, _text) in one.ends.items() if who != HER)
        return f"{head}\nThis is true, and its end is missing. Write one that the others will believe. The real one is in the hat, and a fib of mine as well.\nIn the hat: {writers or 'nobody yet'}" + (f"\n-# Last time: {one.before}" if one.before else "")
    ending = lambda whose: true if whose == TRUTH else one.ends[whose][1]  # noqa: E731
    if not one.over:
        listed = "\n".join(f"**{number}.** {clean(ending(whose))}" for number, whose in enumerate(one.order, 1))
        return f"{head}\n{listed}\nWhich one is true? A point if you find it, and a point for each of you who falls for your fib.\nGuessed: {', '.join(clean(name) for name, _whose in one.guesses.values()) or 'nobody yet'}"
    fell = {whose: [clean(name) for name, took in one.guesses.values() if took == whose] for whose in one.order}
    lines = [f"✅ **{true}**: {', '.join(fell[TRUTH]) or 'nobody knew it'}"]
    lines += [f"{'🌸' if whose == HER else '🎭'} {clean(one.ends[whose][1])}, by {'me' if whose == HER else clean(one.ends[whose][0])}" + (f": fooled {', '.join(fell[whose])}" if fell[whose] else "") for whose in sorted((each for each in one.order if each != TRUTH), key=lambda each: -len(fell[each]))]
    score = ", ".join(f"{'I' if who == HER else clean(name)} {points}" for who, (name, points) in sorted(one.points.items(), key=lambda pair: -pair[1][1]))
    return f"{head}\n" + "\n".join(lines) + f"\nPoints: {score}"
