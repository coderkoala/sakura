#!/usr/bin/env python3
"""A Discord bot on this computer: Sakura herself for her owner, and a reference desk for approved friends."""

import asyncio
import contextlib
import functools
import logging
import os
import re
import signal
import sys
import time
from collections import deque
from datetime import datetime
from pathlib import Path
from typing import Any

import aiohttp
import discord
from dotenv import load_dotenv

import bingo
import box
import canvas
import capsule
import cards
import crosses
import crowd
import daily
import feelings
import fibs
import firsts
import garden
import gnome
import guard
import hints
import holidays
import island
import january
import jar
import knocks
import lamp
import minds
import museum
import night
import parcel
import play
import poem
import post
import reminders
import room
import sakura_side
import story
import twenty
import year
from alarms import Alarms
from anywhere import WAITS_FOR_A_YES, Anywhere
from brain import AT_THE_COMPUTER, GAMES, NO_GUESSES, NOTHING_FOUND, NOT_YOU, THINKS_IN_GAMES, TO_OWNER, VOICE, Allowlist, Due, Few, Gestures, Locks, Memory, ModelError, Persona, Places, Settings, SettingsError, Turns, pieces
from orders import Orders
from guessing import Guessing
from slowly import Slowly
from talking import PRIVATE, Talking, Waiting
from widgets import BLUE, GREEN, GREY, NOBODY, button, buttons, is_old, whisper

HERE = Path(__file__).resolve().parent
CALLED = re.compile(rf"\b{play.HER}\b", re.I)
CALLS = re.compile(rf"^\s*(?:(?:hey|hi|hello|ok|okay|oi|psst),? )?{play.HER}\b[\s,:!.–-]*|(?<![\s,])[\s,]*\b{play.HER}\s*(?=[?.!]*\s*$)", re.I)


@functools.lru_cache(maxsize=64)
def without_call(text: str) -> str:
    """The text without her name. Every meaning asks for it, so it is worked out once for a message."""
    said = CALLS.sub("", text, count=1).strip() or text.strip()
    if said != text.strip():
        said = re.sub(r"[,\s]+and$", "", said, flags=re.I)  # "happy new year everyone and sakura"
    quick = play.spelled(said)  # "hapy new yr"
    known = (each for each in (quick, play.meant(quick)) if each != said)  # "watre teh tree"
    return next((each for each in known if any(what.fullmatch(each) for what in (TREE, NEW_YEAR, TIME_IS, year.MORNING, twenty.BEGINS, gnome.ASKED)) or RESOLUTION.search(each)), said)


def place_of(message: discord.Message) -> int:
    """The server, and for a private chat the chat itself: each has its own tree."""
    return message.guild.id if message.guild is not None else message.channel.id


UNTIL = re.compile(r"\W*(?:how (?:long|much time|many (?:days|hours|minutes|seconds))(?: is it| is left| are left| left| do we have| to go)?|when is|(?P<count>(?:please |can you )?(?:start (?:a|the) |do (?:a|the) )?count ?down(?: with (?:us|me))?))(?: (?:until|till?|to|before|for))?(?: it is| it's)? (?P<what>.+?)\W*", re.I)
TIME_IS = re.compile(r"\W*what(?! is (?:time|day|year|date)\W*$)(?:'?s| is)? (?:the )?(?:time|date|day|year)(?: is)?(?: it)?(?: right)?(?: now| today)?(?: even| again)?\W*", re.I)
IN_TOWN = re.compile(r"\W*(?:(?:what(?:'?s| is)? (?:the )?)?time(?: is)?(?: it)?(?: right)?(?: now)?|(?P<new>(?:when (?:is|does|do they have|will it be)|what time is) (?:it )?(?:the )?new year(?:'?s)?(?: eve)?(?: come| start| begin| arrive)?)) in (?P<town>[\w .'-]{2,30}?)(?: right now| now)?\W*", re.I)
RESOLUTION = re.compile(r"\bnew year['’]?s? resolutions?\b|^\W*(?:(?:so|and|well|ok|do you have|have you (?:made|got)|did you make|what (?:are|were|about)|tell (?:me|us)|give (?:me|us)|i need|we need|show (?:me|us)|got)\W+)*(?:any|your|my|our|some) resolutions(?: (?:for (?:me|us|you|(?:the |this |next )?(?:new )?year|\d{4})|this year|next year|yet|already|please))*\W*$|\bnew year['’]?s? resolution\b|\bwhat(?:'?s| is| was) your resolution(?: for (?:(?:the |this |next )?(?:new )?year|\d{4}))?\W*$", re.I)
NO_PINGS = re.compile(r"(?:please )?(?:stop|no more|(?:do not|don'?t)(?: ever)?|never)(?: (?:remind(?:ing)?|ping(?:ing)?) me|(?: with)?(?: the| your| these)? (?:reminders|pings))(?: again| any ?more| please| for me)*[.!]*", re.I)
MAY_PING = re.compile(r"(?:please )?(?:you (?:may|can)|i want you to) (?:remind|ping) me(?: again| now| please)*[.!]*", re.I)
FINISHED = re.compile(r"(?:i )?(?:did it|did that|done|finished|already did)[.!]*", re.I)
YES = re.compile(r"(?:yes|y|ok|okay|do it|go ahead)[.!]*", re.I)
NO = re.compile(r"(?:no|n|nope|stop|cancel|don'?t)[.!]*", re.I)
_ALL = r"(?:sakura|again|once more|too|my (?:dear|love|friends?|flower)|everybody|everyone|all|you|guys|friends|folks|to (?:you|all|us|everybody|everyone)(?: all)?|from [\w' ]{1,30}|\d{4})"
NEW_YEAR = re.compile(rf"\W*(?:(?:hey|hi|hello)\b\W*)?(?:(?:(?:a |i wish (?:you|everybody|everyone|you all) a )?(?:have a )?(?:very )?(?:happy|merry|good) )?(?:slide into )?(?:the )?(?:new year(?:['’]?s)?(?: eve| day)?|turn of the year)|(?:happy|welcome) \d{{4}}|hny)(?:\W+(?:and )?{_ALL})*(?:\W+(?:(?:a (?:bit|little) |i am |i'm )?(?:late|belated)(?: but still| i know| again)?|better late than never|once more|anyway))?\W*", re.I)
HAS_ENOUGH = ("```", "-# I remember", '"Sakura, ', "`/")  # an answer with one of these gets no tip below it: a program, a note, or the name of a game
TREE_STANDS = 3600  # seconds in which somebody who waters the tree gets a line, and not the whole picture again
TREE = re.compile(r"(?:please )?(?:(?P<water>water)|(?:show|look at|how is|how'?s)(?: me| us)?) (?:the|our|my|your) (?:cherry )?tree(?: doing)?(?: please)?[\s?.!]*", re.I)
log = logging.getLogger("bot")


