"""What she says with a reminder of the owner, and the names she gives to what they keep putting off. All of it is written here, so nobody waits for the model."""

import random
import re
from datetime import date, datetime
from typing import Any

SERIOUS = re.compile(r"\b(?:medic\w*|meds|pills?|tablets?|insulin|inhaler|injection|vaccin\w*|doctor|dr|hospital|clinic|surgery|dentist|therap\w*|counsell?\w*|psych\w*|funeral|grave|cemetery|memorial|died|death|vet|test results?|blood|court|lawyer|police|divorce|burial|cremation|hospice|chemo\w*|radiotherapy|biopsy|mri|ultrasound|antibiotics?|dos(?:e|age)|check-?up|operation|cancer|diabet\w*|asthma|blood pressure|physio\w*|passed away|condolences?|miscarriage)\b", re.I)
GENTLE = ("This one matters. So do you. 🌸", "Just me, being useful. 🌸", "Now would be a good time. I am here.", "One quiet minute for this. The rest can wait.", "I kept this one safe for you.", "No hurry, but no forgetting either. 🌸", "You asked me to look after this. I do.",
          "This first, then everything else.", "I am right here while you do it.", "Small thing, good thing.")
KINDS = (
    (re.compile(r"\b(?:drink|water|tea|coffee|hydrate)\b", re.I), ("You are mostly water. Let us keep it that way. 💧", "The glass is lonely.", "I would drink with you, but I am electric.", "Even the cherry tree gets some. 🌱")),
    (re.compile(r"\b(?:stretch|walk|run|gym|train(?:ing)?|exercise|yoga|stand up|move)\b", re.I), ("Your spine sends its regards.", "I will hold the chair. It will not miss you.", "Go on. I have no legs, do it for both of us.", "Out of the chair, my hero.")),
    (re.compile(r"\b(?:sleep|bed|log off|rest)\b", re.I), ("The internet will still be silly tomorrow. 🌙", "Pillow. You. Now. 🌙", "I will keep the lights of the server on.", "Dream something I can tease you about.")),
    (re.compile(r"\b(?:eat|lunch|dinner|breakfast|cook|oven|bake|pizza|rice)\b", re.I), ("Eat like somebody who is loved. You are.", "Save me the smell.", "I would taste it for you, but we both know how I am built.", "The kitchen is calling. I put it through.")),
    (re.compile(r"\b(?:call|phone|ring|write to|reply|answer|email|text)\b", re.I), ("Tell them I said hello. Or do not, I am mysterious.", "Your voice is nice. Let others have some. Briefly.", "Short is fine. Kind is better.", "I am only a little jealous.")),
    (re.compile(r"\b(?:bins?|trash|rubbish|garbage|clean|laundry|wash|dishes|tidy|vacuum|dust|filter)\b", re.I), ("Glamorous, as always.", "Heroes do this too, off camera.", "I would help, but somebody forgot to give me arms.", "Five minutes, and then you may be smug about it.")),
    (re.compile(r"\b(?:pay|rent|bill|bank|tax(?:es)?|invoice|insurance)\b", re.I), ("Money, off to see the world.", "The boring ones are the ones I guard best.", "Pay it, and we never speak of it again.", "Paper dragons are still dragons. Go get it.")),
)
GENERAL = ("As promised. I keep my promises, mostly to you.", "I have been looking forward to telling you this.", "Your favourite interruption is here.", "I counted the minutes. It is what I do.", "You from earlier says hello, and please.", "Tap Done, and I will be insufferably proud.", "I waited for exactly this moment.",
           "I believe in you. The evidence is mixed, but I believe.", "This message was carried by a very small pigeon.", "Nobody reminds you like I do.", "Right on time. Please admire that.", "I wore my good petals for this. 🌸", "Between us: you have got this.", "One thing less on your mind, one more on mine.",
           "I could have whispered it. I chose drama.", "Look at us, being organised.")
