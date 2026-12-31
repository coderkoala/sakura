"""Stories by the fire: whoever sits down brings something, and then she reads a story to all of them with her voice. Only in memory: nothing of it is kept."""

import asyncio
import contextlib
import logging
import re
import secrets
import time
from typing import Any

import discord

import guard
import holes
import play
import post
from widgets import NOBODY, ForFriends, whisper

log = logging.getLogger("bot")
SECONDS, SEATS, REMEMBERS, LONGEST = 60.0, 8, 86400, 1300  # how long she waits for people, how many fit, how long she knows the last story of a channel, and letters of a long one
ASKED = re.compile(r"\W*(?:please )?(?:(?:can|could|will) you )?(?:(?:please )?(?:read|tell) (?:it to us|us (?:(?:a|the|that|our|another) )?(?:last )?(?:bedtime )?story(?: (?:with (?:the )?holes))?|(?:the|that|our) (?:last )?story(?: with (?:the )?holes)?(?: to us)?|(?:me |us )?a (?:bedtime )?story by the fire)"
                   r"(?: again)?(?: by the fire)?|(?:a |the |another )?(?:camp ?fire|stor(?:y|ies) by the fire)(?: stor(?:y|ies))?|light (?:a|the) (?:camp ?)?fire|(?:let'?s |can we )?sit (?:down )?(?:by|around|at) the fire)(?: please| now| tonight| again)*\W*", re.I)
BRINGS = ("a blanket with opinions", "marshmallows, slightly squashed", "a torch that only shines backwards", "tea for everybody", "a chair that says “ouch”", "one very long scarf", "a potato, just in case", "the quiet kind of biscuits", "a lantern called Gerald", "socks for the hedgehog", "a spoon, for reasons", "a cushion in the shape of a cloud")
HELLOS = ("Good evening, {who}. Come closer, the fire does not bite.", "Everybody warm? {who}, you are all here. Then I begin.", "Sit down, {who}. The owl has already bought a ticket.")
ENDS = ("That was the story. The last one out gives the fire a good night kiss, from a distance.", "And that is all. Good night, everybody. Take the potato with you.", "The end. If you heard something rustle, that was me.")
NOBODY_CAME = "🔥 Nobody sat down, so I told the story to the owl. The owl has notes."


def told_by_her() -> list[str]:
    """One of her stories, with her own words in the holes: for a fire where nobody has filled any."""
    story = play.pick(holes.STORIES)
    words = {hole: play.pick(holes.KINDS[hole][3]) for hole in holes.names_in(story)}
    return holes.filled(story, words)


def aloud(people: list[tuple[str, str]], parts: list[str]) -> str:
    """For the voice: a greeting for those who sit there, the story, and a good night."""
    names = [name for name, _brought in people]
    return "\n\n".join([play.pick(HELLOS if len(names) > 1 else HELLOS[:1]).format(who=post.and_all(names)), *(f"{name} has brought {brought}." for name, brought in people[:3]), *parts, play.pick(ENDS)])


class Fire(ForFriends):
    """One fire in one channel. Everybody known may sit down."""

    def __init__(self, bot: Any, message: Any, ours: bool = False):
        super().__init__(bot)
        self.ours = ours
        self.message, self.place = message, message.channel.id
        self.seats: dict[int, tuple[str, str]] = {}  # who: their name, and what they bring
        self.number, self.ends = secrets.token_hex(4), int(time.time() + SECONDS)
        self.page: Any = None
        self.sit.custom_id, self.begin.custom_id = f"fire:{self.number}:sit", f"fire:{self.number}:begin"  # after a restart `on_interaction` knows by these names that it has burned down
        self.sits(message.author)

    async def on_error(self, interaction: discord.Interaction, error: Exception, _item: Any) -> None:
        await self.bot.anywhere.failed(interaction, error)

    def sits(self, who: Any) -> None:
        self.seats[who.id] = guard.name(who.display_name), play.pick(BRINGS)

    def people(self) -> list[tuple[str, str]]:
        return [seat for who, seat in self.seats.items() if self.bot.allowlist.allows(who)]

    def text(self) -> str:
        clean = discord.utils.escape_markdown
        there = [f"🪵 {clean(name)}, with {brought}" for name, brought in self.people()]
        return "\n".join(["🔥 **A story by the fire.** Sit down, bring something, and I read to you with my own voice.", *there, "-# I am reading." if self.is_finished() else f"-# I begin <t:{self.ends}:R>"])

    @discord.ui.button(label="Sit down", emoji="🪵", style=discord.ButtonStyle.primary)
    async def sit(self, interaction: discord.Interaction, _button: Any) -> None:
        if self.is_finished():
            return await whisper(interaction, "I am reading already. Tiptoe in and listen. 🤫")
        if interaction.user.id in self.seats:
            return await whisper(interaction, "You are sitting already, and very nicely.")
        if len(self.seats) >= SEATS:
            return await whisper(interaction, "Every log is taken. Listen from behind the tree, it is the best place anyway. 🌳")
        self.sits(interaction.user)
        await interaction.response.edit_message(content=self.text(), view=self, allowed_mentions=NOBODY)

    @discord.ui.button(label="Begin", emoji="📖", style=discord.ButtonStyle.secondary)
    async def begin(self, interaction: discord.Interaction, _button: Any) -> None:
        if interaction.user.id not in self.seats:
            return await whisper(interaction, "Only somebody who sits here can say that. There is still a log free. 🪵")
        self.stop()
        await interaction.response.edit_message(content=self.text(), view=None, allowed_mentions=NOBODY)

    def leave(self, who: int) -> None:
        """Somebody wants to be forgotten: their seat is free."""
        self.seats.pop(who, None)

    async def run(self) -> None:
        """Waits for people, and then reads: the words are only written when the voice does not work."""
        try:
            try:
                await asyncio.wait_for(self.wait(), SECONDS)
            except asyncio.TimeoutError:
                self.stop()
            if not self.people():
                return await self.becomes(NOBODY_CAME)
            await self.becomes(self.text())
            await self.reads()
        except discord.HTTPException as exc:  # she may not write here any more
            log.warning("The story by the fire could not be told: %s", exc)
        finally:
            self.stop()
            self.bot.anywhere.live.discard(self.number)
            self.bot.fires.pop(self.place, None)

    async def reads(self) -> None:
        parts = self.bot.last_story(self.place, self.ours) or told_by_her()
        async with self.message.channel.typing():
            problem = await self.bot.say(self.message, aloud(self.people(), parts))
        if problem is not None:
            await self.message.channel.send("\n\n".join([f"📖 **{parts[0].rstrip('.')}**", *parts[1:], f"-# {problem}"])[:2000], allowed_mentions=NOBODY)

    async def becomes(self, words: str) -> None:
        if self.page is not None:
            with contextlib.suppress(discord.HTTPException):  # the page is gone, the story is not
                await self.page.edit(content=words, view=None, allowed_mentions=NOBODY)
