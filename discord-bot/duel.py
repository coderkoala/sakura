"""Two people, one silly task, one line each, and a referee who is not neutral."""

import asyncio
import contextlib
import random
import secrets
from typing import Any

import discord

import play
from together import OneText

SECONDS = 300.0  # an answer to a command can be changed for 15 minutes


class Duel(discord.ui.View):
    """Only the two of them can press, and nobody sees a line before both are in."""

    def __init__(self, bot: Any, first: Any, second: Any, task: str):
        super().__init__(timeout=SECONDS)
        self.bot, self.first, self.second, self.task = bot, first, second, task
        self.lines: dict[int, str] = {}
        self.wanted = {each.id for each in (first, second)} - {bot.user.id}
        self.declined = False
        self.number = secrets.token_hex(4)
        for each, what in ((self.write, "line"), (self.leave, "leave")):  # after a restart `on_interaction` knows by this name that the duel is gone
            each.custom_id = f"duel:{self.number}:{what}"
        self.hers: asyncio.Task[tuple[str, bool]] | None = None

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id in self.wanted and self.bot.allowlist.allows(interaction.user.id):
            return True
        await interaction.response.send_message("This is between those two. You may gasp from the side. 🍿", ephemeral=True)
        return False

    @discord.ui.button(label="My line", emoji="✍️", style=discord.ButtonStyle.primary)
    async def write(self, interaction: discord.Interaction, _button: Any) -> None:
        await interaction.response.send_modal(OneText("One line. Make it count", self.task, self.put))

    @discord.ui.button(label="No, thanks", style=discord.ButtonStyle.secondary)
    async def leave(self, interaction: discord.Interaction, _button: Any) -> None:
        self.declined = True
        self.stop()
        await interaction.response.defer()

    async def put(self, interaction: discord.Interaction, line: str) -> None:
        if not self.bot.allowlist.allows(interaction.user.id) or self.is_finished():
            await interaction.response.send_message("Too late, the swords are put away. ⚔️", ephemeral=True)
            return
        self.lines[interaction.user.id] = " ".join(line.split())[:200]
        everybody = self.wanted <= set(self.lines)
        if everybody:
            self.stop()
        await interaction.response.send_message("Sealed. 🤐" if everybody else "Sealed. 🤐 Until the other line is in, you can still change yours.", ephemeral=True)


async def referee(anywhere: Any, duel: Duel) -> tuple[str, Any]:
    """The verdict, and who won. The lines are data for a model without tools."""
    bot, sides = anywhere.bot, [duel.first, duel.second]
    herself = bot.user.id
    if herself in (each.id for each in sides):
        said, failed = await duel.hers if duel.hers else ("", True)
        duel.lines[herself] = "My brush broke. Pretend that this was brilliant." if failed else " ".join(said.split())[:300]
    random.shuffle(sides)  # models like the first one better
    found = None
    for _try in range(2):  # now and then a model forgets the points of one side
        said, failed = await anywhere.quick(play.REFEREE, f"The task: {duel.task}\nA: {duel.lines[sides[0].id]}\nB: {duel.lines[sides[1].id]}")
        if failed or (found := play.judged(said)):
            break
    if not found:  # better no verdict than an invented one
        lines = [f"<@{each.id}>: “{duel.lines[each.id]}”" for each in (duel.first, duel.second)]
        return "\n\n".join([*lines, "👓 The referee has lost her glasses: no points, and nobody lost. Fight again, I will be ready."]), None
    points, parts = {}, []
    for letter, who in zip("ab", sides):
        more, why = play.bias(who.id, bot.settings.owner, herself)
        if found[letter] > (most := play.most_points(duel.lines[who.id], duel.task)):
            found[letter], found[f"about_{letter}"] = most, random.choice(play.YAWNS)
        points[who.id] = found[letter] + more
        extra = f" {more:+d}" if more else ""
        parts.append(f"<@{who.id}>: “{duel.lines[who.id]}”\n**{found[letter]}{extra}** · {found['about_' + letter]} *(Bias: {why.format(owner=bot.settings.owner_name)})*")
    parts.sort(key=lambda each: not each.startswith(f"<@{duel.first.id}>"))
    one, other = points[duel.first.id], points[duel.second.id]
    if one == other:
        return "\n\n".join([*parts, "🤝 **A draw.** Shake hands. Not for too long."]), None
    won = duel.first if one > other else duel.second
    many = bot.friends.count("duel", won.id)
    last = "🏆 I won. The referee sees no problem with that." if won.id == herself else f"🏆 **<@{won.id}> wins**" + (f", win number {many}" if many > 1 else "") + ". The other one gets a bow and my respect. 🌸"
    return "\n\n".join([*parts, last + bot.came_true(won.id, "win")]), won


