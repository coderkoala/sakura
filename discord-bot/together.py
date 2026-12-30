"""What friends do together: the story, the time capsule, and the honorary titles. The part that knows Discord."""

import asyncio
import io
import logging
import random
import re
import secrets
import time
from collections import defaultdict
from datetime import datetime
from typing import Any

import discord

import box
import capsule
import daily
import garden
import january
import play
import post
import reminders
import story
import year
from brain import THINKS_IN_GAMES, pieces

log = logging.getLogger("bot")
NOBODY = discord.AllowedMentions.none()


BOOT = secrets.token_hex(4)  # this run of the program: a form that was opened before a restart is known by it


def is_old(custom_id: str) -> bool:
    return custom_id.startswith("one:") and not custom_id.startswith(f"one:{BOOT}:")


class OneText(discord.ui.Modal):
    """A form with one field, which goes to `then(interaction, text)`."""

    text = discord.ui.TextInput(label="Your line", style=discord.TextStyle.paragraph, max_length=300)

    def __init__(self, title: str, hint: str, then: Any):
        super().__init__(title=title[:45], custom_id=f"one:{BOOT}:{secrets.token_hex(4)}")
        self.text.placeholder, self.then = hint[:100], then

    async def on_submit(self, interaction: discord.Interaction) -> None:
        await self.then(interaction, self.text.value)

    async def on_error(self, interaction: discord.Interaction, error: Exception) -> None:
        await interaction.client.anywhere.failed(interaction, error)


def button(label: str, emoji: str, name: str) -> discord.ui.View:
    """A button that works after a restart too: `on_interaction` reads its name."""
    view = discord.ui.View(timeout=None)
    view.add_item(discord.ui.Button(label=label, emoji=emoji, custom_id=name, style=discord.ButtonStyle.primary))
    view.stop()
    return view


class DigUp(discord.ui.View):
    """The owner takes a capsule away, unopened."""

    def __init__(self, bot: Any):
        super().__init__(timeout=600)
        self.bot = bot
        self.fill()

    def fill(self) -> None:
        self.clear_items()
        if kept := self.bot.capsules.coming()[:25]:
            choose: Any = discord.ui.Select(placeholder="Throw one away, unopened", options=[
                discord.SelectOption(label=each["name"] or "Without a name", value=each["id"], description=f"{datetime.fromtimestamp(each['at']):%d %b %Y, %H:%M}, {len(each['letters'])} letters") for each in kept])

            async def drop(interaction: discord.Interaction) -> None:
                self.bot.capsules.drop(choose.values[0])
                self.fill()
                await interaction.response.edit_message(content=self.words(), view=self)

            choose.callback = drop
            self.add_item(choose)

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        return interaction.user.id == self.bot.settings.owner

    def words(self) -> str:
        lines = [f"- {each['name'] or 'Without a name'}: <t:{int(each['at'])}:f>, {len(each['letters'])} letters" for each in self.bot.capsules.coming()]
        return "\n".join(lines) or "Nothing is buried. For example: `/capsule opens:1 march name:What we hope for`"


class Desk(discord.ui.View):
    """Where the owner strikes lines of the paper, before they are printed or after."""

    def __init__(self, bot: Any, place: int):
        super().__init__(timeout=600)
        self.bot, self.place = bot, place
        self.fill()

    def lines(self) -> dict[str, dict[str, Any]]:
        one = self.bot.post.at(self.place)
        return {which: each for part in ("lines", "printed") for which, each in one[part].items() if each["text"]}

    def fill(self) -> None:
        self.clear_items()
        if kept := self.lines():
            choose: Any = discord.ui.Select(placeholder="Strike a line", options=[discord.SelectOption(label=each["text"][:100], value=which, description=each["name"]) for which, each in kept.items()][:25])

            async def strike(interaction: discord.Interaction) -> None:
                self.bot.post.strike(choose.values[0])
                self.fill()
                await interaction.response.edit_message(content=self.words(), view=self, allowed_mentions=NOBODY)

            choose.callback = strike
            self.add_item(choose)

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        return interaction.user.id == self.bot.settings.owner

    def words(self) -> str:
        coming, clean = self.bot.post.at(self.place)["lines"], discord.utils.escape_markdown
        return "\n".join(f"- {'for the next edition' if which in coming else 'printed'}, {clean(each['name'])}: {clean(each['text'])}" for which, each in self.lines().items()) or "The desk is empty. No line waits, and none is printed."


