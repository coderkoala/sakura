"""A story with holes: whoever presses gives one word without knowing what for, and after three minutes at most she reads the story out. Only in memory: nothing of it is kept."""

import asyncio
import contextlib
import logging
import random
import re
import secrets
import time
from typing import Any

import discord

import bingo
import guard
import play
from widgets import NOBODY, ForFriends, OneText, whisper

log = logging.getLogger("bot")
SECONDS, BEAT, EACH = 180.0, 5.0, 3  # how long she waits for words, how long between two parts of the story, words from one person
ASKS = re.compile(r"\W*(?:(?:please |can we |let'?s |i want to |we want to )?(?:start|play|begin|do|(?:tell|give) (?:me|us)|write) )?(?:a |the |another |one more )?(?:(?:story|stories) with (?:the )?(?:holes|gaps|blanks)|(?:fill|fill in) the (?:holes|gaps|blanks)|mad ?libs?)(?: (?:please|again|with us|now))*\W*", re.I)
IN_A_SERVER = "For that I need several people who do not know what the others wrote. Ask me in a server. 🕳️"
NOT_FUNNY = re.compile(r"\b(?:cancer|tumou?rs?|(?:ill|sick)ness|diseases?|covid|funerals?|corpses?|graves?|blood\w*|guns?|rifles?|bullets?|knif\w+|bombs?|terror\w*|hitler|nazis?|slaves?|refugees?|murder\w*|rap(?:e|es|ed|ist)|prostitut\w*|penis\w*|dicks?|vagina\w*|boobs?|tits?|breasts?|arse\w*|ass(?:hole)?|porn\w*|nudes?|orgasms?|moan\w*|condoms?|dildos?|jews?|jewish|hindus?|christians?|buddhists?|gays?|lesbians?|trans)\b", re.I)  # with a story around it that nobody chose
KINDS = {  # what she asks for, an example, whether it is a whole sentence, and what she takes when nobody gives her one
    "animal": ("An animal", "goose", False, ("hedgehog", "goose", "moth", "llama")),
    "kitchen": ("Something from a kitchen", "sieve", False, ("sieve", "egg timer", "wooden spoon", "lid without a pot")),
    "pocket": ("Something that fits in a pocket", "button", False, ("button", "bus ticket", "half a biscuit", "paper clip")),
    "food": ("Something to eat", "pancakes", False, ("cold pancakes", "soup", "toast", "pickles")),
    "colour": ("A colour", "mint green", False, ("mint green", "beige", "a sort of purple")),
    "job": ("A job", "plumber", False, ("lighthouse keeper", "plumber", "piano tuner")),
    "number": ("A number", "17", False, ("17", "4 and a half", "300")),
    "noise": ("A noise", "plop", False, ("plop", "honk", "fffft")),
    "door": ("What do you say when the doorbell rings?", "I am not here", True, ("I am not here", "One moment, I am a lamp", "Is it the pizza?")),
    "excuse": ("An excuse for being late", "The bus was a swan", True, ("The bus was a swan", "My shoes had other plans", "It was still yesterday at my place")),
    "film": ("A film that does not exist", "The Return of the Spoon", True, ("The Return of the Spoon", "Two Chairs in Autumn", "Fast and Slightly Damp")),
    "rule": ("A rule for guests", "No dancing on the soup", True, ("No dancing on the soup", "Hats sleep outside", "Whoever yawns does the dishes")),
}
STORIES = (
    ("The Night Train", "At midnight the train stopped, although there was no station. Outside stood a {animal} with a suitcase.", "The conductor asked for a ticket. The {animal} looked for a long time, and then handed over a {pocket}. “Seat {number},” said the conductor. “It is the one that smells of {food}.”",
     "In the morning the seat was empty. Only a note was left: “{excuse}.” The {pocket} is valid until Friday."),
    ("The Museum Robbery", "Somebody broke into the museum and stole nothing. Instead, there was one thing too many: a {kitchen}, on a velvet cushion.", "“Worth {number} million,” said the expert, who was really a {job}. The alarm went {noise}, and everybody clapped, because they thought it was part of the art.",
     "Today it hangs between two kings, freshly painted, in {colour}. Visitors cry in front of it. The {kitchen} is wanted back in its kitchen."),
    ("The New Neighbour", "The new neighbour moved in on a Tuesday, with forty boxes and a {animal}. I rang the bell. From inside somebody called: “{door}!”", "On the door hung a sign: “{rule}.” Behind it something went {noise}, and then, more politely, {noise} again.",
     "We are friends now. On Sundays there is {food}. The {animal} does the accounts."),
    ("The Film Night", "The cinema had only one film left: “{film}”. It lasted {number} hours, and the main part was played by a {kitchen}.", "In the second half the {kitchen} looked into the sunset and whispered: “{excuse}.” Nobody in the hall was breathing. Somebody dropped their {food}.",
     "It won every prize there is. In the second part, they say, it can speak French."),
    ("The Job Interview", "“And why do you want to be a {job}?” asked the lady behind the desk. The {animal} put its hat on its knees and thought.", "“{door},” it said at last. The lady wrote that down and underlined it. Then she opened a drawer, took out a {pocket}, and pushed it across the desk without a word.",
     "It starts on Monday. The uniform is {colour}. The {animal} has already bought a mug."),
    ("The Royal Visit", "The queen of a very small country came to tea. She brought {number} trumpeters and a {pocket} on a silver plate.", "“At home we have one law,” she said. “{rule}.” Everybody nodded. At that moment the teapot went {noise}, and the whole court lay down flat, as is the custom.",
     "She stayed for a week. Her crown still hangs in the hall. It is made of {food}, and it is getting smaller."),
    ("The Lost Luggage", "At the airport one suitcase went round and round. It was {colour}, and every few minutes it went {noise}.", "A {job} was called to open it. Inside lay a {kitchen}, folded very neatly, and a letter: “{excuse}. Please feed it twice a day.”",
     "Nobody ever came to fetch it. It has its own trolley now, and a window with a view of the runway."),
    ("The Space Mission", "Rocket number {number} had one passenger: a {animal}, in a suit of {colour}. The whole world was watching.", "“Say something for history,” begged the ground station. It crackled. Then came the first words from up there: “{door}.”",
     "The flag on the moon is really a {kitchen}. From the earth you cannot see it. The {animal} waves every evening."),
    ("The Secret Society", "They meet on the last Thursday of the month, behind the bakery. The password is “{film}”. Whoever forgets it must eat {food}, standing.", "Their leader is a {job} by day. Their treasure is a {pocket}, which nobody may look at for longer than {number} seconds.",
     "What do they want? Nobody knows. In the minutes of the last meeting there is only one line: “We forgot again.”"),
    ("The Weather Report", "“Tomorrow it will rain {food},” said the weatherman, and he did not blink. “Towards evening there will be a {animal} from the west.”", "People laughed. At six o'clock the sky turned {colour}. At seven it went {noise}. At eight nobody was laughing, and everybody was holding a plate.",
     "The city has a new rule since then: “{rule}.” The weatherman has been promoted. He still does not blink."),
)


