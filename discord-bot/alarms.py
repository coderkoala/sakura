"""What happens by the clock: reminders, countdowns, the good morning, and the door while the owner works. A part of the bot."""

import asyncio
import contextlib
import logging
import random
import re
import time
from datetime import datetime, timedelta
from typing import Any

import discord

import nudges
import play
import reminders
import year
from brain import ModelError, clock, days, pieces
from widgets import GREEN, GREY, NOBODY, buttons

log = logging.getLogger("bot")
LOOKS_EVERY = 20.0
LATE_MORNING = 180  # minutes that a good morning can still come when the computer slept
RINGS_EVERY = 3.0
PATIENCE = 60.0  # seconds that one reminder may hold up the others
GIVES_UP = 10  # times that Discord may refuse the same reminder
MY_REMINDERS = re.compile(r"(?:(?:what|which|show|list|do i have|are there)\b.{0,20} )?(?:my |any )?reminders(?: (?:do i have|are (?:set|there)|set|left))?[?.!]*|(?:what|when) (?:do|will|are) you (?:going to )?(?:remind(?:ing)?|ping(?:ing)?) me(?: (?:about|of|for))?[?.!]*|what did i (?:ask|tell) you to remind me (?:of|about)[?.!]*", re.I)
AGAIN = re.compile(r"(?:again|it|that|this|once more|(?:about |of )?(?:it|that|this) again)?", re.I)
OFTEN = re.compile(r"\b(?:every|each) (?:\w+ )?(?:minute|hour|day|week|month|year|morning|afternoon|evening|night|weekday|weekend|(?:mon|tues|wednes|thurs|fri|satur|sun)day)s?\b|\b(?:once|twice|\w+ times) an? (?:hour|day|week|month|year)\b", re.I)


