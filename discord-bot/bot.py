#!/usr/bin/env python3
"""A Discord bot on this computer: Sakura herself for her owner, and a reference desk for approved friends."""

import asyncio
import contextlib
import io
import json
import logging
import os
import random
import re
import sys
import tempfile
import time
from collections import defaultdict
from collections.abc import Callable
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import aiohttp
import discord
from dotenv import load_dotenv

import box
import capsule
import cards
import daily
import garden
import january
import knocks
import nudges
import play
import post
import reminders
import sakura_side
import story
import together
import twenty
import voice
import year
from anywhere import Anywhere
from brain import (BROKEN, GAMES, IN_COMPANY, IN_THEIRS, JEALOUS_GIFS, LENT, NO_GUESSES, NOTHING_FOUND, NOTHING_PRIVATE, RECORD, REPAIR, THINKS, THINKS_FOR_FRIENDS, THINKS_IN_BANTER, TO_OTHERS, TO_OWNER, TOO_MANY, TRANSLATE, WITH_GIFS, Allowlist, Due, Gestures, Memory, ModelError, Persona, Places, Settings, SettingsError,
                   Turns, answer_in, clock, days, gif_in, pieces, request_for, take_gif, thinks_for, user_id, wanted_gif)

HERE = Path(__file__).resolve().parent
GIPHY = "https://api.giphy.com/v1/gifs/search"
WAITS_FOR_A_YES = 180.0  # seconds
MODEL_LOADS = 90.0  # seconds; after a long pause or a restart the model server says that it is loading
LOOKS_EVERY = 20.0
LATE_MORNING = 180  # minutes that a good morning can still come when the computer slept
RINGS_EVERY = 3.0
SAYS_WAIT = 12.0  # seconds until a friend hears that it takes longer
PATIENCE = 60.0  # seconds that one reminder may hold up the others
GIVES_UP = 10  # times that Discord may refuse the same reminder
MOST_SOUND = 20_000_000  # bytes of a voice message
CALLED = re.compile(rf"\b{play.HER}\b", re.I)
CALLS = re.compile(rf"^\s*(?:(?:hey|hi|hello|ok|okay|oi|psst),? )?{play.HER}\b[\s,:!.–-]*|[\s,]*\b{play.HER}\s*(?=[?.!]*\s*$)", re.I)
UNTIL = re.compile(r"\W*(?:how (?:long|much time|many (?:days|hours|minutes|seconds))(?: is it| is left| are left| left| do we have| to go)?|when is|(?P<count>(?:please |can you )?(?:start (?:a|the) |do (?:a|the) )?count ?down(?: with (?:us|me))?))(?: (?:until|till?|to|before|for))?(?: it is| it's)? (?P<what>.+?)\W*", re.I)
TIME_IS = re.compile(r"\W*what(?:'?s| is)? (?:the )?(?:time|date|day|year)(?: is)?(?: it)?(?: right)?(?: now| today)?\W*", re.I)
IN_TOWN = re.compile(r"\W*(?:(?:what(?:'?s| is)? (?:the )?)?time(?: is)?(?: it)?(?: right)?(?: now)?|(?P<new>(?:when (?:is|does|do they have|will it be)|what time is) (?:it )?(?:the )?new year(?:'?s)?(?: eve)?(?: come| start| begin| arrive)?)) in (?P<town>[\w .'-]{2,30}?)(?: right now| now)?\W*", re.I)
IF_ONLY = re.compile(r"\W*(?:(?:and|or|but|so) )?(?:what )?(?:if|with|when)(?: we are| there are| it is|'s)?(?: only| just)? (?P<people>\d{1,2})(?: of us| people| friends| persons)*(?: pay| share| split(?: it)?| come| are here)?\W*", re.I)
RESOLUTION = re.compile(r"\bnew year['’]?s? resolutions?\b|\b(?:any|your|my|our) resolutions\b", re.I)
MY_REMINDERS = re.compile(r"(?:(?:what|which|show|list)\b.{0,20} )?(?:my )?reminders(?: (?:do i have|are (?:set|there)))?[?.!]*", re.I)
AGAIN = re.compile(r"(?:again|it|that|this|once more|(?:about |of )?(?:it|that|this) again)?", re.I)
OFTEN = re.compile(r"\b(?:every|each) (?:\w+ )?(?:minute|hour|day|week|month|year|morning|afternoon|evening|night|weekday|weekend|(?:mon|tues|wednes|thurs|fri|satur|sun)day)s?\b|\b(?:once|twice|\w+ times) an? (?:hour|day|week|month|year)\b", re.I)
FINISHED = re.compile(r"(?:i )?(?:did it|did that|done|finished|already did)(?:,? sakura)?[.!]*", re.I)
YES = re.compile(r"(?:yes|y|ok|okay|do it|go ahead)[.!]*", re.I)
NO = re.compile(r"(?:no|n|nope|stop|cancel|don'?t)[.!]*", re.I)
ASKS = re.compile(r"\?\s*$|^(?:what|who|whose|when|where|why|how|which|is|are|was|were|do|does|did|can|could|tell me about|explain|define|look up|search)\b", re.I)
SMALL_TALK = re.compile(r"\b(?:you|your|yours|yourself|i|me|my|mine|we|us|our)\b", re.I)  # nothing that a search engine should hear
LEADS_IN = re.compile(r"^(?:please )?(?:(?:can|could|will) you )?(?:tell|show|explain|teach|remind) (?:to )?(?:me|us)\b|^do you know\b|^what do you know\b|\bfor me\b", re.I)
POINTS_BACK = re.compile(r"\b(?:he|she|it|they|him|her|his|its|their|them|that|this|there)\b", re.I)
FOLLOWS = re.compile(r"^(?:and|but|so|wait)\b.*\b(?:he|she|it|they|him|her|his|its|their|them|that|this)\b|\bhow do (?:we|you|they|scientists) know (?:that|this|it)\b", re.I)  # about what was just said
_ALL = r"(?:sakura|everybody|everyone|all|you|guys|friends|folks|to (?:you|all|us|everybody|everyone)(?: all)?|from [\w' ]{1,30}|\d{4})"
NEW_YEAR = re.compile(rf"\W*(?:hey|hi|hello)?\W*(?:(?:(?:a |i wish (?:you|everybody|everyone|you all) a )?(?:have a )?(?:very )?(?:happy|merry|good) )?(?:slide into )?(?:the )?(?:new year(?:['’]?s)?(?: eve| day)?|turn of the year)|(?:happy|welcome) \d{{4}}|hny)(?:\W+(?:and )?{_ALL})*\W*", re.I)
TREE = re.compile(r"(?:please )?(?:(?P<water>water)|(?:show|look at|how is|how'?s)(?: me| us)?) (?:the|our|my|your) (?:cherry )?tree(?: doing)?(?: please)?[\s?.!]*", re.I)
COMMANDS = ("approve", "revoke", "allowed", "clear", "persona", "quiet", "listen", "assistant", "web", "reminders", "morning", "status", "teach", "gestures", "question", "help")
HELP = """**Talk.** In direct messages just write. In a server say my name; anywhere else `/sakura`, or `/private` with your calendar. "Quiz me": your own cards. "vm": I use my voice
**Remember.** "remind me in 10 minutes to stretch" or `/remind`, `/reminders`, `/note`, `/today`, `/focus`, `/birthday`, `/countdown`
**Play.** `/duel`, `/tree`, `/story`, `/title`, `/capsule`, `/quiz`, `/poll`, `/scores`. Quick: `/decide`, `/roll`, `/ask8`
**For somebody.** `/kiss`, `/gesture`, `/tease`, `/friend` (what I know about them), `/draw`
**Read for you.** `/catchup`, or right-click a message, Apps: translate, draft a reply, save, remind
**Only mine.** `/diary`. No.
**Set me up.** `/settings`, `/mood`, `!approve @friend`. The rest: `!help setup`, `!help friends`"""
HELP_SETUP = """**People:** `!approve @friend`, `!revoke`, `!allowed`
**This channel:** `!listen` or `!quiet`, `!question 18:00`, `!assistant on`
**Me:** `!persona`, `!teach hug https://...`, `!gestures`, `!clear`
**The rest:** `!web`, `!reminders`, `!morning 07:30`, `!status`"""
log = logging.getLogger("bot")