def names_in(story: tuple[str, ...]) -> list[str]:
    """The holes of a story, in the order in which they come."""
    return list(dict.fromkeys(re.findall(r"{(\w+)}", " ".join(story[1:]))))


def filled(story: tuple[str, ...], words: dict[str, str], mark: str = "{}") -> list[str]:
    """The title and the parts with the words in their holes, and "an" where it has to be."""
    parts = [re.sub(r"\b([Aa]) (?=\{(\w+)\})", lambda each: f"{each[1]}{'n' if words[each[2]][:1].lower() in tuple('aeiou') else ''} ", part) for part in story[1:]]
    return [story[0], *(part.format(**{hole: mark.format(word) for hole, word in words.items()}) for part in parts)]


class Told:
    """A story that was told in a channel, so that she can read it by the fire. In memory only."""

    def __init__(self, story: tuple[str, ...], words: dict[str, tuple[int, str]]):
        self.story, self.words, self.at = story, words, time.time()

    def leave(self, who: int) -> None:
        self.words = {hole: (0, random.choice(KINDS[hole][3])) if each[0] == who else each for hole, each in self.words.items()}

    def parts(self) -> list[str]:
        return filled(self.story, {hole: word for hole, (_who, word) in self.words.items()})


def plain(kind: str, text: str) -> str:
    """The word as it fits into a sentence, or nothing when it is too long."""
    text = re.sub(r"<[^>]*>|https?://\S*|[\[\]`*_|~\\“”\"<>]", "", " ".join(text.split())).strip(" .!?,;:")
    if KINDS[kind][2]:
        return text if len(text) <= 80 else ""
    text = re.sub(r"^(?:an?|the|my|your|our|some) (?=\S)", "", text, flags=re.I)
    return text if len(text) <= 30 and len(text.split()) <= 4 else ""


