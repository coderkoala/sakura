"""What grows over weeks: the jar of good moments, the island and the firsts of the year. The part that knows Discord."""

import logging
import re
import time
from datetime import datetime
from typing import Any

import discord

import feelings
import firsts
import guard
import island
import jar
import museum
import play
import voice
from widgets import BLUE, GREY, NOBODY, OneText, buttons, for_friends, whisper

log = logging.getLogger("bot")


class Slowly:
    """What is said to her. A part of the bot."""

    async def about_the_jar(self, message: discord.Message) -> bool:
        """ "Sakura, for the jar: we laughed all evening", "open the jar", and "a grey day" where there is something in it. With "vm" she reads it aloud."""
        aloud, said = voice.wanted(self.without_me(message.content))
        who, now = message.author, time.time()
        new, out, grey = jar.PUT.fullmatch(said), jar.OUT.fullmatch(said), jar.GREY.fullmatch(said)
        if not (new or out or grey or jar.OPEN.fullmatch(said)):
            return False
        place = message.guild.id if message.guild is not None else 0
        if grey and not (place and self.jar.moments(place, now)):
            return False  # then it is about the weather
        if not place:
            await self.reply(message, "The jar stands in a server, where others can put something in. Say it to me there. 🫙")
        elif new:
            await self.reply(message, self.into_the_jar(place, who, new["text"], now), allowed_mentions=NOBODY)
        elif out:
            gone = self.jar.out(place, who.id, who.display_name, self.settings.owner)
            await self.reply(message, "🫙 It is out, and I have forgotten it already." if gone else "That may only do who put it in, or somebody who is named in it. 🌸" if gone is False else "Which one? Say it right after I read it out, or after you put it in.")
        elif one := self.jar.take(place, now):
            clean = discord.utils.escape_markdown
            await self.reply(message, f"{play.pick(jar.ON_GREY if grey else jar.READS)}\n> {clean(one['text'])}\n**{clean(one['name'])}**, <t:{int(one['at'])}:D>", allowed_mentions=NOBODY)
            if aloud and (problem := await self.say(message, f"{one['text']}\nFrom {one['name']}.")):
                await self.reply(message, f"-# {problem}")
        else:
            await self.reply(message, jar.EMPTY)
        return True

    def into_the_jar(self, place: int, who: Any, text: str, now: float) -> str:
        """Drops it in, or says why not."""
        if play.HEAVY.search(text):
            return play.HELD
        if feelings.is_sad(text) or museum.REAL.search(text) and not re.search(r"\b(?:better|healthy|well again|over|cured|recovered|home again|passed|back home)\b", text, re.I):
            return jar.SOFT.format(who=guard.name(who.display_name))
        if play.TOUCHY.search(text) or guard.is_mean(text):
            return jar.NOT_IN_HERE
        if self.jar.is_full_of(place, who.id, now):
            return jar.FULL
        many = self.jar.drop(place, who.id, who.display_name, text, now)
        return f"{play.pick(jar.DROPPED)}\n-# {'The first one. ' if many == 1 else f'{many} good moments. '}\"Open the jar\" reads one out"

    async def about_the_island(self, message: discord.Message) -> bool:
        """ "Sakura, the island", and "forget the name Soup Bay"."""
        said, who = self.without_me(message.content), message.author
        name = island.FORGET.fullmatch(said)
        if not name and not island.ASKED.fullmatch(said):
            return False
        place = message.guild.id if message.guild is not None else 0
        if name:
            gone = self.island.unname(place, name["name"], who.id, who.display_name, self.settings.owner) if place else None
            if gone is None:
                return False  # it is about something else
            await self.reply(message, "Gone from the map. The land stays, and does not mind. 🗺️" if gone else "That may only do who gave the name, or somebody who is meant by it. 🌸")
        elif not place:
            await self.reply(message, "The island belongs to a server, where you discover it together. Ask me there. 🗺️")
        else:
            words, view = self.anywhere.together.island_page(place)
            await message.channel.send(words, view=view, allowed_mentions=NOBODY)
        return True

    async def about_the_firsts(self, message: discord.Message) -> bool:
        """ "Sakura, the firsts of the year"."""
        if not firsts.ASKED.fullmatch(self.without_me(message.content)):
            return False
        place = getattr(message.guild, "id", 0)
        await self.reply(message, self.firsts.show(place, datetime.now().date(), discord.utils.escape_markdown) if place else "The list of firsts belongs to a server, where several of you can be first. Ask me there. 📜", allowed_mentions=NOBODY)
        return True

    def a_first(self, message: discord.Message, talk: bool) -> str:
        """Which first of the year this is, if any. Nobody stands in the list who wants to be left out of the newspaper."""
        place, said = getattr(message.guild, "id", 0), self.without_me(message.content)
        if not place or self.post.out(message.author.id) or not (kind := self.firsts.fits(place, said, talk, datetime.now().date())):
            return ""
        return "" if self.is_no_time_for_games(message, said) else kind

    async def note_a_first(self, message: discord.Message, talk: bool) -> None:
        """After her answer. One small line, and none where they want no tips."""
        if not (kind := self.a_first(message, talk)) or not await self.is_for_me(message):
            return
        place, name = message.guild.id, guard.name(message.author.display_name)
        try:
            line = self.firsts.note(place, kind, message.author.id, name, datetime.now().date())
            if not self.hints.at(place)["off"]:
                await message.channel.send(line, allowed_mentions=NOBODY)
        except (OSError, discord.HTTPException) as exc:  # she has answered, and that is what counts
            log.warning("No first: %s", exc)


