"""What friends do together: the story, the time capsule, and the honorary titles. The part that knows Discord."""

import asyncio
import io
import logging
import random
import re
import time
from collections import defaultdict
from datetime import datetime
from typing import Any

import discord

import box
import capsule
import daily
import drawing
import guard
import play
import reminders
import story
from brain import pieces
from guessing import Cards
from hideout import Hideout
from newsroom import Newsroom
from newyear import NewYear
from slowly import Paths
from widgets import NOBODY, OneText, Shelf, button, for_friends, for_owner, whisper

log = logging.getLogger("bot")
FULL = "The capsule is full, or it was opened already."


def lines_in(one: dict[str, Any]) -> str:
    many = len(one["letters"])
    return f"{many} line{'' if many == 1 else 's'}"


class DigUp(Shelf):
    """The owner takes a capsule away, unopened."""

    hint = "Throw one away, unopened"

    def there(self) -> list[tuple[str, str, str]]:
        return [(each["id"], each["name"] or "Without a name", f"{datetime.fromtimestamp(each['at']):%d %b %Y, %H:%M}, {lines_in(each)}") for each in self.bot.capsules.coming()]

    def drop(self, which: str) -> None:
        self.bot.capsules.drop(which)

    def words(self) -> str:
        lines = [f"- {each['name'] or 'Without a name'}: <t:{int(each['at'])}:f>, {lines_in(each)}" for each in self.bot.capsules.coming()]
        return "\n".join(lines) or "Nothing is buried. For example: `/capsule opens:1 march name:What we hope for`"