class Together:
    def __init__(self, anywhere: Any):
        self.anywhere, self.bot = anywhere, anywhere.bot
        self.offered: dict[str, tuple[int, int, str]] = {}  # promises that wait for a yes, and are written nowhere
        self.writing: defaultdict[int | None, asyncio.Lock] = defaultdict(asyncio.Lock)

    # the story

    async def story(self, interaction: discord.Interaction, begin: str, end: bool, undo: bool) -> None:
        here, stories = interaction.channel_id, self.bot.stories
        if not await (self.anywhere.only_owner(interaction) if end or undo else self.anywhere.is_known(interaction)):
            return
        if undo:
            gone = stories.undo(here)
            await interaction.response.send_message(f"Torn out: “{gone}”" if gone else "There is no story here.", ephemeral=True)
            return
        lines = stories.at(here)
        if end:
            if not lines:
                await interaction.response.send_message("There is no story here that I could end.", ephemeral=True)
                return
            await interaction.response.defer(thinking=True)
            async with self.writing[here]:
                await self.finish(interaction)
            return
        if lines and begin.strip():
            await interaction.response.send_message("One story at a time. This one is not over yet: `/story`", ephemeral=True)
            return
        if not lines:
            mine = not begin.strip()
            lines = stories.add(here, 0 if mine else interaction.user.id, "Sakura" if mine else interaction.user.display_name, begin if begin.strip() else random.choice(story.OPENINGS))
        told = story.so_far(lines[-6:], 1800)
        await interaction.response.send_message(f"📖 **Our story**, line {len(lines)}\n{'…' if len(lines) > 6 else ''}{told}", view=self.pen(), allowed_mentions=NOBODY)

    @staticmethod
    def pen() -> discord.ui.View:
        return button("What happens next?", "✍️", "story:add")

    async def write(self, interaction: discord.Interaction) -> None:
        if not await self.anywhere.is_known(interaction):
            return
        lines = self.bot.stories.at(interaction.channel_id)
        if not lines:
            await interaction.response.send_message("This story is over. Begin a new one: `/story`", ephemeral=True)
            return
        await interaction.response.send_modal(OneText("What happens next?", f"… {lines[-1]['text'][-90:]}", self.go_on))

    async def go_on(self, interaction: discord.Interaction, text: str) -> None:
        here, stories, who = interaction.channel_id, self.bot.stories, interaction.user
        if not text.strip() or not await self.anywhere.is_known(interaction) or not await self.anywhere.may_ask(interaction):
            return
        await interaction.response.defer(thinking=True)
        async with self.writing[here]:  # two lines at once must not both bring a twist
            if not stories.at(here):
                await interaction.followup.send("Too late, somebody wrote “the end”. Begin a new one: `/story`")
                return
            lines = stories.add(here, who.id, who.display_name, text)
            shown = [f"✍️ <@{who.id}>: {lines[-1]['text']}{self.bot.came_true(who.id, 'story')}{self.bot.fits(interaction.guild_id or here, {who.id}, wrote=True)}"]
            self.bot.saw((interaction.guild_id, interaction.channel_id), f"{who.display_name} wrote a line of our story.", [who], f"It was: “{lines[-1]['text'][:200]}”")
            if len(lines) < story.MOST_LINES and story.wants_twist(lines):
                said, failed = await self.anywhere.quick(story.TWIST, story.so_far(lines))
                lines = stories.add(here, 0, "Sakura", random.choice(story.HER_TWISTS) if failed else said)
                shown.append(f"🌸 {lines[-1]['text']}")
            await interaction.followup.send("\n".join(shown)[:2000], view=self.pen(), allowed_mentions=NOBODY)
            if len(lines) >= story.MOST_LINES:
                await self.finish(interaction)

    async def finish(self, interaction: discord.Interaction) -> None:
        here = interaction.channel_id
        if not (lines := self.bot.stories.at(here)):
            await interaction.followup.send("It has ended already.")
            return
        said, _failed = await self.anywhere.quick(story.ENDING, story.so_far(lines))
        title, last = story.ending_in(said)
        whole = [*lines, {"who": 0, "name": "Sakura", "text": last}]
        text = story.book(whole, title)
        which = self.bot.stories.finish(here, story.so_far(whole))
        await interaction.followup.send(f"📖 **{title}**\n{last}\n\nThe end. All of it is in the file. I cried, professionally."[:2000], file=discord.File(io.BytesIO(text.encode()), "story.md"), view=button("Draw a cover", "🎨", f"cover:{which}"), allowed_mentions=NOBODY)
        self.bot.saw((interaction.guild_id, interaction.channel_id), "Our story came to its end.", [])

    async def cover(self, interaction: discord.Interaction, which: str) -> None:
        """A picture for a finished story. The owner sees the exact words before anything is drawn, because friends wrote the story."""
        if not await self.anywhere.only_owner(interaction):
            return
        if not (told := self.bot.stories.done(which)):
            await interaction.response.send_message("That story is too long ago, I only keep the last few.", ephemeral=True)
            return
        await interaction.response.defer(thinking=True, ephemeral=True)
        said, _failed = await self.anywhere.quick(story.SCENE, told)
        await self.draw(interaction, [story.scene_in(said), story.scene_in("")], "The cover of our story.")

    async def tree_picture(self, interaction: discord.Interaction) -> None:
        if not await self.anywhere.only_owner(interaction):
            return
        place, trees = interaction.guild_id or interaction.channel_id, self.bot.trees
        if not trees.blooms(place):
            await interaction.response.send_message("The petals have fallen already. Next bloom, then.", ephemeral=True)
            return
        await interaction.response.defer(thinking=True, ephemeral=True)
        await self.draw(interaction, [trees.scene(place), trees.scene(place, guests=False)], "Our cherry tree, from life. It held still for me.")

    async def draw(self, interaction: discord.Interaction, scenes: list[str], title: str) -> None:
        """Two yeses of the owner: one to the exact words, one to the picture. The first scene counts that names none of the owner's own figures."""
        try:
            for words in scenes:
                if not await self.anywhere.on_computer("names_a_figure", words):
                    break
            else:
                raise RuntimeError("the words name one of your own figures")
            view = self.anywhere.yes_or_no()
            await interaction.followup.send(f"I would draw this. It takes about a minute, and you see it first:\n> {words}", view=view, ephemeral=True)
            await view.wait()
            if not view.said:
                return
            made = await self.anywhere.on_computer("draw", words, "wide")
        except Exception as exc:
            log.warning("No picture: %s", exc)
            await interaction.followup.send(f"I could not draw it: {str(exc)[:300]}", ephemeral=True)
            return
        view = self.anywhere.yes_or_no()  # a stray person can get into a picture whatever the words say
        await interaction.followup.send("Shall I show this to everybody? If somebody is in it who looks like a real person, say no.", file=discord.File(made, "picture.png"), view=view, ephemeral=True)
        await view.wait()
        if view.said:
            await interaction.followup.send(f"🎨 {title}", file=discord.File(made, "picture.png"))

    # the question of the day

    async def ask_daily(self, now: datetime) -> None:
        """Only in channels where the owner switched it on, and only while somebody answers."""
        asked = self.bot.questions
        for channel in asked.due(now):
            place = self.bot.get_channel(channel)
            if place is None:
                continue
            before, number = list(asked.kept[str(channel)]["answers"].values()), asked.next(channel)
            said = ""
            if len(before) > 1:
                chosen, _failed = await self.anywhere.quick(daily.FAVOURITE, "\n".join(f"{at}. {each['text']}" for at, each in enumerate(before, 1)))
                said = daily.liked(chosen, before)
            if str(channel) not in asked.kept:  # switched off while she was reading
                continue
            try:
                sent = await place.send(f"{said}☀️ **Question of the day**\n{daily.QUESTIONS[number]}", view=self.reply_button(), allowed_mentions=NOBODY)
            except (discord.Forbidden, discord.NotFound) as exc:
                log.warning("No question of the day in %s any more: %s", channel, exc)
                asked.keep(channel, None)
                continue
            asked.went(channel, number, sent.id, now)

    @staticmethod
    def reply_button() -> discord.ui.View:
        return button("My answer", "💬", "daily:answer")

    async def reply(self, interaction: discord.Interaction) -> None:
        if not await self.anywhere.is_known(interaction):
            return
        one, message = self.bot.questions.kept.get(str(interaction.channel_id)), interaction.message.id
        if one is None or one["message"] != message:
            await interaction.response.send_message("That one is over. Good answers keep, though.", ephemeral=True)
            return

        async def put(sent: discord.Interaction, text: str) -> None:
            if not text.strip() or not await self.anywhere.is_known(sent):
                return
            if not self.bot.questions.answer(sent.channel_id, message, sent.user.id, sent.user.display_name, text):
                await sent.response.send_message("The page is full, or the question is over.", ephemeral=True)
                return
            await sent.response.edit_message(content=self.bot.questions.show(sent.channel_id)[:2000], allowed_mentions=NOBODY)

        await interaction.response.send_modal(OneText("Question of the day", one["question"], put))

    async def replied(self, message: discord.Message) -> bool:
        """An answer written as a plain reply to the question. She puts it on the page, and does not take it for a question to her."""
        reference = message.reference
        if message.guild is None or reference is None or not message.content.strip():
            return False
        if (put := self.bot.questions.answer(message.channel.id, reference.message_id or 0, message.author.id, message.author.display_name, message.content)) is None:
            return False
        if put:
            await message.channel.get_partial_message(reference.message_id).edit(content=self.bot.questions.show(message.channel.id)[:2000], allowed_mentions=NOBODY)
        return True

    # the box under the tree

    async def box(self, interaction: discord.Interaction) -> None:
        if not await self.anywhere.is_known(interaction):
            return
        place, boxes = interaction.guild_id or interaction.channel_id, self.bot.boxes
        if not boxes.there(place):
            await interaction.response.send_message("It is open already. The next one comes in a few days, to people who water.", ephemeral=True)
            return
        await interaction.response.send_message(boxes.told(place, interaction.user.id, datetime.now().date()), view=button("Try the lock", "🔒", "box:try"), ephemeral=True)

    async def try_lock(self, interaction: discord.Interaction) -> None:
        if await self.anywhere.is_known(interaction):
            await interaction.response.send_modal(OneText("Four signs, in their order", "fox, moon, bell, key", self.turn_lock))

    async def turn_lock(self, interaction: discord.Interaction, text: str) -> None:
        """Everybody sees what was tried and how many signs were right, so a wrong try helps too."""
        if not await self.anywhere.is_known(interaction):
            return
        place, today, who, boxes, signs = interaction.guild_id or interaction.channel_id, datetime.now().date(), interaction.user, self.bot.boxes, box.read(text)
        hidden = "It is open already." if not boxes.there(place) else f"Four different signs, for example: fox, moon, bell, key. There are {', '.join(box.SIGNS.values())}." if not signs else "The lid needs four hands. Somebody else has to look at the box first." if len(boxes.at(place)["known"]) < 2 else ""
        if not hidden and (right := boxes.attempt(place, who.id, signs, today)) is None:
            hidden = "One try a day for each of you. Give the others your best idea."
        if hidden:
            await interaction.response.send_message(hidden, ephemeral=True)
            return
        shown = f"<@{who.id}> tries {' '.join(signs)}"
        if right < len(signs):
            await interaction.response.send_message(f"🔒 {shown}: **{right}** at the right place. One try a day for each of you.", allowed_mentions=NOBODY)
            return
        find, helped = boxes.open(place, today)
        helped = list(dict.fromkeys([who.id, *helped]))
        for each in helped:
            self.bot.friends.count("box", each)
        self.bot.saw((interaction.guild_id, interaction.channel_id), f"{who.display_name} opened the box under our tree, with the help of the others. In it was {box.FINDS[find]}.", [who])
        await interaction.response.send_message(f"📦 {shown}. **Click. It opens!**\nIn it: {find} {box.FINDS[find]}.\nTogether: {', '.join(f'<@{each}>' for each in helped)}. It stays under our tree. I saw all of it, and I am only a little jealous. 🌸", allowed_mentions=NOBODY)

    # the turn of the year

    def turn(self, place: int) -> tuple[str, discord.ui.View]:
        """The page of today with its buttons. Empty on most other days."""
        now, view = datetime.now(), discord.ui.View(timeout=None)
        for can, label, emoji, name in ((year.can_burn(now), "Leave something behind", "🔥", "year:burn"), (year.can_wish(now), "Hang a wish", "🎐", "year:wish"), (year.can_wish(now), "A small promise", "🤞", "year:promise"), (year.can_wish(now), "Our word of the year", "🗳️", "year:word")):
            if can:
                view.add_item(discord.ui.Button(label=label, emoji=emoji, custom_id=name, style=discord.ButtonStyle.primary))
        view.stop()
        words = self.bot.years.show(place, now, self.bot.trees.at(place))
        if words and (old := self.bot.january.at(place)["chosen"].get(str(year.new_one(now) - 1))):
            words += f"\n📜 Our word for {year.new_one(now) - 1} was **{old['word']}**."
        return words[:2000], view

    # the promise and the word of the first week

    def small_promise(self) -> tuple[str, Any]:
        if not year.can_wish(datetime.now()):
            return "Promises are for the first week of January. The rest of the year, good intentions are free. 🌸", None
        return "A small promise for the new year? Only you see it. If you like, I ask you about it after a week, once. 🤞", button("A small promise", "🤞", "year:promise")

    async def promise(self, interaction: discord.Interaction) -> None:
        """Written down only after a yes to being asked. What stays unasked is not kept."""
        if not await self.anywhere.is_known(interaction):
            return
        place = interaction.guild_id
        if not year.can_wish(datetime.now()) or place is None or self.bot.get_channel(interaction.channel_id) is None:
            await interaction.response.send_message(self.small_promise()[0] if place is not None and not year.can_wish(datetime.now()) else "That only works in a server where I am a member.", ephemeral=True)
            return

        async def put(sent: discord.Interaction, text: str) -> None:
            said = " ".join(text.split())[: january.LONGEST]
            if not said or not await self.anywhere.is_known(sent):
                return
            if play.HEAVY.search(text) or january.TENDER.search(text):
                await sent.response.send_message(play.HELD if play.HEAVY.search(text) else january.GENTLE, ephemeral=True)
                return
            which = secrets.token_hex(4)
            self.offered = dict([*self.offered.items(), (which, (place, sent.user.id, said))][-50:])
            view = discord.ui.View(timeout=None)
            for label, answer, style in (("Yes, ask me once", "yes", discord.ButtonStyle.success), ("No, do not ask", "no", discord.ButtonStyle.secondary)):
                view.add_item(discord.ui.Button(label=label, custom_id=f"promise:{answer}:{which}", style=style))
            view.stop()
            await sent.response.send_message(f"🤞 “{discord.utils.escape_markdown(said)}”\nShall I ask you how it is going? Once: when you call me here after a week. I do not say aloud what it is.", view=view, ephemeral=True, allowed_mentions=NOBODY)

        await interaction.response.send_modal(OneText("A small promise to yourself", "Small and kind. For example: call grandma on Sundays", put))

    async def agreed(self, interaction: discord.Interaction, answer: str, which: str) -> None:
        place, who, text = self.offered.pop(which, (0, 0, ""))
        if who != interaction.user.id or not self.bot.allowlist.allows(who):
            said = "I was restarted, and I had not kept it. Write it once more, if you like."
        elif answer == "no":
            said = "Then I have forgotten it already. It is yours. 🌸"
        else:
            at = self.bot.january.promise(place, who, text, time.time())
            said = f"Good. After <t:{int(at)}:D> I ask once, and never again. Until then it lies in a file on the computer of {self.bot.settings.owner_name}. \"Sakura, forget my promise\" deletes it. 🌸"
        await interaction.response.edit_message(content=said, view=None, allowed_mentions=NOBODY)

    async def ask_kindly(self, message: discord.Message) -> None:
        """Her one question about a promise, after she has answered something else. She never begins to speak because of it."""
        kept, who, now, place = self.bot.january, message.author.id, time.time(), getattr(message.guild, "id", 0)
        if not place or not kept.asks(place, who, now) or play.HEAVY.search(message.content) or self.bot.focus is not None or not await self.bot.is_for_me(message):
            return
        if not kept.asks(place, who, now):  # they wrote twice, and the other message was faster
            return
        view = discord.ui.View(timeout=None)
        for label, answer in (("Well!", "well"), ("A little", "little"), ("We do not talk about it", "hush"), ("What was it?", "what")):
            view.add_item(discord.ui.Button(label=label, custom_id=f"promise:{answer}:{who}", style=discord.ButtonStyle.secondary))
        view.stop()
        kept.asked(place, who, now)
        try:
            await self.bot.reply(message, january.ASKING.format(who=who), view=view, allowed_mentions=NOBODY)
        except discord.HTTPException:
            kept.asked(place, who, 0)  # it was not heard, so it does not count
            raise

    async def told(self, interaction: discord.Interaction, answer: str, who: int) -> None:
        """What they say to it. Whatever it is, the promise is deleted then."""
        kept, place = self.bot.january, interaction.guild_id or 0
        if interaction.user.id != who:
            await interaction.response.send_message("That is between the two of us. 😌", ephemeral=True)
            return
        one = kept.mine(place, who)
        if answer == "what":
            await interaction.response.send_message(f"“{discord.utils.escape_markdown(one['text'])}”" if one else "I have deleted it. If you do not remember it either, it is truly free.", ephemeral=True, allowed_mentions=NOBODY)
            return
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
            return "\n".join([f"🗳️ **Our word for {coming}**\nEach of you gives one word, and has one vote for somebody else's. Open until 7 January.", *lines])[:2000], view
        async with self.writing[-place]:
            if word := kept.choose(place, now.year):
                answer, _failed = await self.anywhere.quick(january.MOTTO, f"The word: {word}")
                kept.motto(place, now.year, answer)
        one = kept.at(place)["chosen"].get(str(now.year))
        return (f"📜 Our word for {now.year}: **{clean(one['word'])}**\n*{clean(one['motto'])}*" if one else "We have no word for this year. In the first week of January we choose one together. 🌸"), None

    async def word(self, interaction: discord.Interaction, what: str) -> None:
        if not await self.anywhere.is_known(interaction):
            return
        kept, place = self.bot.january, interaction.guild_id
        if place is None:
            await interaction.response.send_message("That is a game for a server.", ephemeral=True)
            return
        if what == "year:word" or not year.can_wish(datetime.now()):
            await interaction.response.defer(thinking=True)
            words, view = await self.word_page(place)
            await interaction.followup.send(words, allowed_mentions=NOBODY, **({"view": view} if view else {}))
            return

        async def put(sent: discord.Interaction, text: str) -> None:
            if not await self.anywhere.is_known(sent):
                return
            why = "The first week is over, and the list is closed." if not year.can_wish(datetime.now()) else kept.vote(place, sent.user.id, text) if what == "word:vote" else kept.give(place, sent.user.id, sent.user.display_name, text)
            if why:
                await sent.response.send_message(why, ephemeral=True, allowed_mentions=NOBODY)
                return
            words, view = await self.word_page(place)
            await sent.response.edit_message(content=words, view=view, allowed_mentions=NOBODY)

        if what == "word:vote":
            await put(interaction, str(((interaction.data or {}).get("values") or [""])[0]))
        else:
            await interaction.response.send_modal(OneText("Our word of the year", "One word. Everybody here sees it, with your name", put))

    async def new_year(self, interaction: discord.Interaction, what: str) -> None:
        if not await self.anywhere.is_known(interaction):
            return
        place, burns = interaction.guild_id or interaction.channel_id, what == "year:burn"
        words, view = self.turn(place)
        can = year.can_burn if burns else year.can_wish
        if not words or what != "year:show" and not can(datetime.now()):
            await interaction.response.send_message("That fire is out, and the old year with it." if burns and words else "Too late, or too early. The fire is on 31 December, the wishes are in the first week of January. 🎆", ephemeral=True)
            return
        if what == "year:show":
            await interaction.response.send_message(words, view=view, allowed_mentions=NOBODY)
            return

        async def put(sent: discord.Interaction, text: str) -> None:
            if not text.strip() or not await self.anywhere.is_known(sent):
                return
            now, where = datetime.now(), (sent.guild_id, sent.channel_id)
            if not can(now):  # it ended while they were writing
                await sent.response.send_message("The year was faster than you.", ephemeral=True)
                return
            if play.HEAVY.search(text):
                await sent.response.send_message(play.HELD, ephemeral=True)
                return
            if burns:
                self.bot.years.burn(place, now)
                self.bot.saw(where, f"{sent.user.display_name} left something behind in the old year. I did not look.", [sent.user])
            elif not self.bot.years.wish(place, now, sent.user.id, sent.user.display_name, text):
                await sent.response.send_message("The branches are full. Whisper it to the tree, that counts too.", ephemeral=True)
                return
            else:
                self.bot.saw(where, f"{sent.user.display_name} hung a wish for {year.new_one(now)} in our tree.", [sent.user])
            words, view = self.turn(place)
            await sent.response.edit_message(content=words, view=view, allowed_mentions=NOBODY)
            await sent.followup.send(random.choice(year.ASHES) if burns else "It hangs well. I will show it to you again on 31 December. 🎐", ephemeral=True)

        await interaction.response.send_modal(OneText("What stays in the old year?", "I burn it, and nobody sees it", put) if burns else OneText("A wish for the new year", f"Everybody here can read it. {year.LONGEST} characters", put))

    # the newspaper

    def is_open(self, channel: Any, place: int, here: int) -> bool:
        """What happened in a channel may stand in the paper when it was in this one, or where everybody in the same server can read it."""
        if channel == here:
            return True
        found = self.bot.get_channel(channel)
        if found is None or getattr(getattr(found, "guild", None), "id", None) != place or isinstance(found, discord.Thread) and found.is_private():
            return False
        return found.permissions_for(found.guild.default_role).view_channel

    def headlines(self, place: int, here: int, before: dict[str, Any]) -> list[tuple[str, str]]:
        """Only from what is written down about this server anyway, and about nobody who does not want it."""
        bot, now, clean = self.bot, datetime.now(), discord.utils.escape_markdown
        at, tree, one, burned = now.timestamp(), bot.trees.at(place), bot.boxes.at(place), bot.years.at(place)
        seen = [(what, people) for when, channel, what, people, _more in bot.day.seen if 0 <= at - when < bot.day.LASTS and self.is_open(channel, place, here)]
        noted = post.from_notes(seen, self.may_be_named, clean)
        titles = [(clean(each["name"]), clean(each["title"])) for who, each in bot.friends.titles.items() if self.may_be_named(int(who)) and 0 <= at - each["at"] < post.WEEK and self.is_open(each["channel"], place, here)]
        capsules = [len(each["letters"]) for each in bot.capsules.coming() if 0 <= at - each["since"] < post.WEEK and self.is_open(each["channel"], place, here)]
        turned = now.month == 1 and now.day <= 7 or (now.month, now.day) == (12, 31)
        week = post.of_the_week(now, tree, [each[1] for each in garden.STAGES if each[0] <= tree["water"]][-1], before, one, box.FINDS.get(one["found"][-1], "") if one["found"] else "", titles, capsules,
                                burned["burned"].get(str(year.new_one(now) - 1), 0) if turned else 0, len(burned["wishes"].get(str(year.new_one(now)), {})) if turned else 0)
        kinds = {kind for kind, _text in noted}
        return [*(each for each in week if not (each[0] == "box" and "opened" in kinds)), *reversed(noted)]

    def may_be_named(self, who: int) -> bool:
        return self.bot.allowlist.allows(who) and not self.bot.post.out(who)

    async def paper(self, place: int, here: int, who: int) -> tuple[str, discord.ui.View]:
        """The Petal Post. The model is asked once a day for each server, and without it there is a paper all the same."""
        bot, now = self.bot, datetime.now()
        async with self.writing[-place]:
            tree = bot.trees.at(place)
            one = bot.post.edition(place, now.timestamp(), tree, bot.settings.owner)
            found = self.headlines(place, here, one["before"])
            if one["day"] != now.date().isoformat():
                kind, answer = post.mood([kind for kind, _text in found]), ""
                if who == bot.settings.owner or bot.asked.take(who, time.time()):
                    answer, _failed = await self.anywhere.quick(post.RULES, f"The mood of the group this week: {kind}. The month: {now:%B}. The advertisement is from this column: {random.choice(post.GOODS)}.", THINKS_IN_GAMES)
                names = [bot.settings.owner_name, *(name for each in bot.day.seen for name in each[3].values()), *(each["name"] for each in bot.friends.titles.values())]
                weather, advert = post.pieces_in(answer, kind, names)
                bot.post.change(place, day=now.date().isoformat(), weather=weather, advert=advert)
                one = bot.post.at(place)
        view = button("Hand in a line", "✍️", "post:line")
        view.add_item(discord.ui.Button(label="Editor's desk", emoji="🗂️", custom_id="post:desk", style=discord.ButtonStyle.secondary))
        return post.page(one, now.date(), found, tree, self.may_be_named, discord.utils.escape_markdown), view

    async def hand_in(self, interaction: discord.Interaction) -> None:
        """One line for the next edition. The owner hears of it, and can strike it."""
        if not await self.anywhere.is_known(interaction):
            return
        kept, place = self.bot.post, interaction.guild_id
        if place is None or not kept.at(place)["number"]:
            await interaction.response.send_message("There is no paper here yet. Say: Sakura, the newspaper", ephemeral=True)
            return

        async def put(sent: discord.Interaction, text: str) -> None:
            if not await self.anywhere.is_known(sent):
                return
            if not text.strip() or play.HEAVY.search(text):
                await sent.response.send_message(play.HELD if text.strip() else "An empty line. Bold, but no.", ephemeral=True)
                return
            if kept.out(sent.user.id):
                await sent.response.send_message("You asked me to leave you out of the paper. Say \"Sakura, put me back in the newspaper\" first.", ephemeral=True)
                return
            now = time.time()
            which, why = kept.hand_in(place, sent.user.id, sent.user.display_name, text, now)
            comes = int(max(kept.at(place)["at"] + post.WEEK, now if self.anywhere.is_owner(sent) else now + post.WAITS))
            await sent.response.send_message(why or f"Taken! It can be printed from <t:{comes}:D> on, with your name, unless {self.bot.settings.owner_name} strikes it. ✍️", ephemeral=True, allowed_mentions=NOBODY)
            if which and not self.anywhere.is_owner(sent):
                line, clean = kept.at(place)["lines"][which], discord.utils.escape_markdown
                try:
                    await self.bot.to_owner(f"📰 A line for the Petal Post{f' in {clean(sent.guild.name)}' if getattr(sent.guild, 'name', '') else ''}, from {clean(line['name'])}: “{clean(line['text'])}”\nIt can be printed from <t:{comes}:f> on.", view=button("Strike it", "✂️", f"strike:{which}"), allowed_mentions=NOBODY)
                except discord.HTTPException as exc:  # it is on the desk all the same
                    log.warning("The owner did not hear of a line for the paper: %s", exc)

        await interaction.response.send_modal(OneText("A line for the Petal Post", f"Everybody here can read it, with your name. The first {post.LONGEST} characters", put))

    async def strike(self, interaction: discord.Interaction, which: str) -> None:
        if await self.anywhere.only_owner(interaction):
            said = "✂️ Struck." if self.bot.post.strike(which) else "It is no longer there."
            await interaction.response.edit_message(content=f"{interaction.message.content}\n{said}"[:2000], view=None, allowed_mentions=NOBODY)

    async def desk(self, interaction: discord.Interaction) -> None:
        if await self.anywhere.only_owner(interaction):
            desk = Desk(self.bot, interaction.guild_id or 0)
            await interaction.response.send_message(desk.words(), view=desk, ephemeral=True, allowed_mentions=NOBODY)

    # the time capsule

    async def capsule(self, interaction: discord.Interaction, opens: str, name: str) -> None:
        if not await self.anywhere.only_owner(interaction):
            return
        if not opens.strip():
            view = DigUp(self.bot)
            await interaction.response.send_message(view.words()[:2000], ephemeral=True, **({"view": view} if view.children else {}))
            return
        now, said = datetime.now(), ""
        if not interaction.guild_id or self.bot.get_channel(interaction.channel_id) is None:
            said = "I can only bury one where I am a member, or I could not open it there."
        elif (at := reminders.moment(opens, now)) is None:
            said = "When shall I open it? For example: in 30 days, 1 march, friday 18:00."
        else:
            try:
                one = self.bot.capsules.bury(at.timestamp(), now.timestamp(), interaction.channel_id, name)
            except ValueError as exc:
                said = str(exc)
        if said:
            await interaction.response.send_message(said, ephemeral=True)
            return
        await interaction.response.send_message(self.lid(one), view=button("Put a line in", "💌", f"capsule:{one['id']}"), allowed_mentions=NOBODY)

    @staticmethod
    def lid(one: dict[str, Any]) -> str:
        return (f"⏳ **A time capsule{': ' + one['name'] if one['name'] else ''}**\nI open it here <t:{int(one['at'])}:F>, <t:{int(one['at'])}:R>, for everybody to read. One line each, until then I show it to nobody."
                f" (It lies in a file on my person's computer, so no state secrets.)\nLetters: {len(one['letters'])}")

    async def letter(self, interaction: discord.Interaction, which: str) -> None:
        if not await self.anywhere.is_known(interaction):
            return
        one = self.bot.capsules.kept.get(which)
        if one is None:
            await interaction.response.send_message("This one is no longer in the ground.", ephemeral=True)
            return

        async def put(sent: discord.Interaction, text: str) -> None:
            if not text.strip() or not await self.anywhere.is_known(sent):
                return
            many = self.bot.capsules.put(which, sent.user.id, sent.user.display_name, text)
            if many is None:
                await sent.response.send_message("It is full, or open already.", ephemeral=True)
                return
            self.bot.saw((sent.guild_id, sent.channel_id), f"{sent.user.display_name} put a letter into the time capsule.", [sent.user])
            await sent.response.edit_message(content=self.lid(self.bot.capsules.kept[which]), allowed_mentions=NOBODY)
            await sent.followup.send("It is in. Press again if you want to change it.", ephemeral=True)

        await interaction.response.send_modal(OneText("A line for later", "What will be true by then?", put))

    async def open(self, now: float) -> None:
        """The capsules whose day has come. One that Discord does not take stays in the ground until the next look."""
        for one in self.bot.capsules.due(now):
            allows = self.bot.allowlist.allows
            rung = discord.AllowedMentions(everyone=False, roles=False, users=[discord.Object(int(each)) for each in one["letters"] if allows(int(each))])
            for number, piece in enumerate(pieces(capsule.opened(one))):
                if number < one.get("sent", 0):
                    continue
                try:
                    try:
                        place = await self.bot.place(one["channel"])
                        if place is None:
                            raise LookupError
                        await place.send(piece, allowed_mentions=rung)
                    except (LookupError, discord.Forbidden, discord.NotFound):  # the channel is gone
                        await self.bot.to_owner(piece)
                except Exception as exc:  # nothing is thrown away, and the next capsule has its turn
                    log.warning("A time capsule could not be opened, I try again: %s: %s", type(exc).__name__, exc)
                    self.bot.capsules.change(one["id"], at=now + (3600 if isinstance(exc, discord.HTTPException) and exc.status < 500 else 60))
                    break
                self.bot.capsules.change(one["id"], sent=number + 1)
            else:
                self.bot.capsules.drop(one["id"])

    # honorary titles

    async def title(self, interaction: discord.Interaction, who: Any, new: bool, forget: bool) -> None:
        """Everybody known may look, ask for their own, and give it back. For others only the owner decides."""
        kept, mine, now = self.bot.friends, self.anywhere.is_owner(interaction), time.time()
        if not await self.anywhere.is_known(interaction):
            return
        whom, own = who or interaction.user, who is None or who.id == interaction.user.id
        old, seen = kept.titles.get(str(whom.id)), [each for each in self.bot.day.about(whom.id, interaction.channel_id, now) if not play.DEMANDS.search(" ".join(re.findall(r"“(.*?)”", each)))]
        said, hidden = "", True
        if whom.id == self.bot.user.id:
            said, hidden = f"I have one already: Sakura, First of Her Name, Property of {self.bot.settings.owner_name}. 😌", False
        elif forget:
            said = "Only your own. 😌" if not own and not mine else "The title and its joke are forgotten." if kept.untitle(whom.id) else "There was no title."
        elif old and not new:
            said, hidden = f"🎖️ <@{whom.id}>, **{old['title']}**" + (f"\n{old['why']}" if old["channel"] == interaction.channel_id else ""), False
        elif not own and not mine:
            said = "They must ask for it themselves."
        elif not self.bot.allowlist.allows(whom.id):
            said = "I only give titles to people my person trusts."
        elif old and not mine and now - old["at"] < play.TITLE_LASTS:
            said = f"One title a week. You will be **{old['title']}** a little longer."
        elif not seen:
            said = "A title must be earned, and I saw nothing here in the last day. Water the tree or fight a duel."
        if said:
            await interaction.response.send_message(said, ephemeral=hidden, allowed_mentions=NOBODY)
            return
        if not await self.anywhere.may_ask(interaction):
            return
        await interaction.response.defer(thinking=True)
        found = None
        for _try in range(2):  # the first one may use their own words
            answer, failed = await self.anywhere.quick(play.TITLE, "\n".join(f"{number}. {each}" for number, each in enumerate(seen, 1)))
            if failed or (found := play.title_in(answer, seen, whom.display_name)):
                break
        title, why, joke = found or (lambda usual: (usual[0], seen[-1], usual[1]))(random.choice(play.TITLES))
        kept.entitle(whom.id, whom.display_name[:40], title, why, joke, interaction.channel_id, now)
        await interaction.followup.send(f"🎖️ Kneel, <@{whom.id}>{', ' + old['title'] if old else ''}. Rise as **{title}**.\nFor the record: {why}{self.bot.came_true(whom.id, 'title')}", allowed_mentions=NOBODY)
        self.bot.saw((interaction.guild_id, interaction.channel_id), f"I gave {whom.display_name} the title {title}.", [whom])


def named(custom_id: str) -> tuple[str, str]:
    """What a button of this file is for, and which one it means."""
    if match := re.fullmatch(r"(capsule|cover|strike):([0-9a-f]{8})", custom_id):
        return match[1], match[2]
    if re.fullmatch(r"tree:(?:draw|water)|box:(?:look|try)|year:(?:show|burn|wish|promise|word)|word:(?:give|vote)|post:(?:line|desk)", custom_id):
        return custom_id, ""
    return {"story:add": "story", "daily:answer": "daily"}.get(custom_id, ""), ""
