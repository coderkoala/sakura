"""The turn of the year on Discord: what is burned, wishes, a small promise and the word for the year. A part of `Together`."""

import logging
import random
import re
import secrets
import time
from datetime import datetime
from typing import Any

import discord

import bingo
import feelings
import guard
import january
import museum
import play
import year
from widgets import BLUE, GREEN, GREY, NOBODY, OneText, button, buttons, chosen, for_friends, whisper

log = logging.getLogger("bot")


class NewYear:
    def turn(self, place: int) -> tuple[str, discord.ui.View]:
        """The page of today with its buttons. Empty on most other days."""
        now = datetime.now()
        burns = [("Leave something behind", "🔥", "year:burn", BLUE)] if year.can_burn(now) else []
        wishes = [("Hang a wish", "🎐", "year:wish", BLUE), ("A small promise", "🤞", "year:promise", BLUE), ("Our word of the year", "🗳️", "year:word", BLUE)] if year.can_wish(now) else []
        words = self.bot.years.show(place, now, self.bot.trees.at(place))
        if words and (old := self.bot.january.at(place)["chosen"].get(str(year.new_one(now) - 1))):
            words += f"\n📜 Our word for {year.new_one(now) - 1} was **{old['word']}**."
        if words and (now.month, now.day) == (1, 1):
            words = f"{words[:1850]}\n-# 🎋 Today a slip hangs in the tree for each of you: \"Sakura, my slip\""
        return words[:2000], buttons(*burns, *wishes)

    def gave(self, place: int, who: int, names: set[str]) -> list[tuple[str, str]]:
        """What somebody gave to the games and showed there themselves: in this server, or in a private chat in all of them. No promise, no line of a capsule, nothing tender, and nothing with somebody else in it."""
        bot, then = self.bot, year.new_one(datetime.now())
        here = lambda kept: [one for each, one in kept.kept.items() if not place or each == str(place)]
        found = [("likes", bot.friends.liking(who))]
        found += [("wish", wishes[str(who)]["text"]) for one in here(bot.years) for of, wishes in one["wishes"].items() if of == str(then) and str(who) in wishes]
        found += [("excuse", each["text"]) for one in here(bot.museum) for each in one["pieces"] if each["who"] == who]
        found += [("moment", each["text"]) for one in here(bot.jar) for each in one["moments"] if each["who"] == who]
        found += [("place", each["name"]) for one in here(bot.island) for each in one["fields"].values() if each["who"] == who and each["name"]]
        found += [("guess", each["text"]) for one in here(bot.bingo) if one["year"] == then for each in one["guesses"].values() if each["who"] == who and not each["asks"]]
        sore = lambda text: january.TENDER.search(text) or bingo.SORE.search(text) or museum.REAL.search(text) or bingo.KIN.search(text) or play.TOUCHY.search(text) or feelings.is_sad(text) or guard.is_mean(text) or "<@" in text
        named = lambda text: any(len(name) > 1 and re.search(rf"(?<!\w){re.escape(name)}(?!\w)", text, re.I) for name in names)
        kinds: dict[str, list[tuple[str, str]]] = {}
        for kind, text in found:
            if text and not sore(text) and not named(text) and (kind == "place" or not bingo.a_name_in(text)):
                kinds.setdefault(kind, []).append((kind, " ".join(text.split())[:120]))
        return random.sample([random.choice(each) for each in kinds.values()], len(kinds))

    async def letter_from_then(self, message: discord.Message) -> tuple[str, str]:
        """A letter from the end of the year, for the one who asks. The whole message, and only the words, to be read aloud."""
        bot, who, year_ = self.bot, message.author, year.new_one(datetime.now())
        if self.is_no_moment(message):
            return "The letter can wait. Today I would rather hear how you are. 🌸", ""
        mine, name = who.id == bot.settings.owner, guard.name(who.display_name)
        names = {each for seen in bot.day.seen for each in seen[3].values()} | {bot.settings.owner_name}
        things = self.gave(getattr(message.guild, "id", 0), who.id, names - {name})
        said = ""
        if things and (mine or bot.asked.take(who.id, time.time())):
            async with message.channel.typing():
                said = (await self.anywhere.quick(year.WRITER.format(year=year_, who=name), "\n".join(f"{year.CALLED[kind]}: {text}" for kind, text in things[:3])))[0]
        text = year.letter_in(said, names - {name}) or year.letter_of(things)
        clean = discord.utils.escape_markdown
        more = "-# I made it up, out of what you gave to our games" if things else "-# Give me more to write about: \"Sakura, I like …\", or \"my excuse: …\""
        return f"{play.pick(year.STAMP).format(year=year_)}\n> Dear {clean(name)},\n> {clean(text)}\n> Your Sakura 🌸\n{more}", f"Dear {name}. {text} Your Sakura."

    def others(self, who: Any) -> set[str]:
        """The names she has heard in the last day, and the owner's, without that of this person."""
        return ({name for each in self.bot.day.seen for name in each[3].values()} | {self.bot.settings.owner_name}) - {who.display_name, guard.name(who.display_name)}

    def slip(self, place: int, shared: bool, who: Any) -> str:
        """New Year's Day: a slip out of the tree. In a server each one uncovers a piece of what the year holds for all of them."""
        now = datetime.now()
        if not year.can_draw(now):
            return year.SLIPS_CLOSED.format(year=now.year + ((now.month, now.day) > (1, 1)))
        of, name = year.new_one(now), discord.utils.escape_markdown(guard.name(who.display_name))
        number, many, new = self.bot.years.drew(place, now, who.id) if shared else (who.id, 0, True)
        head = f"🎋 A slip for {name}, {of}. " if new else f"🎋 The tree does not bargain, {name}. It is still this one: "
        return f"{head}{year.slip(place, number, of)}" + (f"\n{year.ahead(place, of, many)}" if shared else "")

    def small_promise(self) -> tuple[str, Any]:
        if not year.can_wish(datetime.now()):
            return "Promises are for the first week of January. The rest of the year, good intentions are free. 🌸", None
        return "A small promise for the new year? Only you see it. If you like, I ask you about it after a week, once. 🤞", button("A small promise", "🤞", "year:promise")

    @for_friends
    async def promise(self, interaction: discord.Interaction) -> None:
        """Written down only after a yes to being asked. What stays unasked is not kept."""
        place = interaction.guild_id
        if not year.can_wish(datetime.now()) or not self.anywhere.member_at(interaction):
            return await whisper(interaction, self.small_promise()[0] if place is not None and not year.can_wish(datetime.now()) else "That only works in a server where I am a member.")

        async def put(sent: discord.Interaction, text: str) -> None:
            said = year.plain(text)
            if not await self.anywhere.is_known(sent):
                return
            if play.HEAVY.search(text) or january.TENDER.search(text):
                return await whisper(sent, play.held(text) if play.HEAVY.search(text) else january.GENTLE)
            if why := year.why_no_promise(said, self.others(sent.user)):
                return await whisper(sent, why)
            which = secrets.token_hex(4)
            self.offered = dict([*self.offered.items(), (which, (place, sent.user.id, said))][-50:])
            view = buttons(("Yes, ask me once", "", f"promise:yes:{which}", GREEN), ("No, do not ask", "", f"promise:no:{which}", GREY))
            await whisper(sent, f"🤞 “{discord.utils.escape_markdown(said)}”\nShall I ask you once how it is going, when you call me here after a week? I will not say what it is.", view=view)

        await interaction.response.send_modal(OneText("A small promise to yourself", "Small and kind. For example: call grandma on Sundays", put))

    async def agreed(self, interaction: discord.Interaction, answer: str, which: str) -> None:
        place, who, text = self.offered.get(which, (0, interaction.user.id, ""))
        if who != interaction.user.id:
            return await whisper(interaction, "That is between the two of us. 😌")
        if not self.offered.pop(which, None):
            said = "I was restarted, and I had not kept it. Write it once more, if you like."
        elif answer == "no":
            said = "Then I have forgotten it already. It is yours. 🌸"
        else:
            at = self.bot.january.promise(place, who, text, time.time())
            said = f"Good. After <t:{int(at)}:D> I ask you once. Until then it lies in a file on {self.bot.settings.owner_name}'s computer. \"Sakura, forget my promise\" deletes it. 🌸"
        await interaction.response.edit_message(content=said, view=None, allowed_mentions=NOBODY)

    async def bring_the_word(self, message: discord.Message) -> bool:
        """After the first week somebody has to count. She does, and says once what the word is. Later it only stands in the first newspaper of a month."""
        kept, now, place = self.bot.january, datetime.now(), getattr(message.guild, "id", 0)
        if not place or now.month != 1 or year.can_wish(now) or not kept.untold(place, now.year) or self.is_no_moment(message) or not await self.bot.is_for_me(message):
            return False
        if place in self.counting:  # two wrote at once
            return False
        self.counting.add(place)
        try:
            words, _view = await self.word_page(place)
        finally:
            self.counting.discard(place)
        await self.bot.reply(message, f"The list is closed, and I have counted twice.\n{words}", allowed_mentions=NOBODY)
        return True

    def is_no_moment(self, message: Any) -> bool:
        """Somebody is sad, or the owner works: her small matters can wait."""
        return self.bot.focus is not None or bool(play.HEAVY.search(message.content)) or feelings.is_sad(message.content) or self.bot.lately.is_sad(message.channel.id, message.author.id, time.time())

    async def there_you_are(self, message: discord.Message) -> bool:
        """The owner calls her for the first time in the new year, and says something else than that. Once, after her answer, and not into something sad or serious."""
        bot, now, said = self.bot, datetime.now(), self.bot.without_me(message.content)
        if message.author.id != bot.settings.owner or year.phase(now.date()) != "first" or bot.day.greeted(bot.settings.owner, now) or said.startswith("!"):
            return False
        if self.is_no_moment(message) or bot.is_no_time_for_games(message, said) or not await bot.is_for_me(message) or bot.day.greeted(bot.settings.owner, now):
            return False
        bot.day.turn(bot.settings.owner, "greeted", now.timestamp())
        if re.search(r"new year|\bhny\b", said, re.I):  # the answer was about that
            return False
        await message.channel.send(random.choice(year.THERE).format(who=bot.settings.owner_name, year=now.year), allowed_mentions=NOBODY)
        return True

    async def ask_kindly(self, message: discord.Message) -> bool:
        """Her one question about a promise, after she has answered something else. She never begins to speak because of it."""
        kept, who, now, place = self.bot.january, message.author.id, time.time(), getattr(message.guild, "id", 0)
        if not place or not kept.asks(place, who, now) or self.is_no_moment(message) or not await self.bot.is_for_me(message):
            return False
        if not kept.asks(place, who, now):  # they wrote twice, and the other message was faster
            return False
        view = buttons(*((label, "", f"promise:{answer}:{who}", GREY) for label, answer in (("Well!", "well"), ("A little", "little"), ("We do not talk about it", "hush"), ("What was it?", "what"))))
        kept.asked(place, who, now)
        try:
            await self.bot.reply(message, january.ASKING.format(who=who), view=view, allowed_mentions=NOBODY)
        except discord.HTTPException:
            kept.asked(place, who, 0)  # it was not heard, so it does not count
            raise
        return True

    async def told(self, interaction: discord.Interaction, answer: str, who: int) -> None:
        """What they say to it. Whatever it is, the promise is deleted then."""
        kept, place = self.bot.january, interaction.guild_id or 0
        if interaction.user.id != who:
            return await whisper(interaction, "That is between the two of us. 😌")
        one = kept.mine(place, who)
        if answer == "what":
            return await whisper(interaction, f"“{discord.utils.escape_markdown(one['text'])}”" if one else "I have deleted it. If you do not remember it either, it is truly free.")
        kept.done(place, who)
        await interaction.response.edit_message(content=random.choice(january.ANSWERED[answer]), view=None, allowed_mentions=NOBODY)

    async def word_page(self, place: int) -> tuple[str, Any]:
        """The list in the first week, and afterwards the word. The first who asks then makes her count."""
        kept, now, clean = self.bot.january, datetime.now(), discord.utils.escape_markdown
        coming = year.new_one(now)
        if year.can_wish(now):
            lines = [f"• **{clean(each['word'])}** ({clean(each['name'])}){': ' + str(votes) + (' vote' if votes == 1 else ' votes') if votes else ''}" for votes, _who, each in kept.count(place)]
            view = button("Give a word", "✍️", "word:give")
            if lines:
                view.add_item(discord.ui.Select(placeholder="Vote for one of the others", custom_id="word:vote", options=[discord.SelectOption(label=each["word"], value=who, description=f"from {each['name']}"[:100]) for _votes, who, each in kept.count(place)]))
            return "\n".join([f"🗳️ **Our word for {coming}**\nEach of you gives one word, and has one vote for somebody else's. {'**Today is the last day**, tomorrow I count.' if (now.month, now.day) == (1, 7) else 'Open until 7 January.'}", *lines])[:2000], view
        async with self.writing[-place]:
            if word := kept.choose(place, now.year):
                answer, _failed = await self.anywhere.quick(january.MOTTO, f"The word: {word}")
                kept.motto(place, now.year, answer)
        one = kept.at(place)["chosen"].get(str(now.year))
        if one and not one.get("told"):
            kept.told(place, now.year)
        return (f"📜 Our word for {now.year}: **{clean(one['word'])}**\n*{clean(one['motto'])}*" if one else "We have no word for this year. In the first week of January we choose one together. 🌸"), None

    def give_word(self, place: int, who: Any, text: str) -> str:
        """Why the word was not taken, or nothing."""
        if guard.is_mean(text) or guard.BAD.search(text):
            return guard.NOT_HERE
        return self.bot.january.give(place, who.id, who.display_name, text) if year.can_wish(datetime.now()) else january.CLOSED

    @for_friends
    async def word(self, interaction: discord.Interaction, what: str) -> None:
        kept, place = self.bot.january, interaction.guild_id
        if place is None:
            return await whisper(interaction, "That is a game for a server.")
        if what == "year:word" or not year.can_wish(datetime.now()):
            await interaction.response.defer(thinking=True)
            words, view = await self.word_page(place)
            await interaction.followup.send(words, allowed_mentions=NOBODY, **({"view": view} if view else {}))
            return

        async def put(sent: discord.Interaction, text: str) -> None:
            if not await self.anywhere.is_known(sent):
                return
            why = self.give_word(place, sent.user, text) if what != "word:vote" else kept.vote(place, sent.user.id, text) if year.can_wish(datetime.now()) else january.CLOSED
            if why:
                return await whisper(sent, why)
            words, view = await self.word_page(place)
            await sent.response.edit_message(content=words, view=view, allowed_mentions=NOBODY)

        if what == "word:vote":
            await put(interaction, chosen(interaction))
        else:
            await interaction.response.send_modal(OneText("Our word of the year", "One word. Everybody here sees it, with your name", put))

    @for_friends
    async def new_year(self, interaction: discord.Interaction, what: str) -> None:
        place, burns = interaction.guild_id or interaction.channel_id, what == "year:burn"
        words, view = self.turn(place)
        can = year.can_burn if burns else year.can_wish
        if not words or what != "year:show" and not can(datetime.now()):
            return await whisper(interaction, "That fire is out. The next one burns on 31 December. 🔥" if burns and words else "Too late, or too early. The fire is on 31 December, the wishes are in the first week of January. 🎆")
        if what == "year:show":
            await interaction.response.send_message(words, view=view, allowed_mentions=NOBODY)
            return

        async def put(sent: discord.Interaction, text: str) -> None:
            if not await self.anywhere.is_known(sent):
                return
            now, where = datetime.now(), (sent.guild_id, sent.channel_id)
            if not can(now):  # it ended while they were writing
                return await whisper(sent, "The year was faster than you.")
            if why := play.held(text) if play.HEAVY.search(text) else "" if burns else play.not_here(text):
                return await whisper(sent, why)
            text = year.plain(text)
            if why := ("" if text else year.NOTHING) if burns else year.why_not(text, self.others(sent.user)):
                return await whisper(sent, why)
            if burns:
                self.bot.years.burn(place, now)
                self.bot.saw(where, f"{sent.user.display_name} left something behind in the old year. I did not look.", [sent.user])
            elif not self.bot.years.wish(place, now, sent.user.id, sent.user.display_name, text):
                return await whisper(sent, "The branches are full. Whisper it to the tree, that counts too.")
            else:
                self.bot.saw(where, f"{sent.user.display_name} hung a wish for {year.new_one(now)} in our tree.", [sent.user])
            words, view = self.turn(place)
            await sent.response.edit_message(content=words, view=view, allowed_mentions=NOBODY)
            await sent.followup.send(random.choice(year.ASHES) if burns else play.pick(year.HUNG).format(year=year.new_one(now)), ephemeral=True)

        await interaction.response.send_modal(OneText("What stays in the old year?", "I burn it, and nobody sees it", put) if burns else OneText("A wish for the new year", f"Everybody here can read it. {year.LONGEST} characters", put))