class Paths:
    """The buttons under the map. A part of `Together`."""

    def island_page(self, place: int) -> tuple[str, discord.ui.View]:
        kept = self.bot.island
        kept.begins_again(place, datetime.now().date())
        way = [] if kept.at(place)["whole"] else [("Go one field", "🥾", "island:go", BLUE)]
        return kept.show(place, discord.utils.escape_markdown)[:2000], buttons(*way, ("The book", "📖", "island:book", GREY))

    @for_friends
    async def which_way(self, interaction: discord.Interaction) -> None:
        kept, place = self.bot.island, interaction.guild_id or interaction.channel_id
        kept.begins_again(place, datetime.now().date())
        if why := kept.may_go(place, interaction.user.id, datetime.now().date()):
            return await whisper(interaction, why)
        view = buttons()
        view.add_item(discord.ui.Select(placeholder="Which way?", custom_id="island:way", options=[discord.SelectOption(label=where[0].upper() + where[1:100], value=field) for field, where in list(kept.white(place).items())[:25]]))
        await whisper(interaction, island.SETS_OUT, view=view)

    @for_friends
    async def arrives(self, interaction: discord.Interaction) -> None:
        """They see what is there, and give it a name."""
        kept, place = self.bot.island, interaction.guild_id or interaction.channel_id
        field = str(((interaction.data or {}).get("values") or [""])[0])
        if why := kept.may_go(place, interaction.user.id, datetime.now().date()) or ("" if field in kept.white(place) else island.TAKEN):
            return await whisper(interaction, why)
        what, odd = island.FOUND[kept.sign(place, field)]

        async def put(sent: discord.Interaction, text: str) -> None:
            if not await self.anywhere.is_known(sent):
                return
            if play.HEAVY.search(text):
                return await whisper(sent, play.HELD)
            name = "" if play.TOUCHY.search(text) or guard.is_mean(text) or guard.BAD.search(text) else island.a_name(text)
            if not name:
                return await whisper(sent, f"{island.NOT_A_NAME} You wrote: {discord.utils.escape_markdown(text[:200])}")
            why, new = kept.discover(place, sent.user.id, field, name, datetime.now().date())
            if new is None:
                return await whisper(sent, why)
            clean = discord.utils.escape_markdown
            self.bot.saw((sent.guild_id, sent.channel_id), f"{sent.user.display_name} discovered “{name}” on our island.", [sent.user])
            near, one = kept.near(place, field), kept.at(place)
            said = [f"🥾 <@{sent.user.id}> came to {what} and called it **{clean(name)}**. {odd}" + (f" From there you can see {clean(near)}." if near else "")]
            if one["whole"]:
                said.append(island.WHOLE.format(many=len(one["fields"]) - 1, people=len({each["who"] for each in one["fields"].values()} - {0})))
            words, view = self.island_page(place)
            await sent.response.send_message("\n".join([*said, "", words])[:2000], view=view, allowed_mentions=NOBODY)

        await interaction.response.send_modal(OneText(f"You come to {what}", f"{odd} What do you call this place?", put))

    @for_friends
    async def island_book(self, interaction: discord.Interaction) -> None:
        """Every place that has been found, for the one who asks."""
        text = self.bot.island.book(interaction.guild_id or interaction.channel_id, discord.utils.escape_markdown)
        first = text[:1950].rpartition("\n")[0] if len(text) > 1950 else text
        await whisper(interaction, first)
        if rest := text[len(first):].strip():
            await interaction.followup.send(rest[:2000], ephemeral=True, allowed_mentions=NOBODY)
