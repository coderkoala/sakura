"""The year bingo on Discord: guesses, cards and ticks, and the letter from the future. A part of the bot, and one of `Together`."""

import re
import time
from datetime import datetime
from typing import Any

import discord

import bingo
import guard
import fire
import holes
import play
import voice
import year
from brain import TOO_MANY
from widgets import BLUE, GREEN, GREY, NOBODY, OneText, buttons, chosen, for_friends, whisper

PEOPLE = re.compile(r"\W*(?:(?:and|so) )?(?:who(?: are|'re|'s| is) (?:(?:all )?(?:these|those|the)(?: \w+)? (?:people|guys|friends|folks|persons)|they(?: all)?|all of them|(?:every(?:body|one)|all) here|here)|who (?:was|has been|came|came by|wrote))(?: here| in here| in this channel)?\W*", re.I)
IN_A_SERVER = "Bingo belongs to a server, where others can guess, too. Say it to me there. 🎯"
NOT_YOURS = "Only the one who guessed it, or whom it is about, can do that. 🌸"


class Guessing:
    """What is said to her. A part of the bot."""

    async def about_the_bingo(self, message: discord.Message) -> bool:
        """ "Sakura, year bingo", "my guess: Bertil gets a hat", "my card", "it happened: the hat" and "take back my guess"."""
        said, who = self.without_me(message.content), message.author
        new, tick, back, card = bingo.GUESS.fullmatch(said), bingo.HAPPENED.fullmatch(said), bingo.BACK.fullmatch(said), bingo.CARD.fullmatch(said)
        page = bingo.SHOW.fullmatch(said)
        if not (new or tick or back or card or page):
            return False
        place, games = getattr(message.guild, "id", 0), self.anywhere.together
        if (tick or back or card) and not (place and self.bingo.at(place)["year"]):
            return False  # they mean something else that happened
        if not place:
            await self.reply(message, IN_A_SERVER)
            return True
        self.bingo.begins(place, datetime.now(), new=bool(new or page))
        view: Any = None
        if new:
            words, view = await games.new_guess(place, who, new["text"])
        elif card:
            words, view = games.my_card(place, who.id)
        elif tick:
            words, view = games.came_true((place, message.channel.id), who, tick["text"] or "")
        elif back:
            words = games.take_back(place, who.id, back["text"] or "")
        else:
            words, view = games.bingo_page(place)
        about = [discord.Object(each) for each in bingo.people_in(words) if view and new and each not in self.pings.out]
        await self.reply(message, words[:2000], allowed_mentions=discord.AllowedMentions(everyone=False, roles=False, users=about), **({"view": view} if view else {}))
        return True

    async def about_the_scores(self, message: discord.Message) -> bool:
        """ "Who is winning?", as with `/scores`."""
        if not play.SCORES.fullmatch(self.without_me(message.content)):
            return False
        await self.reply(message, self.anywhere.score_page(), allowed_mentions=NOBODY)
        return True

    async def about_the_letter(self, message: discord.Message) -> bool:
        """ "Sakura, a letter from the future", with "vm" read aloud. Nothing of it is kept."""
        aloud, said = voice.wanted(self.without_me(message.content))
        if not year.LETTER.fullmatch(said):
            return False
        words, plain = await self.anywhere.together.letter_from_then(message)
        await self.reply(message, words, allowed_mentions=NOBODY)
        if aloud and plain and (problem := await self.say(message, plain)):
            await self.reply(message, f"-# {problem}")
        return True

    async def about_the_holes(self, message: discord.Message) -> bool:
        """ "Sakura, a story with holes": everybody gives a word, and nobody knows what for."""
        if not holes.ASKS.fullmatch(self.without_me(message.content)):
            return False
        if await self.only_in_a_server(message, holes.IN_A_SERVER):
            return True
        here = message.channel.id
        if here in self.holes:
            await self.reply(message, "One is open already, a little further up. It still wants words. 🕳️")
            return True
        await holes.Holes(self, message.guild.id, here).begins(message.channel, holes.SECONDS)
        return True

    async def about_the_fire(self, message: discord.Message) -> bool:
        """ "Sakura, read it to us": whoever wants sits down, and she reads a story with her voice."""
        said = self.without_me(message.content)
        if not fire.ASKED.fullmatch(voice.wanted(said)[1] or said) and not fire.ASKED.fullmatch(said):
            return False
        here, who = message.channel.id, message.author.id
        if here in self.fires:
            await self.reply(message, "The fire is burning already, a little further up. There is a log free. 🪵")
            return True
        if who != self.settings.owner and not self.asked.take(who, now := time.time()):
            await self.reply(message, TOO_MANY.format(owner=self.settings.owner_name, at=self.asked.again(who, now)))
            return True
        one = fire.Fire(self, message, ours=bool(re.search(r"\bour\b", said, re.I)))
        if message.guild is None:  # nobody else can sit down
            await one.reads()
            return True
        await one.begins(message.channel, fire.SECONDS)
        return True

    def last_story(self, channel: int, ours: bool = False) -> list[str]:
        """What she can read there: the `/story` that goes on when they ask for "our story", and else the last one with holes. Without any name."""
        if ours and (lines := [each["text"] for each in self.stories.at(channel)]):
            while len(" ".join(lines)) > fire.LONGEST and len(lines) > 1:  # the newest are worth more
                lines.pop(0)
            return ["Our story so far.", *lines]
        told = self.told.get(channel)
        return told.parts() if told is not None and time.time() - told.at < fire.REMEMBERS else []

    async def about_the_people(self, message: discord.Message) -> bool:
        """ "Who are these people?", from the owner: who called her in this channel in the last day, and what they told everybody themselves."""
        if message.author.id != self.settings.owner or message.guild is None or not PEOPLE.fullmatch(self.without_me(message.content)):
            return False
        names = {who: name for _at, where, _what, people, _more in self.day.seen for who, name in people.items() if where == message.channel.id and who != self.settings.owner and self.anywhere.together.may_be_named(who)}
        lines = []
        for who, name in names.items():
            title, likes = self.friends.titles.get(str(who), {}).get("title"), self.friends.liking(who)
            lines.append(discord.utils.escape_markdown(", ".join(filter(None, (name, title, likes and f"likes {likes}")))))
        await self.reply(message, "Whom I heard here in the last day:\n" + "\n".join(f"• {each}" for each in lines) if lines else "Nobody but you has called me here in the last day. That is plenty of company for me. 😌", allowed_mentions=NOBODY)
        return True


