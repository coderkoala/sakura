"""How an answer comes about: from the assistant for the owner, from the libraries for friends, and the model behind both. A part of the bot."""

import asyncio
import contextlib
import io
import json
import logging
import random
import re
import tempfile
import time
from collections.abc import AsyncIterator, Callable
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import aiohttp
import discord

import canvas
import crowd
import distress
import drawing
import feelings
import garden
import guard
import island
import nudges
import parcel
import play
import post
import reminders
import room
import sakura_side
import voice
import year
from brain import GAMES, IN_COMPANY, IN_THEIRS, JEALOUS_GIFS, LENT, ModelError, NAMED, NAME_IT, NOTHING_FOUND, NOTHING_PRIVATE, NO_GUESSES, NO_MODEL, RECORD, REPAIR, THINKS, THINKS_FOR_FRIENDS, THINKS_IN_BANTER, TOO_MANY, TO_OTHERS, TO_OWNER, TRANSLATE, VOICE, WITH_GIFS, answer_in, days, gif_in, papers, pieces, request_for, take_gif, thinks_for, wanted_gif, without_tables
from widgets import NOBODY

log = logging.getLogger("bot")
GIPHY = "https://api.giphy.com/v1/gifs/search"
MODEL_LOADS = 90.0  # seconds; after a long pause or a restart the model server says that it is loading
GOODBYE = 4.0  # seconds that a stop may wait for the last words
STAYS_WAIT = 20.0  # seconds that somebody in distress may wait for the model, before words of her own come
SAYS_WAIT = 8.0  # seconds until she says that it takes longer
MOMENT = ("One moment, I am still writing. It gets better towards the end. ✍️", "One moment, I am thinking with all my petals. 🌸", "One moment, I am arguing with a comma, and it is winning. ✍️", "One moment. Good things take a while, and I am making one. ⏳", "One moment, I have ink up to the elbows. ✍️")
MOMENT_PLAIN = ("One moment, I am here.", "One moment. I am taking my time for this.")
LONGEST_SEARCH = 300  # letters that the library gets of a question
MOST_SOUND = 20_000_000  # bytes of a voice message
IF_ONLY = re.compile(r"\W*(?:(?:and|or|but|so) )?(?:what )?(?:if|with|when)(?: we are| there are| it is|'s)?(?: only| just)? (?P<people>\d{1,2})(?: of us| people| friends| persons)*(?: pay| share| split(?: it)?| come| are here)?\W*", re.I)
ASKS = re.compile(r"\?\s*$|^(?:what|who|whose|when|where|why|how|which|is|are|was|were|do|does|did|can|could|tell me about|explain|define|look up|search)\b", re.I)
SMALL_TALK = re.compile(r"\b(?:you|your|yours|yourself|i|me|my|mine|we|us|our)\b", re.I)  # nothing that a search engine should hear
LEADS_IN = re.compile(r"^(?:please )?(?:(?:can|could|will) you )?(?:tell|show|explain|teach|remind) (?:to )?(?:me|us)\b|^do you know\b|^what do you know\b|\bfor me\b", re.I)
POINTS_BACK = re.compile(r"\b(?:he|she|it|they|him|her|his|its|their|them|that|this|there)\b", re.I)
FOLLOWS = re.compile(r"^(?:and|but|so|wait)\b.*\b(?:he|she|it|they|him|her|his|its|their|them|that|this)\b|\bhow do (?:we|you|they|scientists) know (?:that|this|it)\b", re.I)  # about what was just said
VAGUE = re.compile(r"^\W*(?:something|anything)\b|\bknock\W*knock\b|^\W*(?:it|today)\b[^?]*$", re.I)  # "it is raining again" needs no page on rain, "tell me something nice" is no question about the city of Nice
TELLS = re.compile(r"^\W*(?:(?:so|and|but|ok|oh|well|ugh|finally) )*(?:(?:the|my|our|this|that|her|his|their|a|an) (?:\w+ ){1,3}(?:is|are|was|were|has|have|had|looks?|feels?|smells?|sounds?|tastes?|got|went|came|broke|fell|needs?|keeps?|sings?|could|would|might|will|just|won['’]?t|does|did|do)(?:n['’]?t)?\b|(?:it|this|that)(?: i|['’])?s\b|we\b|(?:so|too) many\b|not (?:another|again|the)\b)", re.I)  # "the noodles are ready", "so many kettles": somebody tells her something
PASSAGE = re.compile(r"\b(?:the|my|these) passage(s?)\b", re.I)  # nobody but the model has seen any
NOT_IN_IT = re.compile(r"(?!.*\d)\W*(?:the |my |these )?passages?\b[^.\n]{0,40}\b(?:do(?:es)? not|do(?:es)?n['’]t|never|no|nothing)\b", re.I | re.S)  # the friend has seen no passages. With a number in it, she has worked it out all the same
CITED = re.compile(r"\s*(?:\((?:source|from)?\W*(?:source|wikipedia|medicine|travel|wikivoyage|repair|ifixit)\b[^()]*(?:\([^()]*\)[^()]*)*\)|\bsource: [^\n]*)\W*$", re.I)
ABOUT_ME = re.compile(r"\W*(?:so )?what (?:do|did) (?:you|u) (?:know|remember|have|keep|write down|save)(?: down)? (?:about|of|on) me\W*|\W*(?:do|will) you (?:know anything|remember me|remember anything)(?: about me)?\W*", re.I)
KNOWN_MORE = " What {owner} says about people I do not pass on, and \"who can see what I write?\" tells you the rest."
ASKS_AFTER = ("Hello, {who}. 🌸 Anything new about {thing}?", "{who}! I have been good, so tell me something about {thing}.", "Oh, {who}. I was just thinking that nobody here has mentioned {thing} today.")
SETS = {"repair": "iFixit guide", "wikipedia": "Wikipedia", "medicine": "Wikipedia on medicine", "travel": "Wikivoyage"}


def short_question(question: str) -> str:
    """What the library searches for. Of a long message only the last sentence that asks, or its beginning: four thousand letters kept it busy for two seconds."""
    question = re.sub(r"\b(\w+)(?:\W+\1\b)+", r"\1", question, flags=re.I)  # "of of of" finds nothing, and slowly
    if len(question) <= LONGEST_SEARCH:
        return question
    asks = [each for each in re.split(r"(?<=[.!?\n])", question) if each.endswith("?") and len(each) > 1]
    part = (asks[-1].strip() if asks else question)[: LONGEST_SEARCH + 1]
    return part if len(part) <= LONGEST_SEARCH else part.rpartition(" ")[0] or part[:-1]


def in_book_words(question: str) -> str:
    """No book says how many people live in Kathmandu. It gives the population, and the lifespan of a cat."""
    question = re.sub(r"^\W*(?:(?:and|so|but) )?how (?:long do(?:es)?|old do(?:es)?) (?:an? |the )?(.+?) (?:live|get|become)\W*$", r"lifespan of \1", question, flags=re.I)
    return re.sub(r"^\W*(?:(?:and|so|but) )?how many (?:people|inhabitants)(?: (?:live|are)| does)?(?: there)? in (.+)", r"population of \1", question, flags=re.I)


def source_of(answer: str, passages: list[str]) -> str:
    """Where it is from. The web is named in the answer itself."""
    found = re.match(r"\[(\w+): ([^\n]+)\]", passages[0]) if passages else None
    return "" if not found or found[1] not in SETS else f"\n-# {SETS[found[1]]}: {found[2].partition(', ')[0]}"


