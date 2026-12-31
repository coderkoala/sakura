"""The turn of the year on Discord: what is burned, wishes, a small promise and the word for the year. A part of `Together`."""

import logging
import random
import secrets
import time
from datetime import datetime
from typing import Any

import discord

import feelings
import guard
import january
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
        return words[:2000], buttons(*burns, *wishes)

    def look_back(self, place: int) -> str:
        """What the first week was, on its last day. Counted, and nobody is named."""
        bot, now = self.bot, datetime.now()
        wishes, words = len(bot.years.at(place)["wishes"].get(str(now.year), {})), self.bot.january.count(place)
        many = lambda number, one, more: f"{number} {one if number == 1 else more}"
        lines = [f"🎐 {many(wishes, 'wish hangs', 'wishes hang')} in our tree." if wishes else "",
                 f"📜 {many(len(taken), 'first is', 'firsts are')} taken: say \"the firsts\"." if (taken := bot.firsts.seen(place, now.date())) else "",
                 f"🫙 {many(len(moments), 'good moment lies', 'good moments lie')} in the jar." if (moments := [each for each in bot.jar.moments(place, now.timestamp()) if datetime.fromtimestamp(each["at"]).year == now.year]) else "",
                 f"🗳️ {many(len(words), 'word wants', 'words want')} to be our word of the year. Tomorrow I count." if words else "🗳️ We have no word for the year yet. Today is the last day to give one."]
        return "\n".join([f"🌅 **The first week of {now.year} is almost full.** One down, and it was a good one to have you in.", *filter(None, lines), "The lists close tonight. The rest of the year stays open. 🌸"])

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
            said = " ".join(text.split())[: january.LONGEST]
            if not await self.anywhere.is_known(sent):
                return
            if play.HEAVY.search(text) or january.TENDER.search(text):
                return await whisper(sent, play.HELD if play.HEAVY.search(text) else january.GENTLE)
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
            why = guard.NOT_HERE if what != "word:vote" and (guard.is_mean(text) or guard.BAD.search(text)) else "The first week is over, and the list is closed." if not year.can_wish(datetime.now()) else kept.vote(place, sent.user.id, text) if what == "word:vote" else kept.give(place, sent.user.id, sent.user.display_name, text)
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
            if why := play.HELD if play.HEAVY.search(text) else "" if burns else play.not_here(text):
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
            await sent.followup.send(random.choice(year.ASHES) if burns else play.pick(year.HUNG), ephemeral=True)

        await interaction.response.send_modal(OneText("What stays in the old year?", "I burn it, and nobody sees it", put) if burns else OneText("A wish for the new year", f"Everybody here can read it. {year.LONGEST} characters", put))