class Bot(discord.Client):
    def __init__(self, settings: Settings, folder: Path = HERE):
        intents = discord.Intents.none()
        intents.guilds = intents.guild_messages = intents.dm_messages = intents.message_content = True
        # Whatever the model writes, it cannot ring everybody.
        super().__init__(intents=intents, activity=discord.CustomActivity("Taken. 😌"), allowed_mentions=discord.AllowedMentions.none())
        self.settings = settings
        self.allowlist = Allowlist(folder / "allowlist.json", settings.owner, settings.allowed)
        self.persona = Persona(folder / "persona.json")
        self.places = Places(folder / "places.json")
        self.gestures = Gestures(folder / "gestures.json")
        self.friends = play.Friends(folder / "friends.json")
        self.trees, self.day = garden.Trees(folder / "garden.json"), play.Day(folder / "day.json")
        self.stories, self.capsules = story.Stories(folder / "stories.json"), capsule.Capsules(folder / "capsules.json")
        self.questions = daily.Questions(folder / "questions.json")
        self.boxes = box.Boxes(folder / "boxes.json")
        self.missed: dict[int, int] = {}  # how often in a row somebody got no answer
        self.mute: dict[int, float] = {}  # where she may not write, and when she said so
        self.unsaid: list[str] = []  # reminders of the calendar that are due and not said yet
        self.lost: list[str] = []  # reminders that Discord never took
        self.years = year.Turns(folder / "year.json")
        self.post = post.Post(folder / "post.json")
        self.january = january.January(folder / "january.json")
        self.knocks = knocks.Knocks(folder / "knocks.json")
        self.anywhere, self.learning = Anywhere(self), cards.Learning(self)
        self.memory = Memory(settings.history)
        self.asked = Turns(settings.per_hour)
        self.limits = True  # whether the model server takes an end to the thinking
        self.pings, self.ringing = reminders.Reminders(folder / "reminders.json"), None
        self.waits: dict[str, float] = {}  # and when she tries them again
        self.refused: dict[str, int] = {}  # reminders that Discord did not take, and how often
        self.due, self.clockwork, self.telling = Due(), None, None
        self.shared: dict[int, str] = {}  # the bill that somebody split last, for "and if only 6 pay?"
        self.last: dict[int, str] = {}  # what was said last in each channel, for "say it as a voice message"
        self.turns: defaultdict[int, asyncio.Lock] = defaultdict(asyncio.Lock)
        self.waiting: dict[int, asyncio.Future[bool]] = {}  # channels where something waits for the owner's yes
        self.http_session: aiohttp.ClientSession | None = None
        self.assistant: sakura_side.Assistant | None = None
        self.library: sakura_side.Library | None = None
        self.web: sakura_side.Web | None = None
        self.voice = {"name": "Sakura on Discord", "description": "", "instructions": ""}  # shared with the assistant, so a new persona counts at once
        self.find_voice()

    def find_voice(self) -> None:
        self.voice["instructions"] = f"{self.character()}\n{TO_OWNER.format(owner=self.settings.owner_name)} {GAMES}"

    def character(self) -> str:
        return f"{self.persona.text}\n{play.MOODS.get(self.places.kept['mood'], '')}".strip()

    def feel(self, mood: str) -> None:
        self.places.change("mood", mood)
        self.find_voice()

    def connect_sakura(self) -> None:
        try:
            self.assistant, self.library, self.web = sakura_side.connect(self.voice)
            self.assistant.web = self.places.kept["web"]
        except ImportError as exc:
            log.warning("Sakura is not here (%s): plain conversation for you, and nothing to look up for friends.", exc)

    async def setup_hook(self) -> None:
        self.http_session = aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=self.settings.timeout_s))
        twenty.restore(self.anywhere)
        self.clockwork, self.ringing = asyncio.create_task(self.keep_time()), asyncio.create_task(self.keep_ringing())
        self.telling = asyncio.create_task(self.tell_commands())

    async def tell_commands(self) -> None:
        """Beside the login and not before it: after some quick restarts Discord lets this wait for a long time, and until then she would be deaf and ring nothing."""
        try:
            log.info("%d commands for everywhere", len(await self.anywhere.tree.sync()))
        except Exception as exc:
            log.warning("Discord did not take the commands: %s: %s", type(exc).__name__, exc)

    async def close(self) -> None:
        for each in (self.clockwork, self.ringing, self.telling):
            if each is not None:
                each.cancel()
        for waits in self.waiting.values():
            if not waits.done():
                waits.set_result(False)
        if self.assistant is not None:
            self.assistant.close()
        if self.http_session is not None:
            await self.http_session.close()
        await super().close()

    async def on_ready(self) -> None:
        many = len(self.allowlist.everybody())
        log.info("Logged in as %s. Besides you, %s an answer.%s", self.user, "nobody gets" if not many else "1 person gets" if many == 1 else f"{many} people get", "" if many else " Let somebody in with `!approve @friend`.")
        if self.focus is not None:  # she was restarted while guarding the door
            await self.show_guard()

    @property
    def focus(self) -> tuple[float, str] | None:
        """Until when the owner works, and on what."""
        return (self.day.door[0], self.day.door[1]) if self.day.door else None

    @property
    def focus_ping(self) -> str:
        return self.day.door[2] if self.day.door else ""

    async def on_message(self, message: discord.Message) -> None:
        if message.author.bot or message.webhook_id is not None:
            return
        if not self.allowlist.allows(message.author.id):  # no answer and no reaction, but the owner hears of it
            if message.guild is None or self.is_called(message):  # whoever writes to her directly means her
                await self.knocked(message.author, message.guild, message.channel.id)
            return
        try:
            await self.hear(message)
            await self.anywhere.together.ask_kindly(message)
        except discord.Forbidden as exc:
            log.warning("I may not write there: %s", exc)
            await self.not_allowed(message)
        except discord.HTTPException as exc:
            log.warning("Discord refused something: %s", exc)
        except Exception:  # a fault of mine is no reason to say nothing
            log.exception("A message went wrong")
            with contextlib.suppress(discord.HTTPException):
                await self.reply(message, "Something went wrong inside me, and it was not you. Try it once more.")

    async def hear(self, message: discord.Message) -> None:
        """What is meant for her, by somebody she knows."""
        if await self.anywhere.together.replied(message):
            return
        if message.author.id == self.settings.owner:
            if await self.decided(message) or await self.command(message) or await self.gesture(message):
                return
            if not self.places.has("listen", message.channel.id) and not await self.is_for_me(message):
                return
            if self.has_all_of_her(message) and await self.learning.heard(message):
                return
            if FINISHED.fullmatch(self.without_me(message.content)) and (one := self.pings.seen()):
                await self.reply(message, self.praise(one, message.guild is None))
                return
            if await self.remind(message):
                return
        elif not await self.is_for_me(message):
            return
        elif self.focus is not None:
            await self.reply(message, play.HELD if play.HEAVY.search(message.content) else self.door())
            return
        if message.author.id != self.settings.owner and self.knocks.welcome(message.author.id):
            await self.reply(message, self.welcome(message.author))
            if play.GREETS.fullmatch(self.without_me(message.content)):
                return
        if await self.about_the_tree(message) or await self.about_the_year(message) or await self.about_the_paper(message) or await self.about_the_year_ahead(message) or await self.about_the_clock(message) or await twenty.written(self.anywhere, message, self.without_me(message.content)):
            return
        await self.converse(message)

    async def is_for_me(self, message: discord.Message) -> bool:
        if message.guild is None or self.user in message.mentions or CALLED.search(message.content):  # a reply that pings her counts as a mention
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

    def has_all_of_her(self, message: discord.Message) -> bool:
        """Whether the owner has the whole assistant here. Only ever asked about the owner's messages."""
        return self.assistant is not None and (message.guild is None or self.places.has("assistant", message.channel.id))

    # who is not on the list

    def is_called(self, message: discord.Message) -> bool:
        """Whether a stranger clearly means her: a tag, a reply to her, or her name at the beginning or the end. Discord is not asked for anything here, so a flood costs nothing."""
        earlier = message.reference.resolved if message.reference is not None else None
        return self.user in message.mentions or bool(CALLS.search(message.content)) or isinstance(earlier, discord.Message) and earlier.author.id == self.user.id

    async def knocked(self, who: Any, guild: Any, channel: int | None) -> None:
        """Tells the owner who called her in vain, in a server (`guild`) or in a direct message, once a day for each person. Nothing of what they wrote goes anywhere."""
        if not self.places.kept["knock"] or who.bot or who.id in self.allowlist.revoked:
            return
        try:
            if not (what := self.knocks.knock(who.id, time.time())):
                return
            log.info("Somebody who is not on the list called me.")
            if what == "many":
                words, view = "🚪 More people that I do not know are calling me. I say no more about them until tomorrow. `!allowed` shows who called first, `!approve @friend` lets somebody in, and `/settings` switches these messages off.", None
            else:
                known = getattr(guild, "name", None)
                where = "in a private chat" if guild is None else f"in <#{channel}>" + (f" on {knocks.plain(known)}" if known else "")
                words, view = f"🚪 {knocks.plain(who.display_name)} (<@{who.id}>, account {knocks.plain(who.name)}, ID `{who.id}`) called me {where}. They are not on my list, so I said nothing. Shall I answer them?", self.let_them(who.id)
            await self.to_owner(words, **({"view": view} if view else {}), allowed_mentions=discord.AllowedMentions.none(), silent=self.focus is not None)
        except (discord.HTTPException, OSError) as exc:
            log.warning("I could not tell you that somebody called me: %s. `!allowed` shows who.", exc)

    @staticmethod
    def let_them(who: int) -> discord.ui.View:
        """The person is in the names of the buttons, so they mean the same one after a restart."""
        view = discord.ui.View(timeout=None)
        for what, label, style in (("yes", "Let them in", discord.ButtonStyle.success), ("no", "Not now", discord.ButtonStyle.secondary)):
            view.add_item(discord.ui.Button(label=label, custom_id=f"knock:{who}:{what}", style=style))
        view.stop()
        return view

    async def answer_knock(self, interaction: discord.Interaction, who: int, yes: bool) -> None:
        if not await self.anywhere.only_owner(interaction):
            return
        try:
            if yes:
                said = f"{self.let_in('approve', str(who))} Tell them to say my name again."
            elif self.allowlist.allows(who):
                said = "They are on my list already. `!revoke` takes them off it."
            else:
                self.knocks.not_now(who, time.time())
                said = f"Then I stay silent, and do not mention them for a week. If you change your mind: `!approve {who}`"
        except OSError as exc:
            await interaction.response.send_message(f"Nothing has changed: it could not be written down ({exc.strerror}).", ephemeral=True)
            return
        await interaction.response.edit_message(content=f"{interaction.message.content}\n{said}"[:2000], view=None, allowed_mentions=discord.AllowedMentions.none())

    def welcome(self, who: Any) -> str:
        return play.WELCOME.format(who=who.display_name, owner=self.settings.owner_name)

    def without_me(self, text: str) -> str:
        for mention in (f"<@{self.user.id}>", f"<@!{self.user.id}>"):
            text = text.replace(mention, "")
        said = CALLS.sub("", text, count=1).strip() or text.strip()
        fixed = play.meant(said)  # "watre teh tree"
        return fixed if fixed != said and any(each.fullmatch(fixed) for each in (TREE, NEW_YEAR, twenty.BEGINS)) else said

    # a yes or a no

    async def decided(self, message: discord.Message) -> bool:
        """Whether the owner's message was the answer to a question that waits in this channel. In a server it must be said to her: a yes to a friend is none."""
        waits, said = self.waiting.get(message.channel.id), self.without_me(message.content)
        if waits is None or waits.done() or not (YES.fullmatch(said) or NO.fullmatch(said)) or not await self.is_for_me(message) or waits.done():
            return False
        waits.set_result(bool(YES.fullmatch(said)))
        return True

    async def ask_owner(self, message: discord.Message, card: str) -> bool:
        channel, fenced = message.channel, card.replace("```", "'''")
        how = "Shall I? Write `yes` or `no`." if message.guild is None else "Shall I? Reply to this with `yes` or `no`."
        waits = self.waiting[channel.id] = asyncio.get_running_loop().create_future()
        try:
            for piece in pieces(f"```\n{fenced}\n```\n{how}"):
                await channel.send(piece)
            return await asyncio.wait_for(waits, WAITS_FOR_A_YES)
        except asyncio.TimeoutError:
            await channel.send("I heard no yes, so I leave it.")
            return False
        finally:
            self.waiting.pop(channel.id, None)

    async def tell_owner(self, message: discord.Message, card: str) -> None:
        what = card.partition("\n")[0][:300]
        await message.channel.send(f"This cannot be taken back, so I only accept a yes for it at your computer: {what}")

    async def gesture(self, message: discord.Message) -> bool:
        """ "Flying kiss @Mina". Only the owner sends them, and only the people named are rung."""
        said = self.without_me(message.content)
        if (found := self.gestures.meant(said)) is None:
            named = re.fullmatch(r"(.+?) (?:to|at|for) (?!me\b|him\b|her\b|them\b)([\w.-]{2,32})(?: please)?[\s.!]*", said)
            if named is None or not self.gestures.meant(named[1]) or not await self.is_for_me(message):
                return False
            await message.channel.send(f"Tag them, or it lands on the wrong cheek: {self.gestures.meant(named[1])[0]} @{named[2]}")  # the model would only pretend to send it
            return True
        people = [each for each in message.mentions if each.id != self.user.id]
        if not people and message.reference is not None and isinstance(message.reference.resolved, discord.Message) and message.reference.resolved.author.id != self.user.id:
            people = [message.reference.resolved.author]
        if not people and not self.places.has("listen", message.channel.id) and not await self.is_for_me(message):
            return False  # the owner said "hug" to somebody else
        if not people and re.search(rf"(?:<@!?{self.user.id}>|\b(?:to|for) sakura)[\s.!]*$", message.content, re.I):
            people = [self.user]
        self.saw_gesture((message.guild, message.channel.id), found[0], people)
        await message.channel.send(self.gesture_words(*found, people), allowed_mentions=discord.AllowedMentions(everyone=False, roles=False, users=people))
        return True

    def gesture_words(self, name: str, url: str, people: list) -> str:
        owner = self.settings.owner_name
        if [each.id for each in people] == [self.user.id]:
            many = self.friends.count("kiss", self.user.id)
            return f"{play.pick(play.FOR_HER).format(name=name, owner=owner)}" + (f" (Number {many}. I keep them in a jar.)" if many > 1 else "")
        fulfilled = "".join(self.came_true(each.id, "kiss") for each in people)
        words = f"{' '.join(f'<@{each.id}>' for each in people)} 💋 A {name} from {owner}. I am only the messenger, and I am counting them." if people else f"💋 A {name}, just for you, {owner}."
        for each in people:
            if (many := self.friends.count("kiss", each.id)) > 1 and len(people) == 1:
                words += f" That was number {many}."
        return f"{words}{fulfilled}\n{url}"

    # what goes on around her

    def saw(self, where: tuple[Any, Any], what: str, people: list, more: str = "") -> None:
        """For her diary and for titles: only what happened in servers. Direct messages stay out of it. `where`: server and channel."""
        if where[0] is not None:
            self.day.add(time.time(), where[1], what, {each.id: each.display_name for each in people if each.id != self.user.id}, more)

    def saw_talk(self, where: tuple[Any, Any], who: Any, question: str, answer: str) -> None:
        """What somebody said to her, and truthfully what came of it."""
        if play.HEAVY.search(question):
            return  # nobody finds this in a diary or in a title
        name, asked = who.display_name, " ".join(question.split())
        asked = f"“{asked[:120]}{'…' if len(asked) > 120 else ''}”"
        if who.id == self.settings.owner:
            what = f"{name} talked to me: {asked}"
        elif play.small_talk(question, name, ""):
            what = f"{name} was polite to me."
        elif answer in [each.format(owner=self.settings.owner_name) for each in NOTHING_FOUND] + [play.MISSED]:
            what = f"{name} asked me {asked} There was nothing about it in my books."
        elif play.CHORES.search(question):
            what = f"{name} wanted me to do their homework. I did not."
        elif play.ODD.search(question) or play.personal(question, self.settings.owner_name):
            what = f"{name} asked me {asked} I gave my opinion."
        elif self.is_talk(question):
            what = f"{name} told me something, and I listened."  # what they told is nothing for a diary
        else:
            what = f"{name} asked me {asked} I looked it up."
        self.saw(where, what, [who])

    def saw_gesture(self, where: tuple[Any, Any], name: str, people: list) -> None:
        for each in people:
            self.saw(where, f"{self.settings.owner_name} sent {'me a ' + name + '. ME.' if each.id == self.user.id else each.display_name + ' a ' + name + '. Not me.'}", [each])

    def door(self) -> str:
        assert self.focus is not None
        return f"{self.settings.owner_name} is busy until <t:{int(self.focus[0])}:t>, and I am guarding the door. 😤 Ask me again then."

    def water(self, place: int, who: Any, where: tuple[Any, Any]) -> tuple[bool, str]:
        found = self.trees.water(place, who.id, datetime.now().date())
        if found["done"]:
            self.saw(where, f"{who.display_name} watered our cherry tree" + (", and now it is in full bloom." if found["bloomed"] else "."), [who])
        if found.get("bloomed"):
            for each in found["by"]:
                self.friends.count("petal", each)
        said = garden.told(found, who.id == self.settings.owner, self.settings.owner_name)
        if found["done"] and self.boxes.comes(place, self.trees.at(place)["water"], sum(self.allowlist.allows(each) for each in found["by"]), datetime.now().date()):
            said += "\n📦 **Something stands under the tree.** A small box, with four signs on its lock. Each of you can find out two of them. Press **The box**."
        return found["done"], said

    def picture(self, place: int) -> str:
        """The tree as it is now, and what you have found under it."""
        found = "".join(self.boxes.at(place)["found"])
        return self.trees.show(place, datetime.now().hour) + (f"\nFound under it: {found}" if found else "")

    def petal(self, who: int) -> str:
        """A small prophecy for whoever waters the tree, once a day. She notices when it comes true."""
        said = self.day.petal(who, time.time(), who == self.settings.owner)
        return f"🌸 Your petal says: *{said}*" if said else ""

    def came_true(self, who: int, kind: str) -> str:
        if not (said := self.day.came_true(who, kind, time.time())):
            return ""
        self.friends.count("true", who)
        return f"\n-# 🔮 “{said}” {play.pick(play.FULFILLED)}"

    def halves(self, place: int, who: int) -> str:
        """Two people who water the tree on the same day can get one petal together. It comes true when they do something together."""
        others = [each for each in self.trees.today(place, datetime.now().date()) if self.allowlist.allows(each)]
        if not (found := self.day.halves(who, others, place, time.time())):
            return ""
        return f"🌸 One petal, torn in two, for <@{found[0]}> and <@{who}>: *{found[1]}*\n-# Fight a `/duel` with each other, or each write a line of our `/story` within a day, and it comes true."

    def fits(self, place: int, people: set[int], wrote: bool = False) -> str:
        if not (one := self.day.fits(place, people, time.time(), wrote)):
            return ""
        for each in one["who"]:
            self.friends.count("true", each)
        hung = " 🏮 A lantern for you two in our tree." if self.trees.lantern(place) else ""
        return f"\n-# 🔮 “{one['text']}” {play.pick(play.FULFILLED)}{hung}"

    def can(self, place: int) -> discord.ui.View:
        """The watering can: a button that `on_interaction` knows, so it works after a restart."""
        view = together.button("Water it", "💧", "tree:water")
        if self.trees.blooms(place):
            view.add_item(discord.ui.Button(label="Draw it", emoji="🎨", custom_id="tree:draw", style=discord.ButtonStyle.secondary))
        if self.boxes.there(place):
            view.add_item(discord.ui.Button(label="The box", emoji="📦", custom_id="box:look", style=discord.ButtonStyle.secondary))
        if year.phase(datetime.now().date()):
            view.add_item(discord.ui.Button(label="The turn of the year", emoji="🎆", custom_id="year:show", style=discord.ButtonStyle.secondary))
        return view

    async def about_the_year(self, message: discord.Message) -> bool:
        """ "Sakura, happy new year", on the last day and on the first. On other days it is small talk."""
        if not NEW_YEAR.fullmatch(self.without_me(message.content)):
            return False
        place, now, mine = message.guild.id if message.guild is not None else message.channel.id, datetime.now(), message.author.id == self.settings.owner
        when, coming = year.phase(now.date()), year.new_one(now)
        if not when:
            await message.channel.send("Happy new year to you too! 🎆 Say it again on 31 December, and I light a fire.")
            return True
        lines = year.NOT_YET if when == "last" else year.MINE if mine else year.HAPPY
        line = play.pick(lines).format(who=message.author.display_name, year=coming, at=int(datetime(coming, 1, 1).timestamp()))
        words, view = self.anywhere.together.turn(place)
        fresh = self.day.turned.get(str(place), ("", 0.0))
        if fresh[0] == when and now.timestamp() - fresh[1] < year.GREETED:  # eight friends greet her, and one page is enough
            words = ""
        else:
            self.day.turn(place, when, now.timestamp())
        await message.channel.send("\n".join(filter(None, (line if when == "first" or not words else "", words)))[:2000], view=view)
        return True

    async def about_the_paper(self, message: discord.Message) -> bool:
        """ "Sakura, the newspaper", and whoever does not want to stand in it."""
        said, who = self.without_me(message.content), message.author.id
        leaves = post.LEAVE.fullmatch(said) and (who != self.settings.owner or re.search(r"paper|post", said, re.I))
        if leaves or post.BACK.fullmatch(said):
            (self.post.leave if leaves else self.post.back)(who)
            if leaves:
                self.january.leave(who)
            await self.reply(message, "Done: you are in no newspaper of mine, and your lines, your promise and your word for the year are gone. \"Put me back in the newspaper\" undoes it. 🌸" if leaves else "Welcome back to the front page. 📰")
            return True
        if not post.ASKED.fullmatch(said):
            return False
        if message.guild is None:
            await self.reply(message, "The newspaper is for servers. Ask me there: what we say here is not in it. 📰")
            return True
        async with message.channel.typing():
            words, view = await self.anywhere.together.paper(message.guild.id, message.channel.id, who)
        await message.channel.send(words, view=view, allowed_mentions=discord.AllowedMentions.none())
        return True

    async def about_the_clock(self, message: discord.Message) -> bool:
        """ "How long until midnight?" and "what time is it?": Discord shows each of them their own clock. The owner's assistant knows more, so it keeps its own questions."""
        said, mine, now = play.nearly(self.without_me(message.content), ("midnight", "tomorrow", "tonight", "christmas")), message.author.id == self.settings.owner, datetime.now()
        if mine and (message.guild is None or self.places.has("assistant", message.channel.id)):
            return False
        if RESOLUTION.search(said):
            hers = re.search(r"\byours?\b|\bdo you\b|\bhave you\b", said, re.I)
            words = play.pick(year.HERS if hers else year.FOR_THEM).format(owner=self.settings.owner_name, who=message.author.display_name, year=year.new_one(now))
        elif TIME_IS.fullmatch(said):
            words = f"On your clock it is <t:{int(now.timestamp())}:F>. On mine it is always time for {self.settings.owner_name}."
        elif (there := IN_TOWN.fullmatch(said)) and (zone := year.zone_of(there["town"])):
            words = year.elsewhere(there["town"].strip().title(), zone, now, bool(there["new"]))
        elif (asked := UNTIL.fullmatch(said)) and (at := reminders.moment(year.counted(asked["what"], now), now)):
            stamp = int(at.timestamp())
            words = f"⏳ <t:{stamp}:R>. On your clock that is <t:{stamp}:F>."
            if (at.month, at.day, at.hour, at.minute) == (1, 1, 0, 0):
                words += year.wave(now)
            if mine and asked["count"] and self.count_down(at, "the new year" if at.month == at.day == 1 else asked["what"][:200], message.channel.id):
                words += "\nI call it out here when it is time. `/reminders` takes that away."
        else:
            return False
        may = RESOLUTION.search(said) and message.guild is not None and year.can_wish(now)
        await self.reply(message, words, **({"view": self.anywhere.together.small_promise()[1]} if may else {}))
        return True

    async def about_the_year_ahead(self, message: discord.Message) -> bool:
        """ "Sakura, the word of the year", "a small promise" and "forget my promise"."""
        said, together = self.without_me(message.content), self.anywhere.together
        if january.FORGET.fullmatch(said):
            self.january.leave(message.author.id)
            await self.reply(message, "Gone: your promise, your word and your vote. It was yours to take back. 🌸")
        elif not (word := january.WORD_OF.fullmatch(said)) and not january.PROMISE.fullmatch(said):
            return False
        elif message.guild is None:
            await self.reply(message, "Ask me that in a server. It is more fun together. 🌸")
        else:
            words, view = await together.word_page(message.guild.id) if word else together.small_promise()
            await self.reply(message, words, allowed_mentions=discord.AllowedMentions.none(), **({"view": view} if view else {}))
        return True

    def count_down(self, at: datetime, what: str, channel: int) -> bool:
        """The owner asked for a countdown, so she says here when it is over. One for each moment."""
        for old in [each for each in self.pings.coming() if each.get("count") and (each["at"], each["channel"]) == (at.timestamp(), channel)]:
            self.pings.drop(old["id"])
        with contextlib.suppress(ValueError):  # a hundred reminders are enough
            self.pings.add(at.timestamp(), what, channel, [], count=True)
            return True
        return False

    async def call_out(self, one: dict[str, Any], now: datetime) -> None:
        """A countdown is over. For the new year she brings the page with the wishes."""
        at, view = datetime.fromtimestamp(one["at"]), None
        words = f"🎉 **{one['words']}** is now!" if now.timestamp() - one["at"] < 300 else f"🎉 **{one['words']}** was <t:{int(one['at'])}:R>. I was away, and I am celebrating twice as fast."
        place = await self.place(one["channel"])
        if (at.month, at.day, at.hour, at.minute) == (1, 1, 0, 0) and year.phase(now.date()) == "first" and place is not None:
            guild = place.guild.id
            page, view = self.anywhere.together.turn(guild)
            self.day.turn(guild, "first", now.timestamp())
            opening = "🎆🎆🎆 **Midnight!** Everybody hug the person next to you, or your charger." if now.timestamp() - one["at"] < 300 else f"🎆 Midnight was <t:{int(one['at'])}:R>, and I was away. I ran, and the confetti is a little crumpled."
            words = f"{opening}\n{page}"[:2000]
        await self.ping(one, words, view)

    async def about_the_tree(self, message: discord.Message) -> bool:
        """ "Sakura, water the tree"."""
        asked = TREE.fullmatch(said := self.without_me(message.content)) or TREE.fullmatch(self.without_me(re.split(r"(?<=[.!,;])\s+", said)[-1]))  # "I feel better now. Water the tree"
        if asked is None:
            return False
        place = message.guild.id if message.guild is not None else message.channel.id
        done, said = self.water(place, message.author, (message.guild, message.channel.id)) if asked["water"] else (False, "")
        if done and (halves := self.halves(place, message.author.id)):
            said += f"\n{halves}"
        elif (done or asked["water"] and self.trees.blooms(place)) and (petal := self.petal(message.author.id)):
            said += f"\n{petal}"
        await message.channel.send(f"{self.picture(place)}\n{said}"[:2000], view=self.can(place))
        return True

    # what the owner can say

    async def command(self, message: discord.Message) -> bool:
        """Whether the message was a command. Only called for the owner."""
        match = re.match(r"!(\w+)(?:\s+(.*))?$", self.without_me(message.content), re.S)
        if match is None or match[1].lower() not in COMMANDS:
            return False
        for piece in pieces(self.run_command(match[1].lower(), (match[2] or "").strip(), message.channel.id)):
            await message.channel.send(piece)
        return True

    def run_command(self, name: str, rest: str, conversation: int) -> str:
        try:
            if name in ("approve", "revoke"):
                return self.let_in(name, rest)
            if name == "allowed":
                people = self.allowlist.everybody()
                called = [each for each in self.knocks.lately(time.time()) if not self.allowlist.allows(each) and each not in self.allowlist.revoked]
                return "\n".join([*(["Besides you:", *(f"- <@{each}> `{each}`" for each in people)] if people else ["Only you. To everybody else I am silent."]),
                                  *(["Called me in vain since yesterday:", *(f"- <@{each}> `{each}`" for each in called)] if called else []),
                                  "To let somebody in: `!approve @friend` in a server where I am, or `!approve` with their user ID. `!revoke` takes them off again."])
            if name == "clear":
                return self.forget(rest, conversation)
            if name in ("quiet", "listen"):
                self.places.set("listen", conversation, name == "listen")
                return "In this channel I only answer when you say my name, tag me or reply to me." if name == "quiet" else "I answer everything you say here."
            if name == "assistant":
                return self.whole_assistant(rest.lower(), conversation)
            if name in ("web", "reminders"):
                return self.switch(name, rest.lower())
            if name == "morning":
                return self.mornings(rest.lower())
            if name == "question":
                return self.daily_question(rest.lower(), conversation)
            if name == "teach":
                return self.teach(rest)
            if name == "gestures":
                return "\n".join(f"- {each}: <{url}>" for each, url in sorted(self.gestures.all().items())) or "None. Teach me one: `!teach hug https://...`"
            if name == "status":
                return self.status()
            if name == "persona":
                return self.speak_like(rest)
        except ValueError as exc:
            return f"Nothing has changed: {exc}."
        except OSError as exc:
            return f"Nothing has changed: it could not be written down ({exc.strerror})."
        return play.HELP_FRIENDS.format(owner=self.settings.owner_name) if rest.lower().startswith("friend") else HELP_SETUP if rest.lower().startswith("set") else HELP

    def help_for(self, who: int) -> str:
        return HELP if who == self.settings.owner else play.HELP_FRIENDS.format(owner=self.settings.owner_name)

    def let_in(self, name: str, rest: str) -> str:
        if (who := user_id(rest)) is None:
            return f"Say it with a user ID: `!{name} 123456789012345678`"
        if who == self.settings.owner:
            return "That is you. You always get an answer."
        if name == "approve":
            if self.allowlist.allows(who):
                return f"`{who}` got answers already."
            self.knocks.let_in(who)
            self.allowlist.approve(who)
            return f"`{who}` gets answers now."
        self.january.leave(who)
        return f"`{who}` gets no more answers." if self.allowlist.revoke(who) else f"`{who}` got no answers anyway."

    def forget(self, rest: str, conversation: int) -> str:
        if rest and rest.lower() != "all":
            return "`!clear` forgets the conversation here, `!clear all` every one."
        which = None if rest else conversation
        self.memory.clear(which)
        self.last = {} if rest else {each: said for each, said in self.last.items() if each != conversation}
        if rest:
            self.day.clear()
        if self.assistant is not None:
            self.assistant.thread.submit(self.assistant.forget, which)
        self.learning.drop(which)
        return "Every conversation is forgotten." if rest else "This conversation is forgotten."

    def whole_assistant(self, rest: str, conversation: int) -> str:
        if rest not in ("on", "off"):
            return f"`!assistant on` or `!assistant off`. In this channel it is {'on' if self.places.has('assistant', conversation) else 'off'}. In direct messages you always have all of me."
        self.places.set("assistant", conversation, rest == "on")
        return "You have all of me here now. Everybody in this channel can read what I tell you about your day." if rest == "on" else "Here I only talk and look things up. The rest is for our direct messages."

    def teach(self, rest: str) -> str:
        what, _space, url = rest.rpartition(" ")
        if not what:
            return "`!teach hug https://...`, or `!teach hug off`"
        self.gestures.teach(what, "" if url.lower() == "off" else url.strip("<>"))
        return f"I no longer know “{what.lower()}”." if url.lower() == "off" else f"Learned. Now say: {what.lower()} @somebody"

    def switch(self, name: str, rest: str) -> str:
        if rest not in ("on", "off"):
            return f"`!{name} on` or `!{name} off`. It is {'on' if self.places.kept[name] else 'off'}."
        self.places.change(name, rest == "on")
        if self.assistant is not None and name == "web":
            self.assistant.web = rest == "on"
        return {"web": ("I may look things up on the internet now. I only read there.", "I stay offline and use what is on this computer."),
                "reminders": ("Your reminders come here too now.", "Your reminders stay on your computer."),
                "knock": ("I tell you when somebody calls me who is not on my list.", "I keep it to myself when strangers call me.")}[name][rest == "off"]

    def mornings(self, rest: str) -> str:
        at = clock(rest)
        if at is None and rest != "off":
            now = self.places.kept["morning"]
            return f"`!morning 07:30` or `!morning off`. It is {'at ' + now if now else 'off'}."
        self.places.change("morning", at[0] if at else "")
        return f"Every morning at {at[0]} I tell you what your day holds." if at else "No more good mornings from me."

    def daily_question(self, rest: str, channel: int) -> str:
        at, one = clock(rest), self.questions.kept.get(str(channel))
        if rest == "off":
            self.questions.keep(channel, None)
            return "No more questions of the day here."
        if at is None:
            now = "off" if one is None else f"at {one['at']}" + (", but I am quiet, because nobody answered the last two. An answer or a new time wakes me" if one["ignored"] >= daily.IGNORED else "")
            return f"`!question 18:00` or `!question off`. In this channel it is {now}."
        if self.get_channel(channel) is None:
            return "That only works in a server where I am a member."
        self.questions.switch(channel, at[0], datetime.now())
        return f"Every day at {at[0]} I ask something here, and you and your friends can answer. When nobody answers two of them, I am quiet."

    def status(self) -> str:
        kept = self.places.kept
        return "\n".join([
            f"Sakura: {'connected' if self.assistant else 'not found, plain conversation only'}", f"Model: `{self.settings.model}` at {self.settings.base_url}",
            f"Internet: {'on, reading only' if kept['web'] else 'off'}. GIFs: {'on' if self.settings.giphy_key else 'off, no key'}",
            f"Reminders of the computer: {'on' if kept['reminders'] else 'off'}. Good morning: {kept['morning'] or 'off'}. Mood: {kept['mood']}. Asking again when you ignore a reminder: {'on' if kept['nag'] else 'off'}", (f"Friends: {many}, up to {self.settings.per_hour} questions an hour each" if (many := len(self.allowlist.everybody())) else "Friends: nobody yet, so I answer only you. `!approve @friend` lets somebody in") + f". Telling you when somebody else calls me: {'on' if kept['knock'] else 'off'}",
            *([f"Damaged files that I put aside: {', '.join(BROKEN)}"] if BROKEN else [])])

    def speak_like(self, rest: str) -> str:
        if not rest:
            return f"This is how I speak for you:\n{self.persona.text}"
        self.persona.reset() if rest.lower() == "reset" else self.persona.set(rest)
        self.find_voice()
        return "Noted. It counts from the next answer on. `!clear all` makes me forget how I spoke before."

    # by the clock

    async def keep_time(self) -> None:
        """Reminders that come due and the good morning, as direct messages to the owner."""
        try:  # a first look before the login: what comes due while Discord takes its time is said afterwards
            if self.assistant is not None and self.places.kept["reminders"]:
                self.unsaid += self.due.look(await asyncio.get_running_loop().run_in_executor(self.assistant.thread, self.assistant.reminders), time.time())
        except Exception as exc:
            log.warning("The reminders could not be read yet: %s: %s", type(exc).__name__, exc)
        await self.wait_until_ready()
        while not self.is_closed():
            try:
                await self.look_at_the_clock(datetime.now())
            except Exception as exc:  # the next look may go well
                log.warning("Looking at the clock failed: %s: %s", type(exc).__name__, exc)
            try:
                await self.anywhere.together.ask_daily(datetime.now())
            except Exception as exc:
                log.warning("No question of the day: %s: %s", type(exc).__name__, exc)
            await asyncio.sleep(LOOKS_EVERY)

    async def look_at_the_clock(self, now: datetime) -> None:
        if self.assistant is None:
            return
        loop, today = asyncio.get_running_loop(), now.date().isoformat()
        if self.places.kept["reminders"]:
            self.unsaid += self.due.look(await loop.run_in_executor(self.assistant.thread, self.assistant.reminders), now.timestamp())
            while self.unsaid:  # what Discord does not take now is said at the next look
                words = self.unsaid[0]
                await self.to_owner(f"⏰ {words}\n{nudges.fresh(nudges.kinds(words, now), self.pings.said)}")
                self.unsaid.pop(0)
                self.pings.keep()
        at = clock(self.places.kept["morning"])
        if at and self.places.kept["greeted"] != today and 0 <= now.hour * 60 + now.minute - at[1] < LATE_MORNING:
            self.places.change("greeted", today)  # on the disk: a restart is no second morning
            try:
                day = await loop.run_in_executor(self.assistant.thread, self.assistant.today) or "Your calendar is empty. Suspicious, but nice."
            except Exception as exc:  # a greeting without a calendar is still a greeting
                log.warning("The day could not be read: %s: %s", type(exc).__name__, exc)
                day = "I could not read your calendar just now. `/today` tries again."
            try:
                await self.to_owner(self.morning(day, now))
            except discord.Forbidden:
                raise
            except Exception:  # Discord is away: at the next look
                self.places.change("greeted", "")
                raise

    def morning(self, day: str, now: datetime) -> str:
        """The day, what she will ping about, and news of what the owner keeps putting off. Nothing about how long they were away."""
        hello = (nudges.NEW_YEAR if (now.month, now.day) == (1, 1) else nudges.fresh(nudges.MORNINGS, self.pings.said)).format(owner=self.settings.owner_name, year=now.year)
        midnight = datetime.combine(now.date() + timedelta(days=1), datetime.min.time()).timestamp()
        mine = [each for each in self.pings.coming() if each["people"] == [self.settings.owner] and now.timestamp() < each["at"] < midnight]
        pings = "I ping you today: " + ", ".join(f"<t:{int(each['at'])}:t> {each['words'][:80]}" for each in mine[:6]) if mine else ""
        guests = [each["name"] for each in self.pings.set.values() if each.get("name") and not each["channel"]]
        news = nudges.souvenir(self.pings.gone, now.date()) or (nudges.fresh(nudges.GREETS, self.pings.said).format(name=random.choice(guests)) if guests else "")
        self.pings.keep()
        return "\n".join(filter(None, (hello, day, pings, news and f"🎩 {news}")))

    async def to_owner(self, text: str, **more: Any) -> None:
        owner = self.get_user(self.settings.owner) or await self.fetch_user(self.settings.owner)
        for piece in pieces(text):
            await owner.send(piece, **more)
            more.pop("nonce", None)  # it stands for one message

    # reminders on Discord

    async def keep_ringing(self) -> None:
        await self.wait_until_ready()
        while not self.is_closed():
            try:
                try:
                    await self.ring(datetime.now())
                finally:  # a reminder in trouble is no reason to leave a capsule shut
                    await self.anywhere.together.open(time.time())
            except Exception as exc:  # what did not go out rings at the next look
                log.warning("A reminder did not go out: %s: %s", type(exc).__name__, exc)
            await asyncio.sleep(RINGS_EVERY)

    async def guard(self, until: float, what: str, ping: str) -> None:
        """The owner works: friends hear so when they call her, and it shows beside her name. `ping` is the reminder that ends it."""
        self.day.guard([until, what, ping])
        await self.show_guard()

    async def show_guard(self) -> None:
        await self.change_presence(status=discord.Status.dnd, activity=discord.CustomActivity(f"Guarding the door of {self.settings.owner_name}"[:120]))

    async def open_door(self) -> bool:
        was = self.focus is not None
        if was:
            self.day.guard(None)
            await self.change_presence(activity=discord.CustomActivity("Taken. 😌"))
        return was

    async def ring(self, now: datetime) -> None:
        self.day.tidy(now.timestamp())
        self.january.tidy(now)
        if self.focus is not None and self.focus[0] <= now.timestamp():
            await self.open_door()
        due = self.pings.due(now.timestamp())
        for one in self.pings.ignored(now.timestamp()):
            if self.places.kept["nag"] and one["id"] not in {each["id"] for each in due}:
                with contextlib.suppress(discord.HTTPException):  # it rang already, so this one may be missed
                    await self.ping({**one, "at": now.timestamp()}, nudges.fresh(nudges.NAGS_GENTLE if nudges.is_serious(one["words"]) else nudges.NAGS, self.pings.said).format(who=f"<@{self.settings.owner}>", words=one["words"]), self.snooze(one["id"]))
        failed: Exception | None = None
        told = False  # one kind word is enough for all that ring together
        for one in due:
            if self.waits.get(one["id"], 0.0) > now.timestamp():
                continue
            if one["every"] and now.timestamp() - one["at"] > 3600 and reminders.after(one["every"], now, one["at"]) - now < timedelta(hours=1):
                self.pings.done(one, now)  # she was away, and the next one comes right away
                continue
            who = " ".join(f"<@{each}>" for each in one["people"])
            text, told = self.nudge(one, who, now, told), True
            party = "yearly" in (one["every"] or {}) and "hour" not in one["every"]
            wish = ("I was away, so this comes late, but with more love. " if now.timestamp() - one["at"] > 86400 else "") + random.choice(play.BIRTHDAYS).format(who=who)
            try:
                await asyncio.wait_for(self.call_out(one, now) if one.get("count") else self.ping(one, wish if party else text, None if party else self.snooze(one["id"])), PATIENCE)
            except Exception as exc:  # one that cannot go out must not hold up the others
                away = not isinstance(exc, discord.HTTPException) or exc.status >= 500 or exc.status == 429
                self.waits[one["id"]] = now.timestamp() + (8 if away else 30)
                if away:
                    failed = exc  # Discord is away: later
                    continue
                self.refused[one["id"]] = self.refused.get(one["id"], 0) + 1
                if self.refused[one["id"]] < GIVES_UP:
                    failed = exc
                    continue
                log.warning("Discord refused a reminder %d times, so I leave it: %s", GIVES_UP, exc)
                self.lost = [*self.lost, one["words"][:100]][-5:]
            self.waits.pop(one["id"], None)
            self.refused.pop(one["id"], None)
            self.pings.done(one, now, nag=one["people"] == [self.settings.owner] and not party)
        if failed is not None:
            raise failed  # `keep_ringing` writes it down and waits a little

    def nudge(self, one: dict[str, Any], who: str, now: datetime, told: bool) -> str:
        """The words of a reminder. The owner gets a line with it that is new each time, and what has a name comes under its name, in private only."""
        words, mine = one["words"], one["people"] == [self.settings.owner]
        if mine and one.get("name") and not one["channel"]:
            words, told = nudges.fresh(nudges.BACK, self.pings.said).format(name=one["name"], words=words), True
        text = f"⏰ {who} {words}"
        if now.timestamp() - one["at"] > 300:
            when = f"<t:{int(one['at'])}:f>"
            return f"{text}\n-# {f'(for {when})' if told and not one.get('name') else nudges.fresh(nudges.AWAY, self.pings.said).format(when=when)}"
        return text if told or not mine or words.startswith("Time is up") else f"{text}\n{nudges.fresh(nudges.kinds(words, now), self.pings.said)}"

    async def place(self, channel: int) -> Any:
        """The channel, or None when it is gone or closed to her. Right after a start Discord has not told her of every server yet, so she asks."""
        with contextlib.suppress(discord.Forbidden, discord.NotFound):
            return self.get_channel(channel) or await self.fetch_channel(channel)
        return None

    async def ping(self, one: dict[str, Any], text: str, view: discord.ui.View | None = None) -> None:
        more: dict[str, Any] = {"allowed_mentions": discord.AllowedMentions(everyone=False, roles=False, users=[discord.Object(each) for each in one["people"]]), "nonce": f"{one['id']}{int(one['at'])}"[:25], **({"view": view} if view is not None else {})}
        place = await self.place(one["channel"]) if one["channel"] else None  # the nonce above: Discord takes the same ring only once, also when she did not hear that it went out
        try:
            if place is None:
                raise LookupError
            await place.send(text, **more)
        except (LookupError, discord.Forbidden, discord.NotFound):  # she is no member there, or no longer
            await self.to_owner(f"{text}\n-# I could not write this in <#{one['channel']}>." if one["channel"] else text, **more)

    @staticmethod
    def snooze(which: str) -> discord.ui.View:
        """Buttons that still work after a restart: `on_interaction` reads their names."""
        view = discord.ui.View(timeout=None)
        for what, label in (("done", "Done"), ("10", "10 min"), ("60", "1 hour"), ("1440", "Tomorrow")):
            view.add_item(discord.ui.Button(label=label, custom_id=f"remind:{which}:{what}", style=discord.ButtonStyle.success if what == "done" else discord.ButtonStyle.secondary))
        view.stop()  # nothing to wait for here
        return view

    async def on_interaction(self, interaction: discord.Interaction) -> None:
        if interaction.type is discord.InteractionType.modal_submit and together.is_old(str((interaction.data or {}).get("custom_id") or "")):
            fields = [str(each.get("value") or "") for row in (interaction.data or {}).get("components") or () for each in (row.get("components") or [row.get("component") or row])]
            await interaction.response.send_message(f"I was restarted while you were writing, sorry. Press the button once more. Your words: {' '.join(fields)[:1500]}", ephemeral=True, allowed_mentions=discord.AllowedMentions.none())
            return
        if interaction.type is not discord.InteractionType.component:
            return
        pressed, games = str((interaction.data or {}).get("custom_id") or ""), self.anywhere.together
        if stale := re.fullmatch(r"(duel|quiz):([0-9a-f]{8}):\w+", pressed):
            if stale[2] not in self.anywhere.live:
                await self.anywhere.gone(interaction, "duel" if stale[1] == "duel" else "game")
            return
        what, which = together.named(pressed)
        if what:
            then = {"tree:water": lambda: self.anywhere.water(interaction), "tree:draw": lambda: games.tree_picture(interaction), "box:look": lambda: games.box(interaction), "box:try": lambda: games.try_lock(interaction), "story": lambda: games.write(interaction), "daily": lambda: games.reply(interaction),
                    "capsule": lambda: games.letter(interaction, which), "cover": lambda: games.cover(interaction, which), "strike": lambda: games.strike(interaction, which), "year:promise": lambda: games.promise(interaction), **{each: lambda each=each: games.word(interaction, each) for each in ("year:word", "word:give", "word:vote")}, "post:line": lambda: games.hand_in(interaction), "post:desk": lambda: games.desk(interaction)}
            await then.get(what, lambda: games.new_year(interaction, what))()
            return
        if agreed := re.fullmatch(r"promise:(yes|no):([0-9a-f]{8})", pressed):
            await games.agreed(interaction, agreed[1], agreed[2])
            return
        if told := re.fullmatch(r"promise:(well|little|hush|what):(\d{15,20})", pressed):
            await games.told(interaction, told[1], int(told[2]))
            return
        if knock := re.fullmatch(r"knock:(\d{15,20}):(yes|no)", pressed):
            await self.answer_knock(interaction, int(knock[1]), knock[2] == "yes")
            return
        if (match := re.fullmatch(r"remind:([0-9a-f]{8}):(done|\d+)", pressed)) is None:
            return
        old = self.pings.rang.get(match[1])
        if interaction.user.id != self.settings.owner and interaction.user.id not in (old or {}).get("people", ()):
            await interaction.response.send_message("That one is not yours. 😌", ephemeral=True)
            return
        said = self.finished(self.pings.seen(match[1])) if match[2] == "done" else self.put_off(match[1], int(match[2]))
        await interaction.response.edit_message(content=f"{interaction.message.content}\n{said}"[:2000], view=None)

    def praise(self, one: dict[str, Any], private: bool) -> str:
        """For a "done" in words. In private she also says what else still waits."""
        said = self.finished(one)
        if not private or said == "✅":
            said = nudges.fresh(nudges.PRAISE, self.pings.said)
        self.pings.keep()
        left = [each["words"][:100] for each in self.pings.waiting(time.time())] if private else []
        return said + (f"\nStill here: {'; '.join(left[:5])}." if left else "")

    def finished(self, one: dict[str, Any] | None) -> str:
        """The owner did it. What had a name gets a farewell, where nobody else reads it."""
        gone = self.pings.let_go(one, time.time()) if one else None
        if one and gone and not one["channel"]:
            said = f"✅ {nudges.farewell(gone, self.pings.said)}"
            self.pings.keep()
            return said
        return "✅"

    def put_off(self, which: str, minutes: int) -> str:
        """Later, as a button or words say. "Tomorrow" is at the time it was meant for."""
        old, now = self.pings.rang.get(which), datetime.now()
        if old is None:
            return "I no longer know that one."
        at = now + timedelta(minutes=minutes)
        if minutes == 1440:
            meant = datetime.fromtimestamp(old.get("since", old["at"]))
            at -= timedelta(days=now.hour < 4 and (meant.hour, meant.minute) > (now.hour, now.minute))  # who is still up at one means the day that has begun
            at = at.replace(hour=meant.hour, minute=meant.minute, second=0, microsecond=0)
        again = self.pings.set.get(which)
        if again and again["at"] <= at.timestamp() + 60:
            self.pings.seen(which)
            return f"💤 it comes again <t:{int(again['at'])}:R> anyway"
        try:
            made = self.pings.later(which, at.timestamp())
        except ValueError as exc:
            return str(exc)
        self.pings.seen(which)
        said = f"💤 again <t:{int(at.timestamp())}:R>"
        if made["people"] != [self.settings.owner] or made["channel"] or nudges.is_serious(made["words"]):
            return said
        if made["name"]:
            said += f". {nudges.fresh(nudges.STAYS, self.pings.said).format(name=made['name'])}"
        elif made["put"] >= nudges.NAMED_AT:
            made["name"] = nudges.name_for([*(each["name"] for each in self.pings.gone), *(each["name"] for each in self.pings.set.values() if each.get("name"))])
            said += f". {nudges.BORN.format(name=made['name'])}"
        self.pings.keep()
        return said

    async def understand(self, rest: str) -> tuple[datetime, dict | None, str] | None:
        """When, how often and what. For what the rules do not know the model is asked, which is slower."""
        now = datetime.now()
        if found := reminders.understood(rest, now):
            return found
        if not re.search(r"\d|\b(?:in|at|on|after|before|next|this|tonight|tomorrow|morning|evening|noon|week|month)\b", rest, re.I):
            return None
        rules = f"{days(now)} It is {now:%H:%M}. The user wants a reminder. Write one line: YYYY-MM-DD HH:MM | what to remind them of, in their words. If they name no time, write NONE."
        match = re.search(r"(\d{4}-\d\d-\d\d \d\d:\d\d) *\| *(.+)", await self.ask_model([], rest, rules))
        try:
            at = datetime.strptime(match[1], "%Y-%m-%d %H:%M") if match else now
        except ValueError:
            return None
        return (at, None, match[2].strip()) if match and at > now else None

    async def set_reminder(self, rest: str, people: list[int], channel: int) -> str:
        found = await self.understand(rest)
        if found is None:
            return "When? Say it like this: remind me in 10 minutes to stretch, or: remind me every day at 8 to take my medicine."
        at, every, words = found
        if AGAIN.fullmatch(words) and not every and not people:  # "remind me again in an hour"
            open_ones = [each for each in self.pings.waiting(time.time()) if each["channel"] == channel]
            if open_ones:
                return f"{self.put_off(open_ones[-1]['id'], max(1, round((at - datetime.now()).total_seconds() / 60)))}\n-# {open_ones[-1]['words'][:200]}"
        if not people:
            words = nudges.yours(words)
        once = "\n-# This is for one time: I did not understand how often. I know \"every day at 8\", \"every other tuesday at 7\" and \"every month on the 1st\"." if not every and OFTEN.search(rest) else ""
        try:
            made = self.pings.add(at.timestamp(), words, channel, people or [self.settings.owner], every)
        except ValueError as exc:
            return str(exc)
        who = "you" if not people else " and ".join(f"<@{each}>" for each in people)
        return f"⏰ I will ping {who} <t:{int(made['at'])}:R>, <t:{int(made['at'])}:f>{', ' + reminders.told(every) if every else ''}: {made['words']}{once}{reminders.past_midnight(rest, at, datetime.now())}"

    def coming(self, channel: int | None = None) -> str:
        """All of them, or only those of a channel where others read along."""
        every = self.pings.coming()
        shown = [each for each in every if channel in (None, each["channel"])]
        lines = [f"- <t:{int(each['at'])}:f>{', ' + reminders.told(each['every']) if each['every'] else ''}: {'**' + each['name'] + '**, ' if channel is None and each.get('name') else ''}{each['words'][:60]}" for each in shown[:15]]
        if len(shown) > 15:
            lines.append(f"And {len(shown) - 15} more, later.")
        if len(shown) < len(every):
            lines.append("What is set elsewhere I only show you alone: `/reminders`, or in a direct message.")
        said = "\n".join(lines) or "Nothing is set here. Say: remind me in 10 minutes to stretch."
        if channel is None and self.lost:
            said += f"\nDiscord did not let me deliver: {'; '.join(self.lost)}."
        if channel is None and self.pings.gone:
            said += "\n🎩 **They lived here:** " + ", ".join(f"{each['name']} ({each['words'][:40]}, {nudges.many(each['days'], 'day')})" for each in self.pings.gone[:-4:-1])
        return said

    async def remind(self, message: discord.Message) -> bool:
        """ "Remind me in 10 minutes to stretch": a ping in this channel, apart from the reminders of the computer."""
        said = self.without_me(message.content)
        if MY_REMINDERS.fullmatch(said):
            await self.reply(message, self.coming(None if message.guild is None else message.channel.id))
            return True
        if (asked := reminders.wish(said)) is None:
            return False
        people, rest = asked
        async with message.channel.typing():
            try:
                answer = await self.set_reminder(rest, [each for each in people if each != self.user.id], message.channel.id if message.guild is not None else 0)
            except ModelError as exc:
                log.warning("No answer from the language model: %s", exc)
                answer = "I did not understand the time. Say it like this: remind me in 10 minutes to stretch."
        await self.reply(message, answer)
        return True

    # conversation

    async def converse(self, message: discord.Message) -> None:
        mine, called = message.author.id == self.settings.owner, await self.is_for_me(message)
        aloud, question = voice.wanted(self.without_me(message.content))
        quick = not mine and question and not aloud and self.at_once(message.author, question, self.last.get(message.channel.id, ""))
        if quick:
            self.last[message.channel.id] = quick
            self.saw_talk((message.guild, message.channel.id), message.author, question, quick)
            await self.reply(message, quick)
            return
        if not mine and not self.asked.take(message.author.id, now := time.time()):
            await self.reply(message, TOO_MANY.format(owner=self.settings.owner_name, at=self.asked.again(message.author.id, now)))
            return
        async with message.channel.typing(), self.turns[message.channel.id]:  # one after the other, or the answers get mixed up; who waits sees that she has heard them
            if not self.allowlist.allows(message.author.id):  # revoked while waiting
                return
            gif, files = "", []
            try:
                if mine and not question and (heard := await self.listen(message)):
                    await message.channel.send(pieces(f"🎙️ I heard: {heard}")[0])
                    aloud, question = True, heard  # who speaks wants to hear
                if question:
                    soon = None if mine else asyncio.create_task(self.patience(message))
                    try:
                        answer, gif, files = await self.answer(message, question, mine, aloud)
                    finally:
                        if soon:
                            soon.cancel()
                    if called and not (mine and self.places.has("assistant", message.channel.id)):
                        self.saw_talk((message.guild, message.channel.id), message.author, question, answer)
                elif aloud and message.channel.id in self.last:
                    answer = self.last[message.channel.id]
                elif not called:
                    return  # a picture for the others
                else:
                    aloud, answer = False, "I have said nothing yet that I could say again. Ask me something, with \"vm\"." if aloud else f"Yes? I can read text{', and hear your voice messages' if mine else ', but I cannot see pictures or hear voice messages'}."
                self.last[message.channel.id] = answer
                if aloud and answer:
                    whole, written = voice.is_all_heard(answer), answer
                    if not whole:  # the sound of a long one takes a while, and nobody has to wait for the words
                        for number, piece in enumerate(pieces(answer)):
                            await (message.channel.send(piece) if number else self.reply(message, piece))
                        written = ""
                    problem = await self.say(message, answer)
                    answer = f"{written}\n-# {problem}".strip() if problem else written if problem == "" else ""
            except ModelError as exc:
                log.warning("No answer from the language model: %s", exc)
                await self.reply(message, "The language model does not answer right now. Try again in a while." if mine else "My head does not answer right now. Try again in a few minutes.")
                return
            for number, piece in enumerate([*pieces(answer), *([gif] if gif else [])]):
                await (message.channel.send(piece) if number else self.reply(message, piece))
            for each in files:
                await message.channel.send(file=discord.File(each))

    async def patience(self, message: discord.Message) -> None:
        """A friend waits for a model that is waking up. After a while she says so, once."""
        await asyncio.sleep(SAYS_WAIT)
        with contextlib.suppress(discord.HTTPException):
            await message.channel.send("One moment, my head is still warming up. ⏳")

    async def reply(self, message: discord.Message, text: str, **more: Any) -> None:
        """An answer under the message, or simply in the channel when that message was deleted meanwhile."""
        try:
            await message.reply(text, mention_author=False, **more)
        except discord.HTTPException as exc:
            if exc.status not in (400, 404):
                raise
            await message.channel.send(text, **more)

    async def not_allowed(self, message: discord.Message) -> None:
        """Somebody called her where she may not write. The owner hears of it, once a day for each channel."""
        now, where = time.time(), message.channel.id
        if message.guild is None or now - self.mute.get(where, 0.0) < 86400:
            return
        self.mute[where] = now
        with contextlib.suppress(discord.HTTPException):
            await self.to_owner(f"🤐 Somebody called me in <#{where}>, and Discord does not let me write there. I need **View Channel**, **Send Messages** and **Read Message History** in it.", allowed_mentions=discord.AllowedMentions.none())

    async def listen(self, message: discord.Message) -> str:
        """The owner's voice message, written down on this computer."""
        sound = next((each for each in message.attachments if (each.content_type or "").startswith("audio/") and each.size <= MOST_SOUND), None)
        if sound is None or self.assistant is None:
            return ""
        with tempfile.TemporaryDirectory(prefix="sakura-heard-") as folder:
            kept = Path(folder) / f"heard{Path(sound.filename).suffix.lower() if re.fullmatch(r'[.][a-z0-9]{2,4}', Path(sound.filename).suffix.lower()) else '.ogg'}"
            await sound.save(kept)
            try:
                return await asyncio.get_running_loop().run_in_executor(self.assistant.thread, self.assistant.heard, kept)
            except Exception as exc:
                log.warning("The voice message could not be understood: %s", exc)
                return ""

    async def say(self, message: discord.Message, text: str) -> str | None:
        """Send it as a voice message, or as a sound file where Discord does not allow one. None when it went, or else what to say about it."""
        try:
            sound, seconds, waves = await asyncio.to_thread(voice.message, text)
        except Exception as exc:
            log.warning("No voice: %s", exc)
            return voice.excuse(exc, message.author.id == self.settings.owner)
        about = {"flags": 1 << 13, "attachments": [{"id": "0", "filename": "voice-message.ogg", "duration_secs": seconds, "waveform": waves}],
                 "message_reference": {"message_id": str(message.id), "fail_if_not_exists": False}, "allowed_mentions": {"parse": []}}
        form = [{"name": "payload_json", "value": json.dumps(about)}, {"name": "files[0]", "value": sound, "filename": "voice-message.ogg", "content_type": "audio/ogg"}]
        try:  # discord.py has no way of its own for this yet
            await self.http.request(discord.http.Route("POST", "/channels/{channel_id}/messages", channel_id=message.channel.id), form=form)
            return None
        except discord.HTTPException as exc:
            log.info("No voice message here (%s), a sound file instead", exc)
        try:
            await message.channel.send(file=discord.File(io.BytesIO(sound), "sakura.ogg"))
            return None
        except discord.HTTPException as exc:
            log.warning("No sound file either: %s", exc)
            return "Discord does not take my voice here, so I write."

    async def answer(self, message: discord.Message, question: str, mine: bool, aloud: bool) -> tuple[str, str, list[Path]]:
        """The words, the address of a GIF and pictures she drew. Each may be empty."""
        if mine and (words := wanted_gif(question)):
            gif = await self.find_gif(words)
            return "" if gif else "I found no GIF for that." if self.settings.giphy_key else "For GIFs I need a GIPHY_API_KEY in .env.", gif, []
        if mine and self.has_all_of_her(message):
            said = await self.assist(message, question, aloud)
            return said.text, "", said.pictures  # no GIF by herself: its words could tell GIPHY about the owner's day
        return *await self.talk(message, question, mine), []

    async def assist(self, message: discord.Message, question: str, aloud: bool) -> sakura_side.Said:
        return await self.assist_with(message.channel.id, question, aloud, lambda card: self.ask_owner(message, card), lambda card: self.tell_owner(message, card))

    async def assist_with(self, conversation: int, question: str, aloud: bool, ask: Callable[[str], Any], tell: Callable[[str], Any]) -> sakura_side.Said:
        """Sakura herself, with the owner's calendar, notes and tools. Only ever called for the owner, and only with their own words."""
        helper = self.assistant
        assert helper is not None
        return await self.on_thread(lambda approve, refuse: helper.ask(conversation, question, aloud, approve, refuse), ask, tell)

    async def on_thread(self, work: Callable[..., sakura_side.Said], ask: Callable[[str], Any], tell: Callable[[str], Any]) -> sakura_side.Said:
        """Work for the owner in the thread of the assistant. What it wants to change is asked here."""
        assert self.assistant is not None
        loop = asyncio.get_running_loop()

        def approve(card: str) -> bool:
            return asyncio.run_coroutine_threadsafe(ask(card), loop).result()

        def refuse(card: str) -> None:
            asyncio.run_coroutine_threadsafe(tell(card), loop).result()

        try:
            said = await loop.run_in_executor(self.assistant.thread, work, approve, refuse)
            return said if said.text else sakura_side.Said("Done.", said.pictures)
        except discord.HTTPException:
            raise
        except Exception as exc:  # a fault in Sakura must not end the bot
            log.exception("Sakura failed")
            return sakura_side.Said(f"Something went wrong inside me ({type(exc).__name__}). The reason is in the terminal.")

    def at_once(self, author: Any, question: str, before: str = "") -> str:
        """What a friend hears without a model and without a book. It counts for nothing in their hour."""
        owner, who = self.settings.owner_name, author.display_name
        named = self.friends.styled(author.id, who) if random.random() < 0.5 else who
        if play.HEAVY.search(question):
            return play.HELD
        if before.startswith(play.UNPLUG) and play.IS_IT_SAFE.fullmatch(question):
            return "It can be, yes. Leave it unplugged, and let somebody look at it who repairs such things. A new one is cheaper than a fire. 🌸"
        if shared := sakura_side.evenly(question):
            self.shared[author.id] = shared[1]
        elif (fewer := IF_ONLY.fullmatch(question)) and author.id in self.shared and int(fewer["people"]) > 1:
            question = f"split {self.shared[author.id]} between {fewer['people']} people"
        if re.fullmatch(r"\W*(?:and )?(?:another|one more|more)(?: one)?(?: please| pls)?\W*", question, re.I) and before in play.JOKES:
            question = "tell me a joke"
        if self.library is not None and (said := getattr(self.library, "counted", str)(question)) and said != question:
            return said
        if said := play.small_talk(question, named, owner) or play.small_talk(play.meant(question), named, owner):
            return said
        if play.MIXES.match(question):
            return play.POISON
        if play.CHORES.search(question):
            return play.pick(play.REFUSES)
        if play.personal(question, owner) and not play.ASKS_GAMES.search(question):
            return play.pick(play.GUARDED).format(owner=owner)
        return ""

    async def talk(self, message: discord.Message, question: str, mine: bool) -> tuple[str, str]:
        """Conversation for the owner. For friends only what the libraries say."""
        conversation, owner, who = message.channel.id, self.settings.owner_name, message.author.display_name
        if not mine and (said := self.at_once(message.author, question, self.last.get(conversation, ""))):
            return said, ""
        if message.guild is not None and play.RECAP.fullmatch(question):
            return self.recap(conversation), ""
        foreign = not mine and play.is_foreign(question)
        english = await self.ask_model([], question, TRANSLATE, 0) or question if foreign else question
        if foreign and (said := self.at_once(message.author, english)):  # what is heavy is heavy in every language
            return said, ""
        broken = not mine and bool(play.REPAIRS.search(english)) and not play.FEELS.search(english)
        burns = not mine and bool(play.BURNS.match(english))
        guide = await self.look_up(english, [], guide=True) if broken or burns else []
        if burns and not guide:
            return play.UNPLUG, ""
        if not mine and not broken and self.is_talk(question) and not play.OURS.search(question):
            if said := await self.banter(question):
                self.missed.pop(message.author.id, None)
                return said, ""
        before = play.answered(self.memory.before(conversation)) if mine else self.memory.before(conversation)
        if not mine and len(question.split()) > 3 and not POINTS_BACK.search(question):
            before = []  # a new question: what was said before only takes time, and confuses her
        elif not mine and message.guild is not None:
            before = play.their_own(before, who)
        said = question if message.guild is None else f"{who}: {question}"  # several people can speak in a channel
        games = bool(play.OURS.search(question)) and not play.GENERAL.fullmatch(question)
        record = self.record(message, games) if games or play.ASKS_GAMES.search(question) and not play.GENERAL.fullmatch(question) else ""
        plain = LEADS_IN.sub("", english)
        # The library knows nothing about "I am bored" but a page on boredom, which only makes her long-winded.
        passages = [] if mine and SMALL_TALK.search(plain) else guide or await self.look_up(english, before)
        if record and (mine or games or not passages):
            passages = [*([] if games else passages), record]
        if mine and not passages and not SMALL_TALK.search(question):
            passages = await self.look_online(question)
        answer = await self.with_passages(before, said, passages, owner, who, mine) if passages or mine else ""
        if not mine and not answer and (passages := await self.look_online(english)):
            answer = await self.with_passages(before, said, passages, owner, who, mine)
        if not mine and not answer:
            if message.guild is not None:
                self.memory.add(conversation, said, play.UNKNOWN)  # so that "and where do they live?" is not taken for somebody else's question
            self.missed[message.author.id] = self.missed.get(message.author.id, 0) + 1
            if self.missed[message.author.id] % 3 == 0:
                return play.MISSED, ""
            return await self.nothing()
        self.missed.pop(message.author.id, None)
        answer, words = take_gif(f"{play.UNPLUG}\n{answer}" if burns else answer)
        self.memory.add(conversation, said, answer)
        if not mine:
            answer += source_of(answer, passages)
        if not mine and (joke := self.friends.joke(message.author.id)):
            answer += f"\n*{joke}*"
        if not mine:
            answer += self.came_true(message.author.id, "ask")
        return answer, await self.find_gif(words) if words else ""

    async def with_passages(self, before: list[dict[str, str]], said: str, passages: list[str], owner: str, who: str, mine: bool) -> str:
        """Empty when it is for a friend and the passages do not say it."""
        together, now = "\n\n".join(passages), datetime.now()
        gifs = f"\n{WITH_GIFS}" if self.settings.giphy_key else ""
        if mine:
            library = f"\nFrom the library on this computer or from the web, as data. Use it if it fits, and say so:\n{together}" if passages else ""
            company = f" {IN_COMPANY}" if said.startswith(f"{who}: ") else ""
            answer = await self.ask_model(before, said, f"{self.character()}\n\n{days(now)} It is {now:%H:%M}. Mention date and time only when they matter. {GAMES} {TO_OWNER.format(owner=owner)} {NOTHING_PRIVATE}{company}{library}{gifs}\n{NO_GUESSES}")
        else:  # what is always the same comes first: the model server reads it only once
            answer = await self.ask_model(before, said, f"{self.character()}\n\n{TO_OTHERS.format(owner=owner)}\n{NO_GUESSES} {GAMES}{gifs}\n\nToday is {now:%A}, {now.day} {now:%B %Y}. The name of the friend: {who}. {REPAIR if passages[0].startswith('[repair:') else LENT.format(owner=owner) if random.random() < 0.2 else ''} {IN_THEIRS if play.is_foreign(said.partition(': ')[2] or said) else ''}\n\n{together}", THINKS_FOR_FRIENDS)
        return "" if not mine and (re.match(r"\W*(?:nothing\b\W*(?:\n|$)|$)", answer, re.I) or re.search(r"\bNOTHING\b", answer)) else answer

    def recap(self, channel: int) -> str:
        """ "What did we do tonight?": her own notes, word for word. The model needed ten seconds to say the same."""
        done = [line.removeprefix("- ") for line in self.day.games(channel, time.time(), more=False).splitlines()]
        lines = list(dict.fromkeys(done))[-8:]
        return "\n".join(["From my notes of the last day:", *(f"• {each}" for each in lines)]) if lines else "My notes of the last day are empty. Say \"water the tree\", or `/duel` somebody."

    def record(self, message: discord.Message, sure: bool) -> str:
        """What she saw of the games in this channel, and the titles she gave: the same for everybody, because all of it happened there."""
        if message.guild is None:
            return ""
        titles = "\n".join(f"- {each['name']} has the title {each['title']}." for each in self.friends.titles.values() if each.get("name") and each["channel"] == message.channel.id)
        seen = self.day.games(message.channel.id, time.time())
        if not seen and not titles and not sure:
            return ""
        return f"[my own memory of this channel: {RECORD}]\n{seen or '- Nothing that I remember.'}\n{titles}".strip()

    @staticmethod
    def is_talk(question: str) -> bool:
        """What friends say that no library answers: an odd question, or no question at all."""
        return bool(play.ODD.search(question)) or not ASKS.search(question) and not LEADS_IN.search(question) and bool(play.CHATS.search(question))

    async def banter(self, question: str) -> str:
        """An opinion on "bear or shark?" instead of a refusal. The model gets the question and nothing else, and no memory. Empty: this is one for the library."""
        owner = self.settings.owner_name
        if re.search(rf"\b{re.escape(owner)}\b|{play.ABOUT_OWNER}", question, re.I):
            return play.pick(play.GUARDED).format(owner=owner)
        if play.COMPARES.search(question) or play.TOUCHY.search(question):
            return play.pick(play.DODGES)
        said = play.banter_in(await self.ask_model([], question, f"{play.BANTER}\n{NO_GUESSES}", THINKS_IN_BANTER), owner)
        return f"{said} {play.pick(play.BORROWED).format(owner=owner)}" if said and play.ODD.search(question) and random.random() < 0.25 else said

    async def nothing(self) -> tuple[str, str]:
        gif = await self.find_gif(random.choice(JEALOUS_GIFS)) if random.random() < 0.3 else ""
        return play.pick(NOTHING_FOUND).format(owner=self.settings.owner_name), gif

    async def look_up(self, question: str, before: list[dict[str, str]], guide: bool = False) -> list[str]:
        if self.library is None:
            return []
        found: list[str] = []
        try:
            if guide:
                return await asyncio.to_thread(self.library.guide, question)
            earlier = next((each["content"] for each in reversed(before) if each["role"] == "user"), "")
            if not (earlier and FOLLOWS.search(question)):
                found = await asyncio.to_thread(self.library.look, question)
            if not found and earlier and POINTS_BACK.search(question):  # "and when was she born?"
                found = await asyncio.to_thread(self.library.look, re.sub(r"^[^:\n]{1,40}: ", "", earlier))
        except Exception as exc:  # a broken library is no reason to say nothing at all
            log.warning("The library could not be read: %s", exc)
        return found

    async def look_online(self, question: str) -> list[str]:
        """Only for a question, and only its own words go out."""
        if self.web is None or not self.places.kept["web"] or not ASKS.search(question):
            return []
        try:
            return await asyncio.to_thread(self.web.look, question)
        except Exception as exc:
            log.warning("Nothing from the web: %s", exc)
            return []

    async def find_gif(self, words: str) -> str:
        """The address of a GIF, or nothing. Only these words go to GIPHY."""
        if not self.settings.giphy_key or self.http_session is None:
            return ""
        asked = {"api_key": self.settings.giphy_key, "q": words[:50], "limit": "15", "rating": self.settings.giphy_rating}
        try:
            async with self.http_session.get(GIPHY, params=asked, timeout=aiohttp.ClientTimeout(total=10)) as reply:
                return gif_in(await reply.json(content_type=None), random.choice) if reply.status == 200 else ""
        except (asyncio.TimeoutError, aiohttp.ClientError, ValueError) as exc:
            log.warning("No GIF: %s", type(exc).__name__)  # the message itself could hold the key
            return ""

    async def ask_model(self, before: list[dict[str, str]], question: str, persona: str, think: int = THINKS) -> str:
        """One answer. An empty one is asked for once more: some models think until there is no room left for the answer."""
        wanted = request_for(self.settings, persona, before, question)
        for _try in range(2):
            status, body = await self.post_to_model({**wanted, **(thinks_for(self.settings, think) if self.limits else {})})
            if status == 400 and self.limits:  # another server than Sakura's, which knows no such limit
                self.limits = False
                status, body = await self.post_to_model(wanted)
            if status != 200:
                raise ModelError(f"status {status}: {body[:300]}")
            try:
                answer = answer_in(json.loads(body))
            except ValueError as exc:
                raise ModelError("what came is no JSON") from exc
            if answer:
                return answer
        raise ModelError("the answer was empty. If the model thinks aloud, raise LLM_MAX_TOKENS")

    async def post_to_model(self, wanted: dict[str, Any]) -> tuple[int, str]:
        """Status and body, after waiting for a server that is starting or loading."""
        assert self.http_session is not None
        headers = {"Authorization": f"Bearer {self.settings.api_key}"} if self.settings.api_key else {}
        until = time.monotonic() + MODEL_LOADS
        while True:
            try:
                async with self.http_session.post(f"{self.settings.base_url}/chat/completions", headers=headers, json=wanted) as reply:
                    status, body = reply.status, await reply.text()
            except asyncio.TimeoutError as exc:
                raise ModelError(f"nothing came within {self.settings.timeout_s:.0f} seconds") from exc
            except aiohttp.ClientConnectionError as exc:
                status, body = 503, f"{type(exc).__name__}: {exc}"
            except aiohttp.ClientError as exc:
                raise ModelError(f"{type(exc).__name__}: {exc}") from exc
            if status != 503 or time.monotonic() >= until:
                return status, body
            await asyncio.sleep(3)


SETS = {"repair": "iFixit guide", "wikipedia": "Wikipedia", "medicine": "Wikipedia on medicine", "travel": "Wikivoyage"}


def source_of(answer: str, passages: list[str]) -> str:
    """Where it is from, when the answer itself does not say so."""
    found = re.match(r"\[(\w+): ([^\n]+)\]", passages[0]) if passages else None
    if not found or found[1] not in SETS or re.search(r"\b(?:wikipedia|ifixit|wikivoyage)\b", answer, re.I) and found[1] != "repair":
        return ""
    return f"\n-# {SETS[found[1]]}: {found[2].partition(', ')[0]}"


def main() -> int:
    load_dotenv(HERE / ".env")
    try:
        settings = Settings.from_env(os.environ)
        bot = Bot(settings)
    except SettingsError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    bot.connect_sakura()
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