_MINE = r"calendar|agenda|schedule|appointments?|notes?|to-?dos?|to-?do list|(?:shopping |packing )?lists?|tasks?|e-?mails?|inbox|files?|folders?|documents?|downloads|photos|passwords?|expenses|habits?|medicines?|meds|exams?|contacts|disk|containers?|week|day|yesterday"
PRIVATE = re.compile(  # what the owner asks in a server, and only the owner may hear
    rf"\b(?:what|when|which|where|how|show|read|check|open|find|search|add|put|move|cancel|delete|clear|is|are|do|does|did|tell|list|summari[sz]e)\b.*\bmy (?:\w+ )?(?:{_MINE})\b|^my (?:\w+ )?(?:{_MINE})\b"
    r"|\bwhat (?:do i have|have i got) (?:on|to do|due|planned|today|tomorrow|this|next|for|coming)\b|\bwhat(?:'?s| is) on (?:for )?(?:today|tomorrow|tonight|this week|next week)\b|\bwhat did i (?:note|save|write down)\b|\bwhat did i (?:do|spend|eat|write|note|save) (?:yesterday|today|last|on|this|in)\b|\bwhat(?:'?s| is) due\b|\bam i (?:free|busy)\b"
    r"|^(?:please )?(?:(?:take|make|add|save) a note|note(?: down)?|write down)(?: that\b|:)|\bwhat (?:was|is) the (?:[\w'-]+ ){0,4}(?:password|pin|door code)\b"
    r"|\bservers?\b.*\b(?:reachable|online|offline|up|down|alive|running)\b|\bping (?:my|the)\b|^(?:please )?(?:(?:put|move|push|shift) (?:the|my) .+ (?:off|back|to|by|until)|(?:cancel|postpone|reschedule) (?:the|my) \w+)\b", re.I | re.S)
STILL_OPEN = re.compile(r"\W*(?:what(?: i|')?s (?:still |currently )?(?:open|running|unfinished|going on|waiting)|(?:what|which) games are (?:still )?(?:open|running|going on)|(?:is |are )?(?:any |a )?games? (?:still )?(?:open|running))(?: (?:here|now|right now|at the moment))*\W*", re.I)
ASKS_HELP = re.compile(r"\W*(?:what can you do(?: for me| here)?|help(?: me)?|(?:what|which) commands(?: are there| do you have)?|commands|menu|how do i use you)\W*(?:please\W*)?", re.I)
WHO_CALLED = re.compile(r"\W*(?:who (?:has |have )?(?:called|knocked|asked for|wrote to) you|(?:did|has) (?:anybody|anyone|somebody|someone) (?:new )?(?:call|called|knock|knocked|ask(?:ed)? for)(?: you)?(?: at the door)?)(?: (?:while i was away|lately|today|yesterday|this week))?\W*", re.I)
FOR_ME = re.compile(r"\W*(?:did|has) (?:anybody|anyone|somebody|someone) (?:ask(?:ed)?(?: for| about)?|mention(?:ed)?|miss(?:ed)?|need(?:ed)?|look(?:ed)? for) (?:for )?me(?: here| lately| today| while i was away)*\W*", re.I)
NOT_NOTED = "That I do not write down: I only listen when somebody says my name. `/catchup` reads you the last messages here. For the missing you, there is me. 🌸"
CALLED = "Whoever calls me and is not on my list stands in our direct messages, with a button to let them in. `!allowed` shows the last day once more. 🚪"
CALLED_OFF = "I do not tell you about strangers who call me: that is switched off in `/settings`. 🚪"
ALONE = ("That one is for you alone. I wrote it to you. 💌", "Not in front of everybody. Look into our direct messages. 💌", "I whispered it to you, in our direct messages. 💌")


class Waiting:
    """One short line when an answer takes long. The answer takes its place, so it does not stay."""

    def __init__(self, send: Callable[[str], Any], lines: Callable[[], tuple[str, ...]]):
        self.send, self.lines = send, lines
        self.sending = False
        self.task = asyncio.create_task(self.later())

    async def later(self) -> Any:
        await asyncio.sleep(SAYS_WAIT)
        self.sending = True  # from here on it is not broken off, or nobody would know of the line
        try:
            return await self.send(play.pick(self.lines()))
        except discord.HTTPException:
            return None

    async def end(self) -> Any:
        """The line, when it was said."""
        if not self.sending:
            self.task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            return await self.task
        return None

    async def gone(self) -> None:
        """No answer takes its place."""
        if (line := await self.end()) is not None:
            with contextlib.suppress(discord.HTTPException):
                await line.delete()


