"""What grows over weeks: the jar of good moments, the island, a poem for two and the firsts of the year. The part that knows Discord."""

import logging
import random
import re
import time
from datetime import datetime
from typing import Any

import discord

import canvas
import drawing
import feelings
import firsts
import gnome
import guard
import island
import jar
import lamp
import lost
import night
import parcel
import play
import poem
import voice
import year
from widgets import BLUE, GREY, NOBODY, OneText, buttons, chosen, for_friends, for_owner, whisper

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
            await self.reply(message, "The jar belongs to a server, where others can put something in, too. Say it to me there. 🫙")
        elif new:
            await self.reply(message, self.into_the_jar(place, who, new["text"], now), allowed_mentions=NOBODY)
        elif out:
            gone = self.jar.out(place, who.id, who.display_name, self.settings.owner)
            await self.reply(message, "🫙 It is out, and I have forgotten it already." if gone else "Only the one who put it in can do that, or somebody who is named in it. 🌸" if gone is False else "Which one? Say it right after I read it out, or after you put it in.")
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
            return play.held(text)
        if feelings.is_sad(text) or feelings.is_real(text) and not re.search(r"\b(?:everything is (?:fine|well|okay)(?!,? but)|not (?:ill|sick)|better|healthy|well again|over|cured|recovered|home again|passed|back home)\b", text, re.I):
            return jar.SOFT.format(who=guard.name(who.display_name))
        if play.TOUCHY.search(text) or guard.is_mean(text):
            return jar.NOT_IN_HERE
        if self.jar.is_full_of(place, who.id, now):
            return jar.FULL
        many = self.jar.drop(place, who.id, who.display_name, text, now)
        return f"{play.pick(jar.DROPPED)}" + ("\n-# The first one. \"Open the jar\" reads one out" if many == 1 else "")

    async def about_our_picture(self, message: discord.Message) -> bool:
        """ "Sakura, our picture", and "for our picture: a fox at night"."""
        said = self.without_me(message.content)
        wish = canvas.WISH.fullmatch(said)
        if not wish and not canvas.SHOW.fullmatch(said):
            return False
        if await self.only_in_a_server(message, canvas.IN_A_SERVER):
            return True
        games = self.anywhere.together
        words, view = games.wish((message.guild.id, message.channel.id), message.author, wish["first"] or wish["then"]) if wish else games.picture_page(message.guild.id)
        await self.reply(message, words, allowed_mentions=NOBODY, **({"view": view} if view else {}))
        return True

    async def about_the_island(self, message: discord.Message) -> bool:
        """ "Sakura, the island", "go north", "where is Soup Bay?", "rename Soup Bay to Tea Bay" and "forget the name Soup Bay"."""
        said, who = self.without_me(message.content), message.author
        place = getattr(message.guild, "id", 0)
        name, clean = island.FORGET.fullmatch(said), discord.utils.escape_markdown
        if place and (where := island.WHERE.fullmatch(said)) and (words := self.island.about(place, where["name"], clean)):
            await self.reply(message, words, allowed_mentions=NOBODY)
            return True
        if place and (other := island.RENAME.fullmatch(said)) and self.island.named(place, other["name"]):
            new = self.anywhere.together.fit_for_a_map(other["new"])
            twice = new and self.island.named(place, new) not in ("", self.island.named(place, other["name"]))
            words = island.NOT_A_NAME if not new else clean(island.TWICE.format(name=new)) if twice else f"It is **{clean(new)}** now. I have rubbed the old name out with bread. 🗺️" if self.island.rename(place, other["name"], new, who.id) else "Only the one who gave the name can do that. 🌸"
            await self.reply(message, words, allowed_mentions=NOBODY)
            return True
        goes = place and str(place) in self.island.kept and island.GOES.fullmatch(said)
        if not name and not goes and not island.ASKED.fullmatch(said):
            return False
        if name:
            gone = self.island.unname(place, name["name"], who.id, who.display_name, self.settings.owner) if place else None
            if gone is None:
                return False  # it is about something else
            await self.reply(message, "Gone from the map. The land stays, and does not mind. 🗺️" if gone else "Only the one who gave the name can do that, or somebody who is meant by it. 🌸")
        elif not place:
            await self.reply(message, "The island belongs to a server, where you discover it together. Ask me there. 🗺️")
        else:
            words, view = self.anywhere.together.island_page(place)
            await message.channel.send(words, view=view, allowed_mentions=NOBODY)
        return True

    async def about_the_poem(self, message: discord.Message) -> bool:
        """ "Sakura, a poem for two", and "our poem". Asked to read it, she reads it aloud."""
        aloud, said = voice.wanted(self.without_me(message.content))
        begins, shows, now = poem.BEGIN.fullmatch(said), poem.SHOW.fullmatch(said), time.time()
        if not begins and not shows:
            return False
        self.poems.tidy(now)
        if shows and shows["whose"].lower() == "the" and self.poems.at(message.channel.id) is None:
            return False  # they mean another poem
        if await self.only_in_a_server(message, "That takes two of you. Say it in a server, and whoever presses first writes the first line. ✒️"):
            return True
        place = message.channel.id
        one = self.poems.begin(place, now) if begins or self.poems.at(place) is None else self.poems.at(place)
        words, view = self.anywhere.together.poem_page(one)
        await message.channel.send(words, view=view, allowed_mentions=NOBODY)
        if one["lines"] and shows and (aloud or re.match(r"(?:read|recite|say)\b", shows["how"] or "", re.I)) and (problem := await self.say(message, poem.aloud(one))):
            await self.reply(message, f"-# {problem}")
        return True

    def comes_in(self, who: int) -> None:
        """A friend is here, with words or with a button. Whoever was away for a week gets a postcard when it fits."""
        if who == self.settings.owner:
            return
        try:
            days = self.friends.comes(who, datetime.now().date())
        except OSError as exc:  # a full disk keeps nobody out
            log.warning("I could not write down who was here: %s", exc)
            return
        if days >= gnome.AWAY:
            self.back[who] = time.time()

    async def postcard(self, message: discord.Message) -> bool:
        """From the gnome, after her answer, once: for a friend who was away for a week. Not beside something sad, and not where they want no tips."""
        who, now, place = message.author, time.time(), getattr(message.guild, "id", 0)
        if who.id not in self.back:
            return False
        if now - self.back[who.id] > 86400:  # by now they are no longer just back
            del self.back[who.id]
            return False
        if not place or self.hints.at(place)["off"] or self.focus is not None or self.is_no_time_for_games(message, message.content) or not await self.is_for_me(message):
            return False
        if self.back.pop(who.id, None) is None:  # they wrote twice, and the other message was faster
            return False
        thing = self.friends.liking(who.id)
        asks = f" Do you still like {thing}? I am asking for a hedgehog." if thing else ""
        await self.reply(message, f"📮 This came while you were away, {discord.utils.escape_markdown(guard.name(who.display_name))}. It smells of grass.\n> *{play.pick(gnome.POSTCARDS)}{discord.utils.escape_markdown(asks)}*\n> *Your Bertil* 🧙", allowed_mentions=NOBODY)
        return True

    async def about_the_firsts(self, message: discord.Message) -> bool:
        """ "Sakura, the firsts of the year"."""
        if not firsts.ASKED.fullmatch(self.without_me(message.content)):
            return False
        place = getattr(message.guild, "id", 0)
        await self.reply(message, self.firsts.show(place, datetime.now().date(), discord.utils.escape_markdown) if place else "The list of firsts belongs to a server, where several of you can be first. Ask me there. 📜", allowed_mentions=NOBODY)
        return True

    async def about_the_breakfast(self, message: discord.Message) -> bool:
        """ "Good morning" on the first morning of the year: whoever says it in a server sits down at the table. It is cleared at noon, and stands in no file."""
        now, who = datetime.now(), message.author
        if message.guild is None or not year.is_breakfast(now) or not (hello := year.MORNING.fullmatch(said := self.without_me(message.content))) or self.is_no_time_for_games(message, said):
            return False
        table = self.breakfast.setdefault((message.guild.id, now.year), {})
        free = [each for each in year.BREAKFAST if each not in [dish for _name, dish in table.values()]] or year.BREAKFAST
        name = discord.utils.escape_markdown(guard.name(who.display_name))
        asked = (hello["dish"] or "").lower().replace("breakfast", "")
        dish = f"{asked}, as ordered" if asked else table[who.id][1] if who.id in table else random.choice(free)
        sit = [each for number, each in table.items() if number != who.id][-12:]
        if not self.post.out(who.id):  # who wants to stand in no newspaper eats in peace
            table[who.id] = (name, dish)
        await self.reply(message, year.table(name, sit, dish, now.year), allowed_mentions=NOBODY)
        return True

    async def about_our_lamp(self, message: discord.Message) -> bool:
        """ "Close the day with me": the owner's own small ritual. She asks for one line, keeps it, and gives an old one back. With "vm" she says the good night."""
        aloud, said = voice.wanted(self.without_me(message.content))
        mine, now = message.author.id == self.settings.owner, time.time()
        waits, self.lamp = mine and message.guild is None and now < self.lamp, 0.0 if mine and message.guild is None else self.lamp
        begins, private = lamp.BEGIN.fullmatch(said), message.guild is None
        clean = discord.utils.escape_markdown
        if begins and not mine:
            words = lamp.NOT_YOURS.format(owner=self.settings.owner_name, who=guard.name(message.author.display_name))
        elif mine and not private and (begins or lamp.READ.fullmatch(said) or lamp.OUT.fullmatch(said)):
            words = lamp.ONLY_US
        elif not mine or not private or play.HEAVY.search(said):
            return False
        elif begins and not begins["text"]:
            if self.lately.is_sad(message.channel.id, message.author.id, now):  # no ritual over a sorrow
                return False
            self.lamp, words = now + lamp.WAITS, f"🕯️ {play.pick(lamp.ASKS)}"
        elif lamp.READ.fullmatch(said):
            words = clean(self.evenings.last(message.author.id, now)) or lamp.NONE
        elif lamp.OUT.fullmatch(said):
            words = lamp.GONE if self.evenings.out(message.author.id, now) else lamp.NONE
        elif waits and lamp.NOTHING.fullmatch(said):
            words = play.pick(lamp.EMPTY)
        elif (begins or waits) and lamp.is_line(line := begins["text"] if begins else said):
            words = clean(self.evenings.close(message.author.id, line, now))
        else:
            return False
        await self.reply(message, words, allowed_mentions=NOBODY)
        if aloud and (problem := await self.say(message, words)):
            await self.reply(message, f"-# {problem}")
        return True

    async def about_the_night(self, message: discord.Message) -> bool:
        """ "Sakura, keep watch tonight", and in the morning "how was the night?". With "vm" she says a few soft lines, or reads her report."""
        aloud, said = voice.wanted(self.without_me(message.content))
        who, now = message.author, time.time()
        place, name, mine = getattr(message.guild, "id", 0) or who.id, guard.name(who.display_name), who.id == self.settings.owner
        called, read = discord.utils.escape_markdown(name), ""
        if night.ASKED.fullmatch(said):
            new = self.nights.watch(place, who.id, name, now)
            down = self.is_no_time_for_games(message, said)  # then no jokes about biscuits
            words = "I am here, and I stay up. You need not do anything now. 🏮" if down else play.pick(night.FOR_OWNER if mine else night.STARTS) if new else night.ALREADY
            words, read = f"{words.format(who=called)}\n{night.ONLY_DREAMS}", play.pick(night.SONGS)
        elif not night.REPORT.fullmatch(said):
            return False
        elif not (one := self.nights.mine(place, who.id)):
            if play.RECAP.fullmatch(said) or mine and message.guild is None and not re.search(r"report|log|watch", said, re.I):
                return False  # they ask what they have missed
            words = night.NONE
        elif not self.nights.is_over(place, who.id, now):
            words = night.NOT_YET.format(who=called)
        else:
            words, read = self.night_report(place, who, bool(one))
        await self.reply(message, words, allowed_mentions=NOBODY)
        if aloud and read and (problem := await self.say(message, read)):
            await self.reply(message, f"-# {problem}")
        return True

    def night_report(self, place: int, who: Any, asked: bool) -> tuple[str, str]:
        """As it is written, and as it is read out."""
        name, clean = guard.name(who.display_name), discord.utils.escape_markdown
        told = self.nights.report(place, who.id, clean)
        end = play.pick(night.OWNER_ENDS if who.id == self.settings.owner else night.ENDS)
        words = "\n".join(["🏮 **The night report**", *("• " + re.sub(r"^(\d+:\d\d)[.]", r"**\1**", each) for each in told), end.format(who=clean(name))])
        return words + ("" if asked else "\n-# \"The night report, vm\", and I read it to you."), " … ".join(["The night report.", *told, end.format(who=name)])

    async def tells_of_the_night(self, message: discord.Message) -> bool:
        """The first word of somebody for whom she kept watch: after her answer comes the report, once. Not into something sad or serious."""
        who, now = message.author, datetime.now()
        place = getattr(message.guild, "id", 0) or who.id
        if not self.nights.is_waited_for(place, who.id, now) or self.focus is not None or self.is_no_time_for_games(message, message.content) or not await self.is_for_me(message):
            return False
        if not self.nights.is_waited_for(place, who.id, now):  # they wrote twice, and the other message was faster
            return False
        await self.reply(message, self.night_report(place, who, False)[0], allowed_mentions=NOBODY)
        return True

    async def about_the_parcel(self, message: discord.Message) -> bool:
        """ "Sakura, the parcel": one layer of paper a day, and a guess from each. "Shake the parcel" tells how it sounds, and with "vm" it can be heard."""
        aloud, said = voice.wanted(self.without_me(message.content))
        now, here = datetime.now(), message.channel.id
        kept = self.parcels.at(getattr(message.guild, "id", 0))
        closed = kept is not None and not kept["done"]
        lately = kept is not None and now.timestamp() - self.unpacks.get(here, (0.0, 0))[0] < parcel.LASTS and here not in self.anywhere.twenty
        just_now = closed and lately
        opens, shakes = parcel.OPEN.fullmatch(said) or just_now and parcel.AGAIN.fullmatch(said), parcel.SHAKE.fullmatch(said)
        guess = parcel.GUESS.fullmatch(said) or (parcel.BET.fullmatch(said) if just_now else None)
        asks = parcel.meant(said, just_now) if closed and not (opens or shakes or guess) else ""
        if not (opens or shakes or guess or asks or parcel.ASKED.fullmatch(said) or lately and not closed and parcel.ANOTHER.fullmatch(said)) or message.guild is None and message.author.id == self.settings.owner:
            return False  # the owner may wait for a real one
        if await self.only_in_a_server(message, parcel.IN_A_SERVER):
            return True
        place, games = message.guild.id, self.anywhere.together
        one, view, read = self.parcels.here(place, now.date()), None, ""
        self.unpacks[here] = now.timestamp(), place
        if one is None:
            words = parcel.NEXT
        elif asks:
            words, read = play.pick(parcel.SAYS[asks]), parcel.aloud(one)
            words += f"\n*{parcel.shaken(one)}*" if asks == "spoils" else ""
        elif guess:
            words = games.into_the_hat(place, message.author, guess["text"]) or play.pick(parcel.IN_THE_HAT)
        elif shakes:
            words, read = f"📦 *{parcel.shaken(one)}*" + ("" if aloud else "\n-# \"Shake the parcel, vm\", and you hear it."), parcel.aloud(one)
        elif opens and not self.parcels.may_open(one, now.date()):
            words = parcel.TOMORROW
        else:
            words, view = games.unwrap(place, message.channel.id, message.author) if opens else games.parcel_page(one)
            read = parcel.aloud(one) if not opens else re.sub(r"[*_\\]|^-#", "", words, flags=re.M)
        await self.reply(message, words, allowed_mentions=NOBODY, **({"view": view} if view else {}))
        if aloud and read and (problem := await self.say(message, read)):
            await self.reply(message, f"-# {problem}")
        return True

    async def about_the_lost(self, message: discord.Message) -> bool:
        """ "Lost and found", and "it is so quiet here" in a server: what she hears in the quiet, and one thing that waits for somebody."""
        said, now = self.without_me(message.content).replace("’", "'"), datetime.now()
        place, quiet = getattr(message.guild, "id", 0), lost.QUIET.fullmatch(said)
        if not quiet and not lost.ASKED.fullmatch(said) or quiet and (not place or self.is_no_time_for_games(message, "")):
            return False
        if not place:
            await self.reply(message, "The box stands in a server, where more than one can lose something. Ask me there. 📦")
        elif quiet:
            waits = self.still_open(place, message.channel.id)
            there = f"And something waits here: {random.choice(waits)}." if waits else "And there is a box of things that nobody has asked for. Say \"Sakura, lost and found\"."
            await self.reply(message, f"{'I am here.' if quiet['who'] else 'Shh.'} Listen. 🌸\n*{play.pick(lost.SOUNDS)}*\n{there}", allowed_mentions=NOBODY)
        else:
            words, view = self.anywhere.together.lost_box(place, now.date().isoformat())
            await self.reply(message, words, allowed_mentions=NOBODY, **({"view": view} if view else {}))
        return True

    def a_first(self, message: discord.Message, talk: bool) -> str:
        """Which first of the year this is, if any. Nobody stands in the list who wants to be left out of the newspaper."""
        place, said = getattr(message.guild, "id", 0), self.without_me(message.content)
        if not place or self.post.out(message.author.id) or not (kind := self.firsts.fits(place, said, talk, datetime.now().date())):
            return ""
        if kind == "question" and play.small_talk(said, "", self.settings.owner_name):  # "what can you do?" is no first question worth a page
            return ""
        return "" if self.is_no_time_for_games(message, said) else kind

    async def note_a_first(self, message: discord.Message, talk: bool) -> None:
        """After her answer. One small line, and none where they want no tips."""
        if not (kind := self.a_first(message, talk)) or not await self.is_for_me(message):
            return
        place, name = message.guild.id, guard.name(message.author.display_name)
        try:
            line = self.firsts.note(place, kind, message.author.id, name, datetime.now().date())
            if line and not self.hints.at(place)["off"]:
                await message.channel.send(line, allowed_mentions=NOBODY)
        except (OSError, discord.HTTPException) as exc:  # she has answered, and that is what counts
            log.warning("No first: %s", exc)