class Holes(ForFriends):
    """One story in one channel. Everybody known may press, nobody sees the story or a word of the others."""

    def __init__(self, bot: Any, place: int, channel: int = 0):
        super().__init__(bot)
        self.place, self.channel, self.story = place, channel, play.pick(STORIES)
        self.open, self.words, self.asked = names_in(self.story), {}, {}  # words: hole -> who, their name, the word. asked: who -> hole
        random.shuffle(self.open)
        self.number, self.ends = secrets.token_hex(4), int(discord.utils.utcnow().timestamp() + SECONDS)
        self.page: Any = None
        self.give.custom_id = f"holes:{self.number}:word"  # after a restart `on_interaction` knows by this name that the story is gone

    async def on_error(self, interaction: discord.Interaction, error: Exception, _item: Any) -> None:
        await self.bot.anywhere.failed(interaction, error)

    def text(self) -> str:
        full = len(self.words)
        who = dict.fromkeys(name for _who, name, _word in self.words.values())
        return (f"🕳️ **A story with holes.** I have written one, and {len(self.open)} words are missing. Press, and give me one. What for? You will see.\n"
                f"{'🟣' * full}{'⚪' * (len(self.open) - full)}{' ' + ', '.join(who) if who else ''}\n-# I read it out when all are in, or <t:{self.ends}:R>")

    def hole_for(self, who: int) -> str:
        """The same one until they have filled it, and if possible none that somebody else is thinking about."""
        free = [each for each in self.open if each not in self.words]
        if self.asked.get(who) in free:
            return self.asked[who]
        taken = {hole for each, hole in self.asked.items() if each != who}
        return next((each for each in free if each not in taken), free[0] if free else "")

    def refused(self, who: int, name: str, text: str) -> str:
        """Why a word cannot go in, or nothing."""
        if why := play.not_here(text) or (guard.NOT_HERE if guard.BAD.search(text) or play.TOUCHY.search(text) or bingo.SORE.search(text) or NOT_FUNNY.search(text) else ""):
            return why
        people = {self.bot.settings.owner_name, name, *(each for seen in self.bot.day.seen for each in seen[3].values())}
        if "<@" in text or bingo.KIN.search(text) or any(re.search(rf"\b{re.escape(each)}\b", text, re.I) for each in people if len(each) > 1):
            return "No people, please: I know what happens in the story, and they do not. 🤫"
        return ""

    @discord.ui.button(label="Give a word", emoji="✏️", style=discord.ButtonStyle.primary)
    async def give(self, interaction: discord.Interaction, _button: Any) -> None:
        who = interaction.user.id
        if self.is_finished() or not (hole := self.hole_for(who)):
            return await whisper(interaction, "All the holes are full. Listen! 📖")
        if sum(each[0] == who for each in self.words.values()) >= EACH:
            return await whisper(interaction, f"You gave {EACH} already. Leave a hole for the others. 🌸")
        self.asked[who] = hole

        async def put(sent: discord.Interaction, text: str) -> None:
            await self.put(sent, hole, text)

        await interaction.response.send_modal(OneText(KINDS[hole][0], f"For example: {KINDS[hole][1]}", put))

    async def put(self, interaction: discord.Interaction, hole: str, text: str) -> None:
        if not await self.bot.anywhere.is_known(interaction):
            return
        who, name = interaction.user.id, guard.name(interaction.user.display_name)
        if self.is_finished():
            return await whisper(interaction, "Too late, I am reading already. 📖")
        if why := self.refused(who, name, text):
            return await whisper(interaction, why)
        if not (word := plain(hole, text)):
            return await whisper(interaction, "That does not fit into the hole. A few words at most, please. ✏️")
        if hole in self.words:
            return await whisper(interaction, "Somebody was faster with that one. Press again, there may be another. ✏️")
        if sum(each[0] == who for each in self.words.values()) >= EACH:
            return await whisper(interaction, f"You gave {EACH} already. Leave a hole for the others. 🌸")
        self.words[hole] = (who, name, word)
        self.asked.pop(who, None)
        if len(self.words) == len(self.open):
            self.stop()
        await interaction.response.edit_message(content=self.text(), view=None if self.is_finished() else self, allowed_mentions=NOBODY)

    def leave(self, who: int) -> None:
        """Somebody wants to be forgotten: their words go, too."""
        self.words = {hole: each for hole, each in self.words.items() if each[0] != who}

    def told(self) -> list[str]:
        """The parts of the story, and at the end whose words they were."""
        clean = discord.utils.escape_markdown
        given = {hole: each for hole, each in self.words.items() if self.bot.allowlist.allows(each[0])}
        words = {hole: given[hole][2] if hole in given else random.choice(KINDS[hole][3]) for hole in self.open}
        title, *parts = filled(self.story, {hole: clean(word) for hole, word in words.items()}, "**{}**")
        self.bot.told[self.channel] = Told(self.story, {hole: (given[hole][0] if hole in given else 0, word) for hole, word in words.items()})
        thanks: dict[str, list[str]] = {}
        for hole in names_in(self.story):
            thanks.setdefault(clean(given[hole][1]) if hole in given else "me", []).append(clean(words[hole]))
        return [f"📖 **{title}**\n{parts[0]}", *parts[1:], "-# With words from " + " · ".join(f"{who}: {', '.join(each)}" for who, each in thanks.items()) + "\n-# \"Sakura, read it to us\", and I read it by the fire, with my voice 🔥"]

    async def run(self, channel: Any) -> None:
        """Waits for the words, and reads the story out in parts, so that it is fun for whoever only reads."""
        try:
            try:
                await asyncio.wait_for(self.wait(), SECONDS)
            except asyncio.TimeoutError:
                self.stop()
            if not self.words:
                return await self.becomes("🕳️ Nobody gave me a word, so the story has gone to bed. It was tired anyway.")
            await self.becomes(f"🕳️ The holes are full. {'🟣' * len(self.open)}")
            *parts, thanks = self.told()
            sent = await channel.send(parts[0], allowed_mentions=NOBODY)
            for number in range(2, len(parts) + 1):
                await asyncio.sleep(BEAT)
                await sent.edit(content="\n\n".join([*parts[:number], *([thanks] if number == len(parts) else [])])[:2000], allowed_mentions=NOBODY)
            people = {who: name for who, name, _word in self.words.values()}
            self.bot.day.add(time.time(), channel.id, f"{' and '.join(people.values())} gave me words for a story with holes, “{self.story[0]}”.", people)
        except discord.HTTPException as exc:  # somebody deleted it, or she may not write here any more
            log.warning("The story with holes could not be read out: %s", exc)
        finally:
            self.stop()
            self.bot.anywhere.live.discard(self.number)
            self.bot.holes.pop(channel.id, None)

    async def becomes(self, words: str) -> None:
        if self.page is not None:
            with contextlib.suppress(discord.HTTPException):  # the page is gone, the story is not
                await self.page.edit(content=words, view=None, allowed_mentions=NOBODY)