class Cards:
    """The buttons of the bingo. A part of `Together`."""

    def bingo_page(self, place: int) -> tuple[str, discord.ui.View]:
        kept = self.bot.bingo
        cards = [("My card", "🎟️", "bingo:card", GREEN), ("It happened", "✅", "bingo:tick", GREY)] if kept.theirs(place) >= bingo.NEEDS else []
        if any(kept.at(-place)["cards"]):
            cards.append((f"My card of {kept.at(-place)['year']}", "🎟️", "bingo:old", GREY))
        return kept.show(place), buttons(("Add a guess", "🎯", "bingo:add", BLUE), *cards)

    def my_card(self, place: int, who: int) -> tuple[str, discord.ui.View]:
        """The card, or what is missing for one."""
        return (self.bot.bingo.face(place, who), buttons(("It happened", "✅", "bingo:tick", GREY))) if self.bot.bingo.card(place, who) else self.bingo_page(place)

    async def new_guess(self, place: int, who: Any, text: str) -> tuple[str, discord.ui.View | None]:
        """Takes a guess, or says why not. About somebody else it is only asked."""
        self.bot.bingo.begins(place, datetime.now())  # the form may have been open over midnight
        kept, text = self.bot.bingo, " ".join(text.split()).strip(" .\"“”")
        tagged = [each for each in dict.fromkeys(bingo.people_in(text)) if each != self.bot.user.id]
        known = {name for each in self.bot.day.seen for name in each[3].values()} | {self.bot.settings.owner_name}
        mine = guard.name(who.display_name)
        if why := bingo.why_not(re.sub(rf"(?<!\w){re.escape(mine)}(?!\w)", "Sakura", text, flags=re.I), known - {mine}) or kept.room(place, who.id, text):
            return why, None
        about = tagged[0] if tagged else who.id if re.search(r"\b(?:i|i'?ll|my|me)\b", text, re.I) or len(mine) > 1 and re.search(rf"(?<!\w){re.escape(mine)}(?!\w)", text, re.I) else 0
        if about and not self.bot.allowlist.allows(about):
            return "They do not play with us, so I leave them out of it. 🌸", None
        if about not in (0, who.id) and any(each["asks"] and each["who"] == who.id for each in kept.at(place)["guesses"].values()):
            return "One question at a time: I am still waiting for the yes to your last one. 🌸", None
        if why := await self.judged(who.id, re.sub(rf"<@!?\d+>|\bSakura\b|\bBertil\b|(?<!\w){re.escape(mine)}(?!\w)", "somebody", text, flags=re.I)):
            return why, None
        if about == who.id and not tagged:
            text = re.sub(r"\b(?:I'?ll|I will)\b", f"{mine} will", text) if re.match(r"I'?ll\b|I will\b", text) else text if mine.lower() in text.lower() else f"{mine}: {text}"
        if why := kept.room(place, who.id, text):  # they may have sent two while the first was read
            return why, None
        which = kept.guess(place, who.id, discord.utils.escape_markdown(text), about, time.time())
        if about not in (0, who.id):
            return f"<@{about}>, {mine} has a guess about you: “{text}”. May it go into our bingo?", buttons(("Yes, dare the year", "🎯", f"bingo:yes:{which}", GREEN), ("No", "", f"bingo:no:{which}", GREY))
        missing = bingo.NEEDS - kept.theirs(place)
        then = f"{missing} more, and I deal the cards" if missing > 0 else "Say \"my card\""
        return f"{play.pick(bingo.KEPT)} “{text}”\n-# {then}", buttons(("Add a guess", "🎯", "bingo:add", BLUE), *([("My card", "🎟️", "bingo:card", GREEN)] if missing <= 0 else []))

    async def judged(self, who: int, text: str) -> str:
        """Why not, when the words alone do not say that this is about somebody, or that it hurts. A name that nobody can look up is one too many."""
        async def answer(rules: str) -> str:
            return (await self.anywhere.quick(rules, text, 0, people=False, temperature=0))[0]

        listed, said, somebody = "", "", False
        if who == self.bot.settings.owner or self.bot.asked.take(who, time.time()):
            listed, said = await answer(bingo.NAMES), await answer(bingo.JUDGE)
            place = bingo.place_at_the_start(listed, text)
            somebody = bool(place) and "PERSON" in (await answer(bingo.PLACE.format(word=place))).upper() or bool(bingo.POINTS.search(text)) and "CERTAIN" in (await answer(bingo.DESCRIBED)).upper()
        if somebody or re.search(r":\s*person", listed, re.I) or "PERSON" in said.upper() or ":" not in listed and bingo.a_name_in(text):
            return bingo.TAG_THEM
        return bingo.NOT_THIS if "SORE" in said.upper() else ""

    def came_true(self, where: tuple[int, int], who: Any, text: str) -> tuple[str, discord.ui.View | None]:
        """ "It happened: the hat". With no words, or when several could be meant, there is a list."""
        kept, place, now = self.bot.bingo, where[0], datetime.now()
        if kept.at(place)["year"] > now.year:
            return self.not_begun(place), None
        found = [*kept.meant(place, text), *kept.meant(-place, text)] if text else []
        if len(found) == 1:
            return self.tick(where, who, found[0])
        there = {which: each for which, (_where, each) in kept.both(place).items()}
        old = {which for which, (home, _each) in kept.both(place).items() if home != place}
        left = [which for which in found or there if not there[which]["day"] and there[which]["about"] in (0, who.id)][:25]
        if not left or text and not found:
            return ("That is on none of the cards. \"Year bingo\" shows what we have. 🎯" if text else "Everything has happened already. What a year. 🎯"), None
        view = buttons()
        view.add_item(discord.ui.Select(placeholder="What has happened?", custom_id="bingo:pick", options=[discord.SelectOption(label=re.sub(r"\\(?=\W)|<@!?\d+>", "", there[which]["text"])[:100] or "?", value=which, description=f"from {kept.at(-place)['year']}" if which in old else None) for which in left]))
        return "Which one?", view

    def not_begun(self, place: int) -> str:
        coming = self.bot.bingo.at(place)["year"]
        return bingo.NOT_BEGUN.format(year=coming, at=int(datetime(coming, 1, 1).timestamp()))

    def tick(self, where: tuple[int, int], who: Any, which: str) -> tuple[str, discord.ui.View | None]:
        kept, today = self.bot.bingo, datetime.now().date()
        place = kept.home(where[0], which)
        if kept.at(place)["year"] > today.year:
            return self.not_begun(place), None
        one = kept.there(place).get(which)
        if one is None or one["day"]:
            return "That one is ticked already, or gone. 🌸", None
        if one["about"] not in (0, who.id):
            return f"That is for <@{one['about']}> to say. 🌸", None
        lines = kept.happened(place, which, today)
        self.bot.saw(where, f"A guess of our year bingo came true: “{one['text']}”.", [who] if one["about"] else [])
        bows = f"\n🎉 **Bingo!** A whole line for {' and '.join(f'<@{each}>' for each in lines)}." if lines else ""
        return f"{play.pick(bingo.TRUE)} “{one['text']}”{bows}", buttons(("Not yet!", "", f"bingo:undo:{which}", GREY))

    def take_back(self, place: int, who: int, text: str) -> str:
        """Whoever guessed it, whom it is about, and the owner take a guess out. Without words it is their last one."""
        kept, may = self.bot.bingo, lambda one: who in (one["who"], one["about"])
        all_of_them = {**kept.at(-place)["guesses"], **kept.at(place)["guesses"]}
        found = [which for which in all_of_them if text.strip(" .\"“”").lower() in all_of_them[which]["text"].lower()] if text else [which for which, one in all_of_them.items() if one["who"] == who][-1:]
        if len(found) != 1:
            return "Which one? Say it with its words: \"take back my guess: the hat\"."
        if not may(all_of_them[found[0]]) and who != self.bot.settings.owner:
            return NOT_YOURS
        kept.drop(kept.home(place, found[0]), found[0])
        return "Gone. Whoever had it on a card gets a petal there. 🌸"

    @for_friends
    async def bingo_button(self, interaction: discord.Interaction, what: str, which: str = "") -> None:
        kept, place, who = self.bot.bingo, interaction.guild_id, interaction.user
        if not place:
            return await whisper(interaction, IN_A_SERVER)
        kept.begins(place, datetime.now(), new=what == "add")
        if what == "old":
            return await whisper(interaction, kept.face(-place, who.id)[:2000] if str(who.id) in kept.at(-place)["cards"] else "You had no card in that one. This year's are fresh. 🌸")
        if what == "add":
            return await interaction.response.send_modal(OneText("What will the year bring?", "Something small and silly: Bertil gets a hat. No names", self.hand_in_a_guess))
        if what == "card":
            words, view = self.my_card(place, who.id)
            return await whisper(interaction, words[:2000], view=view)
        if what == "tick":
            words, view = self.came_true((place, interaction.channel_id), who, "")
            return await whisper(interaction, words, **({"view": view} if view else {}))
        if what == "pick":
            words, view = self.tick((place, interaction.channel_id), who, chosen(interaction))
            return await interaction.response.send_message(words[:2000], allowed_mentions=NOBODY, ephemeral=view is None, **({"view": view} if view else {}))
        place = kept.home(place, which)
        one = kept.at(place)["guesses"].get(which)
        if one is None:
            return await whisper(interaction, "That guess is no longer there. 🌸")
        if what == "undo":
            if one["about"] not in (0, who.id):
                return await whisper(interaction, f"That is for <@{one['about']}> to say. 🌸")
            if one["day"]:
                kept.happened(place, which, None)
            return await interaction.response.edit_message(content=f"↩️ Not yet: “{one['text']}”. The year has time.", view=None, allowed_mentions=NOBODY)
        if one["about"] != who.id:
            return await whisper(interaction, "Only the one it is about can say that. 😌")
        if what == "yes":
            kept.agreed(place, which)
        else:
            kept.drop(place, which)
        await interaction.response.edit_message(content=f"🎯 It is in, with a blessing: “{one['text']}”" if what == "yes" else "Then not. I have forgotten it already. 🌸", view=None, allowed_mentions=NOBODY)

    async def hand_in_a_guess(self, interaction: discord.Interaction, text: str) -> None:
        if not await self.anywhere.is_known(interaction):
            return
        if bingo.people_in(text) or "@" in text:  # nobody else sees what a form brings
            return await whisper(interaction, f"About somebody else? Say it here in the channel, so that they can answer: \"Sakura, my guess: {text[:200]}\"")
        await interaction.response.defer(ephemeral=True, thinking=True)
        words, view = await self.new_guess(interaction.guild_id, interaction.user, text)
        await interaction.followup.send(words[:2000], ephemeral=True, allowed_mentions=NOBODY, **({"view": view} if view else {}))