class Bot(Alarms, Orders, Slowly, Guessing, Talking, discord.Client):
    def __init__(self, settings: Settings, folder: Path = HERE):
        intents = discord.Intents.none()
        intents.guilds = intents.guild_messages = intents.dm_messages = intents.message_content = True
        # Whatever the model writes, it cannot ring everybody.
        super().__init__(intents=intents, activity=discord.CustomActivity("Taken. 😌"), allowed_mentions=NOBODY)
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
        self.missed: dict[int, int] = Few()  # how often in a row somebody got no answer
        self.mute: dict[int, float] = Few()  # where she may not write, and when she said so
        self.unsaid: list[str] = []  # reminders of the calendar that are due and not said yet
        self.spoken: dict[int, tuple[str, float]] = Few()  # the reminder that "it" means in a channel, 0 for the direct messages, and since when
        self.stopped: set[int] = set()  # who has just stopped a reminder, and may stop all of them, also when she does not know them
        self.lost: list[str] = []  # reminders that Discord never took
        self.years = year.Turns(folder / "year.json")
        self.post = post.Post(folder / "post.json")
        self.january = january.January(folder / "january.json")
        self.gnome = gnome.Gnome(folder / "gnome.json")
        self.museum = museum.Museum(folder / "museum.json")
        self.crosses = crosses.Crosses(folder / "crosses.json")
        self.poems = poem.Poems(folder / "poems.json")
        self.holes: dict[int, Any] = {}  # channel -> the story that still waits for words
        self.told: dict[int, Any] = Few()  # channel -> the last story with holes, for the fire
        self.fires: dict[int, Any] = {}  # channel -> the fire where people sit down
        self.back: dict[int, float] = {}  # friends who came back after a week, and when
        self.tree_seen: dict[int, float] = Few()  # when the whole tree was last shown in a channel
        self.breakfast: dict[tuple[int, int], dict[int, tuple[str, str]]] = Few()  # server and year -> who sits at the table on the first morning, and what they eat
        self.lost_things: dict[tuple[int, str], dict[int, tuple[int, str, str]]] = Few()  # server and day -> which of the three went back, to whom, and how it was lost
        self.canvas = canvas.Canvas(folder / "canvas.json")
        self.nights = night.Nights(folder / "nights.json")
        self.parcels = parcel.Parcels(folder / "parcels.json")
        self.unpacks: dict[int, tuple[float, int]] = {}  # when the parcel was last spoken of in a channel, and the server
        self.jar, self.island = jar.Jar(folder / "jar.json"), island.Island(folder / "island.json")
        self.evenings, self.lamp = lamp.Evenings(folder / "evenings.json"), 0.0  # until when she waits for the line about the day
        self.minds = minds.Minds()  # in memory only
        self.fibs = fibs.Fibs(folder / "fibs.json")
        self.hints, self.firsts = hints.Hints(folder / "hints.json"), firsts.Firsts(folder / "firsts.json")
        self.bingo = bingo.Bingo(folder / "bingo.json")
        self.knocks = knocks.Knocks(folder / "knocks.json")
        self.anywhere, self.learning = Anywhere(self), cards.Learning(self)
        self.memory, self.lately, self.room = Memory(settings.history), feelings.Lately(), room.Room()
        self.asked = Turns(settings.per_hour)
        self.limits = True  # whether the model server takes an end to the thinking
        self.pings, self.ringing = reminders.Reminders(folder / "reminders.json"), None
        self.waits: dict[str, float] = {}  # and when she tries them again
        self.refused: dict[str, int] = {}  # reminders that Discord did not take, and how often
        self.due, self.clockwork, self.telling = Due(self.pings.near), None, None
        self.shared: dict[int, str] = Few()  # the bill that somebody split last, for "and if only 6 pay?"
        self.last: dict[int, str] = Few()  # what was said last in each channel, for "say it as a voice message"
        self.lines: dict[Any, Waiting] = {}  # what she says to somebody in a channel while an answer takes long
        self.turns = Locks()
        self.hearing = asyncio.Lock()  # one voice message of a friend at a time
        self.spoke: deque[int] = deque(maxlen=50)  # messages of friends that were spoken: the answer is spoken, too
        self.unanswered: list[discord.Message] = []  # questions that somebody waits for
        self.ears: set[asyncio.Task[None]] = set()
        self.leaves: asyncio.Task[None] | None = None
        self.rota, self.rush = crowd.Rota(), crowd.Rush()
        self.deleted: deque[int] = deque(maxlen=200)  # messages that somebody took back: nobody waits for an answer to them
        self.waiting: dict[int, asyncio.Future[bool]] = {}  # channels where something waits for the owner's yes
        self.http_session: aiohttp.ClientSession | None = None
        self.assistant: sakura_side.Assistant | None = None
        self.library: sakura_side.Library | None = None
        self.web: sakura_side.Web | None = None
        self.voice = {"name": "Sakura on Discord", "description": "", "instructions": ""}  # shared with the assistant, so a new persona counts at once
        self.find_voice()

    def find_voice(self) -> None:
        self.voice["instructions"] = f"{self.character()}\n{TO_OWNER.format(owner=self.settings.owner_name)} {VOICE} {GAMES} {NO_GUESSES}"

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
        if self.assistant is not None:
            self.warming = asyncio.create_task(asyncio.to_thread(sakura_side.warm))
        play.small_talk("warm up", "", "")  # for her notes
        play.small_talk("warm up", "", self.settings.owner_name)  # so that the first who says hello does not wait for the patterns
        self.clockwork, self.ringing = asyncio.create_task(self.keep_time()), asyncio.create_task(self.keep_ringing())
        self.telling = asyncio.create_task(self.tell_commands())
        with contextlib.suppress(NotImplementedError, RuntimeError, ValueError):  # only in the main thread of a Linux computer
            asyncio.get_running_loop().add_signal_handler(signal.SIGTERM, self.is_stopped)

    def is_stopped(self) -> None:
        """The service is stopped or started anew."""
        if self.leaves is None:
            self.leaves = asyncio.create_task(self.last_words())

    async def last_words(self) -> None:
        """What is not written down yet, a word to whoever waits, and then the end comes as it always did."""
        try:
            self.day.save()
            await self.says_goodbye()
        except Exception as exc:
            log.warning("No last words: %s: %s", type(exc).__name__, exc)
        finally:
            signal.signal(signal.SIGTERM, signal.SIG_DFL)
            os.kill(os.getpid(), signal.SIGTERM)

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
        self.day.save()
        await super().close()

    async def on_ready(self) -> None:
        many = len(self.allowlist.everybody())
        log.info("Logged in as %s. Besides you, %s an answer.%s", self.user, "nobody gets" if not many else "1 person gets" if many == 1 else f"{many} people get", "" if many else " Let somebody in with `!approve @friend`.")
        if self.focus is not None:  # she was restarted while guarding the door
            await self.show_guard()
        if self.pings.damaged:
            try:
                await self.to_owner(self.pings.about_the_damage())
                self.pings.damaged = ""
                self.pings.keep()  # only now: until the owner knows of it, each start finds the damage again
            except discord.HTTPException as exc:
                log.warning("No direct message to the owner: %s", exc)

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
        crowd.ASKING.set(message.author.id)
        try:
            if message.author.id != self.settings.owner and await self.is_for_me(message):
                self.comes_in(message.author.id)  # before the answer: "forget me" deletes that as well
            await self.hear(message)
            if self.rush.is_slowed(message.author.id) or self.lately.is_held(message.author.id, time.time()):
                return
            games = self.anywhere.together
            await games.there_you_are(message) or await games.ask_kindly(message) or await self.postcard(message) or await self.tells_of_the_night(message) or await games.pass_on(message) or await games.bring_the_word(message)  # one thing at a time
        except discord.Forbidden as exc:
            log.warning("I may not write there: %s", exc)
            await self.not_allowed(message)
        except discord.HTTPException as exc:
            log.warning("Discord refused something: %s", exc)
        except Exception:  # a fault of mine is no reason to say nothing
            log.exception("A message went wrong")
            with contextlib.suppress(discord.HTTPException):
                await self.reply(message, NOT_YOU)

    def turn_of(self, channel: int, who: int) -> asyncio.Lock:
        """The answers to one friend come in their order, and nobody waits for those of somebody else."""
        return self.turns[channel if who == self.settings.owner else (channel, who)]

    async def on_raw_message_delete(self, gone: Any) -> None:
        self.deleted.append(gone.message_id)

    async def on_raw_bulk_message_delete(self, gone: Any) -> None:
        self.deleted.extend(gone.message_ids)

    async def hear(self, message: discord.Message, again: bool = False) -> None:
        """What is meant for her, by somebody she knows. `again`: they have edited it while it waited."""
        if not self.lately.is_held(message.author.id, time.time()) and await self.anywhere.together.replied(message):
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
            if await self.remind(message) or not self.has_all_of_her(message) and await self.stays(message):  # the assistant has words of its own for it
                return
        elif not await self.is_for_me(message) or await self.stays(message):
            return
        elif not again and self.rush.too_fast(message.author.id, time.monotonic()) and not self.lately.is_held(message.author.id, time.time()):
            if self.rush.tell(message.author.id, "fast"):
                await self.reply(message, play.pick(crowd.SLOWER).format(who=guard.name(message.author.display_name)))
            return
        elif self.focus is not None:
            await self.reply(message, self.door())
            return
        if message.author.id != self.settings.owner and self.knocks.welcome(message.author.id):
            await self.reply(message, self.welcome(message.author))
            if len(said := self.without_me(message.content)) < 200 and play.GREETS.fullmatch(said):
                return
        for means in self.meanings():
            if await means(message):
                self.was_played(getattr(message.guild, "id", 0), hints.MEANS.get(means.__name__, ""))
                await self.note_a_first(message, talk=False)
                return
        await self.converse(message)
        await self.note_a_first(message, talk=True)

    def was_played(self, place: int, game: str) -> None:
        """So that she does not advertise what they are playing anyway. Only games and days, and only from servers."""
        if place and game:
            with contextlib.suppress(OSError):
                self.write_down(place, game)

    def write_down(self, place: int, game: str) -> None:
        if str(place) not in self.hints.kept:  # what was there before she began to count
            there = {"parcel": self.parcels.kept, "tree": self.trees.kept, "gnome": self.gnome.kept, "museum": self.museum.kept, "jar": self.jar.kept, "island": self.island.kept}
            self.hints.played(place, [each for each, kept in there.items() if str(place) in kept], datetime.now().date())
        self.hints.played(place, [game], datetime.now().date())

    def a_hint(self, message: discord.Message, question: str, answer: str) -> str:
        """A line about a game that fits what was just said. Not when somebody here is sad, or asked something serious."""
        place, key = getattr(message.guild, "id", 0), (message.channel.id, message.author.id)
        if not place or not question or not answer or hints.BUSY.search(question) or key[1] == self.settings.owner and self.focus is not None:
            return ""
        if len(answer) > 1500 or answer.count("\n") > 4 or any(each in answer for each in HAS_ENOUGH):
            return ""
        if self.lately.is_down(*key) or self.lately.talks(*key, time.time()) > 1 or self.is_no_time_for_games(message, question):
            return ""
        if self.a_first(message, talk=True):  # one line under an answer is enough
            return ""
        try:
            self.was_played(place, "seen")
            return self.hints.fitting(place, question, datetime.now().date())
        except OSError as exc:  # a full disk is no reason to keep the answer back
            log.warning("No hint: %s", exc)
            return ""

    def a_quiet_hint(self, message: discord.Message, question: str, answer: str) -> str:
        """The same for the owner in a direct message, where only the evening for two could fit. Once a week at most."""
        if not hints.EVENING.search(question) or hints.BUSY.search(question) or "?" in answer or self.focus is not None or self.lately.is_down(message.channel.id, message.author.id) or self.is_no_time_for_games(message, question):
            return ""
        now = datetime.now()
        if any(datetime.fromtimestamp(each["at"]).date() == now.date() for each in self.evenings.lines(message.author.id, now.timestamp())):  # they had it today
            return ""
        with contextlib.suppress(OSError):
            return self.hints.alone(bool(self.evenings.lines(message.author.id, now.timestamp())), now.date())
        return ""

    def is_no_time_for_games(self, message: discord.Message, said: str) -> bool:
        """Somebody here is sad, or this is serious, unkind or private."""
        now, here = time.time(), message.channel.id
        if self.lately.is_held(message.author.id, now) or any(channel == here and self.lately.is_sad(channel, who, now) for channel, who in self.lately.sad) or feelings.is_serious(said) or hints.SERIOUS.search(said) or play.HEAVY.search(said) or play.TOUCHY.search(said) or guard.is_mean(said):
            return True
        return message.author.id == self.settings.owner and bool(PRIVATE.search(said))

    async def about_the_hints(self, message: discord.Message) -> bool:
        """ "Sakura, no more tips", for the whole server, and "tips please"."""
        said = self.without_me(message.content)
        off = bool(hints.OFF.fullmatch(said))
        place = getattr(message.guild, "id", 0) or (hints.ALONE if message.author.id == self.settings.owner else 0)
        if not place or not off and not hints.ON.fullmatch(said):
            return False
        self.hints.switch(place, not off, datetime.now().date())
        await self.reply(message, ("Then I give no more tips here. 🌸" if place == hints.ALONE else "Then I give no more tips about games here. \"What games are there?\" still finds them. 🌸") if off else "Good. Once a day at most, and only when it fits. 🌸")
        return True

    def meanings(self) -> tuple[Any, ...]:
        """What a message can be besides talk. The first that knows it answers, the others never see it, and what nobody here knows is talk."""
        return (
            self.about_the_tree,  # "water the tree"
            self.about_the_gnome,  # "where is the gnome?"
            self.about_the_museum,  # "my excuse: the bus was a swan"
            self.about_our_picture,  # "for our picture: a fox at night"
            self.about_the_jar,  # "for the jar: we laughed all evening", "open the jar"
            self.about_the_island,  # "the island"
            self.about_our_lamp,  # "close the day with me", from the owner
            self.about_the_firsts,  # "the firsts of the year"
            self.about_the_people,  # "who are these people?", from the owner
            self.about_the_scores,  # "who is winning?"
            self.about_the_bingo,  # "year bingo", "my guess: Bertil gets a hat"
            self.about_the_holes,  # "a story with holes"
            self.about_the_fire,  # "read it to us"
            self.about_the_letter,  # "a letter from the future"
            self.about_the_crosses,  # "noughts and crosses"
            self.about_one_thought,  # "one thought", "mind meld"
            self.about_the_fibs,  # "the hat of fibs"
            self.about_the_poem,  # "a poem for two", "read our poem"
            self.about_the_night,  # "keep watch tonight", "how was the night?"
            self.about_the_parcel,  # "the parcel", "unwrap the parcel", "shake the parcel"
            self.about_the_lost,  # "lost and found", "it is so quiet here"
            self.about_today,  # "what are we celebrating today?"
            self.about_the_slips,  # "my slip", on New Year's Day
            self.about_the_breakfast,  # "good morning", on New Year's Day
            self.about_the_year,  # "happy new year"
            self.about_the_paper,  # "the newspaper", "forget me"
            self.about_the_year_ahead,  # "the word of the year", "a small promise"
            self.about_the_door,  # "focus for 25 minutes", "open the door"
            self.about_my_pings,  # "stop reminding me", from a friend
            self.about_the_clock,  # "how long until midnight?"
            self.about_the_hints,  # "no more tips"
            self.about_twenty_questions,  # "twenty questions", and every question while a game runs
            self.for_you_alone,  # the owner asks for something private in a server
        )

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
                words, view = f"🚪 {knocks.plain(who.display_name)} (<@{who.id}>, account {knocks.plain(who.name)}, ID `{who.id}`) called me {where}. They are not on my list, so I said nothing. Shall I answer them?", buttons(("Let them in", "", f"knock:{who.id}:yes", GREEN), ("Not now", "", f"knock:{who.id}:no", GREY))
            await self.to_owner(words, **({"view": view} if view else {}), allowed_mentions=NOBODY, silent=self.focus is not None)
        except (discord.HTTPException, OSError) as exc:
            log.warning("I could not tell you that somebody called me: %s. `!allowed` shows who.", exc)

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
            return await whisper(interaction, f"Nothing has changed: it could not be written down ({exc.strerror}).")
        await interaction.response.edit_message(content=f"{interaction.message.content}\n{said}"[:2000], view=None, allowed_mentions=NOBODY)

    def welcome(self, who: Any) -> str:
        return play.WELCOME.format(who=guard.name(who.display_name), owner=self.settings.owner_name)

    def without_me(self, text: str) -> str:
        for mention in (f"<@{self.user.id}>", f"<@!{self.user.id}>"):
            text = text.replace(mention, "")
        return without_call(text)

    # a yes or a no

    async def decided(self, message: discord.Message) -> bool:
        """Whether the owner's message was the answer to a question that waits in this channel. In a server it must be said to her: a yes to a friend is none."""
        waits, said = self.waiting.get(message.channel.id), self.without_me(message.content)
        if waits is None or waits.done() or not (YES.fullmatch(said) or NO.fullmatch(said)) or not await self.is_for_me(message) or waits.done():
            return False
        waits.set_result(bool(YES.fullmatch(said)))
        return True

    async def ask_owner(self, message: discord.Message, card: str) -> bool | None:
        """None: neither a yes nor a no came, and whoever asked says so."""
        channel, fenced = message.channel, card.replace("```", "'''")
        how = "Shall I? Write `yes` or `no`." if message.guild is None else "Shall I? Reply to this with `yes` or `no`."
        waits = self.waiting[channel.id] = asyncio.get_running_loop().create_future()
        try:
            for piece in pieces(f"```\n{fenced}\n```\n{how}"):
                await channel.send(piece)
            return await asyncio.wait_for(waits, WAITS_FOR_A_YES)
        except asyncio.TimeoutError:
            return None
        finally:
            self.waiting.pop(channel.id, None)

    async def tell_owner(self, message: discord.Message, card: str) -> None:
        await message.channel.send(AT_THE_COMPUTER + card.partition("\n")[0][:300])

    async def gesture(self, message: discord.Message) -> bool:
        """ "Flying kiss @Mina". Only the owner sends them, and only the people named are rung."""
        said = self.without_me(message.content)
        if (found := self.gestures.meant(said)) is None:
            named = re.fullmatch(r"(.+?) (?:to|at|for) (?!me\b|him\b|her\b|them\b)([\w.\u0300-\u036f\u0900-\u0963\u200d-]{2,32})(?: please)?[\s.!]*", said)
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

    async def only_in_a_server(self, message: discord.Message, why: str) -> bool:
        """Whether this is a private chat, where a game for several people is not possible. Then she says so."""
        if message.guild is None:
            await self.reply(message, why)
        return message.guild is None

    # what goes on around her

    def saw(self, where: tuple[Any, Any], what: str, people: list, more: str = "") -> None:
        """For her diary and for titles: only what happened in servers. Direct messages stay out of it. `where`: server and channel."""
        if where[0] is not None:
            for each in (one for one in people if one.id != self.user.id):
                what, more = (text.replace(each.display_name, guard.name(each.display_name)) for text in (what, more))
            self.day.add(time.time(), where[1], what, {each.id: guard.name(each.display_name) for each in people if each.id != self.user.id}, more)

    def saw_talk(self, where: tuple[Any, Any], who: Any, question: str, answer: str) -> None:
        """What somebody said to her, and truthfully what came of it."""
        if play.HEAVY.search(question) or self.lately.is_held(who.id, time.time()):
            return  # nobody finds this in a diary or in a title
        name, asked = who.display_name, " ".join(question.split())
        asked = f"“{asked[:120]}{'…' if len(asked) > 120 else ''}”"
        if who.id == self.settings.owner:
            what = f"{name} talked to me: {asked}"
        elif play.small_talk(question, name, ""):
            what = f"{name} was polite to me."
        elif answer.startswith((*(each.format(owner=self.settings.owner_name) for each in NOTHING_FOUND), play.MISSED, *play.NOT_IN_BOOKS)):
            what = f"{name} asked me {asked} There was nothing about it in my books."
        elif play.CHORES.search(question):
            what = f"{name} wanted me to do their homework. I did not."
        elif play.ODD.search(question) or play.personal(question, self.settings.owner_name):
            what = f"{name} asked me {asked} I gave my opinion."
        elif self.is_talk(question) or self.lately.talked_last(where[1], who.id):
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
            said += "\n📦 **Something stands under the tree.** A small box, with four signs on its lock. Each of you gets to see two of them. Press **The box**."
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

    def can(self, place: int) -> discord.ui.View:
        """The watering can: a button that `on_interaction` knows, so it works after a restart."""
        return buttons(("Water it", "💧", "tree:water", BLUE), *([("Draw it", "🎨", "tree:draw", GREY)] if self.trees.blooms(place) else []), *([("The box", "📦", "box:look", GREY)] if self.boxes.there(place) else []),
                       *([("The gnome", "🧙", "gnome:show", GREY)] if self.gnome.there(place) else []), *([("The turn of the year", "🎆", "year:show", GREY)] if year.phase(datetime.now().date()) else []))

    async def about_the_slips(self, message: discord.Message) -> bool:
        """ "Sakura, my slip". On other days only "my new year slip" means the tree."""
        asked = year.SLIP.fullmatch(self.without_me(message.content))
        if not asked or not asked["new"] and not year.can_draw(datetime.now()):
            return False
        await self.reply(message, self.anywhere.together.slip(place_of(message), message.guild is not None, message.author), allowed_mentions=NOBODY)
        return True

    async def about_the_year(self, message: discord.Message) -> bool:
        """ "Sakura, happy new year", on the last day and on the first. On other days it is small talk."""
        if not NEW_YEAR.fullmatch(self.without_me(message.content)):
            return False
        place, now, mine = place_of(message), datetime.now(), message.author.id == self.settings.owner
        when, coming = year.phase(now.date()), year.new_one(now)
        if not when:
            late = now.month == 1
            await message.channel.send(play.pick(year.LATE).format(who=guard.name(message.author.display_name), day=year.nth(now.day)) if late else "Happy new year to you too! 🎆 Say it again on 31 December, and I light a fire.")
            return True
        named = re.search(r"\d{4}", message.content)
        wrong = named is not None and int(named[0]) != coming
        if wrong:
            lines = (year.WRONG,)
        elif when == "last":
            lines = year.AHEAD if year.can_wish(now) else year.NOT_YET
        elif mine:
            lines = year.AGAIN if self.day.greeted(message.author.id, now) else year.MINE
        else:
            lines = year.HAPPY
        if mine and when == "first":
            self.day.turn(message.author.id, "greeted", now.timestamp())
        line = play.pick(lines).format(said=named and named[0], who=guard.name(message.author.display_name), year=coming, at=int(datetime(coming, 1, 1).timestamp()))
        words, view = self.anywhere.together.turn(place, now)
        shown, at = self.day.turned.get(str(place), ("", 0.0))
        first_days_over, just_now = now.month == 1 and now.day > 1, now.timestamp() - at < year.GREETED
        if at > now.timestamp():  # the clock was put back over midnight: the new page has been here, and the old one does not come again
            words = ""
        elif shown == when and (first_days_over or just_now):  # eight friends greet her, and one page is enough. After the first day the button still has it
            words = ""
        else:
            self.day.turn(place, when, now.timestamp())
        if when == "last" and not wrong and words:  # the page says it already
            line = ""
        if not words and just_now:  # its buttons hang a few lines further up
            view = None
        await message.channel.send("\n".join(filter(None, (line, words)))[:2000], **({"view": view} if view else {}))
        return True

    async def about_the_paper(self, message: discord.Message) -> bool:
        """ "Sakura, the newspaper", and whoever does not want to stand in it."""
        said, who = self.without_me(message.content), message.author.id
        leaves = post.LEAVE.fullmatch(said) and (who != self.settings.owner or re.search(r"paper|post", said, re.I))
        if leaves or post.BACK.fullmatch(said):
            (self.post.leave if leaves else self.post.back)(who)
            if leaves:
                self.leave_games(who, pings := not re.search(r"paper|post", said, re.I))
            await self.reply(message, "Done. I have forgotten what you like, when you were here, and what you gave to my games: wishes, promises, excuses, good moments, letters, names, " + ("reminders for you, " if pings else "") + "and my notes of the last day. What stays: your scores, your title, the lines in our stories and poems without your name, and that we have met. The newspaper leaves you out until you say \"Sakura, put me back in the newspaper\". 🌸" if leaves else "Welcome back to the front page. 📰")
            return True
        if not post.ASKED.fullmatch(said):
            return False
        if message.guild is None and not re.search(r"petal|\b(?:y?our|the)\W+news ?paper\W*$", said, re.I):
            return False  # "what is in today's newspaper?" asks for the real one
        if await self.only_in_a_server(message, "The newspaper belongs to a server. Ask me there. What we say here is never in it. 📰"):
            return True
        async with message.channel.typing():
            words, view = await self.anywhere.together.paper(message.guild.id, message.channel.id, who)
        await message.channel.send(words, view=view, allowed_mentions=NOBODY)
        return True

    async def about_the_clock(self, message: discord.Message) -> bool:
        """ "How long until midnight?" and "what time is it?": Discord shows each of them their own clock. The owner's assistant knows more, so it keeps its own questions."""
        said, mine, now = play.nearly(self.without_me(message.content), ("midnight", "tomorrow", "tonight", "christmas")), message.author.id == self.settings.owner, datetime.now()
        if mine and (message.guild is None or self.places.has("assistant", message.channel.id)) and not ((counts := UNTIL.fullmatch(said)) and counts["count"]):  # only I can call out here
            return False
        if promises := RESOLUTION.search(said):
            hers = re.search(r"\byours?\b|\bdo you\b|\bhave you\b", said, re.I)
            words = play.pick(year.HERS if hers else year.FOR_THEM).format(owner=self.settings.owner_name, who=guard.name(message.author.display_name), year=year.new_one(now))
        elif TIME_IS.fullmatch(said):
            words = f"On your clock it is <t:{int(now.timestamp())}:F>. On mine it is always time for {self.settings.owner_name}."
        elif now.month == 12 and now.day == 31 and now.hour == 23 and year.ALMOST.fullmatch(said):  # "two minutes!!"
            words = f"⏳ <t:{int(datetime(now.year + 1, 1, 1).timestamp())}:R>! {play.pick(year.SOON)}"
        elif (there := IN_TOWN.fullmatch(said)) and (zone := year.zone_of(there["town"])):
            words = year.elsewhere(there["town"].strip().title(), zone, now, bool(there["new"]))
        elif (asked := UNTIL.fullmatch(said)) and re.fullmatch(rf"(?:the )?(?:new )?(?:year )?{now.year}", asked["what"].strip(" .!?"), re.I):
            words = f"{now.year} is here already. It came <t:{int(datetime(now.year, 1, 1).timestamp())}:R>, and it wiped its shoes. 🌸"
        elif (asked := UNTIL.fullmatch(said)) and (at := reminders.moment(year.counted(asked["what"], now), now)):
            stamp = int(at.timestamp())
            words = f"⏳ <t:{stamp}:R>. On your clock that is <t:{stamp}:F>."
            if (at.month, at.day, at.hour, at.minute) == (1, 1, 0, 0):
                words += self.about_the_turn(now)
            if mine and asked["count"] and self.count_down(at, "the new year" if at.month == at.day == 1 else asked["what"][:200], message.channel.id):
                words += "\nI call it out here when it is time. `/reminders` takes that away."
        else:
            return False
        view = self.anywhere.together.small_promise()[1] if promises and message.guild is not None else None
        await self.reply(message, words, **({"view": view} if view else {}))
        return True

    @staticmethod
    def about_the_turn(now: datetime) -> str:
        """What stands below a countdown to New Year: a wave on the last day, and in January a word for the year that has just begun."""
        if year.phase(now.date()) == "last":
            return year.wave(now)
        if now.month != 1:
            return ""
        elsewhere = f" Is {now.year} still on its way to you? Ask \"when is it new year in New York?\", with your town." if year.can_burn(now) else ""
        return f"\nThis one is hardly unpacked. Let us use it first. 🌸{elsewhere}"

    async def about_the_year_ahead(self, message: discord.Message) -> bool:
        """ "Sakura, the word of the year", "the word of the year: tea", "a small promise", "my wish: …" and "forget my promise"."""
        said, together, now = self.without_me(message.content), self.anywhere.together, datetime.now()
        said, _colon, more = (said, "", "") if january.WISH.fullmatch(said) else said.partition(":")
        if (gone := january.FORGET.fullmatch(said)) and gone["wish"]:
            await self.reply(message, "I have taken it down, and the branch is swinging. 🎐" if self.years.unwish(message.author.id) else "There is no wish of yours in the tree. 🎐")
        elif january.WISH.fullmatch(said):
            if not year.can_wish(now):
                return False
            await self.reply(message, "Wishes hang in the tree by your own hand. Press here and write it down, then I show it again in a year. 🎐", view=button("Hang a wish", "🎐", "year:wish"))
        elif gone:
            self.january.leave(message.author.id)
            await self.reply(message, "Gone: your promise, your word and your vote. It was yours to take back. 🌸")
        elif not (word := january.WORD_OF.fullmatch(said)) and not january.PROMISE.fullmatch(said):
            return False
        elif message.guild is None:
            await self.reply(message, "Ask me that in a server. It is more fun together. 🌸")
        else:
            why = together.give_word(message.guild.id, message.author, more) if word and more.strip() else ""
            words, view = (why, None) if why else await together.word_page(message.guild.id) if word else together.small_promise()
            await self.reply(message, words, allowed_mentions=NOBODY, **({"view": view} if view else {}))
        return True

    async def about_the_tree(self, message: discord.Message) -> bool:
        """ "Sakura, water the tree"."""
        asked = TREE.fullmatch(said := self.without_me(message.content)) or TREE.fullmatch(self.without_me(re.split(r"(?<=[.!,;])\s+", said)[-1]))  # "I feel better now. Water the tree"
        if asked is None:
            return False
        place, now = place_of(message), time.time()
        before = self.trees.looks(place)
        done, said = self.water(place, message.author, (message.guild, message.channel.id)) if asked["water"] else (False, "")
        if (done or asked["water"] and self.trees.blooms(place)) and (petal := self.petal(message.author.id)):
            said += f"\n{petal}"
        seen = self.tree_seen.get(message.channel.id, 0.0)
        if asked["water"] and now - seen < TREE_STANDS and self.trees.looks(place) == before:  # it still stands a few lines above
            await message.channel.send(f"{said}\n-# 💧 {self.trees.at(place)['water']} of {garden.FULL}"[:2000], view=self.can(place))
            return True
        self.tree_seen[message.channel.id] = now
        await message.channel.send(f"{self.picture(place)}\n{said}"[:2000], view=self.can(place))
        return True

    def leave_games(self, who: int, pings: bool = True) -> None:
        """What somebody put into the games goes, in every server, and what she would remind them of."""
        self.back.pop(who, None)
        for table in self.breakfast.values():
            table.pop(who, None)
        for box_ in self.lost_things.values():
            for number in [each for each, one in box_.items() if one[0] == who]:
                del box_[number]
        if pings and who != self.settings.owner:
            self.pings.leave(who)
        for game in self.anywhere.twenty.values():
            game.asked = [(0 if each == who else each, *more) for each, *more in game.asked]
        for each in (*self.holes.values(), *self.told.values(), *self.fires.values(), self.january, self.gnome, self.museum, self.crosses, self.fibs, self.minds, self.poems, self.jar, self.evenings, self.canvas, self.parcels, self.nights, self.island, self.firsts, self.years, self.capsules, self.questions, self.stories, self.friends, self.bingo, self.trees, self.boxes, self.day, self.lately, self.room):
            each.leave(who)

    async def about_the_museum(self, message: discord.Message) -> bool:
        """ "Sakura, my excuse: the bus was a swan", and "Sakura, the excuse museum"."""
        said, who, now = self.without_me(message.content), message.author, time.time()
        new = museum.HANG.fullmatch(said)
        if not new and not museum.VISIT.fullmatch(said):
            return False
        if await self.only_in_a_server(message, "The Museum of Excuses belongs to a server, where others can visit it. Say it to me there. 🖼️"):
            return True
        self.museum.tidy(now)
        if not new:
            shown = [self.plate(each) for each in self.museum.tour(message.guild.id, now)]
            many = len(self.museum.pieces(message.guild.id, now))
            await self.reply(message, "\n\n".join([f"🖼️ **The Museum of Excuses**, {many} {'piece' if many == 1 else 'pieces'}. Please walk slowly, as if you had time.", *shown])[:2000] if shown else museum.EMPTY)
            return True
        text = new["text"]
        if play.HEAVY.search(text):
            await self.reply(message, play.held(text))
        elif feelings.is_sad(text) or feelings.is_real(text):
            await self.reply(message, museum.REASON.format(who=guard.name(who.display_name)))
        elif play.TOUCHY.search(text) or guard.is_mean(text):
            await self.reply(message, museum.DODGE)
        elif self.museum.is_full_of(message.guild.id, who.id, now):
            await self.reply(message, museum.FULL)
        else:
            async with message.channel.typing():
                plate = await self.curated(text[:museum.LONGEST])
            if self.museum.is_full_of(message.guild.id, who.id, now):  # several at once
                await self.reply(message, museum.FULL)
                return True
            piece = self.museum.hang(message.guild.id, who.id, who.display_name, text, plate, now)
            self.saw((message.guild, message.channel.id), f"{who.display_name} hung an excuse in the museum.", [who])
            await self.reply(message, f"🔨 It hangs.\n\n{self.plate(piece)}")
        return True

    async def curated(self, text: str) -> str:
        """The words on the plate. Without the model there are some in the drawer."""
        try:
            said = play.banter_in(await self.ask_model([], text, museum.CURATOR, THINKS_IN_GAMES), self.settings.owner_name)
        except ModelError:
            said = ""
        return said or play.pick(museum.PLATES)

    @staticmethod
    def plate(piece: dict[str, Any]) -> str:
        clean = discord.utils.escape_markdown
        return f"> {clean(piece['text'])}\n**{clean(piece['name'])}**, {piece['made']}. *{clean(piece['plate'])}*"

    async def about_today(self, message: discord.Message) -> bool:
        """ "Sakura, what are we celebrating today?"."""
        if not holidays.ASKED.fullmatch(self.without_me(message.content)):
            return False
        await self.reply(message, holidays.today(datetime.now().date()))
        return True

    async def about_the_crosses(self, message: discord.Message) -> bool:
        """ "Sakura, noughts and crosses"."""
        if not crosses.ASKED.fullmatch(self.without_me(message.content)):
            return False
        if await self.only_in_a_server(message, "That takes two of you. Say it in a server, and whoever presses first begins. 🌸"):
            return True
        words, view = self.anywhere.together.crosses_page(self.crosses.begin(message.channel.id, time.time()))
        await message.channel.send(words, view=view, allowed_mentions=NOBODY)
        return True

    async def about_one_thought(self, message: discord.Message) -> bool:
        """ "Sakura, one thought": the game that goes on here, or a new one."""
        if not minds.ASKED.fullmatch(self.without_me(message.content)):
            return False
        if await self.only_in_a_server(message, minds.IN_A_SERVER):
            return True
        old = self.minds.rounds.get(message.channel.id)
        words, view = self.anywhere.together.mind_page(old if old is not None and not old.over else self.minds.begin(message.channel.id))
        await message.channel.send(words, view=view, allowed_mentions=NOBODY)
        return True

    async def about_the_fibs(self, message: discord.Message) -> bool:
        """ "Sakura, the hat of fibs": the hat that stands here, or a new one."""
        if not fibs.ASKED.fullmatch(self.without_me(message.content)):
            return False
        if await self.only_in_a_server(message, "For that I need two of you who fib, and I am an honest flower. Mostly. Say it in a server. 🎩"):
            return True
        old = self.fibs.rounds.get(message.channel.id)
        one = old if old is not None and not old.over else self.fibs.begin(message.guild.id, message.channel.id, old and old.points)
        words, view = self.anywhere.together.fibs_page(one)
        await message.channel.send(words, view=view, allowed_mentions=NOBODY)
        return True

    async def about_twenty_questions(self, message: discord.Message) -> bool:
        return await twenty.written(self.anywhere, message, self.without_me(message.content))

    async def about_the_gnome(self, message: discord.Message) -> bool:
        """ "Sakura, where is the gnome?"."""
        if not gnome.ASKED.fullmatch(self.without_me(message.content)):
            return False
        if await self.only_in_a_server(message, "The gnome lives in a server, where somebody can look for him. Ask me there. 🧙"):
            return True
        self.gnome.news(message.guild.id, message.author.id)  # they see it now
        words, view = self.anywhere.together.gnome_page(message.guild.id)
        await message.channel.send(words, view=view, allowed_mentions=NOBODY)
        return True

    async def on_interaction(self, interaction: discord.Interaction) -> None:
        if getattr(interaction, "guild_id", None) and self.allowlist.allows(interaction.user.id):
            pressed = str((interaction.data or {}).get("name") or (interaction.data or {}).get("custom_id") or "")
            self.was_played(interaction.guild_id, hints.PRESSED.get(pressed.partition(":")[0], "") if not pressed.startswith(("tree:draw", "bingo:yes", "bingo:no")) and pressed not in ("canvas:paint", "post:desk") else "")
        if interaction.type is discord.InteractionType.modal_submit and is_old(str((interaction.data or {}).get("custom_id") or "")):
            if not await self.anywhere.is_known(interaction):
                return
            fields = [str(each.get("value") or "") for row in (interaction.data or {}).get("components") or () for each in (row.get("components") or [row.get("component") or row])]
            return await whisper(interaction, f"I was restarted while you were writing, sorry. Press the button once more. Your words: {' '.join(fields)[:1500]}")
        if interaction.type is not discord.InteractionType.component:
            return
        pressed, games = str((interaction.data or {}).get("custom_id") or ""), self.anywhere.together
        if stale := re.fullmatch(r"(duel|quiz|holes|fire):([0-9a-f]{8}):\w+", pressed):
            if stale[2] not in self.anywhere.live and await self.anywhere.is_known(interaction):
                await self.anywhere.gone(interaction, "duel" if stale[1] == "duel" else "game")
            return
        if (stop := re.fullmatch(r"remind:([0-9a-f]{8}):stop", pressed)) or pressed == "remind:never":  # whoever is pinged may say no, also when she does not know them
            return await (self.no_more(interaction, stop[1]) if stop else self.none_at_all(interaction))
        if ":" not in pressed or not await self.anywhere.is_known(interaction):  # the other buttons belong to a view, which looks after itself
            return
        if then := {"tree:water": self.anywhere.water, "tree:draw": games.tree_picture, "box:look": games.box, "box:try": games.try_lock, "story:add": games.write, "daily:answer": games.reply, "year:promise": games.promise, "post:line": games.hand_in, "post:desk": games.desk,
                    "gnome:show": games.show_gnome, "gnome:hide": games.hide_gnome, "gnome:spot": games.gnome_goes, "island:go": games.which_way, "island:way": games.arrives, "island:book": games.island_book, "canvas:wish": games.make_a_wish, "canvas:paint": games.paint_our_picture}.get(pressed):
            await then(interaction)
        elif pressed in ("year:word", "word:give", "word:vote"):
            await games.word(interaction, pressed)
        elif pressed in ("year:show", "year:burn", "year:wish"):
            await games.new_year(interaction, pressed)
        elif one := re.fullmatch(r"(capsule|cover|strike):([0-9a-f]{8})", pressed):
            await {"capsule": games.letter, "cover": games.cover, "strike": games.strike}[one[1]](interaction, one[2])
        elif agreed := re.fullmatch(r"promise:(yes|no):([0-9a-f]{8})", pressed):
            await games.agreed(interaction, agreed[1], agreed[2])
        elif told := re.fullmatch(r"promise:(well|little|hush|what):(\d{15,20})", pressed):
            await games.told(interaction, told[1], int(told[2]))
        elif look := re.fullmatch(r"gnome:(\d{1,6}):([0-8])", pressed):
            await games.look_for_gnome(interaction, look[1], int(look[2]))
        elif sign := re.fullmatch(r"cross:([0-9a-f]{8}):([0-8])", pressed):
            await games.put_sign(interaction, sign[1], int(sign[2]))
        elif play_bingo := re.fullmatch(r"bingo:(?:(add|card|old|tick|pick)|(yes|no|undo):([0-9a-f]{8}))", pressed):
            await games.bingo_button(interaction, play_bingo[1] or play_bingo[2], play_bingo[3] or "")
        elif hat := re.fullmatch(r"fib:([0-9a-f]{8}):(put|read|guess|tell|next)", pressed):
            await games.fibs_button(interaction, hat[1], hat[2])
        elif mind := re.fullmatch(r"mind:([0-9a-f]{8}):(word|show|next)", pressed):
            await games.mind_button(interaction, mind[1], mind[2])
        elif thing := re.fullmatch(r"lost:(\d{4}-\d\d-\d\d):([0-2])", pressed):
            await games.lost_button(interaction, thing[1], int(thing[2]))
        elif paper := re.fullmatch(r"parcel:(\d{1,6}):(open|guess)", pressed):
            await games.parcel_button(interaction, int(paper[1]), paper[2])
        elif verse := re.fullmatch(r"poem:([0-9a-f]{8}):(line|bell|end)", pressed):
            await games.poem_button(interaction, verse[1], verse[2])
        elif knock := re.fullmatch(r"knock:(\d{15,20}):(yes|no)", pressed):
            await self.answer_knock(interaction, int(knock[1]), knock[2] == "yes")
        elif rang := re.fullmatch(r"remind:([0-9a-f]{8}):(done|\d+)", pressed):
            await self.answer_ring(interaction, rang[1], rang[2])

    async def answer_ring(self, interaction: discord.Interaction, which: str, what: str) -> None:
        """The buttons under a reminder: "done", or how many minutes later."""
        old = self.pings.rang.get(which)
        if interaction.user.id != self.settings.owner and interaction.user.id not in (old or {}).get("people", ()):
            return await whisper(interaction, "That one is not yours. 😌")
        if interaction.user.id != self.settings.owner and old and len(old["people"]) > 1:  # the others need their buttons still
            return await whisper(interaction, "✅" if what == "done" else self.put_off(which, int(what), interaction.user.id))
        said = self.finished(self.pings.seen(which)) if what == "done" else self.put_off(which, int(what))
        await interaction.response.edit_message(content=f"{interaction.message.content}\n{said}"[:2000], view=None)

    async def no_more(self, interaction: discord.Interaction, which: str) -> None:
        """One press of somebody who is reminded of what they did not ask for: never again this one, and the owner hears of it."""
        who, old = interaction.user.id, self.pings.rang.get(which) or self.pings.set.get(which)
        if who == self.settings.owner or old is None or who not in old["people"]:
            return await whisper(interaction, "That one is not yours. 😌" if old and who != self.settings.owner else "You set it, so you take it away: `/reminders`." if old else "It is gone already. 🌸")
        goes_on = bool(old["every"]) or any(which in (each["id"], each.get("root")) for each in self.pings.set.values())
        alone = old["people"] == [who]
        self.stopped.add(who)
        self.pings.leave(who, which)
        said = f"🔕 All right, no more of this one.{f' I tell {self.settings.owner_name}, so that nobody waits for you.' if goes_on else ''} No hard feelings, I promise. 🌸"
        more = {"ephemeral": True, "allowed_mentions": NOBODY, "view": buttons(("No reminders from anybody", "", "remind:never", GREY))}
        if alone:  # nobody else needs the buttons
            await interaction.response.edit_message(content=f"{interaction.message.content}\n🔕"[:2000], view=None)
            await interaction.followup.send(said, **more)
        else:
            await interaction.response.send_message(said, **more)
        if goes_on:
            await self.tell_quietly(f"🔕 <@{who}> wants no more pings about this, so I stop: {old['words'][:300]}")

    async def none_at_all(self, interaction: discord.Interaction) -> None:
        who = interaction.user.id
        if who == self.settings.owner or not self.allowlist.allows(who) and who not in self.stopped:
            return await whisper(interaction, "That one is not yours. 😌")
        await whisper(interaction, self.leave_me(who))

    def leave_me(self, who: int) -> str:
        """Somebody wants no pings that others set, now and later."""
        self.pings.leave(who)
        self.pings.want(who, False)
        return "🔕 Done: I ping you about nothing that others set, now or later. If you ever miss it: \"Sakura, you may remind me\". 🌸"

    async def tell_quietly(self, words: str) -> None:
        with contextlib.suppress(discord.HTTPException):
            await self.to_owner(words, silent=True, allowed_mentions=NOBODY)

    async def about_my_pings(self, message: discord.Message) -> bool:
        """ "Sakura, stop reminding me" and "you may remind me", from whoever is not the owner."""
        said, who = self.without_me(message.content), message.author.id
        if who == self.settings.owner or not (match := NO_PINGS.fullmatch(said) or MAY_PING.fullmatch(said)):
            return False
        if match.re is MAY_PING:
            self.pings.want(who, True)
        await self.reply(message, self.leave_me(who) if match.re is NO_PINGS else f"🔔 Gladly. When {self.settings.owner_name} asks me to remind you of something, I ping you. One press stops it.")
        return True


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