class Alarms:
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
            try:
                while self.unsaid:  # what Discord does not take now is said at the next look
                    words = self.unsaid[0]
                    await self.to_owner(f"⏰ {words}\n{nudges.fresh(nudges.kinds(words, now), self.pings.said)}")
                    self.unsaid.pop(0)
            finally:
                self.pings.nearly([*(["", now.timestamp(), words] for words in self.unsaid), *self.due.soon(now.timestamp())])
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
        hello = (nudges.NEW_YEAR if (now.month, now.day) == (1, 1) and not self.day.greeted(self.settings.owner, now) else nudges.fresh(nudges.MORNINGS, self.pings.said)).format(owner=self.settings.owner_name, year=now.year)
        pings = self.pings_of("today", now)
        guests = [each["name"] for each in self.pings.set.values() if each.get("name") and not each["channel"]]
        news = nudges.souvenir(self.pings.gone, now.date()) or (nudges.fresh(nudges.GREETS, self.pings.said).format(name=random.choice(guests)) if guests else "")
        self.pings.keep()
        return "\n".join(filter(None, (hello, day, pings, news and f"🎩 {news}")))

    def pings_of(self, day: str, now: datetime, aloud: bool = False) -> str:
        """What she will ping the owner about today or tomorrow: the calendar knows nothing of it."""
        midnight = datetime.combine(now.date() + timedelta(days=1), datetime.min.time())
        begins, ends = (now, midnight) if day == "today" else (midnight, midnight + timedelta(days=1))
        mine = [each for each in self.pings.coming() if each["people"] == [self.settings.owner] and begins.timestamp() < each["at"] < ends.timestamp()]
        at = (lambda each: f"{datetime.fromtimestamp(each['at']):%H:%M}") if aloud else (lambda each: f"<t:{int(each['at'])}:t>")
        return f"I ping you {day}: " + ", ".join(f"{at(each)} {each['words'][:80]}" for each in mine[:6]) + (f", and {len(mine) - 6} more" if len(mine) > 6 else "") if mine else ""

    async def to_owner(self, text: str, **more: Any) -> None:
        owner = self.get_user(self.settings.owner) or await self.fetch_user(self.settings.owner)
        for piece in pieces(text):
            await owner.send(piece, **more)
            more.pop("nonce", None)  # it stands for one message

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
        for some, moment in (((self.day, self.gnome, self.museum, self.crosses, self.poems, self.jar, self.evenings, self.canvas, self.nights, self.post, self.knocks), now.timestamp()), ((self.january, self.bingo, self.years), now), ((self.hints, self.firsts, self.parcels, self.questions), now.date())):
            for each in some:
                each.tidy(moment)
        if self.focus is not None and self.focus[0] <= now.timestamp():
            await self.open_door()
        due = self.pings.due(now.timestamp())
        for one in self.pings.ignored(now.timestamp()):
            if self.places.kept["nag"] and one["id"] not in {each["id"] for each in due}:
                with contextlib.suppress(discord.HTTPException):  # it rang already, so this one may be missed
                    await self.ping({**one, "at": now.timestamp()}, nudges.fresh(nudges.NAGS_GENTLE if nudges.is_serious(one["words"]) else nudges.NAGS, self.pings.said).format(who=f"<@{self.settings.owner}>", words=one["words"]), self.snooze(one["id"]))
        failed: Exception | None = None
        told = False  # one kind word is enough for all that ring together, and none stands beside a funeral
        grave = any(nudges.is_serious(each["words"]) for each in due)
        for one in due:
            if self.waits.get(one["id"], 0.0) > now.timestamp():
                continue
            if one["every"] and now.timestamp() - one["at"] > 3600 and reminders.after(one["every"], now, one["at"]) - now < timedelta(hours=1):
                self.pings.done(one, now)  # she was away, and the next one comes right away
                continue
            who = " ".join(f"<@{each}>" for each in one["people"])
            others = [each for each in one["people"] if each != self.settings.owner]
            quiet = grave and not nudges.is_serious(one["words"])
            text, told = self.nudge(one, who, now, told or quiet), told or not quiet
            party = "yearly" in (one["every"] or {}) and "hour" not in one["every"]
            wish = ("I was away, so this comes late, but with more love. " if now.timestamp() - one["at"] > 86400 else "") + random.choice(play.BIRTHDAYS).format(who=who)
            try:
                await asyncio.wait_for(self.call_out(one, now) if one.get("count") else self.ping(one, wish if party else text, self.snooze(one["id"], bool(others), party) if others or not party else None, **({"quiet": True} if others and not 7 <= now.hour < 23 else {})), PATIENCE)
            except Exception as exc:  # one that cannot go out must not hold up the others
                away = exc.status >= 500 or exc.status == 429 if isinstance(exc, discord.HTTPException) else not isinstance(exc, (AttributeError, LookupError, TypeError, ValueError))  # a mistake of mine does not go away by trying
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
        text = f"⏰ {who} {words}" if self.settings.owner in one["people"] else f"⏰ {who} {self.settings.owner_name} asks me to remind you: {words}"
        if now.timestamp() - one["at"] > 300:
            when = f"<t:{int(one['at'])}:f>"
            return f"{text}\n-# {f'(for {when})' if told and not one.get('name') else nudges.fresh(nudges.AWAY_GENTLE if nudges.is_serious(one['words']) else nudges.AWAY, self.pings.said).format(when=when)}"
        return text if told or not mine or words.startswith("Time is up") else f"{text}\n{nudges.fresh(nudges.kinds(words, now), self.pings.said)}"

    async def place(self, channel: int) -> Any:
        """The channel, or None when it is gone or closed to her. Right after a start Discord has not told her of every server yet, so she asks."""
        with contextlib.suppress(discord.Forbidden, discord.NotFound):
            return self.get_channel(channel) or await self.fetch_channel(channel)
        return None

    async def ping(self, one: dict[str, Any], text: str, view: discord.ui.View | None = None, quiet: bool = False) -> None:
        more: dict[str, Any] = {"allowed_mentions": discord.AllowedMentions(everyone=False, roles=False, users=[discord.Object(each) for each in one["people"]]), "nonce": f"{one['id']}{int(one['at'])}"[:25], **({"view": view} if view is not None else {})}
        if quiet:
            more["silent"] = True  # somebody else has set it, and they may be asleep
        place = await self.place(one["channel"]) if one["channel"] else None  # the nonce above: Discord takes the same ring only once, also when she did not hear that it went out
        try:
            if place is None:
                raise LookupError
            await place.send(text, **more)
        except (LookupError, discord.Forbidden, discord.NotFound):  # she is no member there, or no longer
            await self.to_owner(f"{text}\n-# I could not write this in <#{one['channel']}>." if one["channel"] else text, **more)

    @staticmethod
    def snooze(which: str, others: bool = False, party: bool = False) -> discord.ui.View:
        """Buttons that still work after a restart: `on_interaction` reads their names. Whoever did not set it can stop it with one press."""
        stop = [("No more of these", "🔕", f"remind:{which}:stop", GREY)] if others else []
        if party:
            return buttons(*stop)
        return buttons(("Done", "", f"remind:{which}:done", GREEN), *((label, "", f"remind:{which}:{minutes}", GREY) for minutes, label in ((10, "10 min"), (60, "1 hour"), (1440, "Tomorrow"))), *stop)

    def praise(self, one: dict[str, Any], private: bool) -> str:
        """For a "done" in words. In private she also says what else still waits."""
        said = self.finished(one)
        if not private or said == "✅":
            said = nudges.fresh(nudges.PRAISE_GENTLE if nudges.is_serious(one["words"]) else nudges.PRAISE, self.pings.said)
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

    def put_off(self, which: str, minutes: int, who: int = 0) -> str:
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
        alone = bool(who) and len(old["people"]) > 1  # one of several has pressed: nothing changes for the others
        if again and again["at"] <= at.timestamp() + 60:
            if not alone:
                self.pings.seen(which)
            return f"💤 it comes again <t:{int(again['at'])}:R> anyway"
        try:
            made = self.pings.later(which, at.timestamp(), who)
        except ValueError as exc:
            return str(exc)
        if not alone:
            self.pings.seen(which)
        said = f"💤 again <t:{int(at.timestamp())}:R>"
        if made["people"] != [self.settings.owner] or made["channel"]:
            return said
        if nudges.is_serious(made["words"]):
            said += f". {nudges.fresh(nudges.LATER_GENTLE, self.pings.said)}"
            self.pings.keep()
            return said
        if made["name"]:
            said += f". {nudges.fresh(nudges.STAYS, self.pings.said).format(name=made['name'])}"
        elif made["put"] >= nudges.NAMED_AT:
            made["name"] = nudges.name_for([*(each["name"] for each in self.pings.gone), *(each["name"] for each in self.pings.set.values() if each.get("name"))])
            said += f". {nudges.BORN.format(name=made['name'])}"
        else:
            said += f". {nudges.fresh(nudges.LATER, self.pings.said)}"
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
        match = re.search(r"(\d{4}-\d\d-\d\d \d\d:\d\d) *\| *(.+)", await self.ask_model([], rest, rules, people=False))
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
        if why := self.not_for_them(people, every):
            return why
        try:
            made = self.pings.add(at.timestamp(), words, channel, people or [self.settings.owner], every)
        except ValueError as exc:
            return str(exc)
        self.speaks_of(channel, made["id"])
        who = "you" if not people else " and ".join(f"<@{each}>" for each in people)
        return f"⏰ I will ping {who} <t:{int(made['at'])}:R>, <t:{int(made['at'])}:f>{', ' + reminders.told(every) if every else ''}: {made['words']}{once}{reminders.past_midnight(rest, at, datetime.now())}"

    def not_for_them(self, people: list[int], every: dict[str, Any] | None) -> str:
        """Why somebody is not pinged: they did not ask for it, so it must stay kind."""
        for each in [one for one in people if one != self.settings.owner]:
            if each in self.pings.out:
                return reminders.SAYS_NO.format(who=f"<@{each}>")
            if every and ("seconds" in every or not self.allowlist.allows(each)):
                return "Others I ping once a day at most: more would be nagging, and that I only do with you. 😌" if self.allowlist.allows(each) else f"Again and again I only ping people who know me. `!approve <@{each}>` lets them in, or let me do it once."
            if sum(each in one["people"] for one in self.pings.set.values()) >= reminders.A_FRIEND_HAS:
                return f"<@{each}> has {reminders.A_FRIEND_HAS} reminders from us already, and I want to stay welcome there. `/reminders` takes one away."
        return ""

    def speaks_of(self, channel: int, which: str = "") -> None:
        """Which reminder "it" is in this channel now. Nothing, when the talk went on to something else."""
        self.spoken.pop(channel, None)
        if which:
            self.spoken[channel] = which, time.monotonic()

    def spoken_of(self, channel: int) -> dict[str, Any] | None:
        which, at = self.spoken.get(channel, ("", 0.0))
        return self.pings.set.get(which) if time.monotonic() - at < reminders.STILL_MEANT else None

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
        said, here = self.without_me(message.content), message.channel.id if message.guild is not None else 0
        if MY_REMINDERS.fullmatch(said):
            await self.reply(message, self.coming(here or None))
            shown = [each["id"] for each in self.pings.coming() if here in (0, each["channel"])]
            self.speaks_of(here, shown[0] if len(shown) == 1 else "")
            return True
        one = self.spoken_of(here)  # before it is taken away
        if changed := self.changed(said, here):
            if here and one and not one["channel"]:  # it is kept between the two of them
                changed = await self.tell_alone(changed, "⏰ Changed. The rest I tell you alone. 💌")
            await self.reply(message, changed)
            if one and one["id"] not in self.pings.set:
                self.speaks_of(here)
            return True
        if (asked := reminders.wish(said)) is None:
            self.speaks_of(here)
            if here and (named := reminders.TAG_THEM.fullmatch(said)) and reminders.understood(named["rest"].strip(" .!,"), datetime.now()):
                await self.reply(message, f"Tag them, so that I ping the right one: remind @{named['who']} {named['rest'][:200]}", allowed_mentions=NOBODY)
                return True
            return False
        people, rest = asked
        if not here and [each for each in people if each not in (self.user.id, message.author.id)]:
            await self.reply(message, "Here only you would hear it. Say that in a server where they are, and I ping them there.")
            return True
        alone = here and not [each for each in people if each != self.user.id] and nudges.is_serious(rest)  # nobody else has to know of a doctor
        async with message.channel.typing():
            try:
                answer = await self.set_reminder(rest, [each for each in people if each != self.user.id], 0 if alone else here)
            except ModelError as exc:
                log.warning("No answer from the language model: %s", exc)
                answer = "I did not understand the time. Say it like this: remind me in 10 minutes to stretch."
        if alone and answer.startswith("⏰"):
            self.speaks_of(here, self.spoken.get(0, ("",))[0])
            answer = await self.tell_alone(answer, "⏰ Kept, and I will tell you alone. 💌")
        await self.reply(message, answer)
        return True

    async def tell_alone(self, words: str, said: str) -> str:
        """Writes something to the owner alone. What to say about it where others read along."""
        try:
            await self.to_owner(words)
            return said
        except discord.HTTPException as exc:
            log.warning("No direct message to the owner: %s", exc)
            return "⏰ Kept. I ping you in a direct message, if Discord lets me write to you. `/reminders` shows it."

    def changed(self, said: str, channel: int) -> str:
        """ "Snooze", "put the medicine one off by an hour" and "cancel the plumber reminder". Empty when it is about something else, such as the calendar."""
        now, it = datetime.now(), self.spoken_of(channel)
        if it and reminders.OFF.fullmatch(said):
            return self.taken_away(it)
        if (move := reminders.MOVE.fullmatch(said)) and (by := move["by"] or move["again"]):
            found = reminders.named_so(move["what"], self.here(self.pings.coming(), channel)) if move["what"] else [it] if it else []
            if len(found) == 1 and (at := reminders.moved(by, datetime.fromtimestamp(found[0]["at"]), now)):
                self.speaks_of(channel, found[0]["id"])
                return self.moved(found[0], at)
        if gone := reminders.CANCEL.fullmatch(said):
            found = reminders.named_so(gone["what"], self.here(self.pings.coming(), channel))
            if len(found) != 1:
                return "Which one? " + "; ".join(each["words"][:60] for each in found[:5]) if found else ""
            return self.taken_away(found[0])
        if not (asked := reminders.SNOOZE.fullmatch(said)):
            return ""
        what, by = asked["what"] or asked["other"] or "", asked["by"] or ""
        rang = self.here(self.pings.waiting(now.timestamp()), channel)
        rang = reminders.named_so(what, rang) if what else rang[-1:]
        coming = reminders.named_so(what, self.here(self.pings.coming(), channel)) if what and not rang else []
        if len(rang) + len(coming) != 1:
            return "Which one? " + "; ".join(each["words"][:60] for each in [*rang, *coming][:5]) if rang or coming else ""
        one = (rang or coming)[0]
        start = now if rang else datetime.fromtimestamp(one["at"])
        seconds = reminders.length(by) if by else 600.0
        at = start + timedelta(seconds=seconds) if seconds else reminders.moment(by, now)
        if at is None or at <= now:
            return "Until when? For example: snooze for 20 minutes, or: put it off until tomorrow at 9."
        if rang:
            return f"{self.put_off(one['id'], max(1, round((at - now).total_seconds() / 60)) if by != 'tomorrow' else 1440)}\n-# {one['words'][:200]}"
        return self.moved(one, at)

    def taken_away(self, one: dict[str, Any]) -> str:
        self.pings.drop(one["id"])
        return f"Taken away: {one['words'][:300]}{', ' + reminders.told(one['every']) if one['every'] else ''}, <t:{int(one['at'])}:f>."

    def moved(self, one: dict[str, Any], at: datetime) -> str:
        self.pings.move(one["id"], at.timestamp())
        return f"💤 <t:{int(at.timestamp())}:f> instead{', only this once' if one['every'] else ''}: {one['words'][:300]}"

    async def about_the_door(self, message: discord.Message) -> bool:
        """ "Focus for 25 minutes" and "open the door", as with `/focus`. Only the owner has a door."""
        said = self.without_me(message.content)
        if message.author.id != self.settings.owner or len(said) > 200:
            return False
        if self.focus is not None and reminders.OPENS.fullmatch(said):
            await self.reply(message, await self.guard_door(0, "", 0))
            return True
        if not (found := reminders.FOCUS.fullmatch(said)) or found["on"] and not found["first"]:  # "focus on the good things" is no work
            return False
        now, lasts = datetime.now(), (found["first"] or found["second"] or "for 25 minutes").lower()
        seconds = reminders.length(re.sub(r"^for ", "", lasts))
        until = now + timedelta(seconds=seconds) if seconds else reminders.moved(re.sub(r"^(?:until|till|for) ", "", lasts), now, now)
        if until is None:
            await self.reply(message, "Until when? For example: focus for 25 minutes, or: focus until six.")
            return True
        minutes = max(1, round((until - now).total_seconds() / 60))
        more = "" if minutes <= reminders.FOCUS_MOST else "\n-# Four hours are the most. Then you get up and eat something."
        await self.reply(message, await self.guard_door(min(minutes, reminders.FOCUS_MOST), found["on"] or found["that"] or "", message.channel.id if message.guild is not None else 0) + more)
        return True

    async def guard_door(self, minutes: int, on: str, channel: int) -> str:
        """Begins or ends the time in which friends hear that the owner is busy. What to say about it."""
        if self.focus_ping:  # a new one takes the place of the old one
            self.pings.drop(self.focus_ping)
        if not minutes:
            return "🚪 The door is open again. They missed you. I did not, I was right here." if await self.open_door() else "The door was open already."
        until = datetime.now() + timedelta(minutes=minutes)
        try:
            ping = self.pings.add(until.timestamp(), f"Time is up{f': {on[:100]}' if on else ''}. Stand up, drink something. 💧", channel, [self.settings.owner])
        except ValueError as exc:
            return str(exc)
        await self.guard(until.timestamp(), on[:100], ping["id"])
        return f"🚪 I am guarding the door until <t:{int(until.timestamp())}:t>: friends hear that you are busy. Go. I believe in you."

    def here(self, some: list[dict[str, Any]], channel: int) -> list[dict[str, Any]]:
        """The owner's own reminders, and in a server only those of that channel."""
        return [each for each in some if each["people"] == [self.settings.owner] and channel in (0, each["channel"])]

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
        guild = place.guild.id if place is not None and place.guild is not None else 0  # in private there is no page to bring
        if (at.month, at.day, at.hour, at.minute) == (1, 1, 0, 0) and year.phase(now.date()) == "first" and guild:
            page, view = self.anywhere.together.turn(guild, now)
            shown, when = self.day.turned.get(str(guild), ("", 0.0))
            page = "" if shown == "first" and now.timestamp() - when < year.GREETED else page  # somebody was faster than the clock
            opening = "🎆🎆🎆 **Midnight!** Everybody hug the person next to you, or your charger." if now.timestamp() - one["at"] < 300 else f"🎆 Midnight was <t:{int(one['at'])}:R>, and I was away. I ran, and the confetti is a little crumpled."
            words = f"{opening}\n{page}".strip()[:2000]
        await self.ping(one, words, view)
        if view:  # not before, or a second try comes without the page
            self.day.turn(guild, "first", now.timestamp())