class Together(NewYear, Newsroom, Hideout, Paths, Cards):
    def __init__(self, anywhere: Any):
        self.anywhere, self.bot = anywhere, anywhere.bot
        self.offered: dict[str, tuple[int, int, str]] = {}  # promises that wait for a yes, and are written nowhere
        self.counting: set[int] = set()  # servers whose word of the year she is counting right now
        self.writing: defaultdict[int | None, asyncio.Lock] = defaultdict(asyncio.Lock)

    # the story

    async def story(self, interaction: discord.Interaction, begin: str, end: bool, undo: bool) -> None:
        here, stories = interaction.channel_id, self.bot.stories
        if not await (self.anywhere.only_owner(interaction) if end or undo else self.anywhere.is_known(interaction)):
            return
        if undo:
            gone = stories.undo(here)
            return await whisper(interaction, f"Torn out: “{gone}”" if gone else "There is no story here.")
        lines = stories.at(here)
        if end:
            if not lines:
                return await whisper(interaction, "There is no story here that I could end.")
            await interaction.response.defer(thinking=True)
            async with self.writing[here]:
                await self.finish(interaction)
            return
        if lines and begin.strip():
            return await whisper(interaction, "One story at a time. This one is not over yet: `/story`")
        if not lines:
            mine = not begin.strip()
            lines = stories.add(here, 0 if mine else interaction.user.id, "Sakura" if mine else interaction.user.display_name, begin if begin.strip() else random.choice(story.OPENINGS))
        told = story.so_far(lines[-6:], 1800)
        await interaction.response.send_message(f"📖 **Our story**, line {len(lines)}\n{'…' if len(lines) > 6 else ''}{told}", view=self.pen(), allowed_mentions=NOBODY)

    @staticmethod
    def pen() -> discord.ui.View:
        return button("What happens next?", "✍️", "story:add")

    @for_friends
    async def write(self, interaction: discord.Interaction) -> None:
        lines = self.bot.stories.at(interaction.channel_id)
        if not lines:
            return await whisper(interaction, "This story is over. Begin a new one: `/story`")
        await interaction.response.send_modal(OneText("What happens next?", f"… {lines[-1]['text'][-90:]}", self.go_on))

    async def go_on(self, interaction: discord.Interaction, text: str) -> None:
        here, stories, who = interaction.channel_id, self.bot.stories, interaction.user
        if guard.SLURS.search(text) and await self.anywhere.is_known(interaction):
            return await whisper(interaction, guard.NOT_HERE)
        if not await self.anywhere.is_known(interaction) or not await self.anywhere.may_ask(interaction):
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

    @for_owner
    async def cover(self, interaction: discord.Interaction, which: str) -> None:
        """A picture for a finished story. The owner sees the exact words before anything is drawn, because friends wrote the story."""
        if not (told := self.bot.stories.done(which)):
            return await whisper(interaction, "That story is too long ago, I only keep the last few.")
        await interaction.response.defer(thinking=True, ephemeral=True)
        said, _failed = await self.anywhere.quick(story.SCENE, told)
        await self.draw(interaction, [story.scene_in(said), story.scene_in("")], "The cover of our story.")

    @for_owner
    async def tree_picture(self, interaction: discord.Interaction) -> None:
        place, trees = interaction.guild_id or interaction.channel_id, self.bot.trees
        if not trees.blooms(place):
            return await whisper(interaction, "The tree is not in bloom any more. Next time, then. 🌸")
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
            await interaction.followup.send(play.pick(drawing.PAINTS), ephemeral=True)
            made = await self.anywhere.on_computer("draw", words, "wide")
        except Exception as exc:
            log.warning("No picture: %s", exc)
            await interaction.followup.send(drawing.trouble(str(exc)), ephemeral=True)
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
                sent = await place.send(f"{said}☀️ **Question of the day**\n{daily.QUESTIONS[number]}", view=button("My answer", "💬", "daily:answer"), allowed_mentions=NOBODY)
            except (discord.Forbidden, discord.NotFound) as exc:
                log.warning("No question of the day in %s any more: %s", channel, exc)
                asked.keep(channel, None)
                continue
            asked.went(channel, number, sent.id, now)

    @for_friends
    async def reply(self, interaction: discord.Interaction) -> None:
        one, message = self.bot.questions.kept.get(str(interaction.channel_id)), interaction.message.id
        if one is None or one["message"] != message:
            return await whisper(interaction, "That question is closed. Keep your answer for the next one. 🌸")

        async def put(sent: discord.Interaction, text: str) -> None:
            if not await self.anywhere.is_known(sent):
                return
            if why := play.not_here(text):
                return await whisper(sent, why)
            if not self.bot.questions.answer(sent.channel_id, message, sent.user.id, sent.user.display_name, text):
                return await whisper(sent, "The page is full, or the question is over.")
            await sent.response.edit_message(content=self.bot.questions.show(sent.channel_id)[:2000], allowed_mentions=NOBODY)

        await interaction.response.send_modal(OneText("Question of the day", one["question"], put))

    async def replied(self, message: discord.Message) -> bool:
        """An answer written as a plain reply to the question. She puts it on the page, and does not take it for a question to her."""
        reference = message.reference
        if message.guild is None or reference is None or not message.content.strip() or play.not_here(message.content):
            return False
        if (put := self.bot.questions.answer(message.channel.id, reference.message_id or 0, message.author.id, message.author.display_name, message.content)) is None:
            return False
        if put:
            await message.channel.get_partial_message(reference.message_id).edit(content=self.bot.questions.show(message.channel.id)[:2000], allowed_mentions=NOBODY)
        return True

    # the box under the tree

    @for_friends
    async def box(self, interaction: discord.Interaction) -> None:
        place, boxes = interaction.guild_id or interaction.channel_id, self.bot.boxes
        if not boxes.there(place):
            return await whisper(interaction, "It is open already. The next one comes in a few days, if you water the tree.")
        await whisper(interaction, boxes.told(place, interaction.user.id, datetime.now().date()), view=button("Try the lock", "🔒", "box:try"))

    @for_friends
    async def try_lock(self, interaction: discord.Interaction) -> None:
        await interaction.response.send_modal(OneText("Four signs, in their order", "fox, moon, bell, key", self.turn_lock))

    @for_friends
    async def turn_lock(self, interaction: discord.Interaction, text: str) -> None:
        """Everybody sees what was tried and how many signs were right, so a wrong try helps too."""
        place, today, who, boxes, signs = interaction.guild_id or interaction.channel_id, datetime.now().date(), interaction.user, self.bot.boxes, box.read(text)
        hidden = "It is open already." if not boxes.there(place) else f"Four different signs, for example: fox, moon, bell, key. There are {', '.join(box.SIGNS.values())}." if not signs else "The lid needs four hands: two of you have to look at the signs first." if len(boxes.at(place)["known"]) < 2 else ""
        if not hidden and (right := boxes.attempt(place, who.id, signs, today)) is None:
            hidden = "One try a day for each of you. Give the others your best idea."
        if hidden:
            return await whisper(interaction, hidden)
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

    # the time capsule

    @for_owner
    async def capsule(self, interaction: discord.Interaction, opens: str, name: str) -> None:
        if not opens.strip():
            view = DigUp(self.bot)
            await interaction.response.send_message(view.words()[:2000], ephemeral=True, **({"view": view} if view.children else {}))
            return
        now, said = datetime.now(), ""
        if not self.anywhere.member_at(interaction):
            said = "I can only bury one where I am a member, or I could not open it there."
        elif (at := reminders.moment(opens, now)) is None:
            said = "When shall I open it? For example: in 30 days, 1 march, friday 18:00."
        else:
            try:
                one = self.bot.capsules.bury(at.timestamp(), now.timestamp(), interaction.channel_id, name)
            except ValueError as exc:
                said = str(exc)
        if said:
            return await whisper(interaction, said)
        await interaction.response.send_message(self.lid(one), view=button("Put a line in", "💌", f"capsule:{one['id']}"), allowed_mentions=NOBODY)

    def lid(self, one: dict[str, Any]) -> str:
        return (f"⏳ **A time capsule{': ' + one['name'] if one['name'] else ''}**\nI open it here <t:{int(one['at'])}:F>, <t:{int(one['at'])}:R>, and then everybody can read it. One line from each of you."
                f" (Until then it lies in a file on {self.bot.settings.owner_name}'s computer, so no state secrets.)\nIn it: {lines_in(one)}")

    @for_friends
    async def letter(self, interaction: discord.Interaction, which: str) -> None:
        one = self.bot.capsules.kept.get(which)
        if one is None:
            return await whisper(interaction, "This capsule was opened already, or taken away.")

        async def put(sent: discord.Interaction, text: str) -> None:
            if not await self.anywhere.is_known(sent):
                return
            if why := play.not_here(text) or ("" if one["at"] > time.time() else FULL):  # it is being opened right now
                return await whisper(sent, why)
            many = self.bot.capsules.put(which, sent.user.id, sent.user.display_name, text)
            if many is None:
                return await whisper(sent, FULL)
            self.bot.saw((sent.guild_id, sent.channel_id), f"{sent.user.display_name} put a line into the time capsule.", [sent.user])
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
            said = "You can only give back your own title. 😌" if not own and not mine else "The title and its joke are forgotten." if kept.untitle(whom.id) else "There was no title."
        elif old and not new:
            said, hidden = f"🎖️ <@{whom.id}>, **{old['title']}**" + (f"\n{old['why']}" if old["channel"] == interaction.channel_id else ""), False
        elif not own and not mine:
            said = "A title is only for those who ask: they have to type `/title` themselves."
        elif not self.bot.allowlist.allows(whom.id):
            said = f"I only give titles to friends whom {self.bot.settings.owner_name} has let in."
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
        if (newer := kept.titles.get(str(whom.id))) != old:  # they asked twice, and the other one was faster
            return await interaction.followup.send(f"🎖️ <@{whom.id}>, **{newer['title']}**" if newer else "There was no title.", allowed_mentions=NOBODY)
        title, why, joke = found or (lambda usual: (usual[0], seen[-1], usual[1]))(random.choice(play.TITLES))
        kept.entitle(whom.id, whom.display_name[:40], title, why, joke, interaction.channel_id, now)
        await interaction.followup.send(f"🎖️ Kneel, <@{whom.id}>{', ' + old['title'] if old else ''}. Rise as **{title}**.\nFor the record: {why}{self.bot.came_true(whom.id, 'title')}", allowed_mentions=NOBODY)
        self.bot.saw((interaction.guild_id, interaction.channel_id), f"I gave {whom.display_name} the title {title}.", [whom])
