"""The Petal Post on Discord: the edition, a line from a friend, and the editor's desk. A part of `Together`."""

import logging
import random
import time
from datetime import datetime
from typing import Any

import discord

import box
import garden
import guard
import play
import post
import year
from brain import THINKS_IN_GAMES
from widgets import BLUE, GREY, NOBODY, OneText, Shelf, button, buttons, for_friends, for_owner, whisper

log = logging.getLogger("bot")


class Desk(Shelf):
    """Where the owner strikes lines of the paper, before they are printed or after."""

    hint = "Strike a line"

    def __init__(self, bot: Any, place: int):
        self.place = place
        super().__init__(bot)

    def lines(self) -> dict[str, dict[str, Any]]:
        one = self.bot.post.at(self.place)
        return {which: each for part in ("lines", "printed") for which, each in one[part].items() if each["text"]}

    def there(self) -> list[tuple[str, str, str]]:
        return [(which, each["text"], each["name"]) for which, each in self.lines().items()]

    def drop(self, which: str) -> None:
        self.bot.post.strike(which)

    def words(self) -> str:
        coming, clean = self.bot.post.at(self.place)["lines"], discord.utils.escape_markdown
        return "\n".join(f"- {'for the next edition' if which in coming else 'printed'}, {clean(each['name'])}: {clean(each['text'])}" for which, each in self.lines().items()) or "The desk is empty. No line waits, and none is printed."


class Newsroom:
    def headlines(self, place: int, here: int, before: dict[str, Any]) -> list[tuple[str, str]]:
        """Only from what is written down about this server anyway, and about nobody who does not want it."""
        bot, now, clean = self.bot, datetime.now(), discord.utils.escape_markdown
        at, tree, one, burned = now.timestamp(), bot.trees.at(place), bot.boxes.at(place), bot.years.at(place)
        seen = [(what, people) for when, channel, what, people, _more in bot.day.seen if 0 <= at - when < bot.day.LASTS and self.is_open(channel, place, here)]
        noted = post.from_notes(seen, self.may_be_named, clean)
        titles = [(clean(each["name"]), clean(each["title"])) for who, each in bot.friends.titles.items() if self.may_be_named(int(who)) and 0 <= at - each["at"] < post.WEEK and self.is_open(each["channel"], place, here)]
        capsules = [len(each["letters"]) for each in bot.capsules.coming() if 0 <= at - each["since"] < post.WEEK and self.is_open(each["channel"], place, here)]
        turned = year.phase(now.date())
        week = post.of_the_week(now, tree, [each[1] for each in garden.STAGES if each[0] <= tree["water"]][-1], before, one, box.FINDS.get(one["found"][-1], "") if one["found"] else "", titles, capsules,
                                burned["burned"].get(str(year.new_one(now) - 1), 0) if turned else 0, len(burned["wishes"].get(str(year.new_one(now)), {})) if turned else 0)
        if now.month > 1 and now.day <= 7 and (word := bot.january.at(place)["chosen"].get(str(now.year))):
            week.append(("word", f"**From January:** our word for {now.year} is still “{clean(word['word'])}”. {clean(word['motto'])}"))
        kinds = {kind for kind, _text in noted}
        return [*(each for each in week if not (each[0] == "box" and "opened" in kinds)), *reversed(noted)]

    def is_open(self, channel: Any, place: int, here: int) -> bool:
        """What happened in a channel may stand in the paper when it was in this one, or where everybody in the same server can read it."""
        if channel == here:
            return True
        found = self.bot.get_channel(channel)
        if found is None or getattr(getattr(found, "guild", None), "id", None) != place or isinstance(found, discord.Thread) and found.is_private():
            return False
        return found.permissions_for(found.guild.default_role).view_channel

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
        view = buttons(("Hand in a line", "✍️", "post:line", BLUE), ("Editor's desk", "🗂️", "post:desk", GREY))
        return post.page(one, now.date(), found, tree, self.may_be_named, discord.utils.escape_markdown), view

    @for_friends
    async def hand_in(self, interaction: discord.Interaction) -> None:
        """One line for the next edition. The owner hears of it, and can strike it."""
        kept, place = self.bot.post, interaction.guild_id
        if place is None or not kept.at(place)["number"]:
            return await whisper(interaction, "There is no paper here yet. Say: Sakura, the newspaper")

        async def put(sent: discord.Interaction, text: str) -> None:
            if not await self.anywhere.is_known(sent):
                return
            if not text.strip() or play.HEAVY.search(text):
                return await whisper(sent, play.HELD if text.strip() else "An empty line. Bold, but no.")
            if guard.is_mean(text):
                return await whisper(sent, guard.NOT_HERE)
            if kept.out(sent.user.id):
                return await whisper(sent, "You asked me to leave you out of the paper. Say \"Sakura, put me back in the newspaper\" first.")
            now = time.time()
            which, why = kept.hand_in(place, sent.user.id, sent.user.display_name, text, now)
            comes = int(max(kept.at(place)["at"] + post.WEEK, now if self.anywhere.is_owner(sent) else now + post.WAITS))
            await whisper(sent, why or f"Taken! It can be printed from <t:{comes}:D> on, with your name, unless {self.bot.settings.owner_name} strikes it. ✍️")
            if which and not self.anywhere.is_owner(sent):
                line, clean = kept.at(place)["lines"][which], discord.utils.escape_markdown
                try:
                    await self.bot.to_owner(f"📰 A line for the Petal Post{f' in {clean(sent.guild.name)}' if getattr(sent.guild, 'name', '') else ''}, from {clean(line['name'])}: “{clean(line['text'])}”\nIt can be printed from <t:{comes}:f> on.", view=button("Strike it", "✂️", f"strike:{which}"), allowed_mentions=NOBODY)
                except discord.HTTPException as exc:  # it is on the desk all the same
                    log.warning("The owner did not hear of a line for the paper: %s", exc)

        await interaction.response.send_modal(OneText("A line for the Petal Post", f"Everybody here can read it, with your name. The first {post.LONGEST} characters", put))

    @for_owner
    async def strike(self, interaction: discord.Interaction, which: str) -> None:
        said = "✂️ Struck." if self.bot.post.strike(which) else "It is no longer there."
        await interaction.response.edit_message(content=f"{interaction.message.content}\n{said}"[:2000], view=None, allowed_mentions=NOBODY)

    @for_owner
    async def desk(self, interaction: discord.Interaction) -> None:
        desk = Desk(self.bot, interaction.guild_id or 0)
        await interaction.response.send_message(desk.words(), view=desk, ephemeral=True, allowed_mentions=NOBODY)
