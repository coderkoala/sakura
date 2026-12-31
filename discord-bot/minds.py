"""One thought: everybody writes a word in secret, and she shows them all at once. Then each looks for the word that lies between them, again and again, until they write the same. It takes a few minutes, and lives in memory only."""

import re
import secrets
from collections import Counter
from dataclasses import dataclass, field
from typing import Any

import guard
import play
import post

from brain import Few

ASKED = re.compile(r"\W*(?:please |let'?s |let us |can we |shall we |we (?:want to|could) |i want to )*(?:(?:play|start|try|do) )?(?:(?:a (?:round|game) of |the game )?(?:one thought|same thought|the same thought|mind ?meld|mind ?reading|(?:two|great) minds)|(?:think (?:of )?the same(?: (?:thing|word|thought))?)|read each other'?s? (?:minds?|thoughts?))(?: (?:game|together|with me|with us|please|again|now))*\W*", re.I)
ROUNDS, LONG, PEOPLE = 8, 30, 8  # rounds until she gives up, letters of a word, people in one game
IN_A_SERVER = "One thought in two heads: for that I need two heads. Say it in a server. 🧠"
GONE = "That thought has flown away. Say \"Sakura, one thought\", and we begin a new one. 🧠"
TOO_LATE = "The words are on the table already, and yours came a blink too late. Press **My word** once more, for the next round. 🧠"
TOO_FEW = "One word alone is no meeting. Wait for a second one. 🧠"
FULL = "Eight heads are enough for one thought. The next one is yours. 🧠"
USED = "That word was on the table already. Look for a new one, between the last ones. 🧠"
A_WORD = f"One word, or two that belong together, {LONG} letters at most. A thing, an animal, anything. 🧠"
NO_PEOPLE = "No names of anybody here, please. Think of a thing. 🧠"
IT_IS_YOU = "Only those who gave a word can show them. Put yours in first. 🧠"
FAR = ("I can see both of you from here, and you cannot see each other.", "Hm. There is an ocean between those. Somebody has to swim.", "I would have said porridge. Nobody asks me.", "That is not a thought, that is a road trip.", "Interesting. The tree has just put its head in its leaves.", "I hear two radios.")
NEAR = ("Warmer. I felt something crackle.", "The petals are standing on end.", "You are walking round the same house now. One of you has to find the door.", "Do not look at each other. All right, look.")
ONE = ("I had goose bumps, and I have no skin.", "I shall have to keep an eye on you two heads.", "Somebody has left a door open between your heads. Lovely draught.", "I felt it before you wrote it. Prove me wrong.")
NEVER = "Eight rounds, and the words still walk past each other. That is no defeat: whoever thinks the same all the time needs only one chair. 🌸"


@dataclass
class Thought:
    words: dict[int, tuple[str, str]] = field(default_factory=dict)  # of this round, by person: their name and their word
    before: list[dict[int, tuple[str, str]]] = field(default_factory=list)  # the rounds that were shown
    over: str = ""  # "one" or "never"
    id: str = field(default_factory=lambda: secrets.token_hex(4))


def plain(text: str) -> str:
    """The word as it is compared: "The Clouds!" and "cloud" are one thought."""
    words = re.findall(r"\w+", re.sub(r"^\W*(?:an?|the|some|my)\s+", "", text.lower()))
    whole = "".join(words)
    return re.sub(r"(?<=\w\w[^s])s$", "", re.sub(r"(?<=(?:ch|sh|ss|.x))es$", "", re.sub(r"(?<=\w\w)ies$", "y", whole)))


def refused(text: str, names: Any = ()) -> str:
    if why := play.not_here(text):
        return why
    if len(text) > LONG or not 1 <= len(re.findall(r"\w+", text)) <= 3 or not plain(text) or re.search(r"[<>@/\n]|\w[.]\w", text):
        return A_WORD
    if guard.is_rude(text) or play.TOUCHY.search(text) or guard.NOT_FUNNY.search(text):
        return guard.NOT_HERE
    return NO_PEOPLE if guard.names_one(text, names) else ""


class Minds:
    def __init__(self) -> None:
        self.rounds: dict[int, Thought] = Few()  # by channel

    def begin(self, channel: int) -> Thought:
        self.rounds[channel] = one = Thought()
        return one

    def at(self, channel: int, which: str) -> Thought | None:
        one = self.rounds.get(channel)
        return one if one is not None and one.id == which and not one.over else None

    def put(self, one: Thought, who: int, name: str, text: str) -> str:
        """Why it does not count, or nothing. A second word takes the place of the first. When all who played last time have written, the words are shown."""
        if who not in one.words and len(one.words) >= PEOPLE:
            return FULL
        if any(plain(text) == plain(word) for each in one.before for _name, word in each.values()):
            return USED
        one.words[who] = name, text
        if one.before and len(one.words) > 1 and one.before[-1].keys() <= one.words.keys():
            self.show(one)
        return ""

    def show(self, one: Thought) -> bool:
        """All words on the table. False when there are too few."""
        if len(one.words) < 2:
            return False
        one.before, one.words = [*one.before, one.words], {}
        many = Counter(plain(word) for _name, word in one.before[-1].values()).most_common(1)[0][1]
        one.over = "one" if many * 2 > len(one.before[-1]) else "never" if len(one.before) >= ROUNDS else ""  # with three or more, most of them are enough
        return True

    def leave(self, who: int) -> None:
        for one in self.rounds.values():
            one.words.pop(who, None)
            one.before = [{each: said for each, said in shown.items() if each != who} for shown in one.before]
            one.before = [shown for shown in one.before if shown]


def winners(one: Thought) -> tuple[list[str], str]:
    """Who had the same word, and which."""
    last = list(one.before[-1].values()) if one.before else []
    if not last:
        return [], ""
    best = Counter(plain(word) for _name, word in last).most_common(1)[0][0]
    same = [(name, word) for name, word in last if plain(word) == best]
    return [name for name, _word in same], same[0][1]


def page(one: Thought, clean: Any = str) -> str:
    rows = [f"{number}. " + " · ".join(f"{clean(name)}: **{clean(word)}**" for name, word in shown.values()) for number, shown in enumerate(one.before, 1)]
    if one.over == "one":
        names, word = winners(one)
        who = f"{clean(post.and_all(names))} {'both' if len(names) == 2 else 'all'} wrote **{clean(word)}**, in round {len(one.before)}." if len(names) > 1 else ""  # somebody may have asked to be forgotten
        return "\n".join([f"🧠 **One thought!** {who}", *rows, f"-# {ONE[int(one.id, 16) % len(ONE)]}"])
    if one.over:
        return "\n".join(["🧠 **One thought**, nearly.", *rows, NEVER])
    waits = f"-# In already: {clean(post.and_all([name for name, _word in one.words.values()]))}. Nobody sees the words before all are shown." if one.words else "-# Nobody sees your word before all are shown."
    if not one.before:
        return "\n".join(["🧠 **One thought.** Each of you writes a word in secret, any word. Then I show them all, and you look for the word that lies between them, until you write the same.", waits])
    last, spread = one.before[-1].values(), len({plain(word) for _name, word in one.before[-1].values()}) < len(one.before[-1])
    lines = NEAR if spread or len(one.before) > 3 else FAR
    between = post.and_all([f"**{clean(word)}**" for word in dict.fromkeys(word for _name, word in last)])
    return "\n".join(["🧠 **One thought**", *rows, lines[(int(one.id, 16) + len(one.before)) % len(lines)], f"What lies between {between}? Write it, and think of what the others will write.", waits])