async def fight(anywhere: Any, interaction: discord.Interaction, second: Any, topic: str) -> None:
    bot, first, herself = anywhere.bot, interaction.user, anywhere.bot.user.id
    here = interaction.channel_id
    refused = ("With yourself? I admire it, but no." if second.id == first.id else "They are not on my list, so I do not lend them a sword. My person can let them in." if second.id != herself and not bot.allowlist.allows(second.id)
               else "One duel at a time. I only have one whistle." if here in anywhere.duels else "")
    if refused:
        await interaction.response.send_message(refused, ephemeral=True)
        return
    duel = Duel(bot, first, second, " ".join(topic.split())[:150] or random.choice(play.DUELS))
    styled = bot.friends.styled
    head = f"⚔️ {styled(first.id, f'<@{first.id}>')} challenges {'me' if second.id == herself else styled(second.id, f'<@{second.id}>')}!\nThe task: **{duel.task}**"
    anywhere.duels.add(here)
    anywhere.live.add(duel.number)
    if second.id == herself:  # she writes while the other one does, and never sees that line
        duel.hers = asyncio.create_task(anywhere.quick(play.HER_LINE, f"The task: {duel.task}"))
    try:
        ends = int(discord.utils.utcnow().timestamp() + SECONDS)
        await interaction.response.send_message(f"{head}\nOne line each, until <t:{ends}:t>. I am the referee. I am not neutral.", view=duel,
                                                allowed_mentions=discord.AllowedMentions(everyone=False, roles=False, users=[] if second.id == herself else [second]))
        await duel.wait()
        none = discord.AllowedMentions.none()

        async def becomes(words: str) -> None:
            with contextlib.suppress(discord.NotFound):  # somebody deleted the message; the duel goes on
                await interaction.edit_original_response(content=f"{head}\n{words}", view=None, allowed_mentions=none)

        if duel.declined:
            await becomes("🕊️ Called off. Nobody lost, I wrote that down.")
            return
        if missing := duel.wanted - set(duel.lines):
            said = "Nobody wrote a line. The swords go back into the umbrella stand." if missing == duel.wanted else f"Only <@{next(iter(duel.lines))}> wrote something: “{next(iter(duel.lines.values()))}”\nA win by default, and those I do not count."
            await becomes(f"⏳ {said}")
            return
        await becomes("Both lines are in. The referee puts on her glasses. 👓")
        verdict, won = await referee(anywhere, duel)
        verdict += bot.fits(interaction.guild_id or here, {first.id, second.id})
        await interaction.followup.send(verdict[:2000], allowed_mentions=none)
        bot.saw((interaction.guild_id, interaction.channel_id), f"{first.display_name} and {'I' if second.id == herself else second.display_name} fought a duel about “{duel.task}”. I was the referee. " + ("Nobody won." if won is None else f"{'I' if won.id == herself else won.display_name} won."), [first, second],
                " ".join(f"{'I' if each.id == herself else each.display_name} wrote: “{duel.lines[each.id]}”." for each in (first, second)))
    except asyncio.CancelledError:
        duel.stop()
        raise
    finally:
        anywhere.duels.discard(here)
        anywhere.live.discard(duel.number)
        if duel.hers:
            duel.hers.cancel()