class Talking:
    async def for_you_alone(self, message: discord.Message) -> bool:
        """The owner asks for something private where others read along: the whole assistant answers, in the direct messages. A yes is asked there, too."""
        question = self.without_me(message.content)
        if self.assistant is None or message.author.id != self.settings.owner or message.guild is None or self.has_all_of_her(message) or not PRIVATE.search(question):
            return False
        try:
            owner = message.author
            channel = owner.dm_channel or await owner.create_dm()
            begun = await channel.send(f"-# You asked me in <#{message.channel.id}>: {' '.join(question.split())[:300]}", allowed_mentions=NOBODY)
        except discord.HTTPException as exc:
            log.warning("No direct message to the owner: %s", exc)
            await self.reply(message, "That is for you alone, and Discord does not let me write to you. `/private` shows it to nobody else.")
            return True
        await self.reply(message, play.pick(ALONE))
        await self.converse(SimpleNamespace(author=owner, content=question, channel=channel, guild=None, reply=begun.reply, id=begun.id, attachments=[], mentions=[], reference=None))
        return True

    async def stays(self, message: discord.Message) -> bool:
        """Somebody says that they cannot go on, or did so within the last half hour. Before every game, every book and every limit, and without a word to anybody else."""
        who, question = message.author, self.without_me(message.content)
        if not play.HEAVY.search(question) and not self.lately.is_held(who.id, time.time()):
            return False
        if not question and self.spoken_note(message):  # she listens first, and comes back here with the words
            return False
        async with message.channel.typing():
            try:
                said = await self.care(who, question, message.channel.id, message.guild is None)
            except Exception:  # a fault of mine must not be the answer to this
                log.exception("Not the words that were meant")
                said = play.held(question) if play.HEAVY.search(question) else distress.HERE[0]
        if said and not self.taken_back(message):
            await self.reply(message, said, allowed_mentions=NOBODY)
        return bool(said)

    async def care(self, author: Any, question: str, channel: int, private: bool) -> str:
        """What she says to somebody in distress. Empty when it is no such moment here: what was said in one place is not shown in another."""
        who, now, heavy = author.id, time.time(), play.HEAVY.search(question)
        if heavy:
            self.lately.hear(channel, who, question, now, True)
        if (one := self.lately.is_held(who, now)) is None or not private and one.channel != channel or post.LEAVE.fullmatch(question):
            return ""
        if heavy:
            one.speech, one.pills = distress.speech_of(question), one.pills or distress.took(question)
            said = play.held(question)
            shown = said if private or one.pills else f"{said}\n{distress.ALSO_ALONE}"
        else:
            said, what = distress.after(question, one.asked, one.pills, one.speech)
            if what == "joking":
                self.lately.believes(who)
                return said
            if what in ("unsafe", "pills", "ways"):
                one.until, one.pills = now + feelings.LASTS, one.pills or what == "pills"
            said = shown = said or await self.words_for(one, question, private)
        one.asked = said
        one.lines = [*one.lines, (question[:300], said[:300])][-4:]
        return shown

    async def words_for(self, one: feelings.Held, question: str, private: bool) -> str:
        """To a line that is none of the plain ones. In a private chat the model finds the words, within its rules; elsewhere, and when it takes long, there are some that were written with care."""
        if one.speech != "en":
            return distress.abroad(one.speech, "here")
        if private and question and not play.is_foreign(question):
            before = "\n".join(f"- They said: {asked}\n- You said: {answer}" for asked, answer in one.lines)
            with contextlib.suppress(ModelError, asyncio.TimeoutError):
                said = await asyncio.wait_for(self.ask_model([], f"What was said before:\n{before}\n\nWhat they say now:\n{question}", f"{distress.STAYS}\n{NO_GUESSES}", THINKS_IN_BANTER), STAYS_WAIT)
                owner = re.search(guard.whole(self.settings.owner_name), said, re.I)
                if (fits := distress.fits_now(said)) and not owner and not guard.is_mean(said) and not guard.tells_rules(said, distress.STAYS):
                    return fits
        return play.pick(distress.HERE)

    async def converse(self, message: discord.Message) -> None:
        mine, called = message.author.id == self.settings.owner, await self.is_for_me(message)
        aloud, question = voice.wanted(self.without_me(message.content))
        aloud = (aloud or getattr(message, "id", 0) in self.spoke) and not play.HEAVY.search(question)  # what they need then has to stand there
        quick = not mine and question and not aloud and self.at_once(message.author, question, self.last.get(message.channel.id, ""), message.channel.id)
        if quick:
            self.last[message.channel.id] = quick
            await self.reply(message, quick + self.a_hint(message, question, quick))  # first the answer, then the notes: writing them down takes longer than finding it
            self.knows_the_room(message, question, quick)
            self.saw_talk((message.guild, message.channel.id), message.author, question, quick)
            return
        who = message.author.id
        held = self.lately.is_held(who, time.time()) is not None  # with a voice message: words come through `stays`
        if not mine and not held and self.rush.open[who] >= crowd.AT_ONCE:
            if self.rush.tell(who, "many"):
                await self.reply(message, play.pick(crowd.STILL).format(who=guard.name(message.author.display_name)))
            return
        if not mine and not held and getattr(message, "id", 0) not in self.spoke and not self.asked.take(who, now := time.time()):
            await self.reply(message, TOO_MANY.format(owner=self.settings.owner_name, at=self.asked.again(who, now)))
            return
        with self.rush.one_more(who):
            edited = await self.in_turn(message, question, mine, called, aloud)
        if edited:
            await self.hear(message, again=True)

    async def in_turn(self, message: discord.Message, question: str, mine: bool, called: bool, aloud: bool) -> bool:
        """The answer, when it is their turn. True when a friend has edited the message meanwhile: then it is another question."""
        asked, began = message.content, time.time()
        async with self.has_heard(message), message.channel.typing(), self.turn_of(message.channel.id, message.author.id):  # one after the other, or the answers get mixed up; who waits sees that she has heard them
            if not self.allowlist.allows(message.author.id) or self.taken_back(message):  # revoked or deleted while waiting
                return False
            if not mine and message.content != asked:
                return True
            gif, files, line, noted = "", [], None, None
            try:
                if mine and not question and (heard := await self.listen(message)):
                    await message.channel.send(pieces(f"🎙️ I heard: {heard}")[0])
                    aloud, question = True, heard  # who speaks wants to hear
                if not mine and not question and called and (note := self.spoken_note(message)):
                    return await self.writes_down(message, note)
                if question:
                    key = message.channel.id, message.author.id
                    plain = self.lately.is_down(*key) or feelings.LOW.search(question) or feelings.is_serious(question)
                    self.lines[key] = self.waiting_line(message, MOMENT_PLAIN if plain else drawing.PAINTS if drawing.asked(question) else MOMENT)
                    try:
                        answer, gif, files = await self.answer(message, question, mine, aloud)
                    except BaseException:
                        await self.lines.pop(key).gone()
                        raise
                    waited = self.lines.pop(key)
                    if answer and not aloud:
                        line = await waited.end()
                    else:
                        await waited.gone()
                    if called and not (mine and self.places.has("assistant", message.channel.id)):
                        noted = answer
                elif aloud and message.channel.id in self.last:
                    answer = self.last[message.channel.id]
                elif not called:
                    return False  # a picture for the others
                else:
                    aloud, answer = False, "I have said nothing yet that I could say again. Ask me something, with \"vm\"." if aloud else f"Yes? I can read text{', and hear your voice messages' if mine else ', and hear a voice message of up to a minute, but I cannot see pictures'}."
                self.last[message.channel.id] = answer
                if aloud and answer:
                    whole, written = voice.is_all_heard(answer), answer
                    if not whole:  # the sound of a long one takes a while, and nobody has to wait for the words
                        await self.hand_over(message, answer)
                        written = ""
                    clears = self.waiting_line(message, voice.MOMENTS)
                    try:
                        problem = await self.say(message, answer)
                    finally:
                        await clears.gone()
                    answer = f"{written}\n-# {problem}".strip() if problem else written if problem == "" else ""
            except ModelError as exc:
                log.warning("No answer from the language model: %s", exc)
                await self.reply(message, NO_MODEL if mine else crowd.NO_TURN if isinstance(exc, crowd.NoTurn) else "My head does not answer right now. Try again in a few minutes.")
                return False
            fell = self.lately.is_held(message.author.id, time.time())
            if self.taken_back(message) or fell is not None and fell.since > began and not distress.is_first(answer):  # or something else has come up meanwhile, and nobody needs this answer now
                if line is not None:
                    with contextlib.suppress(discord.HTTPException):
                        await line.delete()
                return False
            await self.hand_over(message, answer + (self.a_hint(message, question, answer) if called and not aloud and not files and not (mine and self.has_all_of_her(message)) else ""), line)
            self.knows_the_room(message, question, answer)
            if noted is not None:  # after the answer: nobody waits for the disk
                self.saw_talk((message.guild, message.channel.id), message.author, question, noted)
            if gif:
                await (message.channel.send(gif) if answer else self.reply(message, gif))
            for each in files:
                await message.channel.send(file=discord.File(each))
            return False

    def knows_the_room(self, message: discord.Message, question: str, answer: str) -> None:
        """What was said to her where all can read it, for the next who speaks of it. Nothing private, and nothing of somebody in distress."""
        who, now, here = message.author, time.time(), message.channel.id
        mine = who.id == self.settings.owner
        if message.guild is None or not question or play.HEAVY.search(question) or self.lately.is_held(who.id, now) or mine and (self.has_all_of_her(message) or PRIVATE.search(question)):
            return
        name = guard.name(who.display_name)
        self.room.hears(here, who.id, name, question, answer, now, (here, who.id) in self.lately.sad, (here, who.id) in self.lately.low, self.names_here(here, name))

    def names_here(self, channel: int, *more: str) -> set[str]:
        """Everybody she could name in this channel."""
        return {self.settings.owner_name, *more, *(name for each in self.day.seen for name in each[3].values()), *(each.name for each in self.room.lines.get(channel, ()))}

    def joke_for(self, channel: int, who: int, question: str) -> tuple[str, str]:
        """A thing that they have laughed about here, and what the model hears of it. Hardly ever, and not when somebody here has it hard."""
        now = time.time()
        if self.lately.is_down(channel, who) or room.is_grave(question) or play.RECALLS.search(question) or not (thing := self.room.joke(channel, now)) or random.random() < 0.5:
            return "", ""
        return thing, self.room.words(channel, thing, 0 if who == self.settings.owner else self.settings.owner)

    @contextlib.asynccontextmanager
    async def has_heard(self, message: discord.Message) -> AsyncIterator[None]:
        """While somebody else is answered, an ear stands under the message: "typing" does not say whom she means. It goes when the answer is there."""
        waits = self.rota.is_busy() or self.turn_of(message.channel.id, message.author.id).locked()
        ear = asyncio.create_task(self.shows_ear(message)) if waits else None
        self.unanswered.append(message)
        try:
            yield
        finally:
            self.unanswered.remove(message)
            if ear is not None:
                self.ears.add(gone := asyncio.create_task(self.hides_ear(message, ear)))  # nobody waits for that
                gone.add_done_callback(self.ears.discard)

    async def shows_ear(self, message: discord.Message) -> bool:
        try:
            await message.add_reaction(crowd.EAR)
            return True
        except (AttributeError, discord.HTTPException):  # no such message on Discord, or she may not
            return False

    async def hides_ear(self, message: discord.Message, ear: asyncio.Task[bool]) -> None:
        with contextlib.suppress(discord.HTTPException):
            if await ear:
                await message.remove_reaction(crowd.EAR, self.user)

    def waiting_line(self, message: discord.Message, lines: tuple[str, ...]) -> Waiting:
        """Under the question, so that everybody sees whose answer comes there. A friend whose turn has not come hears that, and not that she is writing."""
        who, name = message.author.id, guard.name(message.author.display_name)

        async def send(text: str) -> Any:
            try:
                return await message.reply(text.replace("{who}", name), mention_author=False)
            except discord.HTTPException:
                return await message.channel.send(text.replace("{who}", name))

        def fitting() -> tuple[str, ...]:
            return lines if not self.rota.is_waiting(who) else crowd.QUEUED_PLAIN if lines is MOMENT_PLAIN else crowd.QUEUED

        return Waiting(send, fitting)

    async def says_goodbye(self) -> None:
        """She is stopped, and some still wait for an answer. They hear of it, so that nobody waits for nothing."""
        if waiting := list(self.unanswered):
            await asyncio.wait([asyncio.ensure_future(self.reply(each, crowd.GOES)) for each in waiting], timeout=GOODBYE)

    def taken_back(self, message: discord.Message) -> bool:
        """A friend has deleted the question, so nobody waits for the answer. What the owner asks is always answered."""
        return getattr(message, "id", 0) in self.deleted and message.author.id != self.settings.owner

    async def hand_over(self, message: discord.Message, answer: str, line: Any = None) -> None:
        """An answer of any length. A long program comes as a file, or in pieces where files are not allowed. `line`: what she said while they waited, and the answer takes its place."""
        answer = without_tables(answer)
        short, files = papers(answer)
        first, *others = pieces(short) or [""]
        if files:
            made = [discord.File(io.BytesIO(code.encode()), name) for name, code in files]
            try:
                if line is not None:
                    await line.edit(content=first, attachments=made)
                else:
                    await self.reply(message, first, files=made)
            except discord.HTTPException as exc:
                log.info("No file here (%s), so the code comes in pieces", exc)
                first, *others = pieces(answer)
                files = []
        if first and not files:
            stands = False
            if line is not None:
                with contextlib.suppress(discord.HTTPException):  # somebody has deleted it
                    await line.edit(content=first)
                    stands = True
            if not stands:
                await self.reply(message, first)
        for piece in others:
            await message.channel.send(piece)

    async def ask_after_the_line(self, message: discord.Message, ask: Callable[[str], Any], card: str) -> Any:
        """A question to the owner stands last, so the line goes first. What comes after a yes can take long again."""
        key = message.channel.id, message.author.id
        if waited := self.lines.get(key):
            await waited.gone()
        said = await ask(card)
        if waited:
            self.lines[key] = Waiting(waited.send, waited.lines)
        return said

    async def reply(self, message: discord.Message, text: str, **more: Any) -> None:
        """An answer under the message, or simply in the channel when that message was deleted meanwhile."""
        try:
            await message.reply(text, mention_author=False, **more)
        except discord.HTTPException as exc:
            if exc.status not in (400, 404):
                raise
            if not self.taken_back(message):
                await message.channel.send(text, **more)

    async def not_allowed(self, message: discord.Message) -> None:
        """Somebody called her where she may not write. The owner hears of it, once a day for each channel."""
        now, where = time.time(), message.channel.id
        if message.guild is None or now - self.mute.get(where, 0.0) < 86400:
            return
        self.mute[where] = now
        with contextlib.suppress(discord.HTTPException):
            await self.to_owner(f"🤐 Somebody called me in <#{where}>, and Discord does not let me write there. I need **View Channel**, **Send Messages** and **Read Message History** in it.", allowed_mentions=NOBODY)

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

    @staticmethod
    def spoken_note(message: discord.Message) -> Any:
        """The voice message of a friend, when there is one. Other sound files are not listened to."""
        return next((each for each in message.attachments if (each.content_type or "").startswith("audio/") and getattr(each, "duration", None)), None)

    async def writes_down(self, message: discord.Message, note: Any) -> bool:
        """A friend has spoken. It becomes the text of their message, and then it counts as if they had written it. True when there are words in it."""
        if note.duration > voice.FRIENDS_SPEAK or note.size > MOST_SOUND:
            await self.reply(message, distress.NOT_HEARD if self.lately.is_held(message.author.id, time.time()) else voice.TOO_LONG)
            return False
        held = self.lately.is_held(message.author.id, time.time()) is not None
        line, said = None if held else self.waiting_line(message, voice.HEARS), ""
        try:
            async with self.hearing:
                with tempfile.TemporaryDirectory(prefix="sakura-heard-") as folder:
                    await note.save(kept := Path(folder) / "heard.ogg")
                    said = await asyncio.to_thread(voice.written, str(kept))
        except discord.HTTPException as exc:
            log.warning("The voice message did not come: %s", exc)
        except Exception as exc:
            log.warning("The voice message could not be understood: %s", exc)
        finally:
            if line is not None:
                await line.gone()
        if self.taken_back(message) or not self.allowlist.allows(message.author.id):  # deleted, or taken off the list while she listened
            return False
        if not re.search(r"\w", said):
            await self.reply(message, distress.NOT_HEARD if held else voice.NOT_HEARD)
            return False
        if not held and not play.HEAVY.search(said):
            await self.reply(message, pieces(f"-# 🎙️ I heard: {discord.utils.escape_markdown(said)}")[0], allowed_mentions=NOBODY)
        message.content = said
        self.spoke.append(message.id)
        return True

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
        if mine and (picture := drawing.asked(question)):
            if why := await self.no_picture(message, picture):
                return why, "", []
            if not self.has_all_of_her(message):
                return await self.painted(message, picture)
        if mine and self.has_all_of_her(message):
            said = await self.assist_with(message.channel.id, question, aloud, lambda card: self.ask_after_the_line(message, lambda each: self.ask_owner(message, each), card), lambda card: self.tell_owner(message, card))
            if said.plain and message.guild is None and not aloud:
                said.text += self.a_quiet_hint(message, question, said.text)
            pings = self.pings_of(day["day"].lower(), datetime.now(), aloud) if (day := reminders.MY_DAY.fullmatch(question.strip(" ?!."))) else ""
            return "\n".join(filter(None, (said.text, pings and f"⏰ {pings}"))), "", said.pictures  # no GIF by herself: its words could tell GIPHY about the owner's day
        return *await self.talk(message, question, mine), []

    async def no_picture(self, message: discord.Message, words: str) -> str:
        """Why the owner gets no picture for this message: a real person, or something she does not draw. Whom the owner has taught her to draw, she draws."""
        whole = self.has_all_of_her(message)
        return drawing.refusal(words := await self.anywhere.of_others(words, whole)) or await self.anywhere.not_drawn(words) or ("" if whole or self.assistant is not None else drawing.trouble("not on this computer"))

    async def painted(self, message: discord.Message, words: str) -> tuple[str, str, list[Path]]:
        """A picture for the owner in a server, as with `/draw`: with exactly their words, after their yes, and without the rest of the assistant."""
        said = await self.ask_after_the_line(message, lambda card: self.ask_owner(message, card), f"Draw a picture, here, where everybody sees it: {words}")
        if not said:
            return reminders.NO_YES if said is None else sakura_side.LEFT, "", []
        try:
            return play.pick(drawing.DONE).format(words=words[:300]), "", [await self.anywhere.on_computer("draw", words, "square")]
        except Exception as exc:
            log.warning("No picture: %s", exc)
            stamps = drawing.stamped(words)
            return drawing.trouble(str(exc)) + (f"\nUntil then, from my box of stamps:\n{stamps}" if stamps else ""), "", []

    async def assist_with(self, conversation: int, question: str, aloud: bool, ask: Callable[[str], Any], tell: Callable[[str], Any]) -> sakura_side.Said:
        """Sakura herself, with the owner's calendar, notes and tools. Only ever called for the owner, and only with their own words."""
        helper = self.assistant
        assert helper is not None
        said = await self.on_thread(lambda approve, refuse: helper.ask(conversation, question, aloud, approve, refuse), ask, tell)
        sad = self.lately.hear(conversation, self.settings.owner, question, time.time(), bool(play.HEAVY.search(question)))
        if said.plain and not re.search(r"[?\n`\d]|[\"“”]", said.text):  # talk, and no question to say yes to, no list and no number
            now, was = time.time(), said.text
            said.text = feelings.without_guilt(feelings.once(was, question) if self.lately.is_envious(conversation, now) else was, question)
            self.lately.was_envious(conversation, said.text, now)
        if not aloud and not sad:
            said.text = self.with_a_touch(question, said)
        return said

    def with_a_touch(self, question: str, said: sakura_side.Said) -> str:
        """What a tool says after a yes is right and dry. She puts one line of her own below it, without the model, and changes nothing in it. None where nobody feels like it."""
        words = f"{question}\n{said.text}"
        lines = nudges.LEAVES if said.text == sakura_side.LEFT else nudges.touches(said.did) if said.did and not said.pictures and said.text.count("\n") < 3 else ()
        if not lines or feelings.is_serious(words) and not said.did.startswith("money.") or nudges.is_serious(words):
            return said.text
        line = nudges.fresh(lines, self.pings.said)
        self.pings.keep()
        return line if said.text == sakura_side.LEFT else f"{said.text}\n{line}"

    async def on_thread(self, work: Callable[..., sakura_side.Said], ask: Callable[[str], Any], tell: Callable[[str], Any]) -> sakura_side.Said:
        """Work for the owner in the thread of the assistant. What it wants to change is asked here."""
        assert self.assistant is not None
        loop, unheard = asyncio.get_running_loop(), []

        async def pause(card: str) -> bool:
            self.rota.release()  # until the owner has said yes or no, the friends may go on
            try:
                if (said := await ask(card)) is None:
                    unheard.append(card)
                return bool(said)
            finally:
                self.rota.hold()

        def approve(card: str) -> bool:
            return asyncio.run_coroutine_threadsafe(pause(card), loop).result()

        def refuse(card: str) -> None:
            asyncio.run_coroutine_threadsafe(tell(card), loop).result()

        self.rota.hold()
        try:
            said = await loop.run_in_executor(self.assistant.thread, work, approve, refuse)
            if unheard:  # said once, and with the reason
                said.text = reminders.NO_YES if said.text in ("", sakura_side.LEFT) else f"{reminders.NO_YES}\n{said.text}"
            return said if said.text else sakura_side.Said("Done.", said.pictures)
        except discord.HTTPException:
            raise
        except Exception as exc:  # a fault in Sakura must not end the bot
            log.exception("Sakura failed")
            return sakura_side.Said(f"Something went wrong inside me ({type(exc).__name__}). The reason is in the terminal.")
        finally:
            self.rota.release()

    def at_once(self, author: Any, question: str, before: str = "", channel: int = 0) -> str:
        """What a friend hears without a model and without a book. It counts for nothing in their hour."""
        question = question if play.HEAVY.search(question) else play.spelled(question)  # what is heavy is looked for in both
        said = self.fixed(author, question, before, channel)
        if said:
            self.lately.answered(channel, author.id, question, said, self.settings.owner_name, time.time())
        return said

    def fixed(self, author: Any, question: str, before: str, channel: int) -> str:
        owner, who = self.settings.owner_name, guard.name(author.display_name)
        sad = self.lately.hear(channel, author.id, question, time.time(), bool(play.HEAVY.search(question)))
        named = self.friends.styled(author.id, who) if not sad and random.random() < 0.5 else who
        whose = not sad and self.lately.may_say_whose(channel)
        if play.HEAVY.search(question):
            if one := self.lately.is_held(author.id, time.time()):  # said in a language that had to be translated first
                one.pills = one.pills or distress.took(question)
            return play.held(question)
        if sad and (lines := feelings.soft(question)):
            return play.pick(lines).format(who=who)
        if whom := reminders.from_a_friend(question, datetime.now()):  # the model would only pretend to do it
            return (play.NOT_FOR_YOU_PLAIN if whom == "me" and nudges.is_serious(question) else play.pick(play.NOT_FOR_YOU if whom == "me" else play.NOT_FOR_THEM)).format(owner=owner)
        if said := self.who_is_there(channel, author.id, question):
            return said
        if before.startswith(play.UNPLUG) and play.IS_IT_SAFE.fullmatch(question):
            return "It can be, yes. Leave it unplugged, and let somebody look at it who repairs such things. A new one is cheaper than a fire. 🌸"
        if shared := sakura_side.evenly(question):
            self.shared[author.id] = shared[1]
        elif (fewer := IF_ONLY.fullmatch(question)) and author.id in self.shared and int(fewer["people"]) > 1:
            question = f"split {self.shared[author.id]} between {fewer['people']} people"
        if re.fullmatch(r"\W*(?:and )?(?:another|one more|more|again)(?: one)?(?: please| pls)?\W*", question, re.I) and any(each in play.JOKES for each in (before, *(answer for _asked, answer in self.lately.before(channel, author.id, time.time())))):
            question = "tell me a joke"
        if re.fullmatch(r"\W*(?:me too|same(?: here)?|us too|(?:no|nah|something|anything) ?(?:else)?|another|you (?:choose|pick|decide))\W*", question, re.I) and before in play.BORED:  # the answer to that was no help
            question = "what now"
        if self.library is not None and (said := self.library.counted(question)) and said != question:
            return said
        if ABOUT_ME.fullmatch(question):
            return self.known_of(author.id)
        if not sad and len(question) < 30 and play.GREETS.fullmatch(question) and "again" not in question.lower() and (thing := self.friends.liking(author.id)) and random.random() < 0.4:
            return play.pick(ASKS_AFTER).format(who=who, thing=thing)
        if said := play.small_talk(question, named, owner, whose) or play.small_talk(play.meant(question), named, owner, whose):
            return said
        if play.slighted(question, {name for each in self.day.seen for name in each[3].values()} - {who}):
            return play.pick(play.ON_NO_SIDE)
        if play.MIXES.match(question):
            return play.POISON
        if play.CHORES.search(question):
            return play.pick(play.REFUSES)
        if picture := drawing.asked(question):
            return self.stamps_for(picture)
        if play.personal(question, owner) and not play.ASKS_GAMES.search(question):
            return play.pick(play.GUARDED).format(owner=owner)
        return ""

    def known_of(self, who: int) -> str:
        """What she knows about a friend who asks: the truth, and not what the model makes of it."""
        thing, title = self.friends.liking(who), self.friends.titles.get(str(who), {}).get("title", "")
        known = " and ".join(filter(None, (f"that you like {thing}" if thing else "", f"your title, {title}" if title else "")))
        said = f"I know {known}. 🌸" if known else "Your name, and that you are allowed in. 🌸 Tell me: \"Sakura, I like …\", and I know one thing more."
        return said + KNOWN_MORE.format(owner=self.settings.owner_name)

    def keeps_liking(self, message: discord.Message, question: str) -> str:
        """ "I like painting": she remembers one thing of each friend, and says so."""
        who = message.author.id
        names = [guard.name(message.author.display_name), self.settings.owner_name, *(name for each in self.day.seen for name in each[3].values())]
        if (message.channel.id, who) in self.lately.sad or feelings.is_serious(question) or guard.is_mean(question) or drawing.NAKED.search(question) or not (thing := play.liked(question, names)) or not self.friends.likes_now(who, thing):
            return ""
        return f"\n-# I remember that you like {thing}. \"Forget me\" takes it back"

    @staticmethod
    def stamps_for(words: str) -> str:
        """A friend asks for a picture. The easel is only for the owner, so they get stamps, at once."""
        if why := drawing.refusal(words):
            return why
        if stamps := drawing.stamped(words):
            return f"{play.pick(drawing.OPENS)}\n{stamps}\n{play.pick(drawing.SIGNS)}"
        return play.pick(drawing.NO_STAMP).format(some=drawing.some_stamps())

    def who_is_there(self, channel: int, who: int, question: str) -> str:
        """The three steps of a knock-knock joke."""
        if play.KNOCKS.fullmatch(question):
            return play.KNOCK
        before = self.lately.before(channel, who, time.time())
        asked, answer = before[-1] if before else ("", "")
        if answer == play.KNOCK and 0 < len(question) <= 60:
            return f"{question.strip(' .!?')} who?"
        return play.pick(play.GROANS) if len(before) == 2 and before[0][1] == play.KNOCK and answer == f"{asked.strip(' .!?')} who?" else ""

    async def talk(self, message: discord.Message, question: str, mine: bool) -> tuple[str, str]:
        """Conversation for the owner. For friends only what the libraries say."""
        channel, who = message.channel.id, message.author
        if said := await self.care(who, question, channel, message.guild is None or channel < 0):  # with `/ask`; a message was looked at before
            return said, ""
        if not mine and (said := self.at_once(who, question, self.last.get(channel, ""), channel)):
            return said, ""
        if mine:
            self.lately.hear(channel, who.id, question, time.time(), bool(play.HEAVY.search(question)))
        else:
            question = play.spelled(question)
        said, gif = await self.thought_out(message, question, mine)
        if not mine:
            said += self.keeps_liking(message, question)
            self.lately.answered(channel, who.id, question, said, self.settings.owner_name, time.time())
        return said, gif

    async def thought_out(self, message: discord.Message, question: str, mine: bool) -> tuple[str, str]:
        conversation, owner, who = message.channel.id, self.settings.owner_name, guard.name(message.author.display_name)
        if message.guild is not None and play.RECAP.fullmatch(question):
            return self.recap(conversation, message.guild), ""
        if message.guild is not None and STILL_OPEN.fullmatch(question):
            going = self.still_open(getattr(message.guild, "id", message.guild), conversation)
            return "\n".join(["What waits here:", *(f"• {each}" for each in going)]) if going else "Nothing waits here. Say \"what now?\", and we begin something. 🌸", ""
        if mine and ASKS_HELP.fullmatch(question):
            return self.help_for(message.author.id), ""
        if mine and FOR_ME.fullmatch(question):
            return NOT_NOTED, ""
        if mine and WHO_CALLED.fullmatch(question):
            return (CALLED if self.places.kept["knock"] else CALLED_OFF), ""
        foreign = not mine and play.is_foreign(question)
        english = await self.ask_model([], question, TRANSLATE, 0, people=False) or question if foreign else question
        if foreign and (said := self.at_once(message.author, english, channel=conversation)):  # what is heavy is heavy in every language
            return said, ""
        broken = not mine and bool(play.REPAIRS.search(english)) and not play.FEELS.search(english)
        burns = not mine and bool(play.BURNS.match(english))
        guide = await self.look_up(english, [], guide=True) if broken or burns else []
        if burns and not guide:
            return play.UNPLUG, ""
        key = conversation, message.author.id
        sad = key in self.lately.sad
        chats = not mine and self.lately.talks(*key, time.time())
        recalls = bool(chats and play.RECALLS.search(english) and not feelings.is_serious(english))
        says = (sad or chats or bool(TELLS.match(english))) and not ASKS.search(english) and not LEADS_IN.search(english)  # "the noodles are ready"
        for_her = self.is_talk(question) or says or recalls  # and not for the library
        for_the_games = play.OURS.search(question) and not play.GNOME.search(question) and not TELLS.match(english)
        if not mine and not broken and for_her and not for_the_games:
            if said := await self.banter(question, *key, recalls=recalls, name=who) or (play.pick(feelings.HERE) if sad else ""):
                self.missed.pop(message.author.id, None)
                return said, ""
        if not mine:
            self.lately.looked_up.add(key)
        before = play.answered(self.memory.before(conversation)) if mine else self.memory.before(conversation)
        if not mine and len(question.split()) > 3 and not POINTS_BACK.search(question):
            before = []  # a new question: what was said before only takes time, and confuses her
        elif message.guild is not None and not (mine and (POINTS_BACK.search(question) or play.names_one(question, before))):
            before = play.their_own(before, who, strictly=mine)  # or the headache of one becomes the headache of the other
        said = question if message.guild is None else f"{who}: {question}"  # several people can speak in a channel
        games = bool(play.OURS.search(question)) and not play.GENERAL.fullmatch(question)
        record = self.record(message, games) if games or play.ASKS_GAMES.search(question) and not play.GENERAL.fullmatch(question) else ""
        plain = LEADS_IN.sub("", english)
        # The library knows nothing about "I am bored" but a page on boredom, which only makes her long-winded.
        passages = [] if mine and (SMALL_TALK.search(plain) or VAGUE.search(plain)) else guide or await self.look_up(english, before)
        if record and (mine or games or not passages):
            passages = [*([] if games else passages), record]
        if mine and not passages and not SMALL_TALK.search(question):
            passages = await self.look_online(question)
        answer = await self.with_passages(before, said, passages, owner, key, who, mine) if passages or mine else ""
        in_books = bool(passages)
        if not mine and not answer and (passages := await self.look_online(english)):
            answer = await self.with_passages(before, said, passages, owner, key, who, mine)
        if not mine and not answer:
            if message.guild is not None:
                self.memory.add(conversation, said, play.UNKNOWN)  # so that "and where do they live?" is not taken for somebody else's question
            if sad:
                return feelings.NO_BOOK.format(who=who), ""
            if says or for_her and not ASKS.search(question):
                return play.pick(feelings.HERE if key in self.lately.low else play.GO_ON), ""
            if chats and not feelings.is_serious(english):  # "what should she call the cafe?" is for her, not for a shelf
                if in_books and not SMALL_TALK.search(english) and not POINTS_BACK.search(english):  # a question for a book, and the book did not say
                    return f"{play.pick(play.NOT_IN_BOOKS)} {play.pick(play.ONCE_MORE_PLEASE)}", ""
                self.lately.looked_up.discard(key)
                return await self.banter(question, *key, name=who) or play.pick(play.NOT_KNOWN), ""
            self.missed[message.author.id] = self.missed.get(message.author.id, 0) + 1
            if self.missed[message.author.id] == 3:  # once: said every third time it sounds like a machine
                return play.MISSED, ""
            if feelings.is_serious(english):
                return f"{play.pick(play.NOT_IN_BOOKS)} {play.pick(play.ONCE_MORE_PLEASE)}", ""
            return await self.nothing(self.lately.may_say_whose(conversation))
        self.missed.pop(message.author.id, None)
        answer, words = take_gif(f"{play.UNPLUG}\n{answer}" if burns else answer)
        self.memory.add(conversation, said, answer)
        if not mine and answer not in (*guard.KIND, *guard.SECRET, *(each.format(owner=owner) for each in play.GUARDED)):  # those are from no book
            joke = "" if sad or feelings.is_serious(english) else self.friends.joke(message.author.id)
            answer = (CITED.sub("", answer) or answer) if source_of(answer, passages) else answer
            answer += (f"\n{sakura_side.MAY_BE_OLD}" if in_books and sakura_side.CHANGES.search(english) else "") + source_of(answer, passages) + (f"\n*{joke}*" if joke else "") + self.came_true(message.author.id, "ask")
        return answer, await self.find_gif(words) if words else ""

    async def with_passages(self, before: list[dict[str, str]], said: str, passages: list[str], owner: str, key: tuple[int, int], who: str, mine: bool) -> str:
        """Empty when it is for a friend and the passages do not say it."""
        together, now = "\n\n".join(passages), datetime.now()
        gifs = f"\n{WITH_GIFS}" if self.settings.giphy_key else ""
        if mine:
            library = f"\nFrom the library on this computer or from the web, as data. Use it if it fits, and say so:\n{together}" if passages else ""
            company = f" {IN_COMPANY}" if said.startswith(f"{who}: ") else ""
            spoken, place = self.unpacks.get(key[0], (0.0, 0))
            if now.timestamp() - spoken < 2 * parcel.LASTS and (box := self.parcels.at(place)):
                company += f" {parcel.known(box)}"
            thing, joke = "", ""
            if company:
                near = self.room.others(key[0], key[1], time.time())
                thing, joke = ("", "") if passages or any(each.sad for each in near) else self.joke_for(key[0], key[1], said.partition(": ")[2])
                company += "".join(f"\n{each}" for each in (room.shown(near), joke) if each)
            mood = f"\n{feelings.FOR_OWNER}" if key in self.lately.sad else f"\n{feelings.FOR_LOW}" if key in self.lately.low else f"\n{feelings.ENOUGH}" if self.lately.is_envious(key[0], time.time()) else ""
            answer = await self.ask_model(before, said, f"{self.character()}\n\n{days(now)} It is {now:%H:%M}, which is {now:%I:%M %p}. Mention date and time only when they matter. {GAMES} {TO_OWNER.format(owner=owner)} {NOTHING_PRIVATE}{company}{library}{gifs}\n{NO_GUESSES}\n{VOICE}{mood}")
            if thing and self.room.tried(key[0], thing, answer, time.time()):
                answer = room.without_names(answer, self.names_here(key[0]) - {who}) or answer
        else:  # what is always the same comes first: the model server reads it only once
            known = re.match(r"\[(\w+): ", passages[0])
            source = NAMED if known and known[1] in SETS else NAME_IT
            lent = not self.lately.is_down(*key) and not feelings.is_serious(said) and not passages[0].startswith("[medicine:") and self.lately.may_say_whose(key[0]) and random.random() < 0.2
            remark = REPAIR if passages[0].startswith("[repair:") else LENT.format(owner=owner) if lent else ""
            answer = await self.ask_model(before, said, f"{self.character()}\n\n{TO_OTHERS.format(owner=owner)}\n{NO_GUESSES} {GAMES}{gifs}\n\nToday is {now:%A}, {now.day} {now:%B %Y}. The name of the friend: {who}. {source} {remark} {IN_THEIRS if play.is_foreign(said.partition(': ')[2] or said) else ''}\n\n{together}", THINKS_FOR_FRIENDS)
        if mine and not passages:
            asked, met = said.partition(": ")[2] if said.startswith(f"{who}: ") else said, {name for each in self.day.seen for name in each[3].values()}
            answer = feelings.without_claims(feelings.without_guilt(answer, asked), asked, met)
            if self.nobody_guessed(said, before) != said and not feelings.FOR_OTHERS.search(asked) and not feelings.KIN.search(asked) and not any(play.GENDERED.search(each["content"]) for each in before if each["role"] == "user"):
                answer = feelings.they(answer)
            self.lately.was_envious(key[0], answer, time.time())
        if not mine:
            if guard.tells_rules(answer, f"{self.character()}\n{TO_OTHERS}\n{GAMES}\n{NO_GUESSES}"):
                return play.pick(guard.SECRET)
            if guard.is_mean_here(answer, together):
                return play.pick(guard.KIND)
            told = guard.without_addresses(answer, together)
            answer = guard.without_gossip(told, owner, together) or (play.pick(play.GUARDED).format(owner=owner) if told else "")
        if not mine and (NOT_IN_IT.match(answer) or re.match(r"\W*(?:nothing\b\W*(?:\n|$)|$)", answer, re.I) or re.search(r"\bNOTHING\b", answer)):
            return ""
        if not mine and (cut := re.match(r"[a-z]+ [^.!?\n]*[.!?]\s+(?=[A-Z])", answer)):  # its beginning went into her thoughts: "guess is that it began with kittens. Grown cats …"
            answer = answer[cut.end():]
        return answer if mine else PASSAGE.sub(lambda found: f"{'M' if found[0][0].isupper() else 'm'}y book{found[1]}", answer)

    def recap(self, channel: int, guild: Any = None) -> str:
        """ "What did we do tonight?": her own notes, word for word. The model needed ten seconds to say the same. When nothing happened in the last day, what her games know about the week."""
        done = [line.removeprefix("- ") for line in self.day.games(channel, time.time(), more=False).splitlines()]
        lines = list(dict.fromkeys(done))[-8:]
        if lines:
            return "\n".join(["From my notes of the last day:", *(f"• {each}" for each in lines)])
        place = getattr(guild, "id", guild) or 0
        week = [text for _kind, text in self.anywhere.together.headlines(place, channel, self.post.at(place)["before"])]
        going = self.still_open(place, channel)
        if week or going:
            return "\n".join(["In my notes the last day is empty." + (" From the week:" if week else ""), *(f"• {each}" for each in week[:5]), *(["What waits here:", *(f"• {each}" for each in going)] if going else [])])
        return "My notes of the last day are empty. Say \"water the tree\", or `/duel` somebody."

    def still_open(self, place: int, channel: int) -> list[str]:
        """What somebody could go on with here, from the files of the games. No names, and nothing of what anybody wrote."""
        tree, wishes, lines = self.trees.at(place), len(self.canvas.at(place)["wishes"]), len(self.stories.at(channel))
        verse, board = self.poems.at(channel), self.crosses.kept.get(str(channel))
        capsules = [f"a time capsule, which opens <t:{int(each['at'])}:R>" for each in self.capsules.coming() if each["channel"] == channel]
        return list(filter(None, (
            f"our tree, watered {tree['water']} of {garden.FULL} times: \"water the tree\"" if tree["water"] else "",
            f"our island, with {found} of {island.WIDE * island.HIGH - 1} fields on the map: \"the island\"" if 0 < (found := len(self.island.at(place)["fields"]) - 1) < island.WIDE * island.HIGH - 1 else "",
            f"our picture, with {wishes} of {canvas.MOST} wishes: \"our picture\"" if 0 < wishes < canvas.MOST else "",
            f"a story without an end, {lines} {'line' if lines == 1 else 'lines'} so far: `/story`" if lines else "",
            "the word of the year, which wants words and votes until 7 January: \"the word of the year\"" if (day := datetime.now()).month == 1 and day.day < 7 and self.january.at(place)["words"] else "",
            f"a parcel with {parcel.LAYERS - len(box['days'])} layers of paper: \"the parcel\"" if (box := self.parcels.at(place)) and not box["done"] and box["days"] else "",
            "a poem that wants its next line: \"a poem for two\"" if verse and verse["lines"] and not verse["done"] else "",
            "a board with petals and leaves: \"noughts and crosses\"" if board and board["moves"] else "",
            "a story with holes, which needs words now" if channel in self.holes else "", *capsules[:1])))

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
        return bool(play.ODD.search(question) or play.SAYS.search(question)) or not ASKS.search(question) and not LEADS_IN.search(question) and bool(play.CHATS.search(question) or play.SIGHS_SO.search(question))

    async def banter(self, question: str, channel: int, who: int, recalls: bool = False, name: str = "") -> str:
        """An opinion on "bear or shark?" instead of a refusal. The model gets the question, what this friend and she said just before, and what the friend told her earlier this evening. Empty: this is one for the library."""
        owner = self.settings.owner_name
        if re.search(rf"{guard.whole(owner)}|{play.ABOUT_OWNER}", question, re.I):
            return play.pick(play.GUARDED).format(owner=owner)
        if play.COMPARES.search(question) or play.TOUCHY.search(question):
            return play.pick(play.DODGES)
        sad = (channel, who) in self.lately.sad
        mood = feelings.FOR_FRIEND if sad else feelings.FOR_LOW if (channel, who) in self.lately.low else ""
        likes = f"This friend likes {thing}. Mention it only when it fits." if (thing := self.friends.liking(who)) and not mood else ""
        lines = "\n".join(f"- They said: {asked}\n- You said: {answer}" for asked, answer in self.lately.before(channel, who, time.time()))
        told = "\n".join(f"- {each}" for each in self.lately.earlier(channel, who, time.time()) if not play.HEAVY.search(each))
        notes = "\n\n".join(filter(None, (  # not among the rules: those stay the same from line to line, and the model server reads them only once
            f"It is {year.moment_of(datetime.now())}. That is only so that you get no day wrong: do not mention it.",
            likes,
            f"What they told you earlier this evening. Come back to it only when it fits:\n{told}" if told else "",
            f"What was said just before, so that you know what \"it\" means. Do not repeat it:\n{lines}" if lines else "")))
        near = self.room.others(channel, who, time.time())
        near = room.near(near, question)
        thing, joke = ("", "") if mood or recalls or near and any(each.sad for each in near) else self.joke_for(channel, who, question)
        notes = "\n\n".join(filter(None, (notes, room.shown(near, self.settings.owner), near and name and f"The one who speaks to you now is {name}.", joke)))
        rules = f"{play.BANTER}\n{NO_GUESSES}" + (f"\n{mood}" if mood else "") + (play.RECALL if recalls else "")
        said = play.banter_in(await self.ask_model([], f"{notes}\n\nWhat they say now:\n{question}" if notes else question, rules, THINKS_IN_BANTER), owner, f"{question} {told} {lines} {joke} {' '.join(each.said for each in near if each.who != self.settings.owner)}")
        if thing and self.room.tried(channel, thing, said, time.time()):
            said = room.without_names(said, self.names_here(channel)) or play.pick(play.GO_ON)
        said = play.pick(guard.SECRET) if guard.tells_rules(said, play.BANTER) else play.pick(guard.KIND) if guard.is_mean(said) else play.pick(play.HARMLESS if play.ODD.search(question) and not mood else feelings.HERE if mood else play.GO_ON) if play.LOOKS.search(said) and not play.LOOKS.search(question) else guard.without_addresses(said)
        if not self.lately.may_ask(channel, said.rstrip(" \"'”").endswith("?")) and not sad:  # to somebody sad she may say "tell me about her"
            said = play.without_question(said)
        lent = said and play.ODD.search(question) and not mood and not feelings.is_serious(question) and self.lately.may_say_whose(channel) and random.random() < 0.25
        return f"{said} {play.pick(play.BORROWED).format(owner=owner)}" if lent else said

    async def nothing(self, whose: bool) -> tuple[str, str]:
        gif = await self.find_gif(random.choice(JEALOUS_GIFS)) if whose and random.random() < 0.3 else ""
        return f"{play.pick(NOTHING_FOUND, whose).format(owner=self.settings.owner_name)} {play.pick(play.OFFERS)}", gif

    async def look_up(self, question: str, before: list[dict[str, str]], guide: bool = False) -> list[str]:
        if self.library is None:
            return []
        found: list[str] = []
        try:
            if guide:
                return await asyncio.to_thread(self.library.guide, short_question(question))
            question, earlier = short_question(question), short_question(next((each["content"] for each in reversed(before) if each["role"] == "user"), ""))
            place = re.match(r"\W*(?!The\b|It\b|That\b|This\b|There\b|A\b)([A-Z]\w{3,}(?: [A-Z]\w+)*)", before[-1]["content"]) if before and re.search(r"\bthere\b", question) else None
            if place and (found := await asyncio.to_thread(self.library.look, in_book_words(re.sub(r"\bthere\b", f"in {place[1]}", question)))):  # where she has just been
                return found
            if not (earlier and FOLLOWS.search(question)):
                found = await asyncio.to_thread(self.library.look, in_book_words(question))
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

    def nobody_guessed(self, question: str, before: list[dict[str, str]]) -> str:
        """The question with a line beside it when the model could guess a he or a she from a name. Among the general rules it had no effect."""
        speaker = re.match(r"([^:\n]{1,40}): ", question)
        told = [each["content"] for each in before if each["role"] == "user"]
        names = [*(name for each in self.day.seen for name in each[3].values()), *(found[1] for each in told if (found := re.match(r"([^:\n]{1,40}): ", each)))]
        text = question[speaker.end():] if speaker else question
        hint = sakura_side.pronoun_hint(text, "\n".join(told), names)
        if not hint:
            return question
        return f"{hint}\n\n{question}" if "\n" in text else f"{question}\n\n{hint}"  # below a whole conversation it was taken for a part of it

    @staticmethod
    def without_the_hint(answer: str) -> str:
        """Now and then the model speaks of the line that it was given."""
        return re.sub(r"[^\n.!?]*\bpronouns?\b[^\n.!?]*[.!?]?", "", answer, flags=re.I).lstrip().rstrip(" \n-") or answer

    async def ask_model(self, before: list[dict[str, str]], question: str, persona: str, think: int = THINKS, people: bool = True, **more: Any) -> str:
        """One answer. An empty one is asked for once more: some models think until there is no room left for the answer. `people`: the answer may speak of somebody. `more` goes to the server as it is."""
        asked = self.nobody_guessed(question, before) if people else question
        wanted = request_for(self.settings, persona, before, asked) | more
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
                return self.without_the_hint(answer) if asked != question else answer
        raise ModelError("the answer was empty. If the model thinks aloud, raise LLM_MAX_TOKENS")

    async def post_to_model(self, wanted: dict[str, Any]) -> tuple[int, str]:
        """Status and body, when it is the turn of whoever asks."""
        async with self.rota.turn(crowd.ASKING.get(), crowd.ASKING.get() == self.settings.owner):
            return await self.when_it_is_there(wanted)

    async def when_it_is_there(self, wanted: dict[str, Any]) -> tuple[int, str]:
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
