"""Which game would fit now? One line under an answer, at most once a day in a server, and never about a game that was played there in the last week. Kept are only days, and nobody's name."""

import random
import re
from datetime import date
from typing import Any

from brain import Kept

REST = 7  # days that a game rests after it was played or mentioned
GAMES = {  # when it fits, and what she says
    "museum": (r"\b(?:late|overslept|excuse|traffic|missed the (?:bus|train)|forgot|alarm clock|deadline)\b", "🖼️ For such cases we have a museum. Say \"Sakura, my excuse: the bus was a swan\"."),
    "jar": (r"\b(?:we had (?:so much )?fun|best (?:day|evening)|good news|so happy|made my day|we laughed|proud|i (?:passed|won(?!['’])|did it|got the job)|finally (?:done|finished))\b", "🫙 That belongs in our jar of good moments. Say \"Sakura, for the jar: …\"."),
    "tree": (r"\b(?:trees?|flowers?|garden|spring|plants?|forest|blossoms?|leaves|rain)\b", "🌱 We could grow a cherry tree here, one watering a day from each of you. Say \"Sakura, water the tree\"."),
    "island": (r"\b(?:travel\w*|trip|holidays?|vacation|sea|beach|ocean|maps?|islands?|mountains?|abroad|flight)\b", "🗺️ There is an island that nobody has a map of yet. Say \"Sakura, the island\"."),
    "picture": (r"\b(?:paint\w*|draw\w*|pictures?|colou?rs?|art|artists?|museum|galler(?:y|ies)|sketch\w*)\b", "🖼️ We have a picture that all of you may put something into, one wish a day. Say \"Sakura, for our picture: a fox at night\"."),
    "gnome": (r"\b(?:hide|hiding|hidden|lost my|find my|where (?:is|are) my|gardens?|keys)\b", "🧙 Speaking of lost things: a garden gnome lives here, and one of you may hide him. Say \"Sakura, where is the gnome?\"."),
    "story": (r"\b(?:books?|novels?|movies?|films?|stor(?:y|ies)|reading|writers?|dragons?|series)\b", "📖 We could write one ourselves, a line from each of you: `/story`."),
    "holes": (r"\b(?:funny|jokes?|silly|nonsense|waiting|five minutes|coffee break|words?|laugh\w*)\b", "🕳️ I have written a story, and some words are missing. Say \"Sakura, a story with holes\", and everybody gives one."),
    "duel": (r"\b(?:argue|argument|debate|bet|funniest|funnier|who would win|fight|rap|puns?|challenge)\b|\bor\b[^?]{2,20}\?", "⚔️ That could be settled properly, one silly line each: `/duel @friend`."),
    "fibs": (r"\b(?:fibs?|lie|lied|lying|liar|bluff\w*|poker face|fun facts?|did you know|fake|true or false|made (?:that|it) up)\b", "🎩 Who of you fibs best? Say \"Sakura, the hat of fibs\", and we find out."),
    "crosses": (r"\b(?:chess|board games?|cards|tic tac toe|checkers|ludo|strategy)\b", "🌸 I have a small board as well, for two: say \"Sakura, noughts and crosses\"."),
    "poem": (r"\b(?:poems?|poets?|poetry|rhymes?|haikus?|lyrics|verses?|sonnets?)\b", "✒️ Two of you could write one with me, slowly, a line each. Say \"Sakura, a poem for two\"."),
    "twenty": (r"\b(?:quiz|trivia|guess|riddles?|puzzles?|animals?|cats?|dogs?|whales?|penguins?)\b", "🤔 Now I am thinking of something, too. Say \"Sakura, twenty questions\", and find out what."),
    "bingo": (r"\b(?:predict\w*|guess(?:es|ing)?|this year|next year|will (?:it|we|somebody)|bingo|lottery|horoscope|future)\b", "🎯 That could go into our year bingo. Say \"Sakura, year bingo\"."),
    "parcel": (r"\b(?:parcels?|packages?|presents?|gifts?|deliver(?:y|ed)|unpack\w*|unwrap\w*|surprises?|birthdays?|curious|curiosity)\b", "📦 There is a parcel here without a sender. Say \"Sakura, the parcel\"."),
    "night": (r"\b(?:good ?night|(?:going|off|time) (?:to|for) bed|go to (?:bed|sleep))\b", "🏮 If you like, I stay up for you, and tell you in the morning who came by. Say \"Sakura, keep watch tonight\"."),
    "minds": (r"\b(?:same thought|same thing|mind reader|telepath\w*|read my mind|great minds|coincidence|exactly what i|thinking of)\b", "🧠 Shall we see how close your heads are? Say \"Sakura, one thought\", all you need is two of you and three minutes."),
    "paper": (r"\b(?:gossip\w*|the news|headlines?|journalis\w*|newspapers?|breaking)\b", "📰 We have a newspaper of our own, and it takes nothing seriously. Say \"Sakura, the newspaper\"."),
    "fire": (r"\b(?:co[sz]y|fireplaces?|campfires?|blankets?|fairy ?tales?|bedtime|audiobooks?|podcasts?|read aloud|snow(?:ing|s)?)\b", "🪵 That calls for a story by the fire, and I read it with my own voice. Say \"Sakura, read it to us\"."),
    "letter": (r"\b(?:letters?|postcards?|time (?:travel|machine)\w*|in (?:ten|five|a few) years|end of the year)\b", "✉️ The end of this year has already written to us. Say \"Sakura, a letter from the future\"."),
    "lost": (r"\b(?:socks?|umbrellas?|gloves?|scarf|scar(?:f|ve)s|swept|tidy\w*|clean(?:ed|ing)? up|lying around)\b", "🧦 I have swept up in here, and some odd things lie in a box. Say \"Sakura, lost and found\"."),
    "firsts": (r"\b(?:(?:my|our|the|for the) first|first time|resolutions?|new start|january)\b", "🥇 I keep a list of what happens for the first time this year. Say \"Sakura, the firsts of the year\"."),
    "today": (r"\b(?:party|celebrat\w*|cake|weekend|friday|festival)\b", "🎏 By the way, today is a holiday. I made it up. Say \"Sakura, what are we celebrating today?\"."),
}
WORDS = {name: re.compile(words, re.I) for name, (words, _line) in GAMES.items()}  # ready before the first who says hello
HIDDEN = ("minds", "parcel", "night", "paper", "fire", "letter", "lost", "firsts", "today")  # what the help does not name, or nobody finds: it goes first
ALONE = 1  # stands for the direct messages of the owner, so that no number of a person is kept
FOR_TWO = {"evenings": "🕯️ I have kept what you gave me on other evenings. Say \"our evenings\".", "lamp": "🕯️ We could end it properly, one line from you and the lamp out. Say \"close the day with me\"."}
EVENING = re.compile(r"\b(?:good night|night night|going to (?:bed|sleep)|off to bed|(?:what a|long|good|nice|full) (?:day|evening)|(?:the|my) day (?:is|was) (?:over|done|long|good|nice))\b", re.I)
BUSY = re.compile(r"\b(?:in a (?:hurry|rush|meeting)|(?:i am|i['’]?m|we are|we['’]re) (?:\w+ )?(?:busy|working)|no time|quickly|real quick|quick question|brb|got ?(?:ta|to) go|have to (?:go|run|work|finish)|asap|urgent\w*)\b", re.I)
SERIOUS = re.compile(r"\b(?:hurts?|pain|sick|ill|illness|doctor|hospital|died|death|dead|funeral|cancer|dose|medicine|pills?|pregnant|bleeding|fever|emergency|police|lawyer|court|debts?|rent|fired|divorce|broke up|smell\w*|smoke|burn\w*|gas|danger\w*|poison\w*|scared|afraid|worried|lonely|crying|help me|war|abus\w+|depress\w+|anxi\w+)\b", re.I)
OFF = re.compile(r"\W*(?:please )?(?:no more|no|stop(?: with)?(?: the| your)?|without) (?:tips|hints|game tips|ads|advertis\w+)(?: please| here)?\W*", re.I)
ON = re.compile(r"\W*(?:please )?(?:more |give us |your |the )?(?:tips|hints)(?: again| on| back)?(?: please)?\W*", re.I)
MEANS = {"about_the_fire": "fire", "about_the_tree": "tree", "about_the_gnome": "gnome", "about_the_museum": "museum", "about_the_jar": "jar", "about_our_picture": "picture", "about_the_island": "island", "about_the_crosses": "crosses", "about_the_fibs": "fibs", "about_the_poem": "poem", "about_the_bingo": "bingo", "about_the_holes": "holes", "about_today": "today", "about_twenty_questions": "twenty", "about_the_parcel": "parcel", "about_one_thought": "minds", "about_the_night": "night", "about_the_paper": "paper", "about_the_letter": "letter", "about_the_lost": "lost", "about_the_firsts": "firsts"}
PRESSED = {"mind": "minds", "parcel": "parcel", "lost": "lost", "post": "paper", "fire": "fire", "tree": "tree", "gnome": "gnome", "island": "island", "canvas": "picture", "cross": "crosses", "poem": "poem", "fib": "fibs", "bingo": "bingo", "story": "story", "holes": "holes", "duel": "duel"}