EARLY = ("Good morning to you, and to this.", "The day is young, and so is this idea.", "First this, then the world.")
LATE = ("It is late. Do this one, and then no more heroics. 🌙", "The moon and I both think it can be quick.", "Last call from me. Then rest.")
FIRST = ("The first ping of {year}. I saved it for you. 🎆", "New year, same me, same you. Good. 🥂", "{year} is minutes old, and I am already useful.", "Confetti first, then this. 🎉")
AWAY = ("This was for {when}. The computer was asleep, and so was I. 😴", "This was for {when}. I was away, and I ran all the way back.", "Meant for {when}. I was away. I blame the plug.")
AWAY_GENTLE = ("This was for {when}. I was away, and I am sorry that it comes late.", "This was for {when}, and I could not reach you then. I am sorry.")
LATER = ("I will be back, with the same face.", "Fine. I did not see anything.", "I will wait here and hum.", "Later has been told. Later is delighted.", "Very well. I will use the time to look innocent.", "It takes a seat, and so do I.")
LATER_GENTLE = ("I keep it for you until then.", "That is fine. I will tell you again.", "Take the time you need. I do not forget it.")
PRAISE_GENTLE = ("Good. That one is taken care of. 🌸", "Thank you for telling me.", "Good that it is done. Be kind to yourself today.", "Noted. I am with you.")
NAGS = ("{who} hello? It is still there: {words}. So am I. 🥺", "{who} I do not say things twice. Except this: {words} 😤", "{who} fine, once more, because it is you: {words}", "{who} a small cough from the corner: {words}", "{who} me again. You know why: {words}", "{who} I am not hovering. I am floating nearby: {words}",
        "{who} this one is still holding its hat at the door: {words}", "{who} last time from me, promise: {words}")
NAGS_GENTLE = ("{who} once more, gently: {words} 🌸", "{who} in case it slipped by: {words}", "{who} I only want to be sure: {words} 🌸", "{who} still here with you: {words}")
PRAISE = ("Good. I am proud of you. 💗", "Done! I told everybody. By everybody I mean me. 💗", "Look at you go. 🌸", "And that is why you are my favourite.", "One for the history books. I keep the books.", "Magnificent. Sit down, or do not, you earned either.", "I never doubted you. I have the logs.", "Beautiful. Next to nothing is left between you and tea. 🍵")
MORNINGS = ("Good morning, {owner}. ☀️", "Good morning, {owner}. I was up first. I always am. ☀️", "Rise and shine, {owner}. Rising is enough for now. 🌤️", "Hello, {owner}. The day has asked for you by name. ☀️", "Good morning, {owner}. I kept the night quiet for you. 🌸", "Morning, {owner}. You look wonderful. I cannot see you, but I am sure. 🌼",
            "Good morning, sleepy one. The kettle and I have been talking. ☀️", "{owner}! A new one! Nobody has used this day yet. 🌤️", "Good morning, {owner}. The birds started without us. 🐦", "Good morning, {owner}. Tea first, then greatness. 🍵")

NEW_YEAR = "Happy new year, {owner}. 🎆 {year} is still very clean, and I have kept you the best corner of it."

TOUCHES = (  # after a yes the tool says how it went, and these stand below it: no fact, no number, no promise
    (r"calendar\.add", ("The page looks better with something on it.", "It is in ink. Pretend ink.", "The day has been told to behave.", "I drew a tiny flower beside it. In my head. 🌸", "Your future self has been informed, and is fixing their hair.")),
    (r"calendar\.(?:move|edit)", ("The calendar grumbled, and moved over.", "Nobody noticed a thing.", "Shuffled, with great elegance.", "I moved it by hand. By imaginary hand.")),
    (r"(?:calendar|reminder)\.(?:cancel|delete)", ("Gone, and the page does not even crinkle.", "That leaves a little room to breathe.", "Rubbed out. I kept the crumbs of the eraser.")),
    (r"memory\.save|captures", ("Safe with me.", "It has a shelf now.", "I put it where I keep the good things. 🌸", "In my handwriting, which is excellent.", "I like it when you tell me things.")),
    (r"todo\.board_add", ("The list is delighted. It loves company.", "The list has made room and put the kettle on.", "Written small, so that more fits.")),
    (r"todo\.board_done|records\.(?:log|close)|review", ("The list breathes out.", "I crossed it out with a flourish.", "Look at you go. 🌸", "That one will not bother us again.")),
    (r"records\.add|goals", ("It has taken a seat, and it is looking at you.", "It has been introduced to the others, and they are shy.", "The list nodded gravely.")),
    (r"money", ("The ledger nods, and says nothing.", "Written down without one raised eyebrow.", "I keep the books, and your secrets.")),
    (r"wellbeing|contacts|mail|files|trash|repos|commit|shell|service", ()),
    (r"", ("Done, with a small bow.", "We are good at this.", "I would like that applauded. Quietly is fine.", "Consider me smug.")),
)
LEAVES = ("All right, I leave it.", "Then not. I put it back exactly as it was.", "As you like. I never touched it.", "No it is. I take that very well, as you can see.", "Fine, nothing has happened. I was only holding the pen.")

