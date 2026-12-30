#!/usr/bin/env python3
"""A Discord bot that answers its owner and approved friends with a language model on this computer."""

import asyncio
import logging
import os
import sys
from collections import defaultdict
from pathlib import Path

import aiohttp
import discord
from dotenv import load_dotenv

from brain import Allowlist, Memory, Persona, Settings, SettingsError, answer_in, pieces, request_for, user_id

HERE = Path(__file__).resolve().parent
COMMANDS = ("approve", "revoke", "allowed", "clear", "persona", "help")
HELP = """**Only you can use these**
`!approve <user_id>` answer this person
`!revoke <user_id>` no longer answer them
`!allowed` who gets an answer
`!clear` forget the conversation here, `!clear all` forget every one
`!persona <system_prompt>` how the assistant speaks for you, `!persona` shows it, `!persona reset` takes the standard one"""
log = logging.getLogger("bot")


class ModelError(Exception):
    pass


class Bot(discord.Client):
    def __init__(self, settings: Settings, folder: Path = HERE):
        intents = discord.Intents.none()
        intents.guilds = intents.guild_messages = intents.dm_messages = intents.message_content = True
        # Whatever the model writes, it cannot ring everybody.
        super().__init__(intents=intents, allowed_mentions=discord.AllowedMentions.none())
        self.settings = settings
        self.allowlist = Allowlist(folder / "allowlist.json", settings.owner, settings.allowed)
        self.persona = Persona(folder / "persona.json")
        self.memory = Memory(settings.history)
        self.turns: defaultdict[int, asyncio.Lock] = defaultdict(asyncio.Lock)
        self.http_session: aiohttp.ClientSession | None = None

    async def setup_hook(self) -> None:
        headers = {"Authorization": f"Bearer {self.settings.api_key}"} if self.settings.api_key else {}
        self.http_session = aiohttp.ClientSession(headers=headers, timeout=aiohttp.ClientTimeout(total=self.settings.timeout_s))

    async def close(self) -> None:
        if self.http_session is not None:
            await self.http_session.close()
        await super().close()

    async def on_ready(self) -> None:
        log.info("Logged in as %s. %d people besides you get an answer.", self.user, len(self.allowlist.everybody()))

    async def on_message(self, message: discord.Message) -> None:
        if message.author.bot or message.webhook_id is not None or not self.allowlist.allows(message.author.id):
            return  # no answer, no reaction and no line in the log
        try:
            if message.author.id == self.settings.owner and await self.command(message):
                return
            if await self.is_for_me(message):
                await self.converse(message)
        except discord.HTTPException as exc:
            log.warning("Discord refused something: %s", exc)

    async def is_for_me(self, message: discord.Message) -> bool:
        if message.guild is None or self.user in message.mentions:  # a reply that pings her counts as a mention
            return True
        reference = message.reference
        if reference is None or reference.message_id is None or reference.channel_id != message.channel.id:
            return False
        earlier = reference.resolved
        if earlier is None:
            try:
                earlier = await message.channel.fetch_message(reference.message_id)
            except discord.HTTPException:
                return False
        return isinstance(earlier, discord.Message) and earlier.author.id == self.user.id

    # what the owner can say

    async def command(self, message: discord.Message) -> bool:
        """Whether the message was a command. Only called for the owner."""
        text = self.without_me(message.content)
        name, _space, rest = text[1:].partition(" ") if text.startswith("!") else ("", "", "")
        if "\n" in name:  # "!persona" and the words below it
            name, _line, more = name.partition("\n")
            rest = f"{more} {rest}"
        name, rest = name.lower(), rest.strip()
        if name not in COMMANDS:
            return False
        for piece in pieces(self.run_command(name, rest, message.channel.id)):
            await message.channel.send(piece)
        return True

    def run_command(self, name: str, rest: str, conversation: int) -> str:
        if name in ("approve", "revoke"):
            if (who := user_id(rest)) is None:
                return f"Say it with a user ID: `!{name} 123456789012345678`"
            if who == self.settings.owner:
                return "That is you. You always get an answer."
            try:
                if name == "approve":
                    return f"`{who}` gets answers now." if self.allowlist.approve(who) else f"`{who}` got answers already."
                return f"`{who}` gets no more answers." if self.allowlist.revoke(who) else f"`{who}` got no answers anyway."
            except OSError as exc:
                return f"Nothing has changed: allowlist.json could not be written ({exc.strerror})."
        if name == "allowed":
            return "\n".join(["Besides you:", *(f"- <@{each}> `{each}`" for each in self.allowlist.everybody())]) if self.allowlist.everybody() else "Only you."
        if name == "clear":
            if rest and rest.lower() != "all":
                return "`!clear` forgets the conversation here, `!clear all` every one."
            self.memory.clear(None if rest else conversation)
            return "Every conversation is forgotten." if rest else "This conversation is forgotten."
        if name == "persona":
            try:
                if not rest:
                    return f"This is how I speak for you:\n{self.persona.text}"
                if rest.lower() == "reset":
                    self.persona.reset()
                    return "I speak in the standard way again."
                self.persona.set(rest)
            except ValueError as exc:
                return f"Nothing has changed: {exc}."
            except OSError as exc:
                return f"Nothing has changed: persona.json could not be written ({exc.strerror})."
            return "Noted. It counts from the next answer on. `!clear all` makes me forget how I spoke before."
        return HELP

    # conversation

    def without_me(self, text: str) -> str:
        for mention in (f"<@{self.user.id}>", f"<@!{self.user.id}>"):
            text = text.replace(mention, "")
        return text.strip()

    async def converse(self, message: discord.Message) -> None:
        question = self.without_me(message.content)
        if not question:
            await message.reply("Yes? I can only read text.", mention_author=False)
            return
        if message.guild is not None:  # several people can speak in a channel
            question = f"{message.author.display_name}: {question}"
        conversation = message.channel.id
        async with self.turns[conversation]:  # one after the other, or the answers get mixed up
            if not self.allowlist.allows(message.author.id):  # revoked while waiting
                return
            try:
                async with message.channel.typing():
                    answer = await self.ask_model(self.memory.before(conversation), question)
            except ModelError as exc:
                log.warning("No answer from the language model: %s", exc)
                await message.reply("The language model does not answer right now. Try again in a while.", mention_author=False)
                return
            self.memory.add(conversation, question, answer)
            first, *rest = pieces(answer)
            await message.reply(first, mention_author=False)
            for piece in rest:
                await message.channel.send(piece)

    async def ask_model(self, before: list[dict[str, str]], question: str) -> str:
        assert self.http_session is not None
        try:
            async with self.http_session.post(f"{self.settings.base_url}/chat/completions", json=request_for(self.settings, self.persona.text, before, question)) as reply:
                if reply.status != 200:
                    raise ModelError(f"status {reply.status}: {(await reply.text())[:300]}")
                answer = answer_in(await reply.json(content_type=None))
        except asyncio.TimeoutError as exc:
            raise ModelError(f"nothing came within {self.settings.timeout_s:.0f} seconds") from exc
        except (aiohttp.ClientError, ValueError) as exc:
            raise ModelError(f"{type(exc).__name__}: {exc}") from exc
        if not answer:
            raise ModelError("the answer was empty. If the model thinks aloud, raise LLM_MAX_TOKENS")
        return answer


def main() -> int:
    load_dotenv(HERE / ".env")
    try:
        settings = Settings.from_env(os.environ)
        bot = Bot(settings)
    except SettingsError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    try:
        bot.run(settings.token, root_logger=True)
    except discord.LoginFailure:
        print("error: Discord does not accept DISCORD_TOKEN", file=sys.stderr)
        return 1
    except discord.PrivilegedIntentsRequired:
        print("error: switch on the Message Content Intent: Discord Developer Portal, your application, Bot", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
