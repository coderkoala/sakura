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

import capsule
import play
import reminders
import story
from brain import pieces

log = logging.getLogger("bot")
NOBODY = discord.AllowedMentions.none()


class OneText(discord.ui.Modal):
    """A form with one field, which goes to `then(interaction, text)`."""

    text = discord.ui.TextInput(label="Your line", style=discord.TextStyle.paragraph, max_length=300)

    def __init__(self, title: str, hint: str, then: Any):
        super().__init__(title=title[:45])
        self.text.placeholder, self.then = hint[:100], then

    async def on_submit(self, interaction: discord.Interaction) -> None:
        await self.then(interaction, self.text.value)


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


class Together:
    def __init__(self, anywhere: Any):
        self.anywhere, self.bot = anywhere, anywhere.bot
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
        told = "\n".join(each["text"] for each in lines[-6:])
        await interaction.response.send_message(f"📖 **Our story**, line {len(lines)}\n{'…' if len(lines) > 6 else ''}{told}"[:2000], view=self.pen(), allowed_mentions=NOBODY)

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
            shown = [f"✍️ <@{who.id}>: {lines[-1]['text']}"]
            self.bot.saw((interaction.guild_id, interaction.channel_id), f"{who.display_name} wrote a line of our story.", [who])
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
        text = story.book([*lines, {"who": 0, "name": "Sakura", "text": last}], title)
        await interaction.followup.send(f"📖 **{title}**\n{last}\n\nThe end. All of it is in the file. I cried, professionally."[:2000], file=discord.File(io.BytesIO(text.encode()), "story.md"), allowed_mentions=NOBODY)
        self.bot.stories.keep(here, [])  # only when it was handed over
        self.bot.saw((interaction.guild_id, interaction.channel_id), "Our story came to its end.", [])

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
            place, allows = self.bot.get_channel(one["channel"]), self.bot.allowlist.allows
            rung = discord.AllowedMentions(everyone=False, roles=False, users=[discord.Object(int(each)) for each in one["letters"] if allows(int(each))])
            for number, piece in enumerate(pieces(capsule.opened(one))):
                if number < one.get("sent", 0):
                    continue
                try:
                    try:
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
        old, seen = kept.titles.get(str(whom.id)), self.bot.day.about(whom.id, interaction.channel_id, now)
        said, hidden = "", True
        if whom.id == self.bot.user.id:
            said, hidden = f"I have one already: Sakura, First of Her Name, Property of {self.bot.settings.owner_name}. 😌", False
        elif forget:
            said = "Only your own. 😌" if not own and not mine else "The title and its joke are forgotten." if kept.untitle(whom.id) else "There was no title."
        elif old and not new:
            said, hidden = f"🎖️ <@{whom.id}>, **{old['title']}**" + (f"\n{old['why']}" if old["channel"] == interaction.channel_id else ""), False
        elif not own and not mine:
            said = "They must kneel themselves, or my person asks for it."
        elif not self.bot.allowlist.allows(whom.id):
            said = "I only give titles to people my person trusts."
        elif old and not mine and now - old["at"] < play.TITLE_LASTS:
            said = f"One title a week. You will be **{old['title']}** a little longer."
        elif not seen:
            said = "A title must be earned, and I saw nothing in this channel in the last day. Ask me something here, water the tree, fight a duel."
        if said:
            await interaction.response.send_message(said, ephemeral=hidden, allowed_mentions=NOBODY)
            return
        if not await self.anywhere.may_ask(interaction):
            return
        await interaction.response.defer(thinking=True)
        answer, _failed = await self.anywhere.quick(play.TITLE, "\n".join(f"{number}. {each}" for number, each in enumerate(seen, 1)))
        title, why, joke = play.title_in(answer, seen) or (lambda usual: (usual[0], seen[-1], usual[1]))(random.choice(play.TITLES))
        kept.entitle(whom.id, title, why, joke, interaction.channel_id, now)
        await interaction.followup.send(f"🎖️ Kneel, <@{whom.id}>{', ' + old['title'] if old else ''}. Rise as **{title}**.\nFor the record: {why}", allowed_mentions=NOBODY)
        self.bot.saw((interaction.guild_id, interaction.channel_id), f"I gave {whom.display_name} the title {title}.", [whom])


def named(custom_id: str) -> tuple[str, str]:
    """What a button of this file is for, and which one it means."""
    match = re.fullmatch(r"(story):add|(capsule):([0-9a-f]{8})", custom_id)
    return (match[1] or match[2], match[3] or "") if match else ("", "")