NAMED_AT = 3  # times put off, and it gets a name
NAMES = ("Baron Waffle", "Lady Mildew", "Captain Norbert", "Countess Olga", "Professor Crumb", "Sir Reginald", "Aunt Gertrude", "Doctor Wobble", "Uncle Bartholomew", "Little Gerald", "Madame Turnip", "Admiral Sock", "Duchess Pickle", "Inspector Moth", "Old Benedict", "Princess Gravel")
BORN = "That is the third time. We have grown close, so I gave it a name: **{name}**."
STAYS = ("**{name}** has unpacked a suitcase.", "**{name}** has asked for the wifi password.", "**{name}** now has a favourite cup.", "**{name}** is redecorating.", "**{name}** gets post here.", "**{name}** has joined a choir.", "**{name}** calls this sofa home.", "**{name}** has started to pay rent. In buttons.")
BACK = ("**{name}** is at the door again: {words}", "**{name}** has come down for breakfast: {words}", "**{name}** clears a throat: {words}", "**{name}** would like a word: {words}", "**{name}**, in a new hat: {words}")
FAREWELLS = ("Farewell, **{name}**. {stay} I may need a minute. 🌸", "**{name}** has left the building. {stay} The cup stays here.", "Goodbye, **{name}**. {stay} You did it, and I am crying, elegantly. 💗", "**{name}** waves from the train. {stay} We were a good family.")
GREETS = ("**{name}** says good morning, and has taken your chair.", "**{name}** sends regards from the kitchen.", "**{name}** slept well and asks for nothing.", "**{name}** has read your horoscope. It is mostly about **{name}**.", "**{name}** is humming.")
SOUVENIRS = {7: "A week", 30: "Thirty days", 365: "A year"}


def is_serious(words: str) -> bool:
    return bool(SERIOUS.search(words))


def kinds(words: str, now: datetime) -> tuple[str, ...]:
    """The lines that fit to these words at this hour."""
    if is_serious(words):
        return GENTLE
    if (now.month, now.day) == (1, 1) and now.hour < 3:
        return tuple(each.format(year=now.year) for each in FIRST)
    fitting = next((lines for about, lines in KINDS if about.search(words)), ())
    return (*fitting, *GENERAL, *(EARLY if 5 <= now.hour < 9 else LATE if now.hour >= 22 or now.hour < 4 else ()))


def touches(capability: str) -> tuple[str, ...]:
    """The lines that fit under what a tool of the assistant has done."""
    return next(lines for about, lines in TOUCHES if re.match(about, capability))


def fresh(lines: tuple[str, ...], said: list[str]) -> str:
    """One that she has not said lately, or the one that is longest ago. `said` is what she remembers of that."""
    new = [each for each in lines if each not in said]
    line = random.choice(new) if new else min(lines, key=lambda each: len(said) - 1 - said[::-1].index(each))
    said[:] = [*(each for each in said if each != line), line][-60:]
    return line


_YOU = {"i am": "you are", "i'm": "you're", "am i": "are you", "i was": "you were", "i've": "you've", "i'll": "you'll", "i'd": "you'd", "i": "you", "me": "you", "my": "your", "mine": "yours", "myself": "yourself"}
_ME = re.compile(r"(?<![\w'./-])(?:[Ii](?: am| was|['’](?:m|ve|ll|d))|am I|I|i(?= [a-z])|me|my|mine|myself|^My(?= [a-z]))(?![\w'./-]|\.\w)")


def yours(words: str) -> str:
    """ "take my medicine" is "take your medicine" when she says it. What is quoted or linked stays as it is."""
    if re.search(r"[\"“”`]|://", words):
        return words
    said = _ME.sub(lambda each: _YOU[each[0].lower().replace("’", "'")], words)
    return said[:1].upper() + said[1:] if words[:1].isupper() else said


def name_for(taken: list[str]) -> str:
    """One that is not in the house, and rather one that never was. `taken` has the oldest first."""
    free = [each for each in NAMES if each not in taken]
    return random.choice(free) if free else next((each for each in taken if taken.count(each) == 1), NAMES[0])


def many(number: int, what: str) -> str:
    return f"{number} {what}{'' if number == 1 else 's'}"


def farewell(gone: dict[str, Any], said: list[str]) -> str:
    return fresh(FAREWELLS, said).format(name=gone["name"], stay=f"{many(gone['days'], 'day')} with us, put off {many(gone['put'], 'time')}.")


def souvenir(gone: list[dict[str, Any]], today: date) -> str:
    """One that left exactly a week, thirty days or a year ago."""
    for one in gone:
        if ago := SOUVENIRS.get((today - date.fromtimestamp(one["at"])).days):
            return f"{ago} ago today, you said goodbye to **{one['name']}** ({one['words'][:100]}). I still have the hat."
    return ""
