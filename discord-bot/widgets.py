"""The small parts that every game shows on Discord: a form with one field, and a button that outlives a restart."""

import functools
import re
import secrets
from typing import Any

import discord

NOBODY = discord.AllowedMentions.none()
BLUE, GREEN, GREY = discord.ButtonStyle.primary, discord.ButtonStyle.success, discord.ButtonStyle.secondary
BOOT = secrets.token_hex(4)  # this run of the program: a form that was opened before a restart is known by it


def is_old(custom_id: str) -> bool:
    return custom_id.startswith("one:") and not custom_id.startswith(f"one:{BOOT}:")


class OneText(discord.ui.Modal):
    """A form with one field, which goes to `then(interaction, text)`."""

    text = discord.ui.TextInput(label="Your line", style=discord.TextStyle.paragraph, max_length=300)

    def __init__(self, title: str, hint: str, then: Any, may_be_blank: bool = False):
        super().__init__(title=title[:45], custom_id=f"one:{BOOT}:{secrets.token_hex(4)}")
        self.text.placeholder, self.then, self.may_be_blank = hint[:100], then, may_be_blank

    async def on_submit(self, interaction: discord.Interaction) -> None:
        if self.text.value.strip() or self.may_be_blank:
            await self.then(interaction, self.text.value)
        else:  # only spaces
            await whisper(interaction, "An empty line. Bold, but no. 🌸")

    async def on_error(self, interaction: discord.Interaction, error: Exception) -> None:
        await interaction.client.anywhere.failed(interaction, error)


def buttons(*each: tuple[str, str, str, discord.ButtonStyle]) -> discord.ui.View:
    """Label, emoji or nothing, name and colour of each. They work after a restart too: `on_interaction` reads the names."""
    view = discord.ui.View(timeout=None)
    for label, emoji, name, style in each:
        view.add_item(discord.ui.Button(label=label, emoji=emoji or None, custom_id=name, style=style))
    view.stop()  # nothing to wait for here
    return view


def button(label: str, emoji: str, name: str) -> discord.ui.View:
    return buttons((label, emoji, name, BLUE))


class ForOwner(discord.ui.View):
    """What only the owner can press, for ten minutes."""

    def __init__(self, bot: Any):
        super().__init__(timeout=600)
        self.bot = bot

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        return interaction.user.id == self.bot.settings.owner


class Shelf(ForOwner):
    """A list from which the owner takes things away. Each kind says what is `there`, how to `drop` one, and the `words` above it."""

    hint = ""

    def __init__(self, bot: Any):
        super().__init__(bot)
        self.fill()

    def fill(self) -> None:
        self.clear_items()
        if kept := self.there()[:25]:
            choose: Any = discord.ui.Select(placeholder=self.hint, options=[discord.SelectOption(label=label[:100], value=which, description=more) for which, label, more in kept])

            async def drop(interaction: discord.Interaction) -> None:
                self.drop(choose.values[0])
                self.fill()
                await interaction.response.edit_message(content=self.words()[:2000], view=self, allowed_mentions=NOBODY)

            choose.callback = drop
            self.add_item(choose)


def _let_in(check: str) -> Any:
    def around(method: Any) -> Any:
        @functools.wraps(method)
        async def checked(self: Any, interaction: discord.Interaction, *args: Any, **more: Any) -> None:
            if await getattr(getattr(self, "anywhere", self), check)(interaction):
                await method(self, interaction, *args, **more)

        return checked

    return around


for_owner, for_friends = _let_in("only_owner"), _let_in("is_known")  # above a method of `Anywhere` or `Together`: everybody else is refused, and it does not begin


async def whisper(interaction: discord.Interaction, text: str, **more: Any) -> None:
    """Said to the one who pressed or asked, and nobody else sees it."""
    await interaction.response.send_message(text, ephemeral=True, allowed_mentions=NOBODY, **more)


def chosen(interaction: discord.Interaction) -> str:
    """What was picked from a list."""
    return str(((interaction.data or {}).get("values") or [""])[0])


def named(custom_id: str) -> tuple[str, str]:
    """What a button of this file is for, and which one it means."""
    if match := re.fullmatch(r"(capsule|cover|strike):([0-9a-f]{8})", custom_id):
        return match[1], match[2]
    if re.fullmatch(r"tree:(?:draw|water)|box:(?:look|try)|year:(?:show|burn|wish|promise|word)|word:(?:give|vote)|post:(?:line|desk)|gnome:(?:show|hide|spot)|island:(?:go|way|book)", custom_id):
        return custom_id, ""
    return {"story:add": "story", "daily:answer": "daily"}.get(custom_id, ""), ""