def sound(place: str, one: dict[str, Any]) -> bool:
    return bool(int(place)) and isinstance(one["off"], bool) and (not one["said"] or bool(date.fromisoformat(one["said"]))) and all(each in GAMES and date.fromisoformat(day) for each, day in one["rests"].items())


class Hints(Kept):
    good = staticmethod(sound)

    def at(self, place: int) -> dict[str, Any]:
        return self.kept.get(str(place)) or {"off": False, "said": "", "rests": {}}

    def _keep(self, place: int, today: date, **new: Any) -> None:
        one = {**self.at(place), **new}
        rests = {each: day for each, day in one["rests"].items() if (today - date.fromisoformat(day)).days < REST}
        self.write({**self.kept, str(place): {**one, "rests": rests}})

    def tidy(self, today: date) -> None:
        """Older days go. Where nothing is left and nothing is switched off, the server goes, too."""
        fresh = lambda day: bool(day) and (today - date.fromisoformat(day)).days < REST
        new = {place: {**one, "said": one["said"] if fresh(one["said"]) else "", "rests": {each: day for each, day in one["rests"].items() if fresh(day)}} for place, one in self.kept.items()}
        self.only({place: one for place, one in new.items() if one["off"] or one["said"] or one["rests"]})

    def switch(self, place: int, on: bool, today: date) -> None:
        self._keep(place, today, off=not on)

    def played(self, place: int, games: list[str], today: date) -> None:
        """Written down once a day for each game, however often it is played."""
        there = self.at(place)["rests"]
        if new := {each: today.isoformat() for each in games if each in GAMES and there.get(each) != today.isoformat()}:
            self._keep(place, today, rests={**there, **new})

    def fitting(self, place: int, text: str, today: date) -> str:
        """The line for a game that fits what was just said. It counts as said."""
        one = self.at(place)
        if one["off"] or one["said"] == today.isoformat():
            return ""
        rested = [each for each in GAMES if each not in one["rests"] or (today - date.fromisoformat(one["rests"][each])).days >= REST]
        fit = [each for each in rested if WORDS[each].search(text) and (each != "firsts" or today.month == 1)]
        fit = [each for each in fit if each in HIDDEN] or fit
        if not fit:
            return ""
        game = random.choice(fit)
        self._keep(place, today, said=today.isoformat(), rests={**one["rests"], game: today.isoformat()})
        return f"\n-# {GAMES[game][1]}"

    def alone(self, has_some: bool, today: date) -> str:
        """The line for the owner at the end of a day, once a week."""
        one, which = self.at(ALONE), "evenings" if has_some else "lamp"
        if one["off"] or one["said"] and (today - date.fromisoformat(one["said"])).days < REST:
            return ""
        self._keep(ALONE, today, said=today.isoformat())
        return f"\n-# {FOR_TWO[which]}"
