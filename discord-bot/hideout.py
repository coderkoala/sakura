"""Games of one page on Discord: Bertil with his note, noughts and crosses, and the hat of fibs. A part of `Together`."""

import time
from datetime import datetime
from typing import Any

import discord

import crosses
import fibs
import gnome
import guard
import holes
import play
from widgets import BLUE, GREY, NOBODY, OneText, buttons, chosen, for_friends, whisper


class Hideout:
    def crosses_page(self, one: dict[str, Any], won: bool = False) -> tuple[str, discord.ui.View | None]:
        """The board as buttons. A leaf or petal that falls off next is marked."""
        board, falls, side = crosses.Crosses.board(one), crosses.Crosses.falls(one), len(one["moves"]) % 2
        if won:
            rows = "\n".join("".join(crosses.SIGNS[board[cell]] if cell in board else "▫️" for cell in range(row, row + 3)) for row in (0, 3, 6))
            return f"{rows}\n{crosses.SIGNS[1 - side]} <@{one['who'][1 - side]}> has three in a row against <@{one['who'][side]}>. {play.pick(crosses.WON)}", None
        view = buttons(*(("falls next" if cell == falls else "" if cell in board else "\u200b", crosses.SIGNS[board[cell]] if cell in board else "", f"cross:{one['id']}:{cell}", GREY) for cell in range(9)))
        for cell, each in enumerate(view.children):
            each.row, each.disabled = cell // 3, cell in board
        turn = f"<@{one['who'][side]}>, take your time" if side < len(one["who"]) else "whoever presses first" if not one["moves"] else "anybody but the first one"
        return f"**Noughts and crosses**, with petals and leaves. Three in a row win. Each of you has three on the board: your fourth takes away your oldest. Take your time, even days.\nNow {crosses.SIGNS[side]}: {turn}.", view

    @for_friends
    async def put_sign(self, interaction: discord.Interaction, which: str, cell: int) -> None:
        one, said = self.bot.crosses.move(interaction.channel_id, which, interaction.user.id, cell, time.time())
        if one is None:
            return await whisper(interaction, said)
        words, view = self.crosses_page(one, said == "won")
        if said == "won":
            self.bot.saw((interaction.guild_id, interaction.channel_id), f"{interaction.user.display_name} won at noughts and crosses.", [interaction.user])
        await interaction.response.edit_message(content=words, view=view, allowed_mentions=NOBODY)

    def fibs_page(self, one: fibs.Round) -> tuple[str, discord.ui.View]:
        """The hat and its buttons."""
        words = fibs.page(one, discord.utils.escape_markdown)[:2000]
        if one.over:
            return words, buttons(("Another one", "🎩", f"fib:{one.id}:next", BLUE))
        if not one.order:
            return words, buttons(("My ending", "✍️", f"fib:{one.id}:put", BLUE), *([("Read them out", "🎩", f"fib:{one.id}:read", GREY)] if len(one.ends) > 2 else []))
        view = buttons(("The truth", "🥁", f"fib:{one.id}:tell", GREY))
        view.add_item(discord.ui.Select(placeholder="I think the true one is …", custom_id=f"fib:{one.id}:guess", options=[discord.SelectOption(label=f"{number}. {fibs.FACTS[one.fact][1] if whose == fibs.TRUTH else one.ends[whose][1]}"[:100], value=str(number - 1)) for number, whose in enumerate(one.order, 1)]))
        return words, view

    @for_friends
    async def fibs_button(self, interaction: discord.Interaction, which: str, what: str) -> None:
        kept, who, here = self.bot.fibs, interaction.user, interaction.channel_id
        one, name = kept.at(here, which), guard.name(interaction.user.display_name)
        if one is None:
            return await whisper(interaction, fibs.GONE)
        if what == "put":
            if one.order:
                return await whisper(interaction, fibs.FULL)
            return await interaction.response.send_modal(OneText("My ending", "Short, and with a straight face", lambda sent, text: self.fib_goes_in(sent, which, text)))
        if what == "read" and not kept.read(one):
            return await whisper(interaction, fibs.TOO_FEW)
        if what == "guess":
            if why := kept.guess(one, who.id, name, int(chosen(interaction) or -1)):
                return await whisper(interaction, why)
            if kept.all_in(one):
                kept.tell(one)
        elif what == "tell" and not kept.tell(one):
            return await whisper(interaction, fibs.NO_VOTES)
        elif what == "next":
            if not one.over:
                return await whisper(interaction, fibs.GONE)
            one = kept.begin(interaction.guild_id or here, here, one.points)
        await self.turn_page(interaction, one)

    @for_friends
    async def fib_goes_in(self, sent: discord.Interaction, which: str, text: str) -> None:
        kept, name = self.bot.fibs, guard.name(sent.user.display_name)
        one, names = kept.at(sent.channel_id, which), {self.bot.settings.owner_name, name, *(each for seen in self.bot.day.seen for each in seen[3].values())}
        if one is None:
            return await whisper(sent, fibs.GONE)
        if why := guard.NOT_HERE if holes.NOT_FUNNY.search(text) and not play.HEAVY.search(text) else kept.refused(one, sent.user.id, text, names):
            return await whisper(sent, why)
        kept.put(one, sent.user.id, name, text)
        await self.turn_page(sent, one)

    async def turn_page(self, interaction: discord.Interaction, one: fibs.Round) -> None:
        """On the same message, so that a whole evening of it is one message."""
        words, view = self.fibs_page(one)
        await interaction.response.edit_message(content=words, view=view, allowed_mentions=NOBODY)

    def gnome_page(self, place: int) -> tuple[str, discord.ui.View]:
        kept = self.bot.gnome
        kept.tidy(time.time())
        one = kept.at(place)
        if one["spot"] is None:
            return kept.show(place, discord.utils.escape_markdown)[:2000], buttons(("Hide him", "🧙", "gnome:hide", BLUE))
        tried = {spot for _who, spot in one["tried"]}
        view = buttons(*(("✗" if spot in tried else "", sign, f"gnome:{one['round']}:{spot}", GREY) for spot, (sign, _where, _office) in enumerate(gnome.SPOTS)))
        for spot, each in enumerate(view.children):  # three by three, so that steps can be counted
            each.row, each.disabled = spot // 3, spot in tried
        return kept.show(place)[:2000], view

    @for_friends
    async def show_gnome(self, interaction: discord.Interaction) -> None:
        place = interaction.guild_id or interaction.channel_id
        self.bot.gnome.news(place, interaction.user.id)  # they see it now
        words, view = self.gnome_page(place)
        await interaction.response.send_message(words, view=view, allowed_mentions=NOBODY)

    @for_friends
    async def hide_gnome(self, interaction: discord.Interaction) -> None:
        """Where to? Only the one who hides him sees this."""
        if why := self.bot.gnome.may_hide(interaction.guild_id or interaction.channel_id, interaction.user.id, time.time()):
            return await whisper(interaction, why)
        view = buttons()
        view.add_item(discord.ui.Select(placeholder="Where to?", custom_id="gnome:spot", options=[discord.SelectOption(label=where, emoji=sign, value=str(spot)) for spot, (sign, where, _office) in enumerate(gnome.SPOTS)]))
        await whisper(interaction, "Quick, nobody is looking. Where shall he go? 🤫", view=view)

    @for_friends
    async def gnome_goes(self, interaction: discord.Interaction) -> None:
        spot = chosen(interaction)
        if spot not in {str(each) for each in range(len(gnome.SPOTS))}:
            return await whisper(interaction, "That is no place for a gnome.")

        async def put(sent: discord.Interaction, text: str) -> None:
            if not await self.anywhere.is_known(sent):
                return
            if why := play.not_here(text):
                return await whisper(sent, why)
            place = sent.guild_id or sent.channel_id
            if why := self.bot.gnome.hide(place, sent.user.id, int(spot), text, time.time()):
                return await whisper(sent, why)
            self.bot.saw((sent.guild_id, sent.channel_id), f"{sent.user.display_name} hid the gnome.", [sent.user])
            words, view = self.gnome_page(place)
            await sent.response.send_message(f"{words}\n{play.pick(gnome.HIDDEN)}"[:2000], view=view, allowed_mentions=NOBODY)

        await interaction.response.send_modal(OneText("A note for whoever finds him", f"Everybody can read it then. {gnome.LONGEST} characters", put, may_be_blank=True))

    @for_friends
    async def look_for_gnome(self, interaction: discord.Interaction, which: str, spot: int) -> None:
        kept, place, who = self.bot.gnome, interaction.guild_id or interaction.channel_id, interaction.user
        kept.tidy(time.time())
        if str(kept.at(place)["round"]) != which:
            return await whisper(interaction, "That hunt is over. Say \"Sakura, where is the gnome?\"")
        found, why = kept.look(place, who.id, spot, datetime.now().date(), time.time())
        if why:
            return await whisper(interaction, why)
        words, view = self.gnome_page(place)
        if not found:
            return await interaction.response.edit_message(content=words, view=view, allowed_mentions=NOBODY)
        many = self.bot.friends.count("gnome", who.id)
        self.bot.saw((interaction.guild_id, interaction.channel_id), f"{who.display_name} found the gnome {gnome.SPOTS[spot][1]}.", [who])
        await interaction.response.edit_message(content=f"🔎 This hunt is over: <@{who.id}> looked {gnome.SPOTS[spot][1]}, and two small boots stuck out.", view=None, allowed_mentions=NOBODY)
        await interaction.followup.send(f"{words}{f' (Find number {many} for them.)' if many > 1 else ''}"[:2000], view=view, allowed_mentions=NOBODY)

    async def pass_on(self, message: Any) -> bool:
        """Two people who are never here at the same time: what the other one did, once, after she has answered something else."""
        place = getattr(message.guild, "id", 0)
        if place and message.author.id in self.bot.gnome.at(place)["tell"] and not self.is_no_moment(message) and await self.bot.is_for_me(message):
            if news := self.bot.gnome.news(place, message.author.id):
                await self.bot.reply(message, f"-# 🧙 {news}")
                return True
        return False
