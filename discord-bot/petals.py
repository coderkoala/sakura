"""Guess my word before the petals are gone. Everybody here guesses together."""

import random
import re
import secrets
import time
from typing import Any

import discord

from together import NOBODY, OneText

MOST, GROWS_OLD = 7, 1800.0  # petals; seconds after which a forgotten word makes room for another
WORDS = {
    "something in a kitchen": ("teapot", "whisk", "toaster", "colander", "dumpling", "cinnamon", "saucepan", "marmalade"), "an animal": ("hedgehog", "octopus", "flamingo", "badger", "porcupine", "dragonfly", "walrus", "pelican"),
    "something in the sky": ("rainbow", "comet", "thunder", "satellite", "eclipse", "snowflake", "constellation"), "something that travels": ("bicycle", "submarine", "suitcase", "postcard", "caravan", "lighthouse", "hovercraft"),
    "something you can hear": ("whistle", "accordion", "echo", "lullaby", "doorbell", "trumpet", "footsteps"), "something in a garden": ("sunflower", "wheelbarrow", "ladybird", "cherry", "scarecrow", "mushroom", "greenhouse"),
    "something at a party": ("lantern", "firework", "confetti", "balloon", "karaoke", "costume", "midnight"),
}
WON = ("I had hoped to keep that one. Well guessed.", "Fine. FINE. That was good.", "I would clap, but I am holding the petals.")
LOST = ("The branch is bare, and I am a little proud.", "I win. I shall be unbearable until tomorrow.", "No petals left. I will grow new ones out of spite.")


class Word(discord.ui.View):
    def __init__(self, bot: Any):
        super().__init__(timeout=None)
        self.bot, self.number, self.began = bot, secrets.token_hex(4), time.time()
        self.kind = random.choice(list(WORDS))
        self.word = random.choice(WORDS[self.kind])
        self.tried: list[str] = []  # letters and whole words that were wrong or right
        self.last, self.over = "", False
        for each, what in ((self.guess, "guess"), (self.leave, "leave")):  # a restart ends it, and `on_interaction` says so
            each.custom_id = f"quiz:{self.number}:{what}"

    def left(self) -> int:
        return MOST - sum(1 for each in self.tried if each not in self.word or 1 < len(each) != len(self.word))

    def solved(self) -> bool:
        return self.word in self.tried or set(self.word) <= set(self.tried)

    def show(self) -> str:
        word = self.word.upper() if self.over else " ".join(each.upper() if each in self.tried else "_" for each in self.word)
        letters = " ".join(sorted(each.upper() for each in self.tried if len(each) == 1))
        return "\n".join([f"🌸 **Guess my word** before the petals are gone. It is {self.kind}, with {len(self.word)} letters.", f"`{word}`", "🌸" * max(self.left(), 0) + "🍂" * (MOST - max(self.left(), 0)), *([f"Tried: {letters}"] if letters else []), *([self.last] if self.last else [])])

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        return await self.bot.anywhere.is_known(interaction)

    @discord.ui.button(label="Guess", emoji="🌸", style=discord.ButtonStyle.primary)
    async def guess(self, interaction: discord.Interaction, _button: Any) -> None:
        await interaction.response.send_modal(OneText("A letter, or the whole word", f"{len(self.word)} letters, {self.left()} petals left", self.put))

    @discord.ui.button(label="We give up", style=discord.ButtonStyle.secondary)
    async def leave(self, interaction: discord.Interaction, _button: Any) -> None:
        await self.end(interaction, "Given up. I will tell nobody except everybody.")

    async def put(self, interaction: discord.Interaction, text: str) -> None:
        said = "".join(re.findall(r"[a-z]", text.lower()))
        if not await self.bot.anywhere.is_known(interaction):
            return
        if self.over or said in self.tried or len(said) not in (1, len(self.word)):
            await interaction.response.send_message("Too late, it is over." if self.over else "That was tried already. I am not taking a petal for it." if said in self.tried else f"One letter, or a word with {len(self.word)} letters.", ephemeral=True)
            return
        self.tried.append(said)
        who = f"<@{interaction.user.id}>"
        if self.solved():
            self.bot.friends.count("quiz", interaction.user.id)
            await self.end(interaction, f"🎉 {who} has it! {random.choice(WON)}", interaction.user)
        elif self.left() <= 0:
            await self.end(interaction, random.choice(LOST))
        else:
            right = said in self.word
            self.last = f"{who}: {said.upper()}. " + ((f"Yes, {many} of them." if (many := self.word.count(said)) > 1 else "Yes!") if right else "No. A petal falls.")
            await interaction.response.edit_message(content=self.show(), view=self, allowed_mentions=NOBODY)

    async def end(self, interaction: discord.Interaction, words: str, winner: Any = None) -> None:
        self.over, self.last = True, words
        self.close()
        what = f"{winner.display_name} guessed my word, “{self.word}”." if winner else f"Nobody guessed my word, “{self.word}”."
        self.bot.saw((interaction.guild_id, interaction.channel_id), what, [winner] if winner else [])
        await interaction.response.edit_message(content=self.show(), view=None, allowed_mentions=NOBODY)

    def close(self) -> None:
        self.stop()
        self.bot.anywhere.live.discard(self.number)


async def begin(anywhere: Any, interaction: discord.Interaction) -> None:
    if not await anywhere.is_known(interaction):
        return
    old = anywhere.words.get(interaction.channel_id)
    if old is not None and not old.over and time.time() - old.began < GROWS_OLD:
        await interaction.response.send_message("One word at a time. The one above still has petals.", ephemeral=True)
        return
    if old is not None:
        old.close()
    word = anywhere.words[interaction.channel_id] = Word(anywhere.bot)
    anywhere.live.add(word.number)
    await interaction.response.send_message(word.show(), view=word, allowed_mentions=NOBODY)