class Paths:
    """The buttons under the map and under the poem. A part of `Together`."""

    def lost_box(self, place: int, day: str) -> tuple[str, discord.ui.View | None]:
        """The box of this day, with a button for each thing that is still in it."""
        back = self.bot.lost_things.get((place, day), {})
        left = [(number, lost.THINGS[which][0]) for number, which in enumerate(lost.today(place, day)) if number not in back]
        return lost.page(place, day, back), buttons(*(("That is mine", sign, f"lost:{day}:{number}", GREY) for number, sign in left)) if left else None

    @for_friends
    async def lost_button(self, interaction: discord.Interaction, day: str, number: int) -> None:
        bot, place = self.bot, interaction.guild_id or interaction.channel_id
        what = lost.THINGS[lost.today(place, day)[number]][1]

        def why_not() -> str:
            if day != datetime.now().date().isoformat():
                return "That was the box of another day. Say \"Sakura, lost and found\", and look what lies there now. 📦"
            return "Somebody was faster, and took it home already. 🌸" if number in bot.lost_things.get((place, day), {}) else ""

        async def put(sent: discord.Interaction, text: str) -> None:
            text, name = " ".join(text.split()).strip(" \"“”"), guard.name(sent.user.display_name)
            others = {bot.settings.owner_name, *(each for seen in bot.day.seen for who, each in seen[3].items() if who != sent.user.id)} - {name}
            if why := why_not() or lost.refused(text, others):
                return await whisper(sent, f"{why}\n-# You wrote: {discord.utils.escape_markdown(text[:300])}")
            clean, before = discord.utils.escape_markdown, self.lost_box(place, day)[0]
            bot.lost_things.setdefault((place, day), {})[number] = (sent.user.id, clean(name), clean(text))
            words, view = self.lost_box(place, day)
            if getattr(getattr(sent, "message", None), "content", "") == before:  # it still shows what she knows
                await sent.response.edit_message(content=words, view=view, allowed_mentions=NOBODY)
            else:  # after a restart, or from a second box in another channel: what stands there stays
                await sent.response.send_message(words, allowed_mentions=NOBODY, **({"view": view} if view else {}))

        if why := why_not():
            return await whisper(interaction, why)
        await interaction.response.send_modal(OneText("How did you lose it?", f"Your {what.removeprefix('a ').removeprefix('an ')}: what happened?", put))

    def poem_page(self, one: dict[str, Any]) -> tuple[str, discord.ui.View | None]:
        """The poem so far and whose turn it is, or the whole."""
        lines = [f"> {'🌸 ' if each['who'] == poem.HER and not one['done'] else ''}{discord.utils.escape_markdown(each['text'])}" for each in one["lines"]]
        if one["done"]:
            by = ", ".join([*(f"<@{who}>" for who in one["who"]), *(["somebody"] if any(each["who"] == poem.NOBODY for each in one["lines"]) else [])])
            return "\n".join([f"📜 **A poem** by {by} and me", *lines, "-# \"Sakura, read our poem\", and I say it aloud"])[:2000], None
        whose, left = poem.next_one(one), poem.MOST - len(poem.theirs(one))
        turn = f"Now <@{whose}>. There is no hurry." if whose else "Now anybody but the one who wrote last." if one["lines"] else "Whoever presses first writes the first line."
        view = buttons(("Write my line", "✒️", f"poem:{one['id']}:line", BLUE), *([("Ring me when it is my turn", "🔔", f"poem:{one['id']}:bell", GREY), ("The end", "🌙", f"poem:{one['id']}:end", GREY)] if one["lines"] else []))
        about = f"{left} more {'line' if left == 1 else 'lines'}, or **The end** when you like it as it is." if one["lines"] else f"A line each, in turn, {poem.MOST} in all, and days may lie between them. Now and then I add one of mine."
        return "\n".join(["✒️ **A poem for two**", *lines, turn, f"-# {about}"])[:2000], view

    @for_friends
    async def poem_button(self, interaction: discord.Interaction, which: str, what: str) -> None:
        kept, place, who = self.bot.poems, interaction.channel_id, interaction.user.id
        if what == "line":
            if why := kept.why_not(place, which, who):
                return await whisper(interaction, why)
            last = kept.at(place, which)["lines"][-1:]

            async def put(sent: discord.Interaction, text: str) -> None:
                await self.new_verse(sent, which, text)

            return await interaction.response.send_modal(OneText("Your line", f"… {last[0]['text'][-90:]}" if last else "The first line. It may be small", put))
        if what == "bell":
            on = kept.bell(place, which, who)
            return await whisper(interaction, "Bells are for the two who write here. Write a line first. 🔔" if on is None else "I ring when it is your turn. Press again, and I stop. 🔔" if on else "No bell any more. The poem waits quietly. 🔕")
        one = kept.at(place, which)
        if one is None or one["done"]:
            return await whisper(interaction, poem.OVER if one else poem.GONE)
        if who not in one["who"] and who != self.bot.settings.owner:
            return await whisper(interaction, "Only the two who write it can end it. 🌸")
        one = kept.end(place, time.time())  # before anything is awaited, or two presses end it twice
        await interaction.response.defer()
        if one:
            return await self.poem_goes_on(interaction, one)
        await interaction.edit_original_response(content="🌙 One line, and then silence. That is a style, too. I have put it away.", view=None, allowed_mentions=NOBODY)

    async def new_verse(self, interaction: discord.Interaction, which: str, text: str) -> None:
        """One of the two sent a line."""
        kept, place, who, text = self.bot.poems, interaction.channel_id, interaction.user, " ".join(text.split())
        if why := poem.not_a_line(text):
            return await whisper(interaction, why[:2000])
        if why := kept.why_not(place, which, who.id):
            return await whisper(interaction, f"{why}\nYour words: {text}")
        one = kept.add(place, which, who.id, text, time.time())
        self.bot.saw((interaction.guild_id, place), f"{who.display_name} wrote a line of our poem.", [who])
        await interaction.response.defer()
        await self.poem_goes_on(interaction, one)

    async def poem_goes_on(self, interaction: discord.Interaction, one: dict[str, Any]) -> None:
        """Her own line when it is time, the page, and a bell for whoever wanted one."""
        kept, place, bot = self.bot.poems, interaction.channel_id, self.bot
        if one["done"] or poem.wants_hers(one):
            may = self.anywhere.is_owner(interaction) or bot.focus is None and bot.asked.take(interaction.user.id, time.time())
            said = (await self.anywhere.quick(poem.RULES.format(what=poem.LAST if one["done"] else poem.NEXT), "\n".join(each["text"] for each in one["lines"])))[0] if may else ""  # without the model she has lines of her own
            before, one = one, kept.hers(place, one, poem.verse_in(said, one))
            if one is None or one["done"] != before["done"]:
                return  # while she was thinking, the other one has ended it, and it is shown there
        words, view = self.poem_page(one)
        if one["done"]:
            await interaction.edit_original_response(content=f"📜 The poem is finished. {play.pick(poem.DONE)}", view=None, allowed_mentions=NOBODY)
            await interaction.followup.send(words, allowed_mentions=NOBODY)
            bot.saw((interaction.guild_id, place), "Our poem was finished.", [])
            return
        await interaction.edit_original_response(content=words, view=view, allowed_mentions=NOBODY)
        if (whose := poem.next_one(one)) in one["bells"] and whose != interaction.user.id and bot.allowlist.allows(whose):
            await interaction.followup.send(f"🔔 <@{whose}>, the poem is waiting for your line.", allowed_mentions=discord.AllowedMentions(everyone=False, roles=False, users=[discord.Object(whose)]))

    def picture_page(self, place: int) -> tuple[str, discord.ui.View]:
        kept = self.bot.canvas
        paint = [("Paint it for real", "🎨", "canvas:paint", GREY)] if kept.is_ready(place) else []
        return kept.show(place, discord.utils.escape_markdown)[:2000], buttons(("A wish", "🖌️", "canvas:wish", BLUE), *paint)

    def wish(self, where: tuple[int, int], who: Any, text: str) -> tuple[str, discord.ui.View | None]:
        """Stamps what somebody wishes for, or says why not. The same rules as for every picture, and only words that have a stamp are kept."""
        kept, place, now = self.bot.canvas, where[0], time.time()
        if why := play.not_here(text) or drawing.refusal(text):
            return why, None
        word = canvas.understood(text)[0]
        if not word:
            return random.choice(drawing.NO_STAMP).format(some=drawing.some_stamps()), None
        if why := kept.why_not(place, who.id, word, now):
            return why, None
        kept.add(place, who.id, guard.name(who.display_name), text, now)
        self.bot.saw(where, f"{who.display_name} wished for this in our picture: {word}.", [who])
        full = len(kept.at(place)["wishes"]) >= canvas.MOST
        words, view = self.picture_page(place)
        return f"{canvas.LAST if full else play.pick(canvas.COMES).format(word=word)}\n{words}", view

    @for_friends
    async def make_a_wish(self, interaction: discord.Interaction) -> None:
        async def put(sent: discord.Interaction, text: str) -> None:
            words, view = self.wish((sent.guild_id or sent.channel_id, sent.channel_id), sent.user, text)
            if view is None:
                return await whisper(sent, words)
            await sent.response.edit_message(content=words, view=view, allowed_mentions=NOBODY)

        await interaction.response.send_modal(OneText("What shall be in our picture?", "A fox, a lighthouse, a whale at night", put))

    @for_owner
    async def paint_our_picture(self, interaction: discord.Interaction) -> None:
        """The whole in real paint. The owner sees the exact words first and the picture before the others, as with the cover of a story."""
        place = interaction.guild_id or interaction.channel_id
        if not self.bot.canvas.is_ready(place):
            return await whisper(interaction, "There is too little in it yet. 🖌️")
        await interaction.response.defer(thinking=True, ephemeral=True)
        await self.draw(interaction, [self.bot.canvas.scene(place)], "Our picture. Everybody has wished for a piece of it.")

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
        await whisper(interaction, island.SETS_OUT, view=self.ways(place))

    def ways(self, place: int) -> discord.ui.View:
        """Every field that can be reached, with the sign on the map from which it is seen."""
        kept, view = self.bot.island, buttons()
        view.add_item(discord.ui.Select(placeholder="Which way?", custom_id="island:way", options=[discord.SelectOption(label=where[0].upper() + where[1:100], value=field, emoji=kept.from_where(place, field)) for field, where in list(kept.white(place).items())[:25]]))
        return view

    @staticmethod
    def fit_for_a_map(text: str) -> str:
        return "" if play.TOUCHY.search(text) or guard.is_mean(text) or guard.is_rude(text) else island.a_name(text)

    @for_friends
    async def arrives(self, interaction: discord.Interaction) -> None:
        """They see what is there, and give it a name."""
        kept, place = self.bot.island, interaction.guild_id or interaction.channel_id
        field = chosen(interaction)
        if why := kept.may_go(place, interaction.user.id, datetime.now().date()):
            return await whisper(interaction, why)
        if field not in kept.white(place):
            return await whisper(interaction, island.TAKEN, view=self.ways(place))
        what, odd = island.FOUND[kept.sign(place, field)]

        async def put(sent: discord.Interaction, text: str) -> None:
            if play.HEAVY.search(text):
                return await whisper(sent, play.held(text))
            today, name = datetime.now().date(), self.fit_for_a_map(text)
            if not name:  # Discord does not take the same line of a list twice, so there is a new list
                return await whisper(sent, f"{island.NOT_A_NAME} You wrote: {discord.utils.escape_markdown(text[:200])}", view=self.ways(place))
            why, new = kept.discover(place, sent.user.id, field, name, today)
            if new is None:
                return await whisper(sent, discord.utils.escape_markdown(why), **({} if kept.may_go(place, sent.user.id, today) else {"view": self.ways(place)}))
            clean = discord.utils.escape_markdown
            self.bot.saw((sent.guild_id, sent.channel_id), f"{sent.user.display_name} discovered “{name}” on our island.", [sent.user])
            near, one = kept.near(place, field), kept.at(place)
            said = [f"🥾 <@{sent.user.id}> came to {what} and called it **{clean(name)}**. {odd}" + (f" From there you can see {clean(near)}." if near else "")]
            if one["whole"]:
                said.append(island.WHOLE.format(many=len(one["fields"]) - 1, people=len({each["who"] for each in one["fields"].values()} - {0})))
            words, view = self.island_page(place)
            await sent.response.send_message("\n".join([*said, "", words])[:2000], view=view, allowed_mentions=NOBODY)

        await interaction.response.send_modal(OneText(f"You come to {what}", f"{odd} Its name? 2 to 32 letters", put))

    @for_friends
    async def island_book(self, interaction: discord.Interaction) -> None:
        """Every place that has been found, for the one who asks."""
        text = self.bot.island.book(interaction.guild_id or interaction.channel_id, discord.utils.escape_markdown)
        first = text[:1950].rpartition("\n")[0] if len(text) > 1950 else text
        await whisper(interaction, first)
        if rest := text[len(first):].strip():
            await interaction.followup.send(rest[:2000], ephemeral=True, allowed_mentions=NOBODY)
