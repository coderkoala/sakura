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
from widgets import GREEN, GREY, buttons

log = logging.getLogger("bot")
LOOKS_EVERY = 20.0
LATE_MORNING = 180  # minutes that a good morning can still come when the computer slept
RINGS_EVERY = 3.0
PATIENCE = 60.0  # seconds that one reminder may hold up the others
GIVES_UP = 10  # times that Discord may refuse the same reminder
MY_REMINDERS = re.compile(r"(?:(?:what|which|show|list)\b.{0,20} )?(?:my )?reminders(?: (?:do i have|are (?:set|there)))?[?.!]*", re.I)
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
        self.gnome.tidy(now.timestamp())
        self.museum.tidy(now.timestamp())
        self.crosses.tidy(now.timestamp())
        self.poems.tidy(now.timestamp())
        self.jar.tidy(now.timestamp())
        self.hints.tidy(now.date())
        self.firsts.tidy(now.date())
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
            quiet = grave and not nudges.is_serious(one["words"])
            text, told = self.nudge(one, who, now, told or quiet), told or not quiet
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
            return f"{text}\n-# {f'(for {when})' if told and not one.get('name') else nudges.fresh(nudges.AWAY_GENTLE if nudges.is_serious(one['words']) else nudges.AWAY, self.pings.said).format(when=when)}"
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
        return buttons(("Done", "", f"remind:{which}:done", GREEN), *((label, "", f"remind:{which}:{minutes}", GREY) for minutes, label in ((10, "10 min"), (60, "1 hour"), (1440, "Tomorrow"))))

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
        if changed := self.changed(said, 0 if message.guild is None else message.channel.id):
            await self.reply(message, changed)
            return True
        if (asked := reminders.wish(said)) is None:
            return False
        people, rest = asked
        here = message.channel.id if message.guild is not None else 0
        alone = here and not [each for each in people if each != self.user.id] and nudges.is_serious(rest)  # nobody else has to know of a doctor
        async with message.channel.typing():
            try:
                answer = await self.set_reminder(rest, [each for each in people if each != self.user.id], 0 if alone else here)
            except ModelError as exc:
                log.warning("No answer from the language model: %s", exc)
                answer = "I did not understand the time. Say it like this: remind me in 10 minutes to stretch."
        if alone and answer.startswith("⏰"):
            try:
                await self.to_owner(answer)
                answer = "⏰ Kept, and I will tell you alone. 💌"
            except discord.HTTPException as exc:
                log.warning("No direct message to the owner: %s", exc)
                answer = "⏰ Kept. I ping you in a direct message, if Discord lets me write to you. `/reminders` shows it."
        await self.reply(message, answer)
        return True

    def changed(self, said: str, channel: int) -> str:
        """ "Snooze", "put the medicine one off by an hour" and "cancel the plumber reminder". Empty when it is about something else, such as the calendar."""
        now = datetime.now()
        if gone := reminders.CANCEL.fullmatch(said):
            found = reminders.named_so(gone["what"], self.here(self.pings.coming(), channel))
            if len(found) != 1:
                return "Which one? " + "; ".join(each["words"][:60] for each in found[:5]) if found else ""
            self.pings.drop(found[0]["id"])
            return f"Taken away: {found[0]['words'][:300]}{', ' + reminders.told(found[0]['every']) if found[0]['every'] else ''}, <t:{int(found[0]['at'])}:f>."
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
        self.pings.move(one["id"], at.timestamp())
        return f"💤 <t:{int(at.timestamp())}:f> instead{', only this once' if one['every'] else ''}: {one['words'][:300]}"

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
        if (at.month, at.day, at.hour, at.minute) == (1, 1, 0, 0) and year.phase(now.date()) == "first" and place is not None:
            guild = place.guild.id
            page, view = self.anywhere.together.turn(guild)
            self.day.turn(guild, "first", now.timestamp())
            opening = "🎆🎆🎆 **Midnight!** Everybody hug the person next to you, or your charger." if now.timestamp() - one["at"] < 300 else f"🎆 Midnight was <t:{int(one['at'])}:R>, and I was away. I ran, and the confetti is a little crumpled."
            words = f"{opening}\n{page}"[:2000]
        await self.ping(one, words, view)
